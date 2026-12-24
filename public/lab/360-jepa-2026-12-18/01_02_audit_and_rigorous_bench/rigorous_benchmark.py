import argparse
import concurrent.futures
import copy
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
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, average_precision_score, f1_score
from sklearn.preprocessing import StandardScaler

REPO = Path("/content/360-JEPA")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "external/vjepa2"))

from pano_jepa import models
from pano_jepa.data import normalize, read_erp
from pano_jepa.geometry import area, directions, masks, warp

TARGET_CATS = ["indoor", "outdoor", "urban", "nature", "skies", "night"]


def fetch_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "360-jepa-rigorous-bench/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def download_one(args):
    aid, cats, img_dir = args
    out_path = img_dir / f"{aid}.jpg"
    if out_path.exists() and out_path.stat().st_size > 10_000:
        return aid, out_path, cats, "cached"
    try:
        files = fetch_json(f"https://api.polyhaven.com/files/{aid}", timeout=15)
        tm = files.get("tonemapped")
        if not tm or not tm.get("url"):
            return aid, None, cats, "no_tonemapped"
        req = urllib.request.Request(tm["url"], headers={"User-Agent": "360-jepa-rigorous-bench/1.0"})
        raw = urllib.request.urlopen(req, timeout=30).read()
        with Image.open(BytesIO(raw)) as im:
            rgb = im.convert("RGB")
            if abs(rgb.width / rgb.height - 2.0) > 0.05:
                return aid, None, cats, "bad_ratio"
            rgb.resize((1024, 512), Image.Resampling.BICUBIC).save(out_path, format="JPEG", quality=92)
        return aid, out_path, cats, "ok"
    except Exception as e:
        return aid, None, cats, f"err:{type(e).__name__}"


