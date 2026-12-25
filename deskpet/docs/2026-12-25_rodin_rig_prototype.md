# Rodin Delta 绑骨原型 — 2026-12-25

给写实版 `Delta-Rodin.usdz` 加 20 根骨骼，并烘焙一段 16 帧的走路循环。**应用尚未接入，也未在 macOS / SceneKit 上验证。**

![走路循环](figures/2026-12-25_rodin_rig_walk.gif)

![姿势测试](figures/2026-12-25_rodin_rig_poses.jpg)

## 做法

- 原网格由 4 万多个毛发碎片组成，Blender 自动权重直接失败（137,032 个顶点全部没有权重）。
- 改为生成封闭的体素代理网格，在代理上算自动权重，再按最近表面转移回原网格；每个顶点最多 4 个骨骼影响。原网格和贴图不变。
- 脚本：`scripts/rig_rodin_model.py`。输出：`Resources/Delta-Rodin-rigged-walk.usdz`。

## 在 Mac 上先验证

```sh
cd deskpet
qlmanage -p Resources/Delta-Rodin-rigged-walk.usdz
```

看走路动画是否播放、毛发和贴图是否正常。之后再确认 SceneKit 能否加载骨骼和动画。

## 已知问题

- 走路脚滑，没有 IK 锁地。
- USDZ 只含走路；姿势图里的趴下、低头、转头只是变形测试。趴下时前爪悬空，低头够不到水碗。
- 没有下颌和眼睑骨骼。
- 模型本身扭头约 60°，走路时未转正。
- `PetSceneView.animateRodin` 仍只移动整只模型，需要改为播放骨骼动画。
