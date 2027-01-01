# 照片 → 可动 3D 狗：半自动入骨（阶段 1）

把任意一只站立的狗的 GLB 网格套上 DeskPet 的 23 根骨骼，并生成走路循环。

整个流程有网页版，见 [web/](web/README.md)。还没有网格时，先看 [generate/](generate/README.md)：从照片生成 GLB。

## 用法

```sh
pip install bpy          # 已用 bpy 5.3.1、Python 3.13 测试
python fit_dog_rig.py dog.glb dog.joints.json dog-rigged.glb --preview dog.png
```

1. 用浏览器打开 `pick_joints.html`（需要联网加载 three.js），选择 GLB。模型只在本机浏览器里读取，不上传。
2. 按提示点 19 个关节，尾巴中段和尾巴尖可以跳过。左右指狗自己的左右，腿从外侧点。
3. 保存 `*.joints.json`，运行上面的命令。

输出的 `*.report.json` 含警告（腿粘连、关节在体外、膝盖反向）和走路速度。桌宠按 `speed_per_second` 移动时脚不打滑。

输出扩展名用 `.glb` 或 `.usdz`。pip 版 bpy 5.3.1 写不出带骨骼动画的 USDZ，要在 Blender 应用里运行：

```sh
blender --background --python fit_dog_rig.py -- dog.glb dog.joints.json dog-rigged.usdz
```

## 测试

`python test_fit_dog_rig.py`。测试用的是胶囊拼成的人造狗，只验证代码，不代表照片生成的网格也能成功。

## 已知限制

- 下颌和眼皮骨骼只占位，没有权重。
- 只有走路；现有 `Delta-clip-*.usdz` 是按 Delta 的体型烘焙的，还不能直接用在别的狗上。
- 2027-01-01 用真实照片生成的 4 只狗（Delta、脊背犬、腊肠犬、欧亚犬）跑通了走路，关节由人看图指定。走路时会把左右腿的站位拉齐、脚底放到地面，所以参展站姿也能用。
- `generate/guess_joints.py` 能自动放关节：用 4 只狗的手动关节校准，在另外 7 只狗上直接走路都正常（看图判断）。腿被挡住的照片（如草地里的柯基）生成不出腿，无法入骨。