def prepare_data(data_dir: Path, n_train: int, n_test: int):
    img_dir = data_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    need = n_train + n_test

    catalog = fetch_json("https://api.polyhaven.com/assets?t=hdris")
    # Stratified balance between indoor & outdoor so linear probe is well-balanced
    indoor_ids = sorted([k for k, v in catalog.items() if "indoor" in v.get("categories", [])])
    outdoor_ids = sorted([k for k, v in catalog.items() if "outdoor" in v.get("categories", []) and "indoor" not in v.get("categories", [])])
    rng = np.random.RandomState(20261218)
    cand_in = [indoor_ids[i] for i in rng.permutation(len(indoor_ids))[: need // 2 + 25]]
    cand_out = [outdoor_ids[i] for i in rng.permutation(len(outdoor_ids))[: need // 2 + 25]]

    # Interleave indoor and outdoor candidates
    candidates = []
    for a, b in zip(cand_in, cand_out):
        candidates.append((a, catalog[a].get("categories", []), img_dir))
        candidates.append((b, catalog[b].get("categories", []), img_dir))

    t0 = time.time()
    valid = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(download_one, c) for c in candidates]
        for fut in concurrent.futures.as_completed(futs):
            aid, path, cats, status = fut.result()
            if path is not None:
                valid.append({"id": aid, "relpath": f"images/{path.name}", "categories": cats})
                if len(valid) % 32 == 0 or len(valid) == need:
                    print(f"  Downloaded {len(valid)}/{need} panoramas ({time.time()-t0:.1f}s)", flush=True)
            if len(valid) >= need:
                break

    assert len(valid) >= need, f"Got {len(valid)}/{need}"
    valid = sorted(valid, key=lambda x: x["id"])[:need]

    # Stratified train/test split by indoor/outdoor
    in_items = [x for x in valid if "indoor" in x["categories"]]
    out_items = [x for x in valid if "indoor" not in x["categories"]]
    rng2 = np.random.RandomState(42)
    rng2.shuffle(in_items)
    rng2.shuffle(out_items)

    n_in_tr = min(len(in_items) // 2, n_train // 2)
    n_out_tr = n_train - n_in_tr
    train_items = in_items[:n_in_tr] + out_items[:n_out_tr]
    test_items = in_items[n_in_tr:] + out_items[n_out_tr:]
    test_items = test_items[:n_test]
    assert set(x["id"] for x in train_items).isdisjoint(set(x["id"] for x in test_items))

    # Write manifests:
    # 1) 16 steps = 512 presentations (64 unique scenes x 8 epochs, reshuffled per epoch, genuine multi-batch)
    lines_16 = []
    for ep in range(8):
        order = np.random.RandomState(100 + ep).permutation(len(train_items))
        for i in order:
            lines_16.append(train_items[i]["relpath"])
    (data_dir / "train_manifest_16steps.txt").write_text("\n".join(lines_16) + "\n", encoding="utf-8")

    # 2) 4 steps = 128 presentations (64 unique scenes x 2 epochs) for -P branch smoke
    lines_4 = []
    for ep in range(2):
        order = np.random.RandomState(200 + ep).permutation(len(train_items))
        for i in order:
            lines_4.append(train_items[i]["relpath"])
    (data_dir / "train_manifest_4steps.txt").write_text("\n".join(lines_4) + "\n", encoding="utf-8")

    (data_dir / "train_unique.json").write_text(json.dumps(train_items, indent=2), encoding="utf-8")
    (data_dir / "test_unique.json").write_text(json.dumps(test_items, indent=2), encoding="utf-8")

    meta = {
        "source": "Poly Haven CC0 360° Panoramas (strictly external, non-demo)",
        "n_train_unique": len(train_items),
        "n_test_heldout": len(test_items),
        "train_indoor": sum("indoor" in x["categories"] for x in train_items),
        "test_indoor": sum("indoor" in x["categories"] for x in test_items),
        "dino_c_steps": len(lines_16) // 32,
        "dino_p_smoke_steps": len(lines_4) // 32,
    }
    (data_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print("External dataset meta:", json.dumps(meta, indent=2))


def compute_layerwise_displacement(out_dir: Path):
    print("\n=== PART 1: LAYERWISE PARAMETER DISPLACEMENT VS ORIGINAL DINOv3-L ===")
    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    cfg_p = yaml.safe_load((REPO / "configs/dino_p.yaml").read_text())

    base_model = models.encoder(cfg_c, None)  # loads weights/dinov3-vitl16-pretrain-lvd1689m
    sd_base = {k: v.detach().cpu().float() for k, v in base_model.state_dict().items()}
    del base_model

    sd_c = {k.replace("body.model.layer.", "body.layer."): v.float() for k, v in models.weights(REPO / "weights/360-jepa-c-dinov3-l.pth").items()}
    sd_p = {k.replace("body.model.layer.", "body.layer."): v.float() for k, v in models.weights(REPO / "weights/360-jepa-p-dinov3-l.pth").items()}

    groups = ["embeddings"] + [f"layer.{i}" for i in range(24)] + ["norm"]

    def group_of(key):
        if key.startswith("body.embeddings."):
            return "embeddings"
        if key.startswith("body.layer."):
            return "layer." + key.split(".")[2]
        if key.startswith("body.norm."):
            return "norm"
        return "other"

    stats = {}
    for name, sd_other in [("360-JEPA-C_vs_DINOv3", sd_c), ("360-JEPA-P_vs_DINOv3", sd_p), ("360-JEPA-C_vs_P", None)]:
        ref = sd_base if sd_other is not None else sd_p
        tgt = sd_other if sd_other is not None else sd_c
        per_g = {}
        total_sq, total_ref_sq = 0.0, 0.0
        for g in groups:
            g_sq, g_ref_sq = 0.0, 0.0
            for k, v0 in ref.items():
                if group_of(k) != g or k not in tgt:
                    continue
                diff = tgt[k] - v0
                g_sq += float((diff * diff).sum().item())
                g_ref_sq += float((v0 * v0).sum().item())
            l2 = math.sqrt(g_sq)
            rel = l2 / max(math.sqrt(g_ref_sq), 1e-12)
            per_g[g] = {"l2": round(l2, 4), "rel_l2": round(rel, 6)}
            total_sq += g_sq
            total_ref_sq += g_ref_sq
        stats[name] = {
            "total_l2": round(math.sqrt(total_sq), 4),
            "total_rel_l2": round(math.sqrt(total_sq) / max(math.sqrt(total_ref_sq), 1e-12), 6),
            "per_group": per_g,
        }
        print(f"[{name}] total_l2={stats[name]['total_l2']:.4f}, total_rel_l2={stats[name]['total_rel_l2']*100:.3f}%")
        print(f"  embed={per_g['embeddings']['rel_l2']*100:.2f}%, L0={per_g['layer.0']['rel_l2']*100:.2f}%, "
              f"L11={per_g['layer.11']['rel_l2']*100:.2f}%, L23={per_g['layer.23']['rel_l2']*100:.2f}%, norm={per_g['norm']['rel_l2']*100:.2f}%")

    (out_dir / "layerwise_displacement.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")

    # Plot layerwise relative displacement
    x_idx = np.arange(len(groups))
    y_c = [stats["360-JEPA-C_vs_DINOv3"]["per_group"][g]["rel_l2"] * 100 for g in groups]
    y_p = [stats["360-JEPA-P_vs_DINOv3"]["per_group"][g]["rel_l2"] * 100 for g in groups]
    y_cp = [stats["360-JEPA-C_vs_P"]["per_group"][g]["rel_l2"] * 100 for g in groups]

    fig, ax = plt.subplots(figsize=(12, 4.5), dpi=150)
    ax.plot(x_idx, y_c, marker="o", linewidth=2, label="360-JEPA-C vs Original DINOv3-L", color="#2563eb")
    ax.plot(x_idx, y_p, marker="s", linewidth=2, label="360-JEPA-P vs Original DINOv3-L", color="#16a34a")
    ax.plot(x_idx, y_cp, marker="^", linewidth=1.6, linestyle="--", label="360-JEPA-C vs 360-JEPA-P", color="#9333ea")
    ax.set_xticks(x_idx)
    ax.set_xticklabels(groups, rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("Relative L2 Parameter Displacement (%)")
    ax.set_title("Layer-wise Parameter Displacement from Original DINOv3-L")
    ax.grid(True, alpha=0.3)
    ax.legend()
    plt.tight_layout()
    plt.savefig(out_dir / "layerwise_weight_displacement.png")
    plt.close(fig)
    return stats


def make_band_masks(device):
    # 16 x 32 ERP patch grid:
    # row 0..15 -> colat = (r + 0.5)*pi/16 -> lat = 90 - colat_deg
    rows = torch.arange(16, device=device).view(16, 1).expand(16, 32)
    cols = torch.arange(32, device=device).view(1, 32).expand(16, 32)
    lat_deg = 90.0 - (rows.float() + 0.5) * 180.0 / 16.0
    equator = (lat_deg.abs() <= 30.0).reshape(-1)                   # |lat| <= 30 deg
    polar = (lat_deg.abs() >= 60.0).reshape(-1)                     # |lat| >= 60 deg
    seam = ((cols <= 1) | (cols >= 30)).reshape(-1)                 # +/-180 deg seam band (4 cols)
    all_mask = torch.ones(512, dtype=torch.bool, device=device)
    return {"all": all_mask, "equator": equator, "seam": seam, "polar": polar}


def build_rotation_matrix(deg: float, device: str):
    # Deterministic mixed tilt+yaw axis (non-trivial 3D spherical rotation)
    axis = np.array([0.52, 0.44, 0.73184698], dtype=np.float64)
    axis /= np.linalg.norm(axis)
    rad = deg * math.pi / 180.0
    mat = Rotation.from_rotvec(axis * rad).as_matrix().astype(np.float32)
    return torch.from_numpy(mat).to(device)


@torch.inference_mode()
def extract_dataset_features(model, rgb_tensors, batch_size=16, device="cuda"):
    feats = []
    for i in range(0, len(rgb_tensors), batch_size):
        chunk = rgb_tensors[i : i + batch_size].to(device)
        x = normalize(chunk)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            out = model(x).float()  # (b, 512, 1024)
        feats.append(out.cpu())
    return torch.cat(feats, dim=0)  # (N, 512, 1024)


@torch.inference_mode()
def evaluate_single_model(label: str, model, test_rgbs: torch.Tensor, train_rgbs: torch.Tensor, train_items, test_items, device="cuda"):
    print(f"\n--- Evaluating [{label}] on {len(test_rgbs)} external held-out panoramas ---", flush=True)
    model = model.eval().to(device)
    N = len(test_rgbs)
    pixels = directions(256, 512, device)
    patches = directions(16, 32, device)          # (16, 32, 3) unit vectors u
    patch_dirs = patches.reshape(512, 3)          # (512, 3)
    w_all = area(torch.arange(512, device=device))  # (512,)
    bands = make_band_masks(device)

    # 1. Extract upright features on test & train
    f_test_up = extract_dataset_features(model, test_rgbs, batch_size=16, device=device)   # (N, 512, 1024) CPU
    f_train_up = extract_dataset_features(model, train_rgbs, batch_size=16, device=device) # (N_tr, 512, 1024) CPU

    # Global token mean across entire held-out test set to remove anisotropy!
    global_mean = f_test_up.reshape(-1, 1024).mean(dim=0, keepdim=True)  # (1, 1024)

    # Anti-collapse metrics (on upright test features)
    flat = f_test_up.reshape(-1, 1024)
    flat_c = flat - global_mean
    chan_std = flat.std(dim=0).mean().item()
    # Subsample 8192 tokens for fast exact SVD
    sub = flat_c[:: max(1, len(flat_c) // 8192)]
    s = torch.linalg.svdvals(sub)
    p_s = (s ** 2) / (s ** 2).sum()
    eff_rank = torch.exp(-(p_s * (p_s + 1e-12).log()).sum()).item()
    # Raw anisotropy check: average pairwise cosine of random pairs before vs after centering
    idx_a = torch.randint(0, len(flat), (4096,), generator=torch.Generator().manual_seed(11))
    idx_b = torch.randint(0, len(flat), (4096,), generator=torch.Generator().manual_seed(22))
    raw_anisotropy = F.cosine_similarity(flat[idx_a], flat[idx_b], dim=-1).mean().item()
    centered_anisotropy = F.cosine_similarity(flat_c[idx_a], flat_c[idx_b], dim=-1).mean().item()

    # 2. Multi-angle sweep: 15, 45, 90, 180 degrees -> raw/centered cosine per band (mean +/- std) + Zero-shot Dense Matching
    angles = [15.0, 45.0, 90.0, 180.0]
    perm = torch.randperm(512, generator=torch.Generator().manual_seed(7)).to(device)
    angle_results = {}
    rot_feats_for_probe = {}

    f_test_up_gpu = f_test_up.to(device)
    mu_gpu = global_mean.to(device).view(1, 1, 1024)
    grid_up_raw = f_test_up_gpu.transpose(1, 2).reshape(N, 1024, 16, 32)
    grid_up_cen = (f_test_up_gpu - mu_gpu).transpose(1, 2).reshape(N, 1024, 16, 32)
    f_up_cen_norm = F.normalize(f_test_up_gpu - mu_gpu, dim=-1)  # (N, 512, 1024) for dense matching

    for deg in angles:
        mat = build_rotation_matrix(deg, device)  # (3, 3)
        # Extract rotated image features in batches
        f_rot_list = []
        for i in range(0, N, 16):
            chunk = test_rgbs[i : i + 16].to(device)
            x = normalize(chunk)
            b = x.shape[0]
            x_rot = warp(x[:, :, 0], pixels, mat.expand(b, 3, 3))[:, :, None]
            with torch.autocast("cuda", dtype=torch.bfloat16):
                f_rot_list.append(model(x_rot).float())
        f_rot = torch.cat(f_rot_list, dim=0)  # (N, 512, 1024)
        if deg in (45.0, 90.0):
            rot_feats_for_probe[int(deg)] = f_rot.cpu()

        # Warp upright features into rotated frame
        f_up_warp_raw = warp(grid_up_raw, patches, mat.expand(N, 3, 3)).flatten(2).transpose(1, 2)
        f_up_warp_cen = warp(grid_up_cen, patches, mat.expand(N, 3, 3)).flatten(2).transpose(1, 2)
        f_rot_cen = f_rot - mu_gpu

        cos_raw = F.cosine_similarity(f_rot, f_up_warp_raw, dim=-1)            # (N, 512)
        cos_cen = F.cosine_similarity(f_rot_cen, f_up_warp_cen, dim=-1)        # (N, 512)
        cos_cen_shuf = F.cosine_similarity(f_rot_cen, f_up_warp_cen[:, perm, :], dim=-1)

        # Band breakdown: per-image weighted mean -> mean +/- std across N=64 images
        band_stats = {}
        for bname, bmask in bands.items():
            bw = w_all[bmask].view(1, -1)
            bw_sum = bw.sum()
            per_img_cen = (cos_cen[:, bmask] * bw).sum(dim=1) / bw_sum
            per_img_raw = (cos_raw[:, bmask] * bw).sum(dim=1) / bw_sum
            per_img_shuf = (cos_cen_shuf[:, bmask] * bw).sum(dim=1) / bw_sum
            band_stats[bname] = {
                "centered_cos_mean": round(per_img_cen.mean().item(), 4),
                "centered_cos_std": round(per_img_cen.std(unbiased=True).item(), 4),
                "raw_cos_mean": round(per_img_raw.mean().item(), 4),
                "centered_margin_mean": round((per_img_cen - per_img_shuf).mean().item(), 4),
            }

        # Zero-shot Dense Correspondence Matching (centered & L2-normalized features):
        # For each query patch q in rotated image (direction u_q), true physical direction in upright image is R @ u_q!
        true_dirs = torch.einsum("ij,nj->ni", mat, patch_dirs)  # (512, 3)
        # Ground-truth nearest grid patch in upright image:
        gt_cos_grid = true_dirs @ patch_dirs.T                  # (512, 512)
        gt_top1_idx = gt_cos_grid.argmax(dim=-1)                # (512,)

        f_rot_cen_norm = F.normalize(f_rot_cen, dim=-1)         # (N, 512, 1024)
        top1_hits, top5_hits, ang_errs_all = [], [], []
        band_ang = {b: [] for b in bands}
        for i in range(N):
            sim = f_rot_cen_norm[i] @ f_up_cen_norm[i].T        # (512, 512)
            top5 = sim.topk(5, dim=-1).indices                  # (512, 5)
            pred_idx = top5[:, 0]                               # (512,)
            pred_dirs = patch_dirs[pred_idx]                    # (512, 3)
            ang = (pred_dirs * true_dirs).sum(dim=-1).clamp(-1.0, 1.0).acos() * (180.0 / math.pi)
            # Hit within 15 deg (~1.3 patch radius) or exact top-k
            top1_hits.append((ang <= 15.0).float().mean().item())
            # Top-5 min angular error <= 15 deg
            top5_dirs = patch_dirs[top5]                        # (512, 5, 3)
            ang5 = (top5_dirs * true_dirs.unsqueeze(1)).sum(dim=-1).clamp(-1.0, 1.0).acos().min(dim=-1).values * (180.0 / math.pi)
            top5_hits.append((ang5 <= 15.0).float().mean().item())
            ang_errs_all.append(ang.mean().item())
            for bname, bmask in bands.items():
                band_ang[bname].append(ang[bmask].mean().item())

        angle_results[f"{int(deg)}deg"] = {
            "bands": band_stats,
            "dense_match_acc15_top1": round(float(np.mean(top1_hits)) * 100, 2),
            "dense_match_acc15_top1_std": round(float(np.std(top1_hits, ddof=1)) * 100, 2),
            "dense_match_acc15_top5": round(float(np.mean(top5_hits)) * 100, 2),
            "dense_match_mean_ang_err_deg": round(float(np.mean(ang_errs_all)), 2),
            "dense_match_band_ang_err_deg": {b: round(float(np.mean(v)), 2) for b, v in band_ang.items()},
        }
        print(
            f"  [{int(deg):3d}deg] centered_cos(all={band_stats['all']['centered_cos_mean']:.3f}±{band_stats['all']['centered_cos_std']:.3f}, "
            f"eq={band_stats['equator']['centered_cos_mean']:.3f}, seam={band_stats['seam']['centered_cos_mean']:.3f}, "
            f"polar={band_stats['polar']['centered_cos_mean']:.3f}) | "
            f"DenseMatch@15° Top1={angle_results[f'{int(deg)}deg']['dense_match_acc15_top1']:.1f}%, "
            f"Top5={angle_results[f'{int(deg)}deg']['dense_match_acc15_top5']:.1f}%, "
            f"MeanAngErr={angle_results[f'{int(deg)}deg']['dense_match_mean_ang_err_deg']:.1f}°"
        )

    # 3. Linear Probe on real external Poly Haven scene attributes (fit on upright train, eval on upright + 45deg + 90deg test)
    # Spherical area-weighted pooling of patch tokens -> (N, 1024)
    w_cpu = area(torch.arange(512)).view(1, 512, 1)
    w_cpu = w_cpu / w_cpu.sum()
    X_tr = (f_train_up * w_cpu).sum(dim=1).numpy()
    X_te_up = (f_test_up * w_cpu).sum(dim=1).numpy()
    X_te_45 = (rot_feats_for_probe[45] * w_cpu).sum(dim=1).numpy()
    X_te_90 = (rot_feats_for_probe[90] * w_cpu).sum(dim=1).numpy()

    scaler = StandardScaler().fit(X_tr)
    X_tr_s = scaler.transform(X_tr)
    X_te_up_s = scaler.transform(X_te_up)
    X_te_45_s = scaler.transform(X_te_45)
    X_te_90_s = scaler.transform(X_te_90)

    probe_per_cat = {}
    for cat in TARGET_CATS:
        y_tr = np.array([1 if cat in x["categories"] else 0 for x in train_items])
        y_te = np.array([1 if cat in x["categories"] else 0 for x in test_items])
        if len(np.unique(y_tr)) < 2 or len(np.unique(y_te)) < 2 or y_tr.sum() < 4 or y_te.sum() < 4:
            continue
        clf = LogisticRegression(C=0.1, max_iter=1000)
        clf.fit(X_tr_s, y_tr)
        entry = {}
        for split_name, Xs in [("upright", X_te_up_s), ("rot_45deg", X_te_45_s), ("rot_90deg", X_te_90_s)]:
            prob = clf.predict_proba(Xs)[:, 1]
            pred = (prob >= 0.5).astype(int)
            entry[split_name] = {
                "acc": round(float(accuracy_score(y_te, pred)) * 100, 2),
                "f1": round(float(f1_score(y_te, pred, zero_division=0)) * 100, 2),
                "ap": round(float(average_precision_score(y_te, prob)) * 100, 2),
            }
        probe_per_cat[cat] = entry

    probe_summary = {}
    for split_name in ["upright", "rot_45deg", "rot_90deg"]:
        probe_summary[split_name] = {
            "mAP": round(float(np.mean([v[split_name]["ap"] for v in probe_per_cat.values()])), 2),
            "mean_acc": round(float(np.mean([v[split_name]["acc"] for v in probe_per_cat.values()])), 2),
            "indoor_acc": probe_per_cat["indoor"][split_name]["acc"] if "indoor" in probe_per_cat else None,
        }
    print(f"  [Linear Probe ({len(probe_per_cat)} attrs)] Upright mAP={probe_summary['upright']['mAP']:.2f}% -> 45°={probe_summary['rot_45deg']['mAP']:.2f}% -> 90°={probe_summary['rot_90deg']['mAP']:.2f}% | Indoor Acc: {probe_summary['upright']['indoor_acc']}% -> {probe_summary['rot_90deg']['indoor_acc']}%")

    del model, f_test_up_gpu, grid_up_raw, grid_up_cen, f_up_cen_norm
    torch.cuda.empty_cache()

    return {
        "label": label,
        "n_test": N,
        "chan_std": round(chan_std, 4),
        "eff_rank": round(eff_rank, 2),
        "raw_anisotropy_cos": round(raw_anisotropy, 4),
        "centered_anisotropy_cos": round(centered_anisotropy, 4),
        "angles": angle_results,
        "linear_probe": {"summary": probe_summary, "per_category": probe_per_cat},
    }


@torch.inference_mode()
def benchmark_pure_inference(device="cuda"):
    print("\n=== PURE FORWARD INFERENCE LATENCY BENCHMARK (EXCL. MODEL LOAD & WARMUP) ===")
    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    model = models.encoder(cfg_c, REPO / "weights/360-jepa-c-dinov3-l.pth").eval().to(device)
    results = {}
    for dtype_name, use_bf16 in [("fp32", False), ("bf16", True)]:
        for bs in [1, 8, 16]:
            x = torch.randn(bs, 3, 1, 256, 512, device=device)
            # Warmup 10 iters
            for _ in range(10):
                with torch.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16):
                    _ = model(x)
            torch.cuda.synchronize()

            iters = 40 if bs == 1 else 20
            start = torch.cuda.Event(enable_timing=True)
            end = torch.cuda.Event(enable_timing=True)
            start.record()
            for _ in range(iters):
                with torch.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16):
                    _ = model(x)
            end.record()
            torch.cuda.synchronize()
            total_ms = start.elapsed_time(end)
            ms_per_batch = total_ms / iters
            ms_per_img = ms_per_batch / bs
            imgs_per_s = 1000.0 / ms_per_img
            results[f"{dtype_name}_bs{bs}"] = {
                "ms_per_image": round(ms_per_img, 2),
                "images_per_sec": round(imgs_per_s, 1),
                "ms_per_batch": round(ms_per_batch, 2),
            }
            print(f"  [{dtype_name:4s} BS={bs:2d}] {ms_per_img:.2f} ms/image ({imgs_per_s:.1f} images/s)")
    del model
    torch.cuda.empty_cache()
    return results


def benchmark_pure_training_throughput(data_dir: Path, device="cuda"):
    print("\n=== PURE TRAINING THROUGHPUT BENCHMARK (-C & -P, BF16, PRELOADED REAL BATCHES) ===")
    train_items = json.loads((data_dir / "train_unique.json").read_text())
    # Preload 16 real external images to GPU to measure pure compute throughput (excluding disk I/O)
    lows, highs = [], []
    for item in train_items[:16]:
        lo, hi = read_erp(data_dir / item["relpath"], paired=True)
        lows.append(lo)
        highs.append(hi)
    lows = torch.stack(lows).to(device)
    highs = torch.stack(highs).to(device)

    pixels = directions(256, 512, device)
    patches = directions(16, 32, device)
    results = {}

    for branch, cfg_file in [("360-JEPA-C (continuous_l1)", "configs/dino_c.yaml"), ("360-JEPA-P (patch_ce, 8192 proto)", "configs/dino_p.yaml")]:
        cfg = yaml.safe_load((REPO / cfg_file).read_text())
        use_ibot = cfg["objective"] == "patch_ce"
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
        mgen = torch.Generator().manual_seed(420)
        rgen = np.random.RandomState(1234)
        n, width, gh, gw = 4, 1024, 24, 48

        def one_microbatch_step(idx_slice):
            lo = lows[idx_slice]
            hi = highs[idx_slice]
            vis, hid = masks(n, mgen, device)
            axes = rgen.normal(size=(n, 3))
            axes /= np.linalg.norm(axes, axis=1, keepdims=True)
            mat = torch.tensor(Rotation.from_rotvec(axes * rgen.uniform(0, np.pi / 2, (n, 1))).as_matrix(), device=device, dtype=torch.float32)
            x = warp(normalize(lo)[:, :, 0], pixels, mat)[:, :, None]
            image = normalize(hi)
            idx_all = torch.cat([hid, vis], dim=1)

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
                a, b = predictor(feat, vis, hid, mod="image")
                if use_ibot:
                    s_logits = proto_head(torch.cat([a, b], dim=1)).float()
                    err = -(q * (s_logits / cfg["student_temp"]).log_softmax(-1)).sum(-1)
                else:
                    err = (torch.cat([a, b], dim=1).float() - targets).abs().mean(-1)
                w_h, w_v = area(hid), area(vis)
                loss = (err[:, : hid.shape[1]] * w_h).sum() / w_h.sum() + cfg["context_weight"] * (err[:, hid.shape[1] :] * w_v).sum() / w_v.sum()

            loss.backward()
            torch.nn.utils.clip_grad_norm_(list(student.parameters()) + list(predictor.parameters()) + aux_params, 1.0)
            opt.step()
            opt.zero_grad(set_to_none=True)
            with torch.no_grad():
                torch._foreach_lerp_(list(teacher.parameters()), list(student.parameters()), 1 - cfg["ema"])
                if use_ibot:
                    torch._foreach_lerp_(list(target_head.parameters()), list(proto_head.parameters()), 1 - cfg["ema"])
            return loss.item()

        # Warmup 3 microbatches
        for w_i in range(3):
            one_microbatch_step(slice((w_i % 4) * 4, ((w_i % 4) + 1) * 4))
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()

        # Timed 12 distinct rotating microbatches (48 samples)
        t0 = time.perf_counter()
        losses = []
        for it in range(12):
            sl = slice((it % 4) * 4, ((it % 4) + 1) * 4)
            losses.append(one_microbatch_step(sl))
        torch.cuda.synchronize()
        dt = time.perf_counter() - t0
        samples_per_s = (12 * n) / dt
        peak_mib = torch.cuda.max_memory_allocated() / 2**20
        results[branch] = {
            "microbatch_size": n,
            "encoder_lr": cfg["encoder_lr"],
            "predictor_lr": cfg["predictor_lr"],
            "predictor_init": "official Meta vjepa2_1_vitl_dist_vitG_384.pt",
            "batch_rotation": "distinct rotating batches across 16 real external images",
            "samples_per_sec": round(samples_per_s, 2),
            "ms_per_microbatch4": round(dt * 1000.0 / 12, 1),
            "peak_vram_mib": round(peak_mib, 1),
        }
        print(f"  [{branch}] {samples_per_s:.2f} samples/s ({dt*1000/12:.1f} ms/microbatch-4), peak_vram={peak_mib:.1f} MiB")

        del student, teacher, predictor, opt
        if use_ibot:
            del proto_head, target_head
        torch.cuda.empty_cache()

    return results


def eval_all(data_dir: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    compute_layerwise_displacement(out_dir)

    train_items = json.loads((data_dir / "train_unique.json").read_text())
    test_items = json.loads((data_dir / "test_unique.json").read_text())
    train_rgbs = torch.stack([read_erp(data_dir / x["relpath"]) for x in train_items])
    test_rgbs = torch.stack([read_erp(data_dir / x["relpath"]) for x in test_items])

    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    cfg_p = yaml.safe_load((REPO / "configs/dino_p.yaml").read_text())

    model_specs = [
        ("Original DINOv3-L", lambda: models.encoder(cfg_c, None)),
        ("360-JEPA-C (DINOv3-L)", lambda: models.encoder(cfg_c, REPO / "weights/360-jepa-c-dinov3-l.pth")),
        ("360-JEPA-P (DINOv3-L)", lambda: models.encoder(cfg_p, REPO / "weights/360-jepa-p-dinov3-l.pth")),
        ("Random-Init DINOv3-L", lambda: models.Dino(None)),
    ]

    all_eval = {}
    for label, builder in model_specs:
        m = builder()
        all_eval[label] = evaluate_single_model(label, m, test_rgbs, train_rgbs, train_items, test_items)

    infer_bench = benchmark_pure_inference()
    (out_dir / "eval_baselines.json").write_text(json.dumps(all_eval, indent=2), encoding="utf-8")
    (out_dir / "inference_latency.json").write_text(json.dumps(infer_bench, indent=2), encoding="utf-8")


def finalize(data_dir: Path, out_dir: Path, ext_c_dir: Path, ext_p_dir: Path):
    train_items = json.loads((data_dir / "train_unique.json").read_text())
    test_items = json.loads((data_dir / "test_unique.json").read_text())
    train_rgbs = torch.stack([read_erp(data_dir / x["relpath"]) for x in train_items])
    test_rgbs = torch.stack([read_erp(data_dir / x["relpath"]) for x in test_items])

    cfg_c = yaml.safe_load((REPO / "configs/dino_c.yaml").read_text())
    all_eval = json.loads((out_dir / "eval_baselines.json").read_text())
    infer_bench = json.loads((out_dir / "inference_latency.json").read_text())
    disp = json.loads((out_dir / "layerwise_displacement.json").read_text())
    meta = json.loads((data_dir / "meta.json").read_text())

    # Evaluate our newly trained external-data model!
    ext_c_model = models.encoder(cfg_c, ext_c_dir / "encoder.pt")
    all_eval["Ext-Trained 360-JEPA-C (PolyHaven 16-step)"] = evaluate_single_model(
        "Ext-Trained 360-JEPA-C (PolyHaven 16-step)", ext_c_model, test_rgbs, train_rgbs, train_items, test_items
    )

    train_bench = benchmark_pure_training_throughput(data_dir)
    loss_c = [json.loads(l) for l in (ext_c_dir / "loss.jsonl").read_text().splitlines() if l.strip()]
    loss_p = [json.loads(l) for l in (ext_p_dir / "loss.jsonl").read_text().splitlines() if l.strip()]

    full_summary = {
        "dataset_meta": meta,
        "layerwise_displacement_summary": {k: {"total_l2": v["total_l2"], "total_rel_l2": v["total_rel_l2"]} for k, v in disp.items()},
        "evaluations": all_eval,
        "pure_inference_benchmark": infer_bench,
        "pure_training_throughput": train_bench,
        "official_train_py_runs": {
            "ext_dino_c_16steps": loss_c,
            "ext_dino_p_smoke_4steps": loss_p,
        },
    }
    (out_dir / "rigorous_benchmark_summary.json").write_text(json.dumps(full_summary, indent=2), encoding="utf-8")

    # Plot multi-angle & band comparison chart
    models_plot = [
        ("Original DINOv3-L", "#64748b"),
        ("360-JEPA-C (DINOv3-L)", "#2563eb"),
        ("360-JEPA-P (DINOv3-L)", "#16a34a"),
        ("Ext-Trained 360-JEPA-C (PolyHaven 16-step)", "#ea580c"),
    ]
    ang_keys = ["15deg", "45deg", "90deg", "180deg"]
    x = np.arange(len(ang_keys))

    fig, axes = plt.subplots(1, 3, figsize=(16, 4.6), dpi=150)
    for mlabel, col in models_plot:
        ys = [all_eval[mlabel]["angles"][a]["bands"]["all"]["centered_cos_mean"] for a in ang_keys]
        es = [all_eval[mlabel]["angles"][a]["bands"]["all"]["centered_cos_std"] for a in ang_keys]
        axes[0].errorbar(x, ys, yerr=es, marker="o", linewidth=2, capsize=3, label=mlabel, color=col)
    axes[0].set_xticks(x); axes[0].set_xticklabels(ang_keys)
    axes[0].set_title("Centered Cosine Alignment (64 External Panoramas)")
    axes[0].set_ylabel("Centered Cosine (mean ± std)")
    axes[0].grid(True, alpha=0.3); axes[0].legend(fontsize=7.5)

    for mlabel, col in models_plot:
        ys = [all_eval[mlabel]["angles"][a]["dense_match_acc15_top1"] for a in ang_keys]
        axes[1].plot(x, ys, marker="s", linewidth=2, label=mlabel, color=col)
    axes[1].set_xticks(x); axes[1].set_xticklabels(ang_keys)
    axes[1].set_title("Zero-Shot Dense Matching Top-1 Acc@15° (%)")
    axes[1].set_ylabel("Top-1 Accuracy (%)")
    axes[1].grid(True, alpha=0.3); axes[1].legend(fontsize=7.5)

    # Band breakdown at 90deg
    band_names = ["equator", "seam", "polar"]
    xb = np.arange(len(band_names))
    w_bar = 0.19
    for idx_m, (mlabel, col) in enumerate(models_plot):
        vals = [all_eval[mlabel]["angles"]["90deg"]["bands"][b]["centered_cos_mean"] for b in band_names]
        errs = [all_eval[mlabel]["angles"]["90deg"]["bands"][b]["centered_cos_std"] for b in band_names]
        axes[2].bar(xb + (idx_m - 1.5) * w_bar, vals, w_bar, yerr=errs, capsize=2, label=mlabel, color=col, alpha=0.9)
    axes[2].set_xticks(xb); axes[2].set_xticklabels(["Equator (|lat|≤30°)", "Seam (±180°)", "Polar (|lat|≥60°)"])
    axes[2].set_title("90° Rotation: Spherical Band Breakdown")
    axes[2].set_ylabel("Centered Cosine (mean ± std)")
    axes[2].grid(True, axis="y", alpha=0.3); axes[2].legend(fontsize=7)

    plt.tight_layout()
    plt.savefig(out_dir / "rigorous_comparison_charts.png")
    plt.close(fig)

    # Build comprehensive Markdown report
    def row_str(mlabel):
        e = all_eval[mlabel]
        a45 = e["angles"]["45deg"]
        a90 = e["angles"]["90deg"]
        a180 = e["angles"]["180deg"]
        lp = e["linear_probe"]["summary"]
        return (
            f"| {mlabel} | {e['raw_anisotropy_cos']:.3f} → {e['centered_anisotropy_cos']:.3f} | "
            f"{a45['bands']['all']['centered_cos_mean']:.3f}±{a45['bands']['all']['centered_cos_std']:.3f} | "
            f"{a90['bands']['all']['centered_cos_mean']:.3f}±{a90['bands']['all']['centered_cos_std']:.3f} | "
            f"{a180['bands']['all']['centered_cos_mean']:.3f}±{a180['bands']['all']['centered_cos_std']:.3f} | "
            f"{a90['dense_match_acc15_top1']:.1f}% ({a90['dense_match_mean_ang_err_deg']:.1f}°) | "
            f"{lp['upright']['mAP']:.1f}% → {lp['rot_90deg']['mAP']:.1f}% |"
        )

    def band_row(mlabel, ang):
        b = all_eval[mlabel]["angles"][ang]["bands"]
        return (
            f"| {mlabel} | {ang} | "
            f"{b['equator']['centered_cos_mean']:.4f} ± {b['equator']['centered_cos_std']:.4f} | "
            f"{b['seam']['centered_cos_mean']:.4f} ± {b['seam']['centered_cos_std']:.4f} | "
            f"{b['polar']['centered_cos_mean']:.4f} ± {b['polar']['centered_cos_std']:.4f} | "
            f"{b['all']['centered_cos_mean']:.4f} ± {b['all']['centered_cos_std']:.4f} |"
        )

    md = f"""# 360-JEPA 严谨基准审计与外部真实全景训练/推理报告

- **时间**：2026-12-18
- **硬件**：Google Colab `NVIDIA L4` (23 GB, 原生 BF16)，`transformers==4.57.0`
- **外部非演示数据集**：**Poly Haven CC0 公开真实 360° 全景图库**（完全独立于 360-JEPA 演示图与 85k 训练集）
  - 严格隔离拆分：**{meta['n_train_unique']} 张训练集**（室内 {meta['train_indoor']} / 室外 {meta['n_train_unique']-meta['train_indoor']}）+ **{meta['n_test_heldout']} 张未见测试集**（室内 {meta['test_indoor']} / 室外 {meta['n_test_heldout']-meta['test_indoor']}），场景零重叠。

---

## 一、原版 DINOv3-L 逐层参数位移审计

- **`360-JEPA-C` vs 原版 `DINOv3-L`**：整体 L2 = `{disp['360-JEPA-C_vs_DINOv3']['total_l2']}`，整体相对位移 = **`{disp['360-JEPA-C_vs_DINOv3']['total_rel_l2']*100:.3f}%`**
- **`360-JEPA-P` vs 原版 `DINOv3-L`**：整体 L2 = `{disp['360-JEPA-P_vs_DINOv3']['total_l2']}`，整体相对位移 = **`{disp['360-JEPA-P_vs_DINOv3']['total_rel_l2']*100:.3f}%`**
- **`360-JEPA-C` vs `360-JEPA-P`**：整体 L2 = `{disp['360-JEPA-C_vs_P']['total_l2']}`，整体相对位移 = **`{disp['360-JEPA-C_vs_P']['total_rel_l2']*100:.3f}%`**
- 完整 26 组（`embeddings`, `layer.0`–`layer.23`, `norm`）位移数据见 `layerwise_displacement.json` 与折线图 `layerwise_weight_displacement.png`。

---

## 二、同口径对比（64 张外部全景，去全局均值中心化 + 零样本稠密匹配 + 线性探针）

> 所有余弦相似度均在扣除 64 张测试集全局 token 均值后再计算，消除各向异性水分（见“随机对余弦：中心化前 → 中心化后”列）。

| 模型 | 随机对各向异性 (原→中心化) | 45° 中心化余弦 | 90° 中心化余弦 | 180° 中心化余弦 | 90° 零样本稠密匹配 Top1@15° (平均角误差) | 线性探针 mAP (正立→90°旋转) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
{row_str("Original DINOv3-L")}
{row_str("360-JEPA-C (DINOv3-L)")}
{row_str("360-JEPA-P (DINOv3-L)")}
{row_str("Ext-Trained 360-JEPA-C (PolyHaven 16-step)")}
{row_str("Random-Init DINOv3-L")}

---

## 三、球面分区拆分（赤道带 / ±180° 接缝带 / 极区，64 张测试集均值 ± 标准差）

| 模型 | 旋转角 | 赤道带 (|lat|≤30°) | ±180° 接缝带 | 极区 (|lat|≥60°) | 全图加权 |
| :--- | :---: | :---: | :---: | :---: | :---: |
{band_row("Original DINOv3-L", "45deg")}
{band_row("360-JEPA-C (DINOv3-L)", "45deg")}
{band_row("360-JEPA-P (DINOv3-L)", "45deg")}
{band_row("Ext-Trained 360-JEPA-C (PolyHaven 16-step)", "45deg")}
{band_row("Original DINOv3-L", "90deg")}
{band_row("360-JEPA-C (DINOv3-L)", "90deg")}
{band_row("360-JEPA-P (DINOv3-L)", "90deg")}
{band_row("Ext-Trained 360-JEPA-C (PolyHaven 16-step)", "90deg")}
{band_row("Original DINOv3-L", "180deg")}
{band_row("360-JEPA-C (DINOv3-L)", "180deg")}
{band_row("360-JEPA-P (DINOv3-L)", "180deg")}
{band_row("Ext-Trained 360-JEPA-C (PolyHaven 16-step)", "180deg")}

---

## 四、真实外部数据训练（`-C` 与 `-P` 双分支）与纯计算性能基准

### 4.1 官方 `torchrun train.py` 实跑记录（零改动）
- **起点**：原版 `DINOv3-L` + Meta 官方预训练 `vjepa2_1_vitl_dist_vitG_384.pt` Predictor
- **超参数**：`encoder_lr=2e-5`，`predictor_lr=1e-4`，`weight_decay=0.04`，`ema=0.996`，`batch=32`（每步 8 个微批 × 4 张，**逐批切换不同外部全景图**）
- **`-C` 分支（`configs/dino_c.yaml`，16 步 = 512 样本呈现）**：
  - Step {loss_c[0]['step']}: `loss={loss_c[0]['loss']:.4f}`, `grad={loss_c[0]['grad']:.4f}` → Step {loss_c[-1]['step']}: `loss={loss_c[-1]['loss']:.4f}`, `grad={loss_c[-1]['grad']:.4f}`，耗时 `{loss_c[-1]['seconds']:.1f}s`，峰值显存 `{loss_c[-1]['peak_allocated_mib']:.1f} MiB`
- **`-P` 分支冒烟（`configs/dino_p.yaml`，8192 prototypes + EMA target_head + centering，4 步 = 128 样本呈现）**：
  - Step {loss_p[0]['step']}: `loss={loss_p[0]['loss']:.4f}`, `grad={loss_p[0]['grad']:.4f}` → Step {loss_p[-1]['step']}: `loss={loss_p[-1]['loss']:.4f}`, `grad={loss_p[-1]['grad']:.4f}`，耗时 `{loss_p[-1]['seconds']:.1f}s`，峰值显存 `{loss_p[-1]['peak_allocated_mib']:.1f} MiB`

### 4.2 纯前向推理延迟（去除模型加载与 10 轮 Warmup，`NVIDIA L4`）

| 精度 & Batch Size | 纯前向延迟 (ms/image) | 吞吐率 (images/s) |
| :--- | ---: | ---: |
| FP32, BS=1 | {infer_bench['fp32_bs1']['ms_per_image']} | {infer_bench['fp32_bs1']['images_per_sec']} |
| FP32, BS=8 | {infer_bench['fp32_bs8']['ms_per_image']} | {infer_bench['fp32_bs8']['images_per_sec']} |
| FP32, BS=16 | {infer_bench['fp32_bs16']['ms_per_image']} | {infer_bench['fp32_bs16']['images_per_sec']} |
| **BF16, BS=1** | **{infer_bench['bf16_bs1']['ms_per_image']}** | **{infer_bench['bf16_bs1']['images_per_sec']}** |
| **BF16, BS=8** | **{infer_bench['bf16_bs8']['ms_per_image']}** | **{infer_bench['bf16_bs8']['images_per_sec']}** |
| **BF16, BS=16** | **{infer_bench['bf16_bs16']['ms_per_image']}** | **{infer_bench['bf16_bs16']['images_per_sec']}** |

### 4.3 纯训练吞吐率（去除磁盘 I/O 与 3 步 Warmup，BF16，微批=4）

| 训练分支 | 吞吐率 (samples/s) | 单微批耗时 (ms) | 峰值显存 (MiB) | Predictor 初始化 |
| :--- | ---: | ---: | ---: | :--- |
| 360-JEPA-C (`continuous_l1`) | **{train_bench['360-JEPA-C (continuous_l1)']['samples_per_sec']}** | {train_bench['360-JEPA-C (continuous_l1)']['ms_per_microbatch4']} | {train_bench['360-JEPA-C (continuous_l1)']['peak_vram_mib']} | Meta `vjepa2_1_vitl_dist_vitG_384.pt` |
| 360-JEPA-P (`patch_ce`, 8192 proto) | **{train_bench['360-JEPA-P (patch_ce, 8192 proto)']['samples_per_sec']}** | {train_bench['360-JEPA-P (patch_ce, 8192 proto)']['ms_per_microbatch4']} | {train_bench['360-JEPA-P (patch_ce, 8192 proto)']['peak_vram_mib']} | Meta `vjepa2_1_vitl_dist_vitG_384.pt` |
"""
    (out_dir / "360-JEPA_严谨基准与外部数据训练报告.md").write_text(md, encoding="utf-8")
    print("\nFINAL MARKDOWN REPORT WRITTEN!")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True, choices=["prepare_data", "eval_all", "finalize"])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--ext-c-dir", type=Path, default=Path("/content/360-JEPA/outputs/ext_dino_c"))
    parser.add_argument("--ext-p-dir", type=Path, default=Path("/content/360-JEPA/outputs/ext_dino_p_smoke"))
    parser.add_argument("--n-train", type=int, default=64)
    parser.add_argument("--n-test", type=int, default=64)
    args = parser.parse_args()

    if args.stage == "prepare_data":
        prepare_data(args.data_dir, args.n_train, args.n_test)
    elif args.stage == "eval_all":
        eval_all(args.data_dir, args.out_dir)
    elif args.stage == "finalize":
        finalize(args.data_dir, args.out_dir, args.ext_c_dir, args.ext_p_dir)


if __name__ == "__main__":
    main()
