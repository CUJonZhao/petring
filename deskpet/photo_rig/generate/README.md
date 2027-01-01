# 照片 → 狗的 3D 网格（阶段 0）

在 Windows 电脑的 NVIDIA 显卡上用 TRELLIS.2 生成 GLB，再交给上一层的 `pick_joints.html` 和 `fit_dog_rig.py`。

1. 双击 `setup_generator.bat`，只需一次。它在 `D:\ComfyUI\dog3d` 另装一份 ComfyUI v0.50.0，不改动原有的 ComfyUI。下载约 9 GB 模型，外加 PyTorch。中断后重新双击即可续传。
2. 把狗的照片（JPG 或 PNG，可多张）拖到 `make_dog.bat` 上。每张生成 3 个版本。
3. 结果在 `D:\ComfyUI\dog3d\results\照片名\`：`cutout.png`、`seed1.glb` 到 `seed3.glb`，贴了照片颜色的 `seed1-photo.glb` 等，以及记录用时、显存峰值和腿部检查的 `report.json`。`best` 是建议拿去入骨的版本；前腿或后腿粘连的版本会标出 `legs_ok: false`。

照片要求：站立侧面，四条腿都看得见，全身入镜，没有遮挡。

## 照片检查和抠图

生成之前先做，不合格就停下并给出中文建议（`report.json` 的 `photo_check`），`--force` 可以强制生成：

1. `dog_finder.py` 用 Mask R-CNN 找出狗、人和其他动物（在 CPU 上跑，权重由 `setup_generator.bat` 下载，约 180 MB）。
2. 只在狗周围抠图，再由 `photo_check.py` 去掉人、别的狗、牵引绳和旁边的物品。
3. 拒绝：找不到狗、太小、坐着、趴着、腿被挡住、正面或背面、被人挡住。只提醒：拍不全、照片偏小、去掉了东西。

只检查照片、不生成网格：`python make_dog.py --check-only 照片...`，结果在 `D:\ComfyUI\dog3d\checks\`。

2027-01-01 用 22 张照片测试（9 张标准侧面照、12 张难照片、1 张 Delta），判断全部正确。门槛是照着这些照片定的，换新照片可能会出错。已知限制：弯着垂下的粗牵引绳可能去不掉；胸背带会保留在狗身上。测试：`python test_photo_check.py`。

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

## 换爪子

照片里爪子被草挡住、或拍得模糊时，生成的爪子常是没有脚趾的木桩。`fix_paws.py` 把它切掉，换上按狗爪结构雕好的爪子（`assets/paw.npz`），粗细、位置和毛色跟着这条腿走：

```sh
python fix_paws.py seed2-photo.glb seed2-paws.glb
```

它是合理的狗爪，不是这只狗自己的爪子。四只脚连在一起时不换。网站在爪子明显太小时自动换（爪印面积不到小腿截面的 1.7 倍，门槛按 12 个模型定），也可以在网页上手动换或恢复。长毛腿的接口处可能看得出一圈。要改爪子的形状，改 `assets/sculpt_paw.py` 后重新运行（另需 scikit-image 和 xatlas）。测试：`python test_fix_paws.py`。

## 换其他狗测试

`fetch_test_photos.py` 从 Wikimedia Commons 下载 9 张不同体型的狗照片和 12 张检查用的难照片，并写出作者和许可（`CREDITS.txt`）。照片只放本机，不进仓库。
