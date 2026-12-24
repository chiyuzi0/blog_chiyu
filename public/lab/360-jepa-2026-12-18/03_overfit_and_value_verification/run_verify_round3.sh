#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH="/content/360-JEPA/external/vjepa2:/content/360-JEPA:${PYTHONPATH:-}"
OUT_DIR="/content/verify_round3_results"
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

echo "=== 3. RESTORE SAME 3 NON-GATED WEIGHTS + META V-JEPA 2.1 PREDICTOR ==="
mkdir -p /content/360-JEPA/weights
python3 - <<'PY'
import os, time
from huggingface_hub import hf_hub_download, snapshot_download

for fname in ["360-jepa-c-dinov3-l.pth", "360-jepa-p-dinov3-l.pth"]:
    target = f"/content/360-JEPA/weights/{fname}"
    if not (os.path.exists(target) and os.path.getsize(target) > 1_000_000_000):
        t0 = time.time()
        hf_hub_download(repo_id="Sofilyzia/360-JEPA", filename=fname, local_dir="/content/360-JEPA/weights")
        print(f"Downloaded {fname} in {time.time()-t0:.1f}s")

dino_dir = "/content/360-JEPA/weights/dinov3-vitl16-pretrain-lvd1689m"
if not os.path.exists(os.path.join(dino_dir, "model.safetensors")):
    t0 = time.time()
    snapshot_download(
        repo_id="camenduru/dinov3-vitl16-pretrain-lvd1689m",
        local_dir=dino_dir,
        allow_patterns=["config.json", "model.safetensors", "preprocessor_config.json"],
    )
    print(f"Downloaded Original DINOv3-L in {time.time()-t0:.1f}s")
PY

VJEPA_CKPT="/content/360-JEPA/weights/vjepa2_1_vitl_dist_vitG_384.pt"
if [ ! -f "$VJEPA_CKPT" ] || [ "$(stat -c%s "$VJEPA_CKPT")" -lt 1000000000 ]; then
  curl -sS -L --retry 3 -o "$VJEPA_CKPT" "https://dl.fbaipublicfiles.com/vjepa2/vjepa2_1_vitl_dist_vitG_384.pt"
fi
ls -lh /content/360-JEPA/weights/

echo "=== 4. RUN FULL ROUND-3 OVERFIT & VALUE VERIFICATION ==="
python3 /content/verify_overfit_and_value.py --data-dir /content/ext_polyhaven --out-dir "${OUT_DIR}"

echo "=== 5. OUTPUT FILES & ZIP PACKAGE ==="
cp -f /content/run_verify_round3.sh "${OUT_DIR}/"
cp -f /content/verify_overfit_and_value.py "${OUT_DIR}/"
ls -lh "${OUT_DIR}"
python3 - <<'PY'
import zipfile, pathlib
out = pathlib.Path("/content/verify_round3_results")
with zipfile.ZipFile("/content/round3_deliverables.zip", "w", zipfile.ZIP_DEFLATED) as zf:
    for p in sorted(out.iterdir()):
        if p.is_file():
            zf.write(p, p.name)
print("Packed /content/round3_deliverables.zip successfully!")
PY
echo "ROUND 3 COMPLETE!"
