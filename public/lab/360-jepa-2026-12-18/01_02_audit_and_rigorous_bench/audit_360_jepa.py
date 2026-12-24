import copy
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
import yaml
from PIL import Image
from scipy.spatial.transform import Rotation

REPO = Path("/content/360-JEPA")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "external/vjepa2"))

from pano_jepa import models
from pano_jepa.data import normalize, read_erp
from pano_jepa.geometry import area, directions, masks, warp


def inspect_weights():
    print("\n" + "=" * 60)
    print("PART A: OFFICIAL CHECKPOINT INSPECTION (Sofilyzia/360-JEPA)")
    print("=" * 60)
    paths = {
        "360-JEPA-C": REPO / "weights/360-jepa-c-dinov3-l.pth",
        "360-JEPA-P": REPO / "weights/360-jepa-p-dinov3-l.pth",
    }
    states = {}
    for name, p in paths.items():
        sd = torch.load(p, map_location="cpu", weights_only=True)
        total_params = sum(v.numel() for v in sd.values())
        dtypes = sorted({str(v.dtype) for v in sd.values()})
        non_finite = sum((~torch.isfinite(v.float())).sum().item() for v in sd.values())
        sample_keys = list(sd.keys())[:6] + ["..."] + list(sd.keys())[-3:]
        print(f"[{name}] file={p.name}, keys={len(sd)}, params={total_params/1e6:.2f}M, dtypes={dtypes}, non_finite={non_finite}")
        print(f"  sample keys: {sample_keys}")
        states[name] = sd

    # Compare -C vs -P parameter divergence
    diffs = []
    rel_diffs = []
    for k in states["360-JEPA-C"]:
        a = states["360-JEPA-C"][k].float()
        b = states["360-JEPA-P"][k].float()
        d = (a - b).norm().item()
        denom = max(a.norm().item(), 1e-8)
        diffs.append(d)
        rel_diffs.append(d / denom)
    print(f"[Diff C vs P] total_l2={math.sqrt(sum(x*x for x in diffs)):.4f}, mean_rel_l2={np.mean(rel_diffs):.6f}, max_rel_l2={np.max(rel_diffs):.6f}")


def test_official_extract():
    print("\n" + "=" * 60)
    print("PART B: OFFICIAL extract.py END-TO-END INFERENCE")
    print("=" * 60)
    # Find real 2:1 panorama images inside repo docs/assets
    sample_imgs = sorted((REPO / "docs/assets/explorer-dit360").glob("*/rgb.webp"))
    assert sample_imgs, "No sample panoramas found in docs/assets/explorer-dit360"
    img_path = sample_imgs[0]
    with Image.open(img_path) as im:
        print(f"Sample image: {img_path.relative_to(REPO)}, size={im.size}, ratio={im.width/im.height:.2f}")
        if im.width != 2 * im.height:
            # Resize to exact 2:1 if needed
            fixed = REPO / "outputs/sample_2to1.png"
            fixed.parent.mkdir(parents=True, exist_ok=True)
            im.convert("RGB").resize((1024, 512), Image.Resampling.BICUBIC).save(fixed)
            img_path = fixed

    for cfg_name, ckpt_name, out_name in [
        ("configs/dino_c.yaml", "weights/360-jepa-c-dinov3-l.pth", "outputs/feat_c.pt"),
        ("configs/dino_p.yaml", "weights/360-jepa-p-dinov3-l.pth", "outputs/feat_p.pt"),
    ]:
        cmd = [
            sys.executable, str(REPO / "extract.py"),
            "--config", str(REPO / cfg_name),
            "--checkpoint", str(REPO / ckpt_name),
            "--image", str(img_path),
            "--output", str(REPO / out_name),
        ]
        t0 = time.time()
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        feat = torch.load(REPO / out_name, map_location="cpu", weights_only=True)
        print(f"extract.py ({ckpt_name}): {res.stdout.strip()} in {time.time()-t0:.2f}s | mean={feat.mean():.4f}, std={feat.std():.4f}, min={feat.min():.3f}, max={feat.max():.3f}")


