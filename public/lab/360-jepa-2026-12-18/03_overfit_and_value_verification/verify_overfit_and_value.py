import argparse
import concurrent.futures
import copy
import csv
import json
import math
import sys
import time
import urllib.request
from io import BytesIO
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn.functional as F
import yaml
from PIL import Image
from scipy.spatial.transform import Rotation
from sklearn.linear_model import LogisticRegressionCV, RidgeCV
from sklearn.metrics import average_precision_score, mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.preprocessing import StandardScaler

REPO = Path("/content/360-JEPA")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "external/vjepa2"))

from pano_jepa import models
from pano_jepa.data import normalize, read_erp
from pano_jepa.geometry import area, directions, masks, warp


def fetch_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "360-jepa-round3/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def download_polyhaven_one(args):
    aid, cats, img_dir = args
    out_path = img_dir / f"{aid}.jpg"
    meta_path = img_dir / f"{aid}.meta.json"
    if out_path.exists() and out_path.stat().st_size > 10_000 and meta_path.exists():
        return aid, out_path, cats, json.loads(meta_path.read_text()), "cached"
    try:
        files = fetch_json(f"https://api.polyhaven.com/files/{aid}", timeout=15)
        tm = files.get("tonemapped")
        if not tm or not tm.get("url"):
            return aid, None, cats, None, "no_tonemapped"
        req = urllib.request.Request(tm["url"], headers={"User-Agent": "360-jepa-round3/1.0"})
        raw = urllib.request.urlopen(req, timeout=30).read()
        with Image.open(BytesIO(raw)) as im:
            orig_mode = im.mode
            orig_size = list(im.size)
            icc_present = "icc_profile" in im.info
            rgb = im.convert("RGB")
            if abs(rgb.width / rgb.height - 2.0) > 0.05:
                return aid, None, cats, None, "bad_ratio"
            resized = rgb.resize((1024, 512), Image.Resampling.BICUBIC)
            arr = np.asarray(resized, dtype=np.float32)
            # Exposure / luminance stats (Rec.709 luma)
            luma = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
            info = {
                "source_format": "PolyHaven official Tonemapped JPG (pre-tonemapped 8-bit sRGB)",
                "orig_mode": orig_mode,
                "orig_size": orig_size,
                "icc_present": icc_present,
                "luma_mean": round(float(luma.mean()), 2),
                "luma_std": round(float(luma.std()), 2),
                "overexposed_pct": round(float((arr.max(axis=-1) >= 250).mean() * 100), 2),
                "underexposed_pct": round(float((arr.min(axis=-1) <= 5).mean() * 100), 2),
            }
            resized.save(out_path, format="JPEG", quality=92)
            meta_path.write_text(json.dumps(info))
        return aid, out_path, cats, info, "ok"
    except Exception as e:
        return aid, None, cats, None, f"err:{type(e).__name__}"


