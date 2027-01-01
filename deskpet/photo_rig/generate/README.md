# 照片 → 狗的 3D 网格（阶段 0）

在 Windows 电脑的 NVIDIA 显卡上用 TRELLIS.2 生成 GLB，再交给上一层的 `pick_joints.html` 和 `fit_dog_rig.py`。

1. 双击 `setup_generator.bat`，只需一次。它在 `D:\ComfyUI\dog3d` 另装一份 ComfyUI v0.50.0，不改动原有的 ComfyUI。下载约 9 GB 模型，外加 PyTorch。中断后重新双击即可续传。
2. 把狗的照片（JPG 或 PNG，可多张）拖到 `make_dog.bat` 上。每张生成 3 个版本。
3. 结果在 `D:\ComfyUI\dog3d\results\照片名\`：`cutout.png`、`seed1.glb` 到 `seed3.glb`，贴了照片颜色的 `seed1-photo.glb` 等，以及记录用时、显存峰值和腿部检查的 `report.json`。`best` 是建议拿去入骨的版本；前腿或后腿粘连的版本会标出 `legs_ok: false`。

照片要求：站立侧面，四条腿都看得见，全身入镜，没有遮挡。

更精细但更占显存：`make_dog.py photo.jpg --resolution 1536`。换安装位置：先设置环境变量 `DOG3D_HOME`。

`trellis2_dog.json` 由 Comfy-Org 的官方模板 `3d_pixal3d_trellis2_image_to_model` 精简而来。`python test_make_dog.py` 不需要显卡。

实测（2027-01-01，RTX 5080 16GB，1024 分辨率，每张图 3 个版本）：每个版本 39–66 秒，整卡显存峰值 13.1–15.5 GB，其中含其他程序的占用。

## 贴照片颜色

`make_dog.py` 会自动做这一步。也可以单独处理已有的网格：

```sh
python paint_from_photo.py cutout.png seed2.glb seed2-photo.glb --check match.png
```

它自动估计拍照角度，把照片里看得见的部分（约占表面的 26–30%）直接贴到模型上。看不见的部分保留生成的花纹，只把色调调到和照片一致，所以背面花纹仍是猜的。照片本身的灯光颜色、牵引带等也会一起贴上。对不上时（轮廓重合低于 0.88）会报错，不输出文件。

2027-01-01 在两张 Delta 图的 6 个网格上测试：轮廓重合 0.93–0.96，粘腿的 2 个都被挑出，其余 4 个都通过。其他狗还没测试。测试：`python test_paint_from_photo.py`。

## 换其他狗测试

`fetch_test_photos.py` 从 Wikimedia Commons 下载 9 张不同体型的狗照片，并写出作者和许可（`CREDITS.txt`）。照片只放本机，不进仓库。
