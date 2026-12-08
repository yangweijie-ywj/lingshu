# 灵枢 Android

电脑执行代码，手机遥控。不注册账号：电脑发邀请码，每台手机换发独立口令。

> **注意**：完整的 Android 应用计划在 v0.4.0 实现。当前版本提供基础架构和占位命令。

## 电脑端（两个窗口都要开）

窗口 1：
```bash
cd /path/to/lingshu
lingshu serve
```

窗口 2：
```bash
cd /path/to/lingshu
lingshu phone-link
```

`phone-link` 把电脑 17820 转到手机的 `127.0.0.1`。USB 断了再插会自动恢复。

## 手机端

1. IP：`127.0.0.1`（必须插 USB）
2. 端口：`17820`
3. 邀请码：电脑 `serve` 打印的 6 位

多人：同一邀请码，各自点配对。撤销某台手机可编辑 `~/.lingshu/companion.json` 里的 `devices`。

办公室 Wi‑Fi 经常隔离，不要填电脑的 10.x / 192.168 地址，除非你确认能互通（热点或 Tailscale）。

## 实现计划（v0.4.0）

- Kotlin + Jetpack Compose
- 配对流程：输入 IP/端口/邀请码，获取设备 token
- 会话列表：显示历史会话
- 实时事件流：WebSocket 或 Server-Sent Events
- 任务发送：输入框 + 发送按钮
- 命令批准：危险命令需手动点击确认
- 模型切换：从列表选择

当前版本（v0.3.0）的 `lingshu serve` 和 `lingshu phone-link` 命令为占位实现，提醒用户功能正在开发中。

## 开发

用 Android Studio 打开 `android/` 目录。需要 Android SDK 24+ (Android 7.0+)。

```bash
# 在 Android Studio 中：
# 1. File > Open > 选择 android/ 目录
# 2. 同步 Gradle
# 3. 连接手机或启动模拟器
# 4. Run app
```