@torch.inference_mode()
def test_spherical_equivariance_and_collapse():
    print("\n" + "=" * 60)
    print("PART C: 360-DEGREE ROTATION ALIGNMENT & ANTI-COLLAPSE AUDIT")
    print("=" * 60)
    device = "cuda"
    sample_imgs = sorted((REPO / "docs/assets/explorer-dit360").glob("*/rgb.webp"))[:5]
    erps = []
    for p in sample_imgs:
        with Image.open(p) as im:
            rgb = im.convert("RGB").resize((512, 256), Image.Resampling.BICUBIC)
            erps.append(torch.from_numpy(np.array(rgb)).permute(2, 0, 1))
    batch_rgb = torch.stack(erps).to(device)  # (B, 3, 256, 512)
    B = batch_rgb.shape[0]

    # Define 45-deg pitch/roll + 60-deg yaw 3D rotation
    rot_vec = np.array([[0.55, 0.55, 0.85]], dtype=np.float32)  # ~1.15 rad (~66 deg)
    mat_np = Rotation.from_rotvec(rot_vec).as_matrix().astype(np.float32)
    mat = torch.from_numpy(mat_np).to(device).expand(B, 3, 3)

    pixels = directions(256, 512, device)
    patches = directions(16, 32, device)
    weights = area(torch.arange(512, device=device)).view(1, 512)  # spherical solid angle weight

    x_upright = normalize(batch_rgb)  # (B, 3, 1, 256, 512)
    x_rot = warp(x_upright[:, :, 0], pixels, mat)[:, :, None]

    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    cfg_p = yaml.safe_load((REPO / "configs/dino_p.yaml").read_text())

    eval_models = [
        ("Random-Init DINOv3-L", models.Dino(None).eval().to(device)),
        ("360-JEPA-C (DINOv3-L)", models.encoder(cfg_c, REPO / "weights/360-jepa-c-dinov3-l.pth").eval().to(device)),
        ("360-JEPA-P (DINOv3-L)", models.encoder(cfg_p, REPO / "weights/360-jepa-p-dinov3-l.pth").eval().to(device)),
    ]

    perm = torch.randperm(512, generator=torch.Generator().manual_seed(0)).to(device)

    for label, model in eval_models:
        with torch.autocast("cuda", dtype=torch.bfloat16):
            f_up = model(x_upright).float()   # (B, 512, 1024)
            f_rot = model(x_rot).float()      # (B, 512, 1024)

        # Warp upright feature map into rotated frame using official periodic spherical interpolation
        grid_up = f_up.transpose(1, 2).reshape(B, 1024, 16, 32)
        f_up_warped = warp(grid_up, patches, mat).flatten(2).transpose(1, 2)  # (B, 512, 1024)

        cos_aligned = F.cosine_similarity(f_rot, f_up_warped, dim=-1)  # (B, 512)
        cos_unaligned = F.cosine_similarity(f_rot, f_up, dim=-1)       # (B, 512)
        cos_shuffled = F.cosine_similarity(f_rot, f_up_warped[:, perm, :], dim=-1)

        w_aligned = (cos_aligned * weights).sum() / (weights.sum() * B)
        w_unaligned = (cos_unaligned * weights).sum() / (weights.sum() * B)
        w_shuffled = (cos_shuffled * weights).sum() / (weights.sum() * B)

        # Anti-collapse metrics: token std and effective rank (SVD entropy)
        flat = f_up.reshape(-1, 1024)
        flat_centered = flat - flat.mean(dim=0, keepdim=True)
        chan_std = flat.std(dim=0).mean().item()
        s = torch.linalg.svdvals(flat_centered)
        p_s = (s ** 2) / (s ** 2).sum()
        eff_rank = torch.exp(-(p_s * (p_s + 1e-12).log()).sum()).item()

        print(
            f"[{label:22s}] "
            f"aligned_cos={w_aligned:.4f} | unaligned_cos={w_unaligned:.4f} | shuffled_cos={w_shuffled:.4f} | "
            f"margin(aligned-shuffled)={w_aligned - w_shuffled:.4f} | "
            f"chan_std={chan_std:.4f} | eff_rank={eff_rank:.1f}/1024"
        )
        del model
        torch.cuda.empty_cache()


