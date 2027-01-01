# 照片 → 狗的 3D 网格（阶段 0）

在 Windows 电脑的 NVIDIA 显卡上用 TRELLIS.2 生成 GLB，再交给上一层的 `pick_joints.html` 和 `fit_dog_rig.py`。

1. 双击 `setup_generator.bat`，只需一次。它在 `D:\ComfyUI\dog3d` 另装一份 ComfyUI v0.50.0，不改动原有的 ComfyUI。下载约 9 GB 模型，外加 PyTorch。中断后重新双击即可续传。
2. 把狗的照片（JPG 或 PNG，可多张）拖到 `make_dog.bat` 上。每张生成 3 个版本。
3. 结果在 `D:\ComfyUI\dog3d\results\照片名\`：`cutout.png`、`seed1.glb` 到 `seed3.glb`，以及记录用时和显存峰值的 `report.json`。

照片要求：站立侧面，四条腿都看得见，全身入镜，没有遮挡。

更精细但更占显存：`make_dog.py photo.jpg --resolution 1536`。换安装位置：先设置环境变量 `DOG3D_HOME`。

`trellis2_dog.json` 由 Comfy-Org 的官方模板 `3d_pixal3d_trellis2_image_to_model` 精简而来。`python test_make_dog.py` 不需要显卡。

实测（2027-01-01，RTX 5080 16GB，1024 分辨率，每张图 3 个版本）：每个版本 39–66 秒，整卡显存峰值 13.1–15.5 GB，其中含其他程序的占用。