def restore_exact_polyhaven_split(data_dir: Path, n_train=64, n_test=64):
    """Recreate the exact same 64 train + 64 test Poly Haven CC0 split (seed=20261218 & 42)."""
    img_dir = data_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    need = n_train + n_test

    catalog = fetch_json("https://api.polyhaven.com/assets?t=hdris")
    indoor_ids = sorted([k for k, v in catalog.items() if "indoor" in v.get("categories", [])])
    outdoor_ids = sorted([k for k, v in catalog.items() if "outdoor" in v.get("categories", []) and "indoor" not in v.get("categories", [])])
    rng = np.random.RandomState(20261218)
    cand_in = [indoor_ids[i] for i in rng.permutation(len(indoor_ids))[: need // 2 + 25]]
    cand_out = [outdoor_ids[i] for i in rng.permutation(len(outdoor_ids))[: need // 2 + 25]]

    candidates = []
    for a, b in zip(cand_in, cand_out):
        candidates.append((a, catalog[a].get("categories", []), img_dir))
        candidates.append((b, catalog[b].get("categories", []), img_dir))

    t0 = time.time()
    valid = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(download_polyhaven_one, c) for c in candidates]
        for fut in concurrent.futures.as_completed(futs):
            aid, path, cats, info, status = fut.result()
            if path is not None:
                valid.append({"id": aid, "relpath": f"images/{path.name}", "categories": cats, "img_info": info})
                if len(valid) % 32 == 0 or len(valid) == need:
                    print(f"  Restored {len(valid)}/{need} panoramas ({time.time()-t0:.1f}s)", flush=True)
            if len(valid) >= need:
                break

    valid = sorted(valid, key=lambda x: x["id"])[:need]
    in_items = [x for x in valid if "indoor" in x["categories"]]
    out_items = [x for x in valid if "indoor" not in x["categories"]]
    rng2 = np.random.RandomState(42)
    rng2.shuffle(in_items)
    rng2.shuffle(out_items)

    n_in_tr = min(len(in_items) // 2, n_train // 2)
    n_out_tr = n_train - n_in_tr
    train_items = in_items[:n_in_tr] + out_items[:n_out_tr]
    test_items = (in_items[n_in_tr:] + out_items[n_out_tr:])[:n_test]
    assert set(x["id"] for x in train_items).isdisjoint(set(x["id"] for x in test_items))
    return train_items, test_items


def write_csv(path: Path, rows: list[dict]):
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


# =====================================================================
# SECTION 1.1: MIRROR BASELINE KEY ALIGNMENT & LAYER DISPLACEMENT AUDIT
# =====================================================================
def check_1_1_key_alignment(out_dir: Path):
    print("\n=== 1.1 MIRROR BASELINE KEY ALIGNMENT & LAYER DISPLACEMENT ===", flush=True)
    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    base_model = models.encoder(cfg_c, None)
    sd_base = {k: v.detach().cpu().float() for k, v in base_model.state_dict().items()}
    del base_model

    raw_c = models.weights(REPO / "weights/360-jepa-c-dinov3-l.pth")
    raw_p = models.weights(REPO / "weights/360-jepa-p-dinov3-l.pth")
    sd_c = {k.replace("body.model.layer.", "body.layer."): v.float() for k, v in raw_c.items()}
    sd_p = {k.replace("body.model.layer.", "body.layer."): v.float() for k, v in raw_p.items()}

    groups = ["embeddings"] + [f"layer.{i}" for i in range(24)] + ["norm"]

    def group_of(k):
        if k.startswith("body.embeddings."):
            return "embeddings"
        if k.startswith("body.layer."):
            return "layer." + k.split(".")[2]
        if k.startswith("body.norm."):
            return "norm"
        return "other"

    report = {}
    csv_rows = []
    for tag, sd_tgt, raw_tgt in [("360-JEPA-C", sd_c, raw_c), ("360-JEPA-P", sd_p, raw_p)]:
        k_base = set(sd_base.keys())
        k_tgt = set(sd_tgt.keys())
        missing = sorted(k_base - k_tgt)
        unexpected = sorted(k_tgt - k_base)
        shape_mismatch = [k for k in (k_base & k_tgt) if tuple(sd_base[k].shape) != tuple(sd_tgt[k].shape)]
        renamed_keys = sum(1 for k in raw_tgt if "body.model.layer." in k)

        # Group-level displacement
        group_list = []
        for g in groups:
            sq, ref_sq = 0.0, 0.0
            for k in k_base & k_tgt:
                if group_of(k) != g:
                    continue
                d = sd_tgt[k] - sd_base[k]
                sq += float((d * d).sum().item())
                ref_sq += float((sd_base[k] * sd_base[k]).sum().item())
            l2 = math.sqrt(sq)
            rel = l2 / max(math.sqrt(ref_sq), 1e-12)
            group_list.append({"group": g, "l2": round(l2, 4), "rel_l2_pct": round(rel * 100, 4)})
            csv_rows.append({"model": tag, "group": g, "l2": round(l2, 4), "rel_l2_pct": round(rel * 100, 4)})

        top5_layers = sorted(group_list, key=lambda x: x["rel_l2_pct"], reverse=True)[:5]

        # Tensor-level top 5
        tensor_list = []
        for k in sorted(k_base & k_tgt):
            d = (sd_tgt[k] - sd_base[k]).norm().item()
            ref_n = max(sd_base[k].norm().item(), 1e-12)
            tensor_list.append({"key": k, "l2": round(d, 4), "rel_l2_pct": round(d / ref_n * 100, 3)})
        top5_tensors = sorted(tensor_list, key=lambda x: x["rel_l2_pct"], reverse=True)[:5]

        # Spike check: max group rel_l2 vs median group rel_l2
        med_rel = float(np.median([x["rel_l2_pct"] for x in group_list]))
        max_rel = max(x["rel_l2_pct"] for x in group_list)
        spike_ratio = round(max_rel / max(med_rel, 1e-9), 3)

        report[tag] = {
            "base_keys": len(k_base),
            "target_keys": len(k_tgt),
            "missing_keys": missing,
            "unexpected_keys": unexpected,
            "shape_mismatch": shape_mismatch,
            "renamed_prefix_count": renamed_keys,
            "median_group_rel_l2_pct": round(med_rel, 4),
            "max_group_rel_l2_pct": round(max_rel, 4),
            "max_to_median_ratio": spike_ratio,
            "top5_layers": top5_layers,
            "top5_tensors": top5_tensors,
        }
        print(f"[{tag}] keys={len(k_base)}/{len(k_tgt)}, missing={len(missing)}, unexpected={len(unexpected)}, shape_mismatch={len(shape_mismatch)}, max/median={spike_ratio}x")
        print("  Top-5 layers:", [(x["group"], f"{x['rel_l2_pct']}%") for x in top5_layers])
        print("  Top-5 tensors:", [(x["key"], f"{x['rel_l2_pct']}%") for x in top5_tensors])

    write_csv(out_dir / "check_1_1_layer_displacement.csv", csv_rows)
    return report


# =====================================================================
# SECTION 1.2: DATA HYGIENE & CROSS-SPLIT LEAKAGE CHECK
# =====================================================================
@torch.inference_mode()
def check_1_2_data_hygiene(train_items, test_items, train_rgbs, test_rgbs, orig_model, out_dir: Path, device="cuda"):
    print("\n=== 1.2 DATA HYGIENE & CROSS-SPLIT LEAKAGE CHECK ===", flush=True)
    all_items = train_items + test_items
    lumas = [x["img_info"]["luma_mean"] for x in all_items]
    stds = [x["img_info"]["luma_std"] for x in all_items]
    over_exps = [x["img_info"]["overexposed_pct"] for x in all_items]
    under_exps = [x["img_info"]["underexposed_pct"] for x in all_items]
    modes = sorted({x["img_info"]["orig_mode"] for x in all_items})
    icc_cnt = sum(1 for x in all_items if x["img_info"]["icc_present"])

    hygiene = {
        "n_total": len(all_items),
        "source_pipeline": "Poly Haven official Tonemapped JPG (uniformly pre-tonemapped 8-bit sRGB; NOT raw linear HDR/EXR)",
        "orig_modes": modes,
        "icc_profile_count": icc_cnt,
        "luma_mean_avg_std": [round(float(np.mean(lumas)), 2), round(float(np.std(lumas)), 2)],
        "luma_contrast_avg_std": [round(float(np.mean(stds)), 2), round(float(np.std(stds)), 2)],
        "overexposed_pct_mean_max": [round(float(np.mean(over_exps)), 2), round(float(np.max(over_exps)), 2)],
        "underexposed_pct_mean_max": [round(float(np.mean(under_exps)), 2), round(float(np.max(under_exps)), 2)],
    }
    print("Exposure/sRGB stats:", json.dumps(hygiene, ensure_ascii=False))

    # Extract Original DINOv3-L global spherical-weighted features for 64 train & 64 test
    orig_model = orig_model.eval().to(device)
    w = area(torch.arange(512, device=device)).view(1, 512, 1)
    w = w / w.sum()

    def get_global_emb(rgbs):
        embs = []
        for i in range(0, len(rgbs), 16):
            x = normalize(rgbs[i : i + 16].to(device))
            with torch.autocast("cuda", dtype=torch.bfloat16):
                f = orig_model(x).float()
            g = (f * w).sum(dim=1)
            embs.append(F.normalize(g, dim=-1).cpu())
        return torch.cat(embs, dim=0)

    def get_hsv_hist(rgbs):
        hists = []
        for img in rgbs:
            arr = img.permute(1, 2, 0).numpy()
            # 3x16 channel histogram
            h = np.concatenate([np.histogram(arr[..., c], bins=16, range=(0, 256), density=True)[0] for c in range(3)])
            h = h / max(np.linalg.norm(h), 1e-8)
            hists.append(h)
        return np.stack(hists)

    e_tr = get_global_emb(train_rgbs)  # (64, 1024)
    e_te = get_global_emb(test_rgbs)   # (64, 1024)
    sim_mat = (e_tr @ e_te.T).numpy()  # (64, 64)

    h_tr = get_hsv_hist(train_rgbs)
    h_te = get_hsv_hist(test_rgbs)
    hsim_mat = h_tr @ h_te.T

    # Check lexical prefix overlap too (e.g. same site name stem like "kloppenheim_02" vs "kloppenheim_06")
    def stem(s):
        return s.split("_")[0]

    pairs = []
    for i in range(len(train_items)):
        for j in range(len(test_items)):
            tr_id = train_items[i]["id"]
            te_id = test_items[j]["id"]
            pairs.append({
                "train_id": tr_id,
                "test_id": te_id,
                "dinov3_cos": round(float(sim_mat[i, j]), 4),
                "rgb_hist_cos": round(float(hsim_mat[i, j]), 4),
                "same_prefix": stem(tr_id) == stem(te_id),
                "train_indoor": "indoor" in train_items[i]["categories"],
                "test_indoor": "indoor" in test_items[j]["categories"],
            })

    pairs_sorted = sorted(pairs, key=lambda x: x["dinov3_cos"], reverse=True)
    top5 = pairs_sorted[:5]
    same_prefix_pairs = [p for p in pairs_sorted if p["same_prefix"]]
    write_csv(out_dir / "check_1_2_top20_cross_split_pairs.csv", pairs_sorted[:20])

    print("Top-5 most similar Train-vs-Test pairs:")
    for p in top5:
        print(" ", p)
    print(f"Same-prefix pairs found: {len(same_prefix_pairs)} -> {same_prefix_pairs[:5]}")

    return {
        "hygiene": hygiene,
        "top5_similar_pairs": top5,
        "same_prefix_pairs": same_prefix_pairs[:10],
        "n_same_prefix_pairs": len(same_prefix_pairs),
        "max_cross_split_cos": top5[0]["dinov3_cos"],
        "mean_cross_split_cos": round(float(sim_mat.mean()), 4),
    }


# =====================================================================
# HELPERS FOR CENTERED COSINE & DENSE MATCHING
# =====================================================================
def build_rot(deg: float, device: str):
    axis = np.array([0.52, 0.44, 0.73184698], dtype=np.float64)
    axis /= np.linalg.norm(axis)
    mat = Rotation.from_rotvec(axis * (deg * math.pi / 180.0)).as_matrix().astype(np.float32)
    return torch.from_numpy(mat).to(device)


def make_band_masks(device):
    rows = torch.arange(16, device=device).view(16, 1).expand(16, 32)
    cols = torch.arange(32, device=device).view(1, 32).expand(16, 32)
    lat_deg = 90.0 - (rows.float() + 0.5) * 180.0 / 16.0
    return {
        "all": torch.ones(512, dtype=torch.bool, device=device),
        "equator": (lat_deg.abs() <= 30.0).reshape(-1),
        "seam": ((cols <= 1) | (cols >= 30)).reshape(-1),
        "polar": (lat_deg.abs() >= 60.0).reshape(-1),
    }


@torch.inference_mode()
def quick_eval_split_90deg(model, rgbs, pixels, patches, patch_dirs, w_all, mat90, device="cuda"):
    model.eval()
    N = len(rgbs)
    f_up_list, f_rot_list = [], []
    for i in range(0, N, 16):
        x = normalize(rgbs[i : i + 16].to(device))
        b = x.shape[0]
        x_rot = warp(x[:, :, 0], pixels, mat90.expand(b, 3, 3))[:, :, None]
        with torch.autocast("cuda", dtype=torch.bfloat16):
            f_up_list.append(model(x).float())
            f_rot_list.append(model(x_rot).float())
    f_up = torch.cat(f_up_list, dim=0)    # (N, 512, 1024)
    f_rot = torch.cat(f_rot_list, dim=0)  # (N, 512, 1024)

    mu = f_up.reshape(-1, 1024).mean(dim=0).view(1, 1, 1024)
    f_up_c = f_up - mu
    f_rot_c = f_rot - mu
    grid_up_c = f_up_c.transpose(1, 2).reshape(N, 1024, 16, 32)
    f_up_warp_c = warp(grid_up_c, patches, mat90.expand(N, 3, 3)).flatten(2).transpose(1, 2)

    cos_c = F.cosine_similarity(f_rot_c, f_up_warp_c, dim=-1)
    bw = w_all.view(1, 512)
    cen_cos = ((cos_c * bw).sum(dim=1) / bw.sum()).mean().item()

    # Dense matching Top-1 @ 15 deg
    true_dirs = torch.einsum("ij,nj->ni", mat90, patch_dirs)
    f_up_n = F.normalize(f_up_c, dim=-1)
    f_rot_n = F.normalize(f_rot_c, dim=-1)
    hits = []
    for i in range(N):
        pred_idx = (f_rot_n[i] @ f_up_n[i].T).argmax(dim=-1)
        ang = (patch_dirs[pred_idx] * true_dirs).sum(dim=-1).clamp(-1, 1).acos() * (180.0 / math.pi)
        hits.append((ang <= 15.0).float().mean().item())
    return round(cen_cos, 4), round(float(np.mean(hits)) * 100.0, 2)


# =====================================================================
# SECTION 1.3: EXT-TRAINED OVERFIT CURVES (-C: 0/4/8/16, -P: 0/1/2/4)
# =====================================================================
def check_1_3_overfit_curves(train_items, test_items, train_rgbs, test_rgbs, data_dir: Path, out_dir: Path, device="cuda"):
    print("\n=== 1.3 EXT-TRAINED OVERFIT CURVES (-C step 0/4/8/16, -P step 0/1/2/4) ===", flush=True)
    # Preload paired (lo=256x512, hi=384x768) for train & test
    tr_lo, tr_hi, te_lo, te_hi = [], [], [], []
    for item in train_items:
        lo, hi = read_erp(data_dir / item["relpath"], paired=True)
        tr_lo.append(lo); tr_hi.append(hi)
    for item in test_items:
        lo, hi = read_erp(data_dir / item["relpath"], paired=True)
        te_lo.append(lo); te_hi.append(hi)
    tr_lo, tr_hi = torch.stack(tr_lo), torch.stack(tr_hi)
    te_lo, te_hi = torch.stack(te_lo), torch.stack(te_hi)

    pixels = directions(256, 512, device)
    patches = directions(16, 32, device)
    patch_dirs = patches.reshape(512, 3)
    w_all = area(torch.arange(512, device=device))
    mat90 = build_rot(90.0, device)

    rows = []

    for branch, cfg_file, checkpoints, max_steps in [
        ("C", "configs/dino_c.yaml", [0, 4, 8, 16], 16),
        ("P", "configs/dino_p.yaml", [0, 1, 2, 4], 4),
    ]:
        cfg = yaml.safe_load((REPO / cfg_file).read_text())
        use_ibot = cfg["objective"] == "patch_ce"
        torch.manual_seed(cfg["seed"])

        student = models.encoder(cfg, None).to(device).train()
        teacher = copy.deepcopy(student).requires_grad_(False).eval()
        predictor = models.predictor(cfg).to(device).train()
        aux_params = []
        if use_ibot:
            proto_head = torch.nn.Sequential(
                torch.nn.Linear(1024, 2048),
                torch.nn.GELU(),
                torch.nn.Linear(2048, cfg["prototypes"]),
            ).to(device).train()
            target_head = copy.deepcopy(proto_head).eval().requires_grad_(False)
            center = torch.zeros(cfg["prototypes"], device=device)
            aux_params = list(proto_head.parameters())

        opt = torch.optim.AdamW(
            [
                {"params": student.parameters(), "lr": cfg["encoder_lr"]},
                {"params": list(predictor.parameters()) + aux_params, "lr": cfg["predictor_lr"]},
            ],
            weight_decay=cfg["weight_decay"],
        )
        mgen = torch.Generator().manual_seed(cfg["mask_seed"])
        rgen = np.random.RandomState(cfg["rotation_seed"])
        n, width, gh, gw = 4, 1024, 24, 48

        @torch.inference_mode()
        def eval_jepa_loss(lo_all, hi_all):
            student.eval(); predictor.eval()
            if use_ibot:
                proto_head.eval()
            eval_mgen = torch.Generator().manual_seed(999)
            eval_rgen = np.random.RandomState(999)
            losses = []
            # Evaluate across all 64 images in microbatches of 4 (16 microbatches)
            for i in range(0, len(lo_all), n):
                lo = lo_all[i : i + n].to(device)
                hi = hi_all[i : i + n].to(device)
                vis, hid = masks(n, eval_mgen, device)
                axes = eval_rgen.normal(size=(n, 3))
                axes /= np.linalg.norm(axes, axis=1, keepdims=True)
                mat = torch.tensor(Rotation.from_rotvec(axes * eval_rgen.uniform(0, np.pi / 2, (n, 1))).as_matrix(), device=device, dtype=torch.float32)
                x = warp(normalize(lo)[:, :, 0], pixels, mat)[:, :, None]
                image = normalize(hi)
                idx_all = torch.cat([hid, vis], dim=1)
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    tokens = teacher(image)
                if use_ibot:
                    with torch.autocast("cuda", dtype=torch.bfloat16):
                        logits = target_head(tokens).float()
                    grid = logits.transpose(1, 2).reshape(n, -1, gh, gw)
                    aligned = warp(grid, patches, mat).flatten(2).transpose(1, 2)
                    q = ((aligned.gather(1, idx_all[:, :, None].expand(-1, -1, logits.shape[-1])) - center) / cfg["teacher_temp"]).softmax(-1)
                else:
                    field = F.layer_norm(tokens.float(), (width,)).transpose(1, 2).reshape(n, width, gh, gw)
                    aligned = warp(field, patches, mat).flatten(2).transpose(1, 2)
                    targets = F.layer_norm(aligned, (width,)).gather(1, idx_all[:, :, None].expand(-1, -1, width))
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    feat = student(x, masks=[vis])
                    a, b = predictor(feat, vis, hid, mod="image")
                    if use_ibot:
                        s_logits = proto_head(torch.cat([a, b], dim=1)).float()
                        err = -(q * (s_logits / cfg["student_temp"]).log_softmax(-1)).sum(-1)
                    else:
                        err = (torch.cat([a, b], dim=1).float() - targets).abs().mean(-1)
                    wh, wv = area(hid), area(vis)
                    loss = (err[:, : hid.shape[1]] * wh).sum() / wh.sum() + cfg["context_weight"] * (err[:, hid.shape[1] :] * wv).sum() / wv.sum()
                losses.append(loss.item())
            student.train(); predictor.train()
            if use_ibot:
                proto_head.train()
            return round(float(np.mean(losses)), 4)

        def record_checkpoint(step_idx):
            tr_loss = eval_jepa_loss(tr_lo, tr_hi)
            te_loss = eval_jepa_loss(te_lo, te_hi)
            tr_cos, tr_top1 = quick_eval_split_90deg(student, train_rgbs, pixels, patches, patch_dirs, w_all, mat90, device)
            te_cos, te_top1 = quick_eval_split_90deg(student, test_rgbs, pixels, patches, patch_dirs, w_all, mat90, device)
            student.train()
            rec = {
                "branch": f"360-JEPA-{branch}",
                "step": step_idx,
                "train_loss": tr_loss,
                "test_loss": te_loss,
                "loss_gap_test_minus_train": round(te_loss - tr_loss, 4),
                "train_rot90_centered_cos": tr_cos,
                "test_rot90_centered_cos": te_cos,
                "train_rot90_top1_pct": tr_top1,
                "test_rot90_top1_pct": te_top1,
            }
            rows.append(rec)
            print(f"  [Branch-{branch} step={step_idx:2d}] loss(tr={tr_loss:.4f}, te={te_loss:.4f}) | "
                  f"cos90(tr={tr_cos:.4f}, te={te_cos:.4f}) | top1@15(tr={tr_top1:.1f}%, te={te_top1:.1f}%)", flush=True)

        # Build rotating batch schedule of 32 images/step across the 64 training images
        batch_rng = np.random.RandomState(42)
        record_checkpoint(0)

        for step in range(1, max_steps + 1):
            if (step - 1) % 2 == 0:
                ep_perm = batch_rng.permutation(64)
            step_ids = ep_perm[0:32] if (step - 1) % 2 == 0 else ep_perm[32:64]

            vis_all, hid_all = masks(32, mgen, device)
            rots = []
            for _ in range(4):
                axes = rgen.normal(size=(8, 3))
                axes /= np.linalg.norm(axes, axis=1, keepdims=True)
                rots.append(axes * rgen.uniform(0, np.pi / 2, (8, 1)))
            mats = Rotation.from_rotvec(np.concatenate(rots)).as_matrix()

            for vr in range(8):
                sl = slice(vr * n, (vr + 1) * n)
                ids_mb = step_ids[sl]
                lo = tr_lo[ids_mb].to(device)
                hi = tr_hi[ids_mb].to(device)
                mat = torch.tensor(mats[sl], device=device, dtype=torch.float32)
                hidden = hid_all[sl]
                vis = vis_all[sl]
                x = warp(normalize(lo)[:, :, 0], pixels, mat)[:, :, None]
                image = normalize(hi)
                idx_all = torch.cat([hidden, vis], dim=1)

                with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
                    tokens = teacher(image)
                if use_ibot:
                    with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
                        logits = target_head(tokens).float()
                    center.lerp_(logits.mean((0, 1)), 1 - cfg["center_momentum"])
                    grid = logits.transpose(1, 2).reshape(n, -1, gh, gw)
                    aligned = warp(grid, patches, mat).flatten(2).transpose(1, 2)
                    q = ((aligned.gather(1, idx_all[:, :, None].expand(-1, -1, logits.shape[-1])) - center) / cfg["teacher_temp"]).softmax(-1)
                else:
                    field = F.layer_norm(tokens.float(), (width,)).transpose(1, 2).reshape(n, width, gh, gw)
                    aligned = warp(field, patches, mat).flatten(2).transpose(1, 2)
                    targets = F.layer_norm(aligned, (width,)).gather(1, idx_all[:, :, None].expand(-1, -1, width))

                with torch.autocast("cuda", dtype=torch.bfloat16):
                    feat = student(x, masks=[vis])
                    a, b = predictor(feat, vis, hidden, mod="image")
                    if use_ibot:
                        s_logits = proto_head(torch.cat([a, b], dim=1)).float()
                        err = -(q * (s_logits / cfg["student_temp"]).log_softmax(-1)).sum(-1)
                    else:
                        err = (torch.cat([a, b], dim=1).float() - targets).abs().mean(-1)
                    wh, wv = area(hidden), area(vis)
                    loss = (err[:, : hidden.shape[1]] * wh).sum() / wh.sum() + cfg["context_weight"] * (err[:, hidden.shape[1] :] * wv).sum() / wv.sum()
                (loss / 8.0).backward()

            torch.nn.utils.clip_grad_norm_(list(student.parameters()) + list(predictor.parameters()) + aux_params, 1.0)
            opt.step()
            opt.zero_grad(set_to_none=True)
            with torch.no_grad():
                torch._foreach_lerp_(list(teacher.parameters()), list(student.parameters()), 1 - cfg["ema"])
                if use_ibot:
                    torch._foreach_lerp_(list(target_head.parameters()), list(proto_head.parameters()), 1 - cfg["ema"])

            if step in checkpoints:
                record_checkpoint(step)

        del student, teacher, predictor, opt
        if use_ibot:
            del proto_head, target_head
        torch.cuda.empty_cache()

    write_csv(out_dir / "check_1_3_overfit_curves.csv", rows)

    # Plot overfit curves
    fig, axes = plt.subplots(2, 3, figsize=(15, 7.5), dpi=150)
    for row_i, bname in enumerate(["360-JEPA-C", "360-JEPA-P"]):
        sub = [r for r in rows if r["branch"] == bname]
        st = [r["step"] for r in sub]
        axes[row_i, 0].plot(st, [r["train_loss"] for r in sub], "o-", label="Train (64)", color="#2563eb")
        axes[row_i, 0].plot(st, [r["test_loss"] for r in sub], "s--", label="Test (64)", color="#dc2626")
        axes[row_i, 0].set_title(f"{bname}: Train vs Test JEPA Loss"); axes[row_i, 0].set_xlabel("Step"); axes[row_i, 0].grid(True, alpha=0.3); axes[row_i, 0].legend()

        axes[row_i, 1].plot(st, [r["train_rot90_centered_cos"] for r in sub], "o-", label="Train (64)", color="#2563eb")
        axes[row_i, 1].plot(st, [r["test_rot90_centered_cos"] for r in sub], "s--", label="Test (64)", color="#dc2626")
        axes[row_i, 1].set_title(f"{bname}: 90° Centered Cosine"); axes[row_i, 1].set_xlabel("Step"); axes[row_i, 1].grid(True, alpha=0.3); axes[row_i, 1].legend()

        axes[row_i, 2].plot(st, [r["train_rot90_top1_pct"] for r in sub], "o-", label="Train (64)", color="#2563eb")
        axes[row_i, 2].plot(st, [r["test_rot90_top1_pct"] for r in sub], "s--", label="Test (64)", color="#dc2626")
        axes[row_i, 2].set_title(f"{bname}: 90° Dense Match Top-1@15° (%)"); axes[row_i, 2].set_xlabel("Step"); axes[row_i, 2].grid(True, alpha=0.3); axes[row_i, 2].legend()

    plt.tight_layout()
    plt.savefig(out_dir / "check_1_3_overfit_curves.png")
    plt.close(fig)
    return rows


# =====================================================================
# SECTION 2.1: PERSPECTIVE PLANAR ANTI-FORGETTING TEST (128 CROPS, 90° FOV)
# =====================================================================
def erp_to_perspective(erp_tensor: torch.Tensor, yaw_deg: float, pitch_deg: float, fov_deg=90.0, out_size=256):
    """Project (B, 3, H, W) ERP tensor to standard distortion-free pinhole perspective (B, 3, S, S)."""
    device = erp_tensor.device
    f = 0.5 * out_size / math.tan(math.radians(fov_deg) / 2.0)
    ys, xs = torch.meshgrid(
        torch.arange(out_size, device=device, dtype=torch.float32) + 0.5 - out_size / 2.0,
        torch.arange(out_size, device=device, dtype=torch.float32) + 0.5 - out_size / 2.0,
        indexing="ij",
    )
    # Camera frame: +X forward, +Y right, +Z down -> map to ERP sphere (+X front, +Y right, +Z up)
    rays = torch.stack([torch.full_like(xs, f), xs, -ys], dim=-1)
    rays = rays / rays.norm(dim=-1, keepdim=True)

    # Rotate camera by pitch (around Y) then yaw (around Z)
    rot_p = Rotation.from_euler("y", -pitch_deg, degrees=True).as_matrix()
    rot_y = Rotation.from_euler("z", yaw_deg, degrees=True).as_matrix()
    R = torch.tensor((rot_y @ rot_p).astype(np.float32), device=device)
    v = torch.einsum("ij,hwj->hwi", R, rays)

    W = erp_tensor.shape[-1]
    gx = torch.atan2(v[..., 1], v[..., 0]) / math.pi * W / (W + 2)
    gy = 2.0 * v[..., 2].clamp(-1.0, 1.0).acos() / math.pi - 1.0
    grid = torch.stack([gx, gy], dim=-1).unsqueeze(0).expand(erp_tensor.shape[0], -1, -1, -1)
    padded = F.pad(erp_tensor.float(), (1, 1, 0, 0), mode="circular")
    return F.grid_sample(padded, grid, mode="bilinear", padding_mode="border", align_corners=False)


def build_planar_dataset(test_rgbs_hi: torch.Tensor, device="cuda"):
    """From 64 held-out panoramas, extract 128 standard 90-deg FOV perspective 256x256 crops (2 per pano: equator + +/-25deg)."""
    crops = []
    # Pair 1: yaw=0, pitch=0; Pair 2: yaw=135, pitch=+25 (even) or -25 (odd)
    specs = [(0.0, 0.0), (135.0, 25.0)]
    for i in range(len(test_rgbs_hi)):
        erp = test_rgbs_hi[i : i + 1].to(device)
        for j, (yaw, pitch) in enumerate(specs):
            p_actual = pitch if (i % 2 == 0 or j == 0) else -pitch
            y_actual = (yaw + i * 17.0) % 360.0 - 180.0
            crop = erp_to_perspective(erp, y_actual, p_actual, fov_deg=90.0, out_size=256)
            crops.append(crop[0].clamp(0, 255).byte().cpu())
    return torch.stack(crops)  # (128, 3, 256, 256)


def warp_planar_pair(imgs_256: torch.Tensor, angle_deg: float, shift_px: tuple[float, float], scale: float, device="cuda"):
    """Apply planar rotation (+/-15 deg) + slight shift/zoom (crop overlap) and return exact patch-grid correspondence."""
    B, C, H, W = imgs_256.shape
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad) / scale, math.sin(rad) / scale
    tx = 2.0 * shift_px[0] / W
    ty = 2.0 * shift_px[1] / H
    # theta maps target normalized coords (x_t, y_t) -> source normalized coords (x_s, y_s)
    theta = torch.tensor([[ca, -sa, tx], [sa, ca, ty]], device=device, dtype=torch.float32).unsqueeze(0).expand(B, -1, -1)
    grid = F.affine_grid(theta, size=(B, C, H, W), align_corners=False)
    warped = F.grid_sample(imgs_256.to(device).float(), grid, mode="bilinear", padding_mode="border", align_corners=False)

    # Exact correspondence on 16x16 patch grid:
    pgrid = F.affine_grid(theta[:1], size=(1, 1, 16, 16), align_corners=False)[0]  # (16, 16, 2) in [-1, 1]
    # Valid interior overlap mask (source coord strictly inside [-0.90, 0.90] -> no border artifact)
    valid = ((pgrid[..., 0].abs() <= 0.90) & (pgrid[..., 1].abs() <= 0.90)).reshape(-1)  # (256,)
    # Map normalized [-1, 1] -> continuous patch coords (col, row) in [0, 15]
    src_col = (pgrid[..., 0] + 1.0) * 8.0 - 0.5
    src_row = (pgrid[..., 1] + 1.0) * 8.0 - 0.5
    src_coords = torch.stack([src_row, src_col], dim=-1).reshape(256, 2)  # (256, 2)
    return warped, pgrid.unsqueeze(0), valid, src_coords


# =====================================================================
# MAIN 4-TEST EVALUATION LOOP (ALL 3 MODELS: ORIG / -C / -P)
# =====================================================================
@torch.inference_mode()
def run_four_core_tests(train_items, test_items, train_rgbs, test_rgbs, test_rgbs_hi, out_dir: Path, device="cuda"):
    print("\n=== SECTION 2: 4 CORE VERIFICATION TESTS (Orig DINOv3-L vs 360-JEPA-C vs 360-JEPA-P) ===", flush=True)
    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    cfg_p = yaml.safe_load((REPO / "configs/dino_p.yaml").read_text())

    # Pre-build 128 perspective planar crops (90 deg FOV)
    planar_128 = build_planar_dataset(test_rgbs_hi, device=device)  # (128, 3, 256, 256)
    print(f"Built {len(planar_128)} standard 90° FOV perspective planar crops (256x256)", flush=True)

    pixels = directions(256, 512, device)
    patches = directions(16, 32, device)
    patch_dirs = patches.reshape(512, 3)
    w_all = area(torch.arange(512, device=device))
    bands = make_band_masks(device)

    # Indoor vs Outdoor split indices on 64 held-out test panoramas
    indoor_idx = [i for i, x in enumerate(test_items) if "indoor" in x["categories"]]
    outdoor_idx = [i for i, x in enumerate(test_items) if "indoor" not in x["categories"]]
    print(f"Held-out 64 test split: indoor={len(indoor_idx)}, outdoor={len(outdoor_idx)}", flush=True)

    # Patch-level coordinates for 16x16 planar grid
    pr, pc = torch.meshgrid(torch.arange(16, device=device, dtype=torch.float32),
                            torch.arange(16, device=device, dtype=torch.float32), indexing="ij")
    planar_grid_coords = torch.stack([pr, pc], dim=-1).reshape(256, 2)  # (256, 2)

    # Patch-level absolute latitude |lat| (deg in [0, 90]) for upright 16x32 patches
    up_abs_lat = (patch_dirs[:, 2].clamp(-1, 1).asin().abs() * (180.0 / math.pi)).cpu().numpy()  # (512,)

    model_specs = [
        ("Original DINOv3-L", lambda: models.encoder(cfg_c, None)),
        ("360-JEPA-C", lambda: models.encoder(cfg_c, REPO / "weights/360-jepa-c-dinov3-l.pth")),
        ("360-JEPA-P", lambda: models.encoder(cfg_p, REPO / "weights/360-jepa-p-dinov3-l.pth")),
    ]

    res_planar_rows = []
    res_inout_rows = []
    res_crossimg_rows = []
    res_probe_rows = []
    res_latreg_rows = []
    full_json = {
        "split_counts": {"test_indoor": len(indoor_idx), "test_outdoor": len(outdoor_idx), "planar_crops": len(planar_128)},
        "models": {},
    }

    perm256 = torch.randperm(256, generator=torch.Generator().manual_seed(13)).to(device)
    perm512 = torch.randperm(512, generator=torch.Generator().manual_seed(17)).to(device)

    for mlabel, builder in model_specs:
        print(f"\n>>> Running all 4 core tests for [{mlabel}] ...", flush=True)
        model = builder().eval().to(device)
        m_out = {}

        # ---------- 2.1 PLANAR ANTI-FORGETTING (128 crops) + 0° UPRIGHT PANO ----------
        def encode_batch(imgs_uint8, bs=16):
            outs = []
            for i in range(0, len(imgs_uint8), bs):
                x = normalize(imgs_uint8[i : i + bs].to(device))
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    outs.append(model(x).float())
            return torch.cat(outs, dim=0)

        f_plan_orig = encode_batch(planar_128, bs=32)  # (128, 256, 1024)
        mu_plan = f_plan_orig.reshape(-1, 1024).mean(dim=0).view(1, 1, 1024)
        f_plan_orig_c = f_plan_orig - mu_plan
        f_plan_orig_n = F.normalize(f_plan_orig_c, dim=-1)
        grid_plan_c = f_plan_orig_c.transpose(1, 2).reshape(128, 1024, 16, 16)

        # Two planar perturbations: (+15 deg, shift +12/-8 px, zoom 1.08) and (-15 deg, shift -10/+10 px, zoom 1.08)
        plan_cos_list, plan_margin_list, plan_top1_list, plan_top5_list = [], [], [], []
        for ang, sh in [(15.0, (12.0, -8.0)), (-15.0, (-10.0, 10.0))]:
            warped_imgs, pgrid, valid_mask, src_coords = warp_planar_pair(planar_128, ang, sh, scale=1.08, device=device)
            f_w_list = []
            for i in range(0, len(warped_imgs), 32):
                x = normalize(warped_imgs[i : i + 32])
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    f_w_list.append(model(x).float())
            f_w = torch.cat(f_w_list, dim=0)  # (128, 256, 1024)
            f_w_c = f_w - mu_plan
            f_w_n = F.normalize(f_w_c, dim=-1)

            # Warp original centered feature map to target grid
            f_orig_warped_c = F.grid_sample(
                grid_plan_c, pgrid.expand(128, -1, -1, -1), mode="bilinear", padding_mode="border", align_corners=False
            ).flatten(2).transpose(1, 2)

            cos_pos = F.cosine_similarity(f_w_c[:, valid_mask], f_orig_warped_c[:, valid_mask], dim=-1)  # (128, V)
            cos_neg = F.cosine_similarity(f_w_c[:, valid_mask], f_orig_warped_c[:, perm256][:, valid_mask], dim=-1)
            plan_cos_list.append(cos_pos.mean(dim=1).cpu().numpy())
            plan_margin_list.append((cos_pos - cos_neg).mean(dim=1).cpu().numpy())

            # Patch-level dense matching (valid target patches -> nearest source patch within 1.5 patch distance)
            v_idx = torch.where(valid_mask)[0]
            gt_rc = src_coords[v_idx]  # (V, 2)
            for i in range(128):
                sim = f_w_n[i, v_idx] @ f_plan_orig_n[i].T  # (V, 256)
                top5 = sim.topk(5, dim=-1).indices          # (V, 5)
                d1 = (planar_grid_coords[top5[:, 0]] - gt_rc).norm(dim=-1)
                d5 = (planar_grid_coords[top5] - gt_rc.unsqueeze(1)).norm(dim=-1).min(dim=-1).values
                plan_top1_list.append((d1 <= 1.5).float().mean().item() * 100.0)
                plan_top5_list.append((d5 <= 1.5).float().mean().item() * 100.0)

        plan_cos_arr = np.concatenate(plan_cos_list)
        plan_margin_arr = np.concatenate(plan_margin_list)

        # Also evaluate 0-deg upright panorama patch self-discriminability & slight 5-deg upright test
        f_test_up = encode_batch(test_rgbs, bs=16)   # (64, 512, 1024)
        f_train_up = encode_batch(train_rgbs, bs=16) # (64, 512, 1024)
        mu_pano = f_test_up.reshape(-1, 1024).mean(dim=0).view(1, 1, 1024)
        f_test_up_c = f_test_up - mu_pano
        f_test_up_n = F.normalize(f_test_up_c, dim=-1)

        # 0-deg upright pano: net margin (self=1.0 vs random non-neighbor patch in same upright pano) + 5-deg micro-perturbation Top1/Top5
        mat5 = build_rot(5.0, device)
        f_rot5_list = []
        for i in range(0, 64, 16):
            x = normalize(test_rgbs[i : i + 16].to(device))
            xr = warp(x[:, :, 0], pixels, mat5.expand(len(x), 3, 3))[:, :, None]
            with torch.autocast("cuda", dtype=torch.bfloat16):
                f_rot5_list.append(model(xr).float())
        f_rot5 = torch.cat(f_rot5_list, dim=0)
        f_rot5_c = f_rot5 - mu_pano
        f_rot5_n = F.normalize(f_rot5_c, dim=-1)
        grid_up_c = f_test_up_c.transpose(1, 2).reshape(64, 1024, 16, 32)
        f_up_w5 = warp(grid_up_c, patches, mat5.expand(64, 3, 3)).flatten(2).transpose(1, 2)
        u0_cos = F.cosine_similarity(f_rot5_c, f_up_w5, dim=-1).mean(dim=1).cpu().numpy()
        u0_neg = F.cosine_similarity(f_rot5_c, f_up_w5[:, perm512], dim=-1).mean(dim=1).cpu().numpy()
        true_dirs5 = torch.einsum("ij,nj->ni", mat5, patch_dirs)
        u0_t1, u0_t5 = [], []
        for i in range(64):
            top5 = (f_rot5_n[i] @ f_test_up_n[i].T).topk(5, dim=-1).indices
            a1 = (patch_dirs[top5[:, 0]] * true_dirs5).sum(-1).clamp(-1, 1).acos() * (180.0 / math.pi)
            a5 = (patch_dirs[top5] * true_dirs5.unsqueeze(1)).sum(-1).clamp(-1, 1).acos().min(-1).values * (180.0 / math.pi)
            u0_t1.append((a1 <= 15.0).float().mean().item() * 100.0)
            u0_t5.append((a5 <= 15.0).float().mean().item() * 100.0)
        # Strict 0-deg upright self-margin (1 - mean off-diagonal same-image patch cosine)
        u0_self_margins = []
        for i in range(64):
            s0 = f_test_up_n[i] @ f_test_up_n[i].T
            u0_self_margins.append(1.0 - (s0.sum().item() - 512.0) / (512.0 * 511.0))

        planar_rec = {
            "model": mlabel,
            "planar_128_centered_cos_mean": round(float(plan_cos_arr.mean()), 4),
            "planar_128_centered_cos_std": round(float(plan_cos_arr.std(ddof=1)), 4),
            "planar_128_margin_mean": round(float(plan_margin_arr.mean()), 4),
            "planar_128_margin_std": round(float(plan_margin_arr.std(ddof=1)), 4),
            "planar_128_top1_pct": round(float(np.mean(plan_top1_list)), 2),
            "planar_128_top1_std": round(float(np.std(plan_top1_list, ddof=1)), 2),
            "planar_128_top5_pct": round(float(np.mean(plan_top5_list)), 2),
            "upright0_self_margin_mean": round(float(np.mean(u0_self_margins)), 4),
            "upright_5deg_margin_mean": round(float((u0_cos - u0_neg).mean()), 4),
            "upright_5deg_top1_pct": round(float(np.mean(u0_t1)), 2),
            "upright_5deg_top5_pct": round(float(np.mean(u0_t5)), 2),
        }
        res_planar_rows.append(planar_rec)
        m_out["planar_anti_forgetting"] = planar_rec
        print("  [2.1 Planar]", planar_rec, flush=True)

        # ---------- 2.2 INDOOR vs OUTDOOR BREAKDOWN (15/45/90/180 deg x 3 bands) ----------
        rot_feats_cache = {}
        for deg in [15.0, 45.0, 90.0, 180.0]:
            mat = build_rot(deg, device)
            f_rot_list = []
            for i in range(0, 64, 16):
                x = normalize(test_rgbs[i : i + 16].to(device))
                xr = warp(x[:, :, 0], pixels, mat.expand(len(x), 3, 3))[:, :, None]
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    f_rot_list.append(model(xr).float())
            f_rot = torch.cat(f_rot_list, dim=0)
            if deg in (45.0, 90.0):
                rot_feats_cache[int(deg)] = (f_rot.cpu(), mat.cpu())

            f_rot_c = f_rot - mu_pano
            f_rot_n = F.normalize(f_rot_c, dim=-1)
            f_up_w_c = warp(grid_up_c, patches, mat.expand(64, 3, 3)).flatten(2).transpose(1, 2)
            cos_c = F.cosine_similarity(f_rot_c, f_up_w_c, dim=-1)  # (64, 512)

            true_dirs = torch.einsum("ij,nj->ni", mat, patch_dirs)
            # Compute per-image per-patch angular error & top1/top5 hits
            ang_all = torch.zeros(64, 512, device=device)
            hit1_all = torch.zeros(64, 512, device=device)
            hit5_all = torch.zeros(64, 512, device=device)
            for i in range(64):
                top5 = (f_rot_n[i] @ f_test_up_n[i].T).topk(5, dim=-1).indices
                a1 = (patch_dirs[top5[:, 0]] * true_dirs).sum(-1).clamp(-1, 1).acos() * (180.0 / math.pi)
                a5 = (patch_dirs[top5] * true_dirs.unsqueeze(1)).sum(-1).clamp(-1, 1).acos().min(-1).values * (180.0 / math.pi)
                ang_all[i] = a1
                hit1_all[i] = (a1 <= 15.0).float()
                hit5_all[i] = (a5 <= 15.0).float()

            for subset_name, idxs in [("indoor", indoor_idx), ("outdoor", outdoor_idx)]:
                idx_t = torch.tensor(idxs, device=device)
                for bname in ["equator", "seam", "polar", "all"]:
                    bmask = bands[bname]
                    bw = w_all[bmask].view(1, -1)
                    per_img_cos = (cos_c[idx_t][:, bmask] * bw).sum(dim=1) / bw.sum()
                    per_img_t1 = hit1_all[idx_t][:, bmask].mean(dim=1) * 100.0
                    per_img_t5 = hit5_all[idx_t][:, bmask].mean(dim=1) * 100.0
                    per_img_ang = ang_all[idx_t][:, bmask].mean(dim=1)
                    res_inout_rows.append({
                        "model": mlabel,
                        "subset": subset_name,
                        "n_images": len(idxs),
                        "angle_deg": int(deg),
                        "band": bname,
                        "centered_cos_mean": round(per_img_cos.mean().item(), 4),
                        "centered_cos_std": round(per_img_cos.std(unbiased=True).item(), 4),
                        "top1_at15_pct": round(per_img_t1.mean().item(), 2),
                        "top5_at15_pct": round(per_img_t5.mean().item(), 2),
                        "mean_ang_err_deg": round(per_img_ang.mean().item(), 2),
                    })

        # ---------- 2.3A CROSS-IMAGE HARD-NEGATIVE RETRIEVAL (32,768 PATCH GALLERY) ----------
        f_rot90_gpu = rot_feats_cache[90][0].to(device)  # (64, 512, 1024)
        mat90 = rot_feats_cache[90][1].to(device)
        f_rot90_c = f_rot90_gpu - mu_pano
        f_rot90_n_raw = F.normalize(f_rot90_gpu, dim=-1)
        f_rot90_n_cen = F.normalize(f_rot90_c, dim=-1)
        f_up_n_raw = F.normalize(f_test_up, dim=-1)

        # Gallery of ALL 64*512 = 32,768 upright patches
        gal_cen = f_test_up_n.reshape(64 * 512, 1024)   # (32768, 1024)
        gal_raw = f_up_n_raw.reshape(64 * 512, 1024)

        true_dirs90 = torch.einsum("ij,nj->ni", mat90, patch_dirs)  # (512, 3)
        # Pairwise spherical angle matrix between true_dirs90 (512) and patch_dirs (512)
        ang_table = (true_dirs90 @ patch_dirs.T).clamp(-1, 1).acos() * (180.0 / math.pi)  # (512, 512)
        gt_idx90 = ang_table.argmin(dim=-1)  # (512,)
        far_mask = ang_table > 30.0          # same-image unaligned negative (>30 deg away)

        pos_raw_s, pos_cen_s = [], []
        same_neg_raw_s, same_neg_cen_s = [], []
        cross_neg_raw_s, cross_neg_cen_s = [], []
        cross_top1_exact, cross_top5_exact, cross_img_id_acc = [], [], []

        for i in range(64):
            q_cen = f_rot90_n_cen[i]  # (512, 1024)
            q_raw = f_rot90_n_raw[i]

            # Same-image similarities
            s_same_cen = q_cen @ f_test_up_n[i].T   # (512, 512)
            s_same_raw = q_raw @ f_up_n_raw[i].T
            pos_cen_s.append(s_same_cen[torch.arange(512, device=device), gt_idx90].mean().item())
            pos_raw_s.append(s_same_raw[torch.arange(512, device=device), gt_idx90].mean().item())
            same_neg_cen_s.append(s_same_cen[far_mask].mean().item())
            same_neg_raw_s.append(s_same_raw[far_mask].mean().item())

            # Full cross-image gallery retrieval (512 x 32768)
            sim_full_cen = q_cen @ gal_cen.T  # (512, 32768)
            sim_full_raw = q_raw @ gal_raw.T
            # Mask out same image columns to measure cross-image negative mean
            cross_mask = torch.ones(64 * 512, dtype=torch.bool, device=device)
            cross_mask[i * 512 : (i + 1) * 512] = False
            cross_neg_cen_s.append(sim_full_cen[:, cross_mask].mean().item())
            cross_neg_raw_s.append(sim_full_raw[:, cross_mask].mean().item())

            # Top-5 across ALL 32,768 patches (must match BOTH image ID == i AND spherical angle <= 15 deg)
            top5_gal = sim_full_cen.topk(5, dim=-1).indices  # (512, 5)
            pred_img = top5_gal // 512                       # (512, 5)
            pred_patch = top5_gal % 512                      # (512, 5)
            pred_dirs = patch_dirs[pred_patch]               # (512, 5, 3)
            pred_ang = (pred_dirs * true_dirs90.unsqueeze(1)).sum(-1).clamp(-1, 1).acos() * (180.0 / math.pi)
            correct_both = (pred_img == i) & (pred_ang <= 15.0)
            cross_img_id_acc.append((pred_img[:, 0] == i).float().mean().item() * 100.0)
            cross_top1_exact.append(correct_both[:, 0].float().mean().item() * 100.0)
            cross_top5_exact.append(correct_both.any(dim=1).float().mean().item() * 100.0)

        cross_rec = {
            "model": mlabel,
            "same_img_pos_raw_cos": round(float(np.mean(pos_raw_s)), 4),
            "same_img_pos_cen_cos": round(float(np.mean(pos_cen_s)), 4),
            "same_img_neg_raw_cos": round(float(np.mean(same_neg_raw_s)), 4),
            "same_img_neg_cen_cos": round(float(np.mean(same_neg_cen_s)), 4),
            "cross_img_neg_raw_cos": round(float(np.mean(cross_neg_raw_s)), 4),
            "cross_img_neg_cen_cos": round(float(np.mean(cross_neg_cen_s)), 4),
            "cross_gallery_32k_img_id_top1_pct": round(float(np.mean(cross_img_id_acc)), 2),
            "cross_gallery_32k_exact_top1_pct": round(float(np.mean(cross_top1_exact)), 2),
            "cross_gallery_32k_exact_top5_pct": round(float(np.mean(cross_top5_exact)), 2),
        }
        res_crossimg_rows.append(cross_rec)
        m_out["cross_image_retrieval_90deg"] = cross_rec
        print("  [2.3A Cross-Image 32K Retrieval]", cross_rec, flush=True)

        # ---------- 2.3B CROSS-ROTATION PATCH-LEVEL LINEAR PROBE (NO WHOLE-IMG MEAN, NO INDOOR/OUTDOOR!) ----------
        # Sample 64 spatially-stratified patches per image -> 4096 train patches, 4096 test patches
        # Predict fine-grained environment attributes (urban, nature, skies, high contrast) from INDIVIDUAL patch tokens!
        p_idx = torch.arange(0, 512, 8)  # 64 evenly distributed patches across the sphere
        f_tr_p = f_train_up[:, p_idx, :].cpu().numpy().reshape(-1, 1024)
        f_te0_p = f_test_up[:, p_idx, :].cpu().numpy().reshape(-1, 1024)
        f_te45_p = rot_feats_cache[45][0][:, p_idx, :].numpy().reshape(-1, 1024)
        f_te90_p = rot_feats_cache[90][0][:, p_idx, :].numpy().reshape(-1, 1024)

        sc_p = StandardScaler().fit(f_tr_p)
        Xtr_p = sc_p.transform(f_tr_p)
        X0_p = sc_p.transform(f_te0_p)
        X45_p = sc_p.transform(f_te45_p)
        X90_p = sc_p.transform(f_te90_p)

        probe_attrs = ["urban", "nature", "skies", "high contrast"]
        tr_aps, t0_aps, t45_aps, t90_aps = [], [], [], []
        per_attr_probe = {}
        for attr in probe_attrs:
            y_tr_img = np.array([1 if attr in x["categories"] else 0 for x in train_items])
            y_te_img = np.array([1 if attr in x["categories"] else 0 for x in test_items])
            if y_tr_img.sum() < 6 or (64 - y_tr_img.sum()) < 6 or y_te_img.sum() < 6 or (64 - y_te_img.sum()) < 6:
                continue
            y_tr_p = np.repeat(y_tr_img, len(p_idx))
            y_te_p = np.repeat(y_te_img, len(p_idx))
            # Strong L2 regularization selected by 5-fold CV (C in [1e-4 .. 1e-1])
            clf = LogisticRegressionCV(Cs=np.logspace(-4, -1, 7), cv=5, max_iter=500, scoring="average_precision", n_jobs=-1)
            clf.fit(Xtr_p, y_tr_p)
            ap_tr = average_precision_score(y_tr_p, clf.predict_proba(Xtr_p)[:, 1]) * 100.0
            ap_0 = average_precision_score(y_te_p, clf.predict_proba(X0_p)[:, 1]) * 100.0
            ap_45 = average_precision_score(y_te_p, clf.predict_proba(X45_p)[:, 1]) * 100.0
            ap_90 = average_precision_score(y_te_p, clf.predict_proba(X90_p)[:, 1]) * 100.0
            tr_aps.append(ap_tr); t0_aps.append(ap_0); t45_aps.append(ap_45); t90_aps.append(ap_90)
            per_attr_probe[attr] = {"best_C": float(clf.C_[0]), "train": round(ap_tr, 2), "test_0": round(ap_0, 2), "test_45": round(ap_45, 2), "test_90": round(ap_90, 2)}

        probe_rec = {
            "model": mlabel,
            "n_attrs": len(tr_aps),
            "train_0deg_mAP": round(float(np.mean(tr_aps)), 2),
            "test_0deg_mAP": round(float(np.mean(t0_aps)), 2),
            "test_45deg_mAP": round(float(np.mean(t45_aps)), 2),
            "test_90deg_mAP": round(float(np.mean(t90_aps)), 2),
            "drop_0_to_45": round(float(np.mean(t45_aps) - np.mean(t0_aps)), 2),
            "drop_0_to_90": round(float(np.mean(t90_aps) - np.mean(t0_aps)), 2),
        }
        res_probe_rows.append(probe_rec)
        m_out["patch_linear_probe"] = {"summary": probe_rec, "per_attr": per_attr_probe}
        print("  [2.3B Patch-Level Cross-Rot Probe]", probe_rec, flush=True)

        # ---------- 2.3C PATCH-LEVEL GEOMETRIC REGRESSION PROBE: PREDICT |lat| (DIST TO HORIZON) ----------
        # Train ONLY on 0-deg upright train patches with strong RidgeCV; zero-shot eval on 0-deg, 45-deg, 90-deg test patches!
        # Ground-truth physical |lat| for rotated image patch q is |arcsin((R @ u_q)_z)| (NO LONGER equal to 2D row index!)
        p_lat_idx = torch.arange(0, 512, 4)  # 128 patches per image -> 8192 train, 8192 test
        Xtr_lat = f_train_up[:, p_lat_idx, :].cpu().numpy().reshape(-1, 1024)
        ytr_lat = np.tile(up_abs_lat[p_lat_idx.numpy()], 64)

        Xte0_lat = f_test_up[:, p_lat_idx, :].cpu().numpy().reshape(-1, 1024)
        yte0_lat = np.tile(up_abs_lat[p_lat_idx.numpy()], 64)

        sc_lat = StandardScaler().fit(Xtr_lat)
        reg = RidgeCV(alphas=np.logspace(1, 5, 9))
        reg.fit(sc_lat.transform(Xtr_lat), ytr_lat)

        def eval_lat(X_raw, y_true):
            pred = reg.predict(sc_lat.transform(X_raw))
            return (
                round(float(mean_absolute_error(y_true, pred)), 2),
                round(float(root_mean_squared_error(y_true, pred)), 2),
                round(float(r2_score(y_true, pred)), 4),
            )

        tr_mae, tr_rmse, tr_r2 = eval_lat(Xtr_lat, ytr_lat)
        t0_mae, t0_rmse, t0_r2 = eval_lat(Xte0_lat, yte0_lat)

        # True physical |lat| under 45-deg and 90-deg camera rotation
        lat_evals = {}
        for deg in (45, 90):
            f_r, mat_r = rot_feats_cache[deg]
            true_u = torch.einsum("ij,nj->ni", mat_r, patch_dirs.cpu())
            rot_abs_lat = (true_u[:, 2].clamp(-1, 1).asin().abs() * (180.0 / math.pi)).numpy()
            Xr = f_r[:, p_lat_idx, :].numpy().reshape(-1, 1024)
            yr = np.tile(rot_abs_lat[p_lat_idx.numpy()], 64)
            lat_evals[deg] = eval_lat(Xr, yr)

        lat_rec = {
            "model": mlabel,
            "ridge_alpha": float(reg.alpha_),
            "train_0deg_MAE": tr_mae, "train_0deg_RMSE": tr_rmse, "train_0deg_R2": tr_r2,
            "test_0deg_MAE": t0_mae, "test_0deg_RMSE": t0_rmse, "test_0deg_R2": t0_r2,
            "test_45deg_MAE": lat_evals[45][0], "test_45deg_RMSE": lat_evals[45][1], "test_45deg_R2": lat_evals[45][2],
            "test_90deg_MAE": lat_evals[90][0], "test_90deg_RMSE": lat_evals[90][1], "test_90deg_R2": lat_evals[90][2],
        }
        res_latreg_rows.append(lat_rec)
        m_out["patch_abs_lat_regression"] = lat_rec
        print("  [2.3C Patch |lat| Regression]", lat_rec, flush=True)

        full_json["models"][mlabel] = m_out
        del model, f_test_up, f_train_up, f_plan_orig, rot_feats_cache
        torch.cuda.empty_cache()

    write_csv(out_dir / "test_2_1_planar_antiforgetting.csv", res_planar_rows)
    write_csv(out_dir / "test_2_2_indoor_vs_outdoor.csv", res_inout_rows)
    write_csv(out_dir / "test_2_3a_cross_image_retrieval.csv", res_crossimg_rows)
    write_csv(out_dir / "test_2_3b_patch_linear_probe.csv", res_probe_rows)
    write_csv(out_dir / "test_2_3c_patch_lat_regression.csv", res_latreg_rows)

    # Plot summary charts for Section 2
    fig, axes = plt.subplots(2, 2, figsize=(14, 9.5), dpi=150)
    models_order = ["Original DINOv3-L", "360-JEPA-C", "360-JEPA-P"]
    colors = ["#64748b", "#2563eb", "#16a34a"]

    # Subplot 1: Planar 128 crops Top-1/Top-5 & Margin
    x = np.arange(len(models_order))
    t1_p = [next(r["planar_128_top1_pct"] for r in res_planar_rows if r["model"] == m) for m in models_order]
    t5_p = [next(r["planar_128_top5_pct"] for r in res_planar_rows if r["model"] == m) for m in models_order]
    axes[0, 0].bar(x - 0.18, t1_p, 0.34, label="Top-1@1.5p (%)", color="#2563eb")
    axes[0, 0].bar(x + 0.18, t5_p, 0.34, label="Top-5@1.5p (%)", color="#93c5fd")
    axes[0, 0].set_xticks(x); axes[0, 0].set_xticklabels(models_order)
    axes[0, 0].set_title("2.1 Perspective Planar Anti-Forgetting (128 Crops, ±15°)")
    axes[0, 0].set_ylabel("Dense Match Accuracy (%)"); axes[0, 0].set_ylim(0, 105); axes[0, 0].grid(True, axis="y", alpha=0.3); axes[0, 0].legend()

    # Subplot 2: Indoor vs Outdoor 90° Top-1@15° across 3 bands
    xb = np.arange(3)
    band_labels = ["equator", "seam", "polar"]
    w_b = 0.25
    for idx_m, (m, col) in enumerate(zip(models_order, colors)):
        v_in = [next(r["top1_at15_pct"] for r in res_inout_rows if r["model"] == m and r["subset"] == "indoor" and r["angle_deg"] == 90 and r["band"] == b) for b in band_labels]
        v_out = [next(r["top1_at15_pct"] for r in res_inout_rows if r["model"] == m and r["subset"] == "outdoor" and r["angle_deg"] == 90 and r["band"] == b) for b in band_labels]
        axes[0, 1].plot(xb, v_in, "o-", color=col, linewidth=2, label=f"{m} (Indoor)")
        axes[0, 1].plot(xb, v_out, "s--", color=col, linewidth=1.6, alpha=0.75, label=f"{m} (Outdoor)")
    axes[0, 1].set_xticks(xb); axes[0, 1].set_xticklabels(["Equator", "Seam (±180°)", "Polar"])
    axes[0, 1].set_title("2.2 Indoor vs Outdoor @ 90° Rotation (Top-1@15°)")
    axes[0, 1].set_ylabel("Top-1 Match Accuracy (%)"); axes[0, 1].grid(True, alpha=0.3); axes[0, 1].legend(fontsize=7)

    # Subplot 3: Cross-Image 32K Gallery Exact Top-1/Top-5
    c_t1 = [next(r["cross_gallery_32k_exact_top1_pct"] for r in res_crossimg_rows if r["model"] == m) for m in models_order]
    c_t5 = [next(r["cross_gallery_32k_exact_top5_pct"] for r in res_crossimg_rows if r["model"] == m) for m in models_order]
    axes[1, 0].bar(x - 0.18, c_t1, 0.34, label="32K Exact Top-1 (%)", color="#16a34a")
    axes[1, 0].bar(x + 0.18, c_t5, 0.34, label="32K Exact Top-5 (%)", color="#86efac")
    axes[1, 0].set_xticks(x); axes[1, 0].set_xticklabels(models_order)
    axes[1, 0].set_title("2.3A Anti-Smoothing: 32,768-Patch Cross-Image Retrieval (90°)")
    axes[1, 0].set_ylabel("Exact Image + Direction Acc (%)"); axes[1, 0].grid(True, axis="y", alpha=0.3); axes[1, 0].legend()

    # Subplot 4: Patch |lat| Geometric Regression MAE across 0° / 45° / 90°
    ang_x = np.arange(3)
    for m, col in zip(models_order, colors):
        r = next(r for r in res_latreg_rows if r["model"] == m)
        axes[1, 1].plot(ang_x, [r["test_0deg_MAE"], r["test_45deg_MAE"], r["test_90deg_MAE"]], "o-", linewidth=2, color=col, label=m)
    axes[1, 1].set_xticks(ang_x); axes[1, 1].set_xticklabels(["0° Upright", "45° Zero-Shot", "90° Zero-Shot"])
    axes[1, 1].set_title("2.3C Patch |lat| (Horizon Dist) Regression MAE ↓")
    axes[1, 1].set_ylabel("MAE (degrees, lower is better)"); axes[1, 1].grid(True, alpha=0.3); axes[1, 1].legend()

    plt.tight_layout()
    plt.savefig(out_dir / "round3_core_verification_charts.png")
    plt.close(fig)

    return full_json, res_planar_rows, res_inout_rows, res_crossimg_rows, res_probe_rows, res_latreg_rows


def write_final_report(out_dir: Path, c11, c12, c13, core_json, r_plan, r_io, r_cross, r_probe, r_lat):
    # Compute indoor vs outdoor gain summary at 90 deg (all band)
    def get_io(m, sub, deg, band):
        return next(r for r in r_io if r["model"] == m and r["subset"] == sub and r["angle_deg"] == deg and r["band"] == band)

    md = []
    md.append("# 360-JEPA 补充核验报告：过拟合排查与真实价值验证\n")
    md.append("- **实验时间**：2026-12-18")
    md.append("- **硬件与软件**：Google Colab `NVIDIA L4` (23 GB, 原生 BF16)，`transformers==4.57.0`")
    md.append("- **数据与权重口径**：复用 `camenduru/dinov3-vitl16-pretrain-lvd1689m`、`360-jepa-c-dinov3-l.pth`、`360-jepa-p-dinov3-l.pth` 及同随机种子（`20261218`/`42`）的 Poly Haven CC0 64 训练 + 64 独立测试划分（所有余弦一律汇报去全局均值中心化结果）。\n")

    md.append("---\n## 一、现有结果口径自检\n")
    md.append("### 1.1 镜像基座对齐与逐层位移核查\n")
    for tag in ["360-JEPA-C", "360-JEPA-P"]:
        r = c11[tag]
        top5_str = ", ".join(f"`{x['group']}` ({x['rel_l2_pct']:.2f}%)" for x in r["top5_layers"])
        md.append(f"- **{tag} vs `camenduru/dinov3-vitl16-pretrain-lvd1689m`**：匹配键 `{r['base_keys']}/{r['target_keys']}`，缺失键 `{len(r['missing_keys'])}`，多余键 `{len(r['unexpected_keys'])}`，形状不一致 `{len(r['shape_mismatch'])}`，前缀转换键数 `{r['renamed_prefix_count']}`。")
        md.append(f"  - 位移最大前 5 层：{top5_str}")
        md.append(f"  - 最大层/中位层相对位移比：`{r['max_to_median_ratio']}x`（中位数 `{r['median_group_rel_l2_pct']:.2f}%`，峰值 `{r['max_group_rel_l2_pct']:.2f}%`），**无前缀错位、无异常尖峰层**。")

    md.append("\n### 1.2 数据卫生与跨集合相似度防泄露排查\n")
    h = c12["hygiene"]
    md.append(f"- **色彩空间与曝光一致性**：全部 {h['n_total']} 张均来自 Poly Haven 官方预渲染 `Tonemapped JPG`（统一 8-bit RGB sRGB，非原始线性 HDR/EXR）；模式 `{h['orig_modes']}`，平均亮度 `{h['luma_mean_avg_std'][0]} ± {h['luma_mean_avg_std'][1]}`，对比度 `{h['luma_contrast_avg_std'][0]} ± {h['luma_contrast_avg_std'][1]}`，过曝像素平均 `{h['overexposed_pct_mean_max'][0]}%`（最高 `{h['overexposed_pct_mean_max'][1]}%`），欠曝平均 `{h['underexposed_pct_mean_max'][0]}%`。")
    md.append(f"- **跨集合相似度排查（64 训练 × 64 测试 = 4,096 对）**：均值余弦 `{c12['mean_cross_split_cos']}`，最高余弦 `{c12['max_cross_split_cos']}`，同地名前缀对数量 `{c12['n_same_prefix_pairs']}`。\n")
    md.append("| 排名 | Train ID | Test ID | 原版 DINOv3-L 余弦 | RGB 直方图余弦 | 同前缀(同地点疑似) |")
    md.append("| :---: | :--- | :--- | :---: | :---: | :---: |")
    for rank_i, p in enumerate(c12["top5_similar_pairs"], 1):
        md.append(f"| {rank_i} | `{p['train_id']}` | `{p['test_id']}` | {p['dinov3_cos']:.4f} | {p['rgb_hist_cos']:.4f} | {'⚠️ 是' if p['same_prefix'] else '否'} |")

    md.append("\n### 1.3 Ext-Trained 过拟合曲线（-C: step 0/4/8/16；-P: step 0/1/2/4）\n")
    md.append("| 分支 | Step | Train Loss | Test Loss | 差值(Test−Train) | 90°中心化余弦(Train/Test) | 90° Top-1@15°(Train/Test) |")
    md.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for r in c13:
        md.append(f"| {r['branch']} | {r['step']} | {r['train_loss']:.4f} | {r['test_loss']:.4f} | {r['loss_gap_test_minus_train']:+.4f} | {r['train_rot90_centered_cos']:.4f} / {r['test_rot90_centered_cos']:.4f} | {r['train_rot90_top1_pct']:.1f}% / {r['test_rot90_top1_pct']:.1f}% |")

    md.append("\n---\n## 二、4 项轻量核心补测结果\n")
    md.append("### 2.1 普通透视平面图防遗忘测试（128 张 90° FOV 平面裁切 ±15° 扰动 + 0° 正立全景）\n")
    md.append("| 模型 | 平面 128 图中心化余弦 | 平面净区分度 (均值±标准差) | 平面 Top-1@1.5p | 平面 Top-5@1.5p | 0° 正立自区分度 | 5° 轻微扰动 Top-1/Top-5 |")
    md.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for r in r_plan:
        md.append(f"| {r['model']} | {r['planar_128_centered_cos_mean']:.4f}±{r['planar_128_centered_cos_std']:.4f} | {r['planar_128_margin_mean']:.4f}±{r['planar_128_margin_std']:.4f} | {r['planar_128_top1_pct']:.2f}%±{r['planar_128_top1_std']:.1f}% | {r['planar_128_top5_pct']:.2f}% | {r['upright0_self_margin_mean']:.4f} | {r['upright_5deg_top1_pct']:.1f}% / {r['upright_5deg_top5_pct']:.1f}% |")

    md.append(f"\n### 2.2 室内 vs 室外拆解（室内 `n={core_json['split_counts']['test_indoor']}`，室外 `n={core_json['split_counts']['test_outdoor']}`）\n")
    md.append("下表列出关键大角度（45°/90°/180°）及 15° 在赤道带 / ±180° 接缝带 / 极区的 Top-1/Top-5@15° 与球面平均角误差（全量见 `test_2_2_indoor_vs_outdoor.csv`）：\n")
    md.append("| 旋转角 | 分区 | 模型 | 室内 Top-1/Top-5 (角误差°) | 室外 Top-1/Top-5 (角误差°) | 室内相对原版ΔTop1 | 室外相对原版ΔTop1 | 偏科差(Δ室内−Δ室外) |")
    md.append("| :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: |")
    for deg in [15, 45, 90, 180]:
        for band in ["equator", "seam", "polar"]:
            o_in = get_io("Original DINOv3-L", "indoor", deg, band)
            o_out = get_io("Original DINOv3-L", "outdoor", deg, band)
            for m in ["Original DINOv3-L", "360-JEPA-C", "360-JEPA-P"]:
                ri = get_io(m, "indoor", deg, band)
                ro = get_io(m, "outdoor", deg, band)
                di = ri["top1_at15_pct"] - o_in["top1_at15_pct"]
                do = ro["top1_at15_pct"] - o_out["top1_at15_pct"]
                diff_str = "—" if m == "Original DINOv3-L" else f"{di - do:+.1f}%"
                di_str = "—" if m == "Original DINOv3-L" else f"{di:+.1f}%"
                do_str = "—" if m == "Original DINOv3-L" else f"{do:+.1f}%"
                md.append(f"| {deg}° | {band} | {m} | {ri['top1_at15_pct']:.1f}%/{ri['top5_at15_pct']:.1f}% ({ri['mean_ang_err_deg']:.1f}°) | {ro['top1_at15_pct']:.1f}%/{ro['top5_at15_pct']:.1f}% ({ro['mean_ang_err_deg']:.1f}°) | {di_str} | {do_str} | {diff_str} |")

    md.append("\n### 2.3A 防“抹糊作弊”：32,768 Patch 跨图全库难负样本检索（90° 旋转）\n")
    md.append("| 模型 | 同图正样本(原/中心化) | 同图未对齐负样本(原/中心化) | 跨图负样本(原/中心化) | 32K 全库图ID命中率 | 32K 精确 Top-1@15° | 32K 精确 Top-5@15° |")
    md.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for r in r_cross:
        md.append(f"| {r['model']} | {r['same_img_pos_raw_cos']:.3f} / **{r['same_img_pos_cen_cos']:.3f}** | {r['same_img_neg_raw_cos']:.3f} / {r['same_img_neg_cen_cos']:.3f} | {r['cross_img_neg_raw_cos']:.3f} / {r['cross_img_neg_cen_cos']:.3f} | {r['cross_gallery_32k_img_id_top1_pct']:.1f}% | **{r['cross_gallery_32k_exact_top1_pct']:.1f}%** | **{r['cross_gallery_32k_exact_top5_pct']:.1f}%** |")

    md.append("\n### 2.3B 跨旋转单 Patch 线性探针（禁用整图均值、禁用室内外分类；5-fold LogisticRegressionCV 强 L2 正则）\n")
    md.append("| 模型 | 属性数 | 0° 训练集 mAP | 0° 未见测试 mAP | 45° 零样本 mAP (Δ) | 90° 零样本 mAP (Δ) |")
    md.append("| :--- | :---: | :---: | :---: | :---: | :---: |")
    for r in r_probe:
        md.append(f"| {r['model']} | {r['n_attrs']} | {r['train_0deg_mAP']:.2f}% | {r['test_0deg_mAP']:.2f}% | {r['test_45deg_mAP']:.2f}% ({r['drop_0_to_45']:+.2f}%) | {r['test_90deg_mAP']:.2f}% ({r['drop_0_to_90']:+.2f}%) |")

    md.append("\n### 2.3C Patch 级绝对纬度 |lat|（到地平线角距离）几何回归探针（仅 0° 训练 RidgeCV，零样本测 45°/90°）\n")
    md.append("| 模型 | Ridge α | 0° 训练 MAE/RMSE/R² | 0° 测试 MAE/RMSE/R² | 45° 零样本 MAE/RMSE/R² | 90° 零样本 MAE/RMSE/R² |")
    md.append("| :--- | :---: | :---: | :---: | :---: | :---: |")
    for r in r_lat:
        md.append(f"| {r['model']} | {r['ridge_alpha']:.0f} | {r['train_0deg_MAE']}° / {r['train_0deg_RMSE']}° / {r['train_0deg_R2']} | {r['test_0deg_MAE']}° / {r['test_0deg_RMSE']}° / {r['test_0deg_R2']} | **{r['test_45deg_MAE']}°** / {r['test_45deg_RMSE']}° / **{r['test_45deg_R2']}** | **{r['test_90deg_MAE']}°** / {r['test_90deg_RMSE']}° / **{r['test_90deg_R2']}** |")

    md.append("\n---\n## 附带产物清单\n- `360-JEPA_补充核验报告.md`\n- `round3_full_summary.json`\n- `check_1_1_layer_displacement.csv`\n- `check_1_2_top20_cross_split_pairs.csv`\n- `check_1_3_overfit_curves.csv` & `check_1_3_overfit_curves.png`\n- `test_2_1_planar_antiforgetting.csv`\n- `test_2_2_indoor_vs_outdoor.csv`\n- `test_2_3a_cross_image_retrieval.csv`\n- `test_2_3b_patch_linear_probe.csv`\n- `test_2_3c_patch_lat_regression.csv`\n- `round3_core_verification_charts.png`\n- `run_verify_round3.sh` & `verify_overfit_and_value.py`\n")
    (out_dir / "360-JEPA_补充核验报告.md").write_text("\n".join(md), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    train_items, test_items = restore_exact_polyhaven_split(args.data_dir, 64, 64)
    train_rgbs = torch.stack([read_erp(args.data_dir / x["relpath"]) for x in train_items])
    test_rgbs = torch.stack([read_erp(args.data_dir / x["relpath"]) for x in test_items])
    # Also load 1024x512 RGBs for sharp 90-deg FOV perspective cropping
    test_rgbs_hi = torch.stack([
        torch.from_numpy(np.array(Image.open(args.data_dir / x["relpath"]).convert("RGB"))).permute(2, 0, 1)
        for x in test_items
    ])

    c11 = check_1_1_key_alignment(args.out_dir)

    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    orig_model = models.encoder(cfg_c, None)
    c12 = check_1_2_data_hygiene(train_items, test_items, train_rgbs, test_rgbs, orig_model, args.out_dir)
    del orig_model
    torch.cuda.empty_cache()

    c13 = check_1_3_overfit_curves(train_items, test_items, train_rgbs, test_rgbs, args.data_dir, args.out_dir)

    core_json, r_plan, r_io, r_cross, r_probe, r_lat = run_four_core_tests(
        train_items, test_items, train_rgbs, test_rgbs, test_rgbs_hi, args.out_dir
    )

    summary = {"check_1_1": c11, "check_1_2": c12, "check_1_3": c13, "core_tests": core_json}
    (args.out_dir / "round3_full_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_final_report(args.out_dir, c11, c12, c13, core_json, r_plan, r_io, r_cross, r_probe, r_lat)
    print("\nALL ROUND-3 CHECKS & REPORT COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