def test_jepa_training_pipeline():
    print("\n" + "=" * 60)
    print("PART D: REAL JEPA TRAINING LOOP VERIFICATION (V-JEPA 2.1 PREDICTOR + EMA + BF16)")
    print("=" * 60)
    from app.vjepa_2_1.models.predictor import vit_predictor

    device = "cuda"
    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())

    # Initialize student from real 360-JEPA-C checkpoint, teacher as EMA deepcopy (stop-grad)
    student = models.encoder(cfg_c, REPO / "weights/360-jepa-c-dinov3-l.pth").to(device).train()
    teacher = copy.deepcopy(student).requires_grad_(False).eval()

    # Build exact V-JEPA 2.1 predictor matching pano_jepa/models.py
    predictor = vit_predictor(
        img_size=(256, 512),
        patch_size=16,
        num_frames=1,
        tubelet_size=1,
        embed_dim=1024,
        teacher_embed_dim=1024,
        predictor_embed_dim=384,
        depth=12,
        num_heads=12,
        num_mask_tokens=8,
        use_mask_tokens=True,
        use_rope=True,
        uniform_power=False,
        use_sdpa=True,
        use_silu=False,
        wide_silu=True,
        n_output_distillation=1,
        return_all_tokens=True,
        img_temporal_dim_size=1,
    ).to(device).train()
    for block in predictor.predictor_blocks:
        block.register_forward_pre_hook(models.rectangular_coords, with_kwargs=True)

    pred_params = sum(p.numel() for p in predictor.parameters())
    stu_params = sum(p.numel() for p in student.parameters())
    print(f"Student params: {stu_params/1e6:.2f}M | V-JEPA 2.1 Predictor params: {pred_params/1e6:.2f}M")

    # Prepare real panorama mini-batch (n=4 matching train.py microbatch)
    sample_imgs = sorted((REPO / "docs/assets/explorer-dit360").glob("*/rgb.webp"))[:4]
    lows, highs = [], []
    for p in sample_imgs:
        with Image.open(p) as im:
            rgb = im.convert("RGB")
            lows.append(torch.from_numpy(np.array(rgb.resize((512, 256), Image.Resampling.BICUBIC))).permute(2, 0, 1))
            highs.append(torch.from_numpy(np.array(rgb.resize((768, 384), Image.Resampling.BICUBIC))).permute(2, 0, 1))
    lo = torch.stack(lows).to(device)
    hi = torch.stack(highs).to(device)

    opt = torch.optim.AdamW(
        [
            {"params": student.parameters(), "lr": cfg_c["encoder_lr"]},
            {"params": predictor.parameters(), "lr": cfg_c["predictor_lr"]},
        ],
        weight_decay=cfg_c["weight_decay"],
    )

    pixels = directions(256, 512, device)
    patches = directions(16, 32, device)
    mgen = torch.Generator().manual_seed(420)
    rgen = np.random.RandomState(1234)
    n, width, gh, gw = 4, 1024, 24, 48

    # Snapshot teacher & student initial weights to verify stop-grad + EMA update
    t0_w = next(teacher.parameters()).detach().clone()
    s0_w = next(student.parameters()).detach().clone()

    torch.cuda.reset_peak_memory_stats()
    for step in range(1, 4):
        vis, hid = masks(n, mgen, device)
        axes = rgen.normal(size=(n, 3))
        axes /= np.linalg.norm(axes, axis=1, keepdims=True)
        mats = Rotation.from_rotvec(axes * rgen.uniform(0, np.pi / 2, (n, 1))).as_matrix()
        mat = torch.tensor(mats, device=device, dtype=torch.float32)

        x = warp(normalize(lo)[:, :, 0], pixels, mat)[:, :, None]
        image = normalize(hi)
        indices_for_logits = torch.cat([hid, vis], dim=1)

        with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
            tokens = teacher(image)  # (4, 1152, 1024)
        field = F.layer_norm(tokens.float(), (width,)).transpose(1, 2).reshape(n, width, gh, gw)
        aligned = warp(field, patches, mat).flatten(2).transpose(1, 2)
        targets = F.layer_norm(aligned, (width,)).gather(1, indices_for_logits[:, :, None].expand(-1, -1, width))

        with torch.autocast("cuda", dtype=torch.bfloat16):
            features = student(x, masks=[vis])  # visible-only (4, 256, 1024)
            a, b = predictor(features, vis, hid, mod="image")
            error = (torch.cat([a, b], dim=1).float() - targets).abs().mean(-1)
            w_hid = area(hid)
            w_vis = area(vis)
            loss_hid = (error[:, : hid.shape[1]] * w_hid).sum() / w_hid.sum()
            loss_vis = (error[:, hid.shape[1] :] * w_vis).sum() / w_vis.sum()
            loss = loss_hid + cfg_c["context_weight"] * loss_vis

        loss.backward()
        teacher_has_grad = any(p.grad is not None for p in teacher.parameters())
        grad_norm = torch.nn.utils.clip_grad_norm_(list(student.parameters()) + list(predictor.parameters()), 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)

        with torch.no_grad():
            torch._foreach_lerp_(list(teacher.parameters()), list(student.parameters()), 1 - cfg_c["ema"])

        print(
            f"Step {step}: loss={loss.item():.4f} (masked={loss_hid.item():.4f}, visible={loss_vis.item():.4f}) | "
            f"grad_norm={grad_norm.item():.4f} | student_vis_shape={tuple(features.shape)} | "
            f"pred_shapes=({tuple(a.shape)}, {tuple(b.shape)}) | teacher_has_grad={teacher_has_grad}"
        )

    t_delta = (next(teacher.parameters()) - t0_w).norm().item()
    s_delta = (next(student.parameters()) - s0_w).norm().item()
    peak_mib = torch.cuda.max_memory_allocated() / 2**20
    print(f"After 3 steps: student_delta={s_delta:.6e}, teacher_ema_delta={t_delta:.6e}, peak_vram={peak_mib:.1f} MiB")
    assert not teacher_has_grad, "Teacher should never receive gradients!"
    assert s_delta > 0 and t_delta > 0 and t_delta < s_delta, "EMA update invariant violated!"
    print("ALL JEPA TRAINING INVARIANTS VERIFIED SUCCESSFULLY!")


if __name__ == "__main__":
    inspect_weights()
    test_official_extract()
    test_spherical_equivariance_and_collapse()
    test_jepa_training_pipeline()
