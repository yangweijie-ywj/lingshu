# 灵枢 Android

电脑执行代码，手机遥控。不注册账号：电脑发邀请码，每台手机换发独立口令。

## 电脑端（两个窗口都要开）

窗口 1：
```bash
cd /path/to/lingshu
lingshu serve
```

窗口 2（USB 连接时必需）：
```bash
cd /path/to/lingshu
lingshu phone-link
```

`phone-link` 把电脑 17820 端口转发到手机的 `127.0.0.1`。USB 断开后重新插上会自动恢复。

## 手机端配对

1. IP：`127.0.0.1`（USB 连接时）或电脑的局域网 IP
2. 端口：`17820`
3. 邀请码：电脑 `serve` 打印的 6 位大写字母+数字
4. 设备名称：可选，如"小明的手机"

多人使用：同一邀请码，各自点配对，每台设备获得独立口令。撤销某台设备可编辑 `~/.lingshu/companion.json` 里的 `devices` 数组。

**办公室 Wi‑Fi 注意**：公司网络通常隔离设备，不要填电脑的 10.x / 192.168 地址，除非你确认能互通（个人热点或 Tailscale）。推荐用 USB + `127.0.0.1`。

## 当前实现（v0.4.0）

v0.4.0 提供：
- ✅ **电脑端完整实现**：`lingshu serve` HTTP 服务 + 配对、会话、事件流、审批
- ✅ **phone-link 实现**：自动保活 `adb reverse`
- ✅ **Android 应用脚手架**：Kotlin + Jetpack Compose，可构建安装
  - 配对界面（UI 完成，逻辑待接入 HTTP API）
  - 会话列表占位页面

**待完善功能**（后续版本）：
- 完整的 HTTP 客户端集成（配对、会话、实时事件）
- 任务输入与发送
- 实时工具输出展示
- 危险命令批准弹窗
- 模型切换

当前版本可以构建并安装到手机，查看界面设计。实际配对和会话功能将在下一迭代实现。

## 开发

需要 Android Studio Hedgehog (2023.1.1) 或更新版本，Android SDK 24+ (Android 7.0+)。

```bash
# 在 Android Studio 中：
# 1. File > Open > 选择 lingshu/android/ 目录
# 2. Gradle 同步（首次会下载依赖）
# 3. 连接手机（开启 USB 调试）或启动模拟器
# 4. Run > Run 'app'
```

**构建 APK**：
```bash
cd android
./gradlew assembleDebug
# APK 位于 app/build/outputs/apk/debug/app-debug.apk
```

## 架构

```
MainActivity.kt
  ├─ PairingScreen    配对界面（输入 IP/端口/邀请码）
  └─ SessionsScreen   会话列表（占位）
```

后续将添加：
- `LingshuApi.kt` - Retrofit HTTP 客户端
- `SessionDetailScreen.kt` - 会话详情与工具输出
- `ApprovalDialog.kt` - 命令批准对话框
- `SettingsScreen.kt` - 模型切换
