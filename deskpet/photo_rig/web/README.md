# 会走路的狗：本机网站（阶段 2a）

上传一张照片 → 自动检查 → 生成 3D 模型 → 自动装骨骼 → 在网页里看它走路 → 下载 GLB。只在这台电脑上能打开，照片不上传。

1. 先装好 [generate](../generate/README.md)，再双击 `setup_web.bat`（只需一次）：在 `D:\ComfyUI\dog3d` 里另装 Python 3.13 和 Blender 的 bpy 5.3.1。
2. 双击 `start_web.bat`，浏览器会打开 http://127.0.0.1:8200 。关掉黑色窗口就停止网站并释放显存。

- 关节由 `generate/guess_joints.py` 自动放好；走得不自然时在网页里拖动调整。
- 腿粘在一起的版本会自动重来，最多 4 次。
- 爪子生成成木桩时会自动换一副；网页上也能手动换，或恢复原来的（`own.glb` 是没换过的模型）。
- 每只狗在 `D:\ComfyUI\dog3d\dogs\` 有一个文件夹，`dog.json` 记录进度；重启后接着做。
- 显卡一次只做一件事；检查新照片排在生成模型前面。
- `vendor/` 是 three.js 0.170.0（MIT）。只改了一处：`GLTFLoader.js` 里 `BufferGeometryUtils.js` 的路径。

测试：`python test_server.py`（显卡、贴色和 Blender 都用假的代替）。
