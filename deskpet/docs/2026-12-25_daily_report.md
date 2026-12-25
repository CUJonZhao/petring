# DeskPet 工作记录 — 2026-12-25

学期结束后恢复 DeskPet 软件主线。上次的 Delta 3D 模型和动作素材保持原样，本次处理事件接口。

## 完成

- 定义事件协议 v1：`device_id`、`sequence`、`observed_at`、`expires_at`、`source`、`state`、`confidence` 都是必填字段。客户端拒绝过期、过低置信度、时间异常以及重复或乱序事件。
- 断线后按 1、2、4、8、16、30 秒退避重连；20 秒无有效事件也会重建连接。用户主动断开会取消重试。
- 连接前、连接中断、事件超过 15 秒或到达 `expires_at` 时，桌宠显示“暂时无法判断”。旧连接的回调不能覆盖新连接状态。
- 模拟网关使用 v1 格式，并提供 `--drop-after` 和 `--pause-after` 两种故障演练模式。

## 验证

- `xcrun swift build` 通过。
- 事件协议检查通过，覆盖过期、时间异常、低置信度与重放。
- 本地 WebSocket 演练通过：网关断开后自动重连并收到新事件；网关停止发送后触发 20 秒看门狗并恢复。
- 重新打开构建后的 macOS 应用，确认连接模拟网关时显示收到的行为，手动断开后显示“暂时无法判断”。
- 本机只有 Apple Command Line Tools，没有 XCTest/Swift Testing 模块，因此检查程序直接编译生产协议源码。

## 后续

- 继续检查更长时间的动画切换和桌宠窗口交互。
- 做正式远程链路前加入配对、身份认证、TLS 和设备时钟同步。协议 v1 当前只用于本地开发；没有接入项圈实时行为分类结果。
- 继续按 Proposal 采集 Delta 的标注数据，验证哪些行为可以可靠展示。

## Delta AI 模型试作

用现有照片生成了站姿参考图，主人确认外形接近 Delta。参考图保存在本机 `deskpet/.work/delta_standing_reference_v1.png`（未提交；原始照片同样不进 Git）。

随后使用 Meshy 3D 的 Image to 3D（Meshy 7.5 几何、Meshy 7 纹理）生成一个带纹理候选，任务 ID 为 `01a2aea7-81f6-7319-835c-e4eb48aedde5`，消耗 30 积分。任务状态 `SUCCEEDED`，返回在线 3D 预览和缩略图，自动估算高度为 0.5 米，标记为可绑定骨骼。此账户的任务结果没有列出可下载格式，因此模型没有导入 DeskPet，也没有替换仓库里的 `Delta.blend` 或 `Delta.usdz`。在线预览的正面、侧面和四肢质量仍需人工检视。

## Rodin 模型接入

- 在用户的 Rodin Creator 账号中，以确认过的站姿参考图生成私有模型，完成几何和毛色贴图，并导出 USDZ 与 GLB。Rodin 资产 ID：`25ca0c43-7d50-4eeb-85fb-6f0aec517f51`。
- 原始模型约 100 万个三角面；使用 `scripts/prepare_rodin_model.py` 压缩到 99,999 面，保留 PBR 纹理，生成 `Resources/Delta-Rodin.usdz`（约 21 MB）。原始导出保存在本机 `.work/rodin_delta_2026-12-25/`。
- 写实 Delta 成为默认外观，原有风格化模型保留为“动画 Delta”选项。写实模型目前没有独立骨骼，只有整体状态动作；原版继续提供头、腿、尾巴等分件动作。
- `scripts/build_app.sh` 已将新模型打包。Release 构建通过；在 macOS 应用预览中确认写实模型能加载，切换两种模型及活动、喝水、休息状态时界面正常。后续若要让写实版做真实步态、趴卧和低头喝水，需要绑定骨骼并制作动画。
