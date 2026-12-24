#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. GPU & ENVIRONMENT ==="
nvidia-smi --query-gpu=name,memory.total,compute_cap --format=csv
python3 - <<'PY'
import torch
print("PyTorch:", torch.__version__, "CUDA:", torch.version.cuda, "BF16 supported:", torch.cuda.is_bf16_supported())
PY

echo "=== 2. CLONE REPOS ==="
cd /content
if [ ! -d /content/360-JEPA ]; then
  git clone --depth 1 https://github.com/DeepCybo-PhysAI/360-JEPA.git /content/360-JEPA
fi
cd /content/360-JEPA

if [ ! -d /content/360-JEPA/external/vjepa2 ]; then
  git clone https://github.com/facebookresearch/vjepa2.git /content/360-JEPA/external/vjepa2
  git -C /content/360-JEPA/external/vjepa2 checkout 204698b45b3712590f06245fbfba32d3be539812
fi

echo "=== 3. INSTALL DEPENDENCIES ==="
python3 - <<'PY'
import importlib
for pkg in ["transformers", "timm", "einops", "huggingface_hub", "scipy", "yaml"]:
    try:
        m = importlib.import_module(pkg)
        print(pkg, getattr(m, "__version__", "installed"))
    except Exception as e:
        print(pkg, "MISSING:", e)
PY

# Ensure transformers supports DINOv3ViTModel (4.57.0+) and required packages exist
if ! python3 - <<'PY'
from transformers import DINOv3ViTConfig, DINOv3ViTModel
print("DINOv3ViTModel already available!")
PY
then
  echo "Installing transformers==4.57.0 and dependencies..."
  pip install -q "transformers==4.57.0" "einops>=0.7" "timm>=0.9" "huggingface_hub>=0.25"
else
  pip install -q "einops>=0.7" "timm>=0.9" "huggingface_hub>=0.25"
fi

echo "=== 4. DOWNLOAD OFFICIAL WEIGHTS (Sofilyzia/360-JEPA) ==="
mkdir -p /content/360-JEPA/weights
python3 - <<'PY'
from huggingface_hub import hf_hub_download
import os, time

for fname in ["360-jepa-c-dinov3-l.pth", "360-jepa-p-dinov3-l.pth"]:
    target = os.path.join("/content/360-JEPA/weights", fname)
    if os.path.exists(target) and os.path.getsize(target) > 1_000_000_000:
        print(f"Cached: {fname} ({os.path.getsize(target)} B)")
        continue
    t0 = time.time()
    p = hf_hub_download(
        repo_id="Sofilyzia/360-JEPA",
        filename=fname,
        local_dir="/content/360-JEPA/weights",
    )
    print(f"Downloaded {fname} -> {p} ({os.path.getsize(p)/1e9:.2f} GB) in {time.time()-t0:.1f}s")
PY

echo "=== 5. OFFICIAL UNIT TESTS ==="
python3 -m unittest test_geometry test_release

echo "=== 6. RUN FULL AUDIT & GPU EXPERIMENTS ==="
PYTHONPATH="/content/360-JEPA/external/vjepa2:/content/360-JEPA" python3 /content/audit_360_jepa.py
