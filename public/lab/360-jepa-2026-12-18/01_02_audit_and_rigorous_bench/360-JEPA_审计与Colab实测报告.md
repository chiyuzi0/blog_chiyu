# DeepCybo-PhysAI/360-JEPA 架构审计与 Colab L4 实测报告

- **审计时间**：2026-12-18
- **目标仓库**：`https://github.com/DeepCybo-PhysAI/360-JEPA`（说明：原查询中的 `PhysAl` 实际为 `PhysAI`）
- **官方权重仓**：`https://huggingface.co/Sofilyzia/360-JEPA`（由官方仓库 README 直接引用）
- **实测环境**：Google Colab L4 GPU（`NVIDIA L4`, `23,034 MiB`, Compute Capability `8.9`, 原生 BF16, `PyTorch 2.14.1+cu130`, `transformers==4.57.0`）
- **驱动工具**：Windows 原生 `google-colab-cli 0.8.1`（总算力消耗 `0.14` 计算单元，实测结束后已执行 `colab stop --all` 释放）

---

## 一、核心结论：是否真的实现了 JEPA？

**结论：是的，确实实现了正统的 JEPA（Joint-Embedding Predictive Architecture）架构，但工程定位上属于「基于预训练骨干的 360° 跨旋转 JEPA 单遍适配（One-pass Adaptation）」，且 `-C` 与 `-P` 两种变体目标函数有明确区别。**

### 1.1 逐项对照 JEPA 核心设计（源码核实）

| JEPA 核心要素 | 360-JEPA 源码实现位置 | 核实结论 |
| :--- | :--- | :--- |
| **纯潜空间预测（无像素解码器）** | `train.py` L194–252 | ✅ 无像素重建，全程在 1024 维 patch 表征空间（`-C`）或 8192 维原型分布空间（`-P`）做预测 |
| **非对称上下文掩码编码** | `pano_jepa/geometry.py` L29–41、`pano_jepa/models.py` L25–38 | ✅ 16×32（512 patch）按四象限各挖 8×8 块（256 可见 / 256 掩码）；Student 通过 `gather` **仅将 256 个可见 patch 及对应 RoPE 送入 Transformer** |
| **Stop-Gradient + EMA Target Encoder** | `train.py` L94、L194–195、L257–260 | ✅ `teacher = copy.deepcopy(student).requires_grad_(False).eval()`，看 384×768 完整高分全景，每步用 `torch._foreach_lerp_` 按 `ema=0.996` 更新 |
| **独立窄瓶颈 Latent Predictor** | `pano_jepa/models.py` L72–106 | ✅ 直接调用 Meta 官方 `facebookresearch/vjepa2`（commit `204698b`）的 `vit_predictor`（12 层、384 维瓶颈、12 头、RoPE + mask tokens，实测 **22.48M** 参数） |
| **360° 球面跨旋转对齐** | `pano_jepa/geometry.py` L7–26、L44–45、`train.py` L173–226 | ✅ Student 输入随机 3D 旋转（0–90°）重采样 ERP；Teacher 24×48 特征网格经同一旋转矩阵与经度周期插值（`circular` padding）对齐到 Student 16×32 射线坐标系，损失按立体角 `sin(colat)` 加权 |

### 1.2 客观边界与注意事项

1. **非从零预训练（From-Scratch）**：训练对 85k 全景图仅过 1 遍（2,656 步）；Student/Teacher 初始化自 `DINOv3-L` 或 `V-JEPA 2.1-L`，Predictor 全部初始化自 Meta 官方 `vjepa2_1_vitl_dist_vitG_384.pt`。
2. **两种预测目标的差异**：
   - **`360-JEPA-C`（`objective: continuous_l1`）**：纯正的 **V-JEPA 连续潜空间 L1 预测**。
   - **`360-JEPA-P`（`objective: patch_ce`）**：在 V-JEPA Predictor 掩码跨视角框架下，叠加了 **iBOT/DINO 式的 8192 原型头 + EMA `target_head` + `center` 中心化 + sharpening 交叉熵**，属于 JEPA 与 iBOT 目标的混合实现。
3. **包含可见块上下文损失（`context_weight: 0.5`）**：由于 Student（旋转 + 256×512）与 Teacher（正立 + 384×768）之间存在视角和分辨率差异，除掩码块外，可见块也参与跨旋转对齐监督。

---

## 二、官方资产与权重核验

Hugging Face 官方权重仓 `Sofilyzia/360-JEPA` 包含 3 个完整适配后的 ViT-L/16（DINOv3-L 架构）Student Encoder 权重（单文件约 1.21 GB），使用 `--checkpoint` 推理无需额外下载 Meta 门控基座模型：

| 文件名 | 初始化来源 | 推理配置 | 实测参数量 | 张量数 | 数据类型 | NaN/Inf |
| :--- | :--- | :--- | ---: | ---: | :--- | ---: |
| `360-jepa-c-dinov3-l.pth` | DINOv3-L | `configs/dino_c.yaml` | **303.13M** | 415 | `float32` | 0 |
| `360-jepa-p-dinov3-l.pth` | DINOv3-L | `configs/dino_p.yaml` | **303.13M** | 415 | `float32` | 0 |
| `360-jepa-c-mtpano-140k.pth` | MTPano-140k | `configs/dino_c.yaml` | (同结构) | — | — | — |

