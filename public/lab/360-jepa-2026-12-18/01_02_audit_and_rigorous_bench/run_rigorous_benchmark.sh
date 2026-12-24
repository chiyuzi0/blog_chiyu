#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH="/content/360-JEPA/external/vjepa2:/content/360-JEPA:${PYTHONPATH:-}"
OUT_DIR="/content/rigorous_results"
mkdir -p "${OUT_DIR}"

echo "=== 0. GPU & SYSTEM ==="
nvidia-smi --query-gpu=name,memory.total,compute_cap --format=csv
python3 - <<'PY'
import torch
print("PyTorch:", torch.__version__, "CUDA:", torch.version.cuda, "BF16:", torch.cuda.is_bf16_supported())
PY

echo "=== 1. CLONE REPOS ==="
cd /content
if [ ! -d /content/360-JEPA ]; then
  git clone --depth 1 https://github.com/DeepCybo-PhysAI/360-JEPA.git /content/360-JEPA
fi
cd /content/360-JEPA
if [ ! -d /content/360-JEPA/external/vjepa2 ]; then
  git clone https://github.com/facebookresearch/vjepa2.git /content/360-JEPA/external/vjepa2
  git -C /content/360-JEPA/external/vjepa2 checkout 204698b45b3712590f06245fbfba32d3be539812
fi

echo "=== 2. INSTALL DEPENDENCIES (transformers==4.57.0) ==="
pip install -q "transformers==4.57.0" "einops>=0.7" "timm>=0.9" "matplotlib>=3.8" "scikit-learn>=1.3" "huggingface_hub>=0.25"

echo "=== 3. DOWNLOAD WEIGHTS (Original DINOv3-L + 360-JEPA-C/P + Meta V-JEPA 2.1-L) ==="
mkdir -p /content/360-JEPA/weights
python3 - <<'PY'
import os, time
from huggingface_hub import hf_hub_download, snapshot_download

# 3a. Official 360-JEPA-C and 360-JEPA-P checkpoints
for fname in ["360-jepa-c-dinov3-l.pth", "360-jepa-p-dinov3-l.pth"]:
    target = f"/content/360-JEPA/weights/{fname}"
    if not (os.path.exists(target) and os.path.getsize(target) > 1_000_000_000):
        t0 = time.time()
        hf_hub_download(repo_id="Sofilyzia/360-JEPA", filename=fname, local_dir="/content/360-JEPA/weights")
        print(f"Downloaded {fname} in {time.time()-t0:.1f}s")
    else:
        print(f"Cached {fname}")

# 3b. Unadapted Original DINOv3-L/16 baseline (public HF mirror)
dino_dir = "/content/360-JEPA/weights/dinov3-vitl16-pretrain-lvd1689m"
if not os.path.exists(os.path.join(dino_dir, "model.safetensors")):
    t0 = time.time()
    snapshot_download(
        repo_id="camenduru/dinov3-vitl16-pretrain-lvd1689m",
        local_dir=dino_dir,
        allow_patterns=["config.json", "model.safetensors", "preprocessor_config.json"],
    )
    print(f"Downloaded Original DINOv3-L -> {dino_dir} in {time.time()-t0:.1f}s")
else:
    print(f"Cached Original DINOv3-L at {dino_dir}")
PY

# 3c. Official Meta V-JEPA 2.1-L checkpoint (contains official pretrained predictor)
VJEPA_CKPT="/content/360-JEPA/weights/vjepa2_1_vitl_dist_vitG_384.pt"
if [ ! -f "$VJEPA_CKPT" ] || [ "$(stat -c%s "$VJEPA_CKPT")" -lt 1000000000 ]; then
  curl -sS -L --retry 3 -o "$VJEPA_CKPT" "https://dl.fbaipublicfiles.com/vjepa2/vjepa2_1_vitl_dist_vitG_384.pt"
fi
ls -lh /content/360-JEPA/weights/

echo "=== 4. PREPARE EXTERNAL DATASET (Poly Haven CC0: 64 Train + 64 Held-out Test) ==="
python3 /content/rigorous_benchmark.py --stage prepare_data --data-dir /content/ext_polyhaven --out-dir "${OUT_DIR}" --n-train 64 --n-test 64

echo "=== 5. PART 1-3: LAYERWISE DISPLACEMENT, CENTERED MULTI-ANGLE/BAND AUDIT, ZERO-SHOT DENSE MATCHING, LINEAR PROBE & INFERENCE BENCHMARK ==="
python3 /content/rigorous_benchmark.py --stage eval_all --data-dir /content/ext_polyhaven --out-dir "${OUT_DIR}"

echo "=== 6. PART 4A: REAL EXTERNAL DATA TRAINING WITH OFFICIAL train.py (configs/dino_c.yaml: 16 steps = 512 presentations) ==="
rm -rf /content/360-JEPA/outputs/ext_dino_c
torchrun --standalone --nproc-per-node=1 /content/360-JEPA/train.py \
  --config /content/360-JEPA/configs/dino_c.yaml \
  --manifest /content/ext_polyhaven/train_manifest_16steps.txt \
  --output /content/360-JEPA/outputs/ext_dino_c

echo "=== 7. PART 4B: REAL -P BRANCH TRAINING SMOKE WITH OFFICIAL train.py (configs/dino_p.yaml: 4 steps = 128 presentations) ==="
rm -rf /content/360-JEPA/outputs/ext_dino_p_smoke
torchrun --standalone --nproc-per-node=1 /content/360-JEPA/train.py \
  --config /content/360-JEPA/configs/dino_p.yaml \
  --manifest /content/ext_polyhaven/train_manifest_4steps.txt \
  --output /content/360-JEPA/outputs/ext_dino_p_smoke

echo "=== 8. PART 4C: EVAL NEWLY TRAINED ext_dino_c + PURE TRAINING THROUGHPUT BENCHMARK (-C & -P) + PLOTS & FINAL REPORT ==="
python3 /content/rigorous_benchmark.py --stage finalize --data-dir /content/ext_polyhaven --out-dir "${OUT_DIR}" \
  --ext-c-dir /content/360-JEPA/outputs/ext_dino_c \
  --ext-p-dir /content/360-JEPA/outputs/ext_dino_p_smoke

echo "=== 9. CHECK OUTPUTS ==="
ls -lh "${OUT_DIR}"
echo "RIGOROUS BENCHMARK COMPLETE!"