- **`360-JEPA-C` vs `360-JEPA-P` 参数差异核验**：
  - 整体 L2 差异：`19.3699`
  - 逐层平均相对 L2 差异：**`6.8743%`**（最大 `1.3087`）
  - 结论：两套权重确由不同训练目标各自适配产出，非重复上传或占位文件。

---

## 三、Colab L4 GPU 端到端实测结果

### 3.1 官方单元测试
- 执行 `python3 -m unittest test_geometry test_release`：**4/4 OK**（耗时 `1.307s`）。
- 85k 数据清单统计：`{'Holo360D': 35437, 'sun360': 24632, 'structured3d': 18000, 'matterport3d': 6931}`。

### 3.2 官方 `extract.py` 端到端推理
- 测试图像：仓库自带真实 2:1 全景图 `docs/assets/explorer-dit360/000/rgb.webp`（`1024 × 512`）。
- 输出结果：
  - `360-jepa-c-dinov3-l.pth` → `outputs/feat_c.pt`，形状 `(16, 32, 1024)`，耗时 `19.91s`（含加载），`mean=-0.0007, std=0.5154, min=-4.152, max=5.309`。
  - `360-jepa-p-dinov3-l.pth` → `outputs/feat_p.pt`，形状 `(16, 32, 1024)`，耗时 `17.95s`（含加载），`mean=0.0000, std=0.5304, min=-4.634, max=5.420`。
- **重要部署踩坑记录**：
  - Colab 默认预装 `transformers 5.24.1` 将 `DINOv3ViTModel` 内部权重前缀调整为 `body.model.layer.*`，直接加载官方权重（`body.layer.*`）会报 `Missing/Unexpected key(s)`。
  - 按官方 `requirements.txt` 安装 **`transformers==4.57.0`** 后即可完全兼容跑通。

### 3.3 360° 跨旋转表征对齐与防坍缩定量测试
取仓库内 5 张真实 2:1 全景图，施加约 **66° 复合 3D 旋转**（rotvec=`[0.55, 0.55, 0.85]`），将未旋转图提取的特征网格按官方球面周期插值 `warp` 对齐到旋转视角后，按球面立体角加权计算余弦相似度与特征有效秩（SVD 熵）：

| 模型 | 旋转对齐余弦 ↑ | 未对齐余弦 | 随机错配余弦 ↓ | 净区分度 (对齐−错配) ↑ | 通道标准差 | 有效秩 (/1024) ↑ |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random-Init DINOv3-L（下界对照） | 0.7989 | 0.5299 | 0.5339 | +0.2649 | 0.6914 | 24.3 |
| **360-JEPA-C (DINOv3-L)** | **0.9086** | 0.5695 | 0.4655 | +0.4431 | 0.3707 | 45.9 |
| **360-JEPA-P (DINOv3-L)** | 0.8649 | 0.4895 | **0.3664** | **+0.4985** | 0.4115 | **53.1** |

- **分析**：
  - 经过大幅度 3D 旋转，同一物理射线方向表征仍保持 **0.86–0.91** 的高一致性，同时非对应位置的相似度被显著拉低（净区分度达 **+0.44 至 +0.50**），有效秩接近随机对照的 **2 倍**，验证模型学到了高判别性、未坍缩的 360° 等变表征。
  - `-C` 的连续几何特征对齐度最高（`0.9086`），`-P` 的空间语义区分度（`+0.4985`）与有效秩（`53.1`）最高，与论文“C 强深度几何、P 强语义分割”的结论完全一致。

### 3.4 JEPA 训练闭环实机验证（L4 BF16）
在 L4 GPU 上使用真实 `360-jepa-c-dinov3-l.pth` 初始化 Student（`303.13M`）与 EMA Teacher，配合官方 `facebookresearch/vjepa2` 的 `vit_predictor`（`22.48M`），按 `train.py` 完整流程（微批 `n=4`，BF16 混合精度）运行 3 步真实训练：

| Step | Total Loss | Masked Loss | Visible Loss | Grad Norm | Student 可见块输出 | Predictor 输出 | Teacher Has Grad |
| ---: | ---: | ---: | ---: | ---: | :--- | :--- | :--- |
| 1 | 1.2079 | 0.8086 | 0.7987 | 19.0609 | `(4, 256, 1024)` | `((4, 256, 1024), (4, 256, 1024))` | `False` |
| 2 | 1.1330 | 0.7512 | 0.7636 | 6.4179 | `(4, 256, 1024)` | `((4, 256, 1024), (4, 256, 1024))` | `False` |
| 3 | 1.0761 | 0.7082 | 0.7359 | 2.0960 | `(4, 256, 1024)` | `((4, 256, 1024), (4, 256, 1024))` | `False` |

- 3 步后参数更新核验：`student_delta = 1.174571e-03`，`teacher_ema_delta = 1.021522e-05`（严格满足 `0 < teacher_ema_delta < student_delta` 且 `teacher_has_grad=False`）。
- 峰值显存占用：**`7,417.7 MiB`（7.24 GB）**，单卡 L4 轻松承载。

---

## 四、附带归档文件说明

本目录同步保存了全部过程脚本与原始实测日志，可直接复现：
1. `360-JEPA_审计与Colab实测报告.md`（本报告）
2. `run_colab_audit.sh`（Colab 环境搭建、权重拉取与测试启动脚本）
3. `audit_360_jepa.py`（权重检验、特征提取、360° 旋转一致性与 JEPA 训练闭环实测脚本）
4. `colab_gpu_audit_raw_log.txt`（Colab L4 完整运行日志原文）
