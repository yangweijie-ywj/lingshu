# 灵枢 Android

电脑执行代码，手机遥控。不注册账号：电脑发邀请码 / 二维码，每台手机换发独立口令。

## 快速开始

### 1. 电脑端

推荐用 Windows 桌面 App（会显示扫码二维码）：

```bash
lingshu desktop
```

或仅 HTTP 服务：

```bash
lingshu serve
```

USB 时另开窗口：

```bash
lingshu phone-link
```

邀请码 6 位（如 `A1B2C3`）保存在 `~/.lingshu/companion.json`。桌面界面「手机遥控」中的二维码内容为：

`lingshu://pair?host=<IP>&port=17820&invite=<邀请码>`

### 2. 手机端

1. 用 Android Studio 构建安装，或 `./gradlew assembleDebug`
2. 打开 App，任选其一：
   - **扫描二维码**：对准电脑端二维码，自动填入 IP / 端口 / 邀请码
   - **手动填写**：IP（USB 用 `127.0.0.1`）、端口 `17820`、邀请码、设备名称
3. 点击「配对」，成功后进入会话列表

### 3. 使用

- **新建会话**：点击右下角 `+` 按钮
- **发送任务**：点击会话 → 底部输入框输入任务 → 发送
- **查看输出**：会话详情「输出」页自动刷新工具调用和输出
- **查看改动**：会话详情「改动」页，与电脑端共用 `/v1/workspace/diff`，按文件看 diff（含未跟踪新文件）
- **中断任务**：运行中 / 待批准时，顶栏「中断」可停止任务；中断后会话空闲，可继续发指令
- **批准命令**：危险命令会弹窗，点击"批准"或"拒绝"
- **切换模型**：会话列表状态区点击「切换模型」，输入模型名后确认；成功后界面显示新模型
- **退出配对**：会话列表右上角退出图标

**注意**：办公室 Wi-Fi 通常隔离设备，推荐用 USB + `127.0.0.1`。

## 功能特性（v0.5.0+）

### ✅ 已实现

- **扫码配对**：扫描电脑端 `lingshu://pair?...` 二维码；仍支持手动输入
- **配对机制**：IP/端口/邀请码，获取独立 token
- **会话管理**：创建会话、列表展示、实时状态（与电脑端桌面 UI 共用）
- **任务执行**：发送任务给电脑端 Agent，查看执行过程
- **长轮询事件流**：自动获取工具调用、输出、错误等实时事件
- **命令审批**：危险命令（如删除文件、git reset）弹窗确认
- **切换模型**：通过 `PATCH /v1/settings` 修改电脑端当前模型，界面同步更新；失败时中文提示
- **中文 UI**：Material 3 设计，深色主题
- **状态展示**：电脑 IP、模型、工作目录、会话状态

### 🔄 技术栈

- **语言**：Kotlin
- **UI**：Jetpack Compose + Material 3
- **网络**：Retrofit + OkHttp + Gson
- **架构**：MVVM（ViewModel + StateFlow）
- **存储**：SharedPreferences（配对信息持久化）

## 开发

### 环境要求

- Android Studio Hedgehog (2023.1.1) 或更新版本
- Android SDK 24+ (Android 7.0+)
- JDK 17

### 构建步骤

```bash
# 在 Android Studio 中：
# 1. File > Open > 选择 lingshu/android/ 目录
# 2. Gradle 同步（首次会下载依赖）
# 3. 连接手机（开启 USB 调试）或启动模拟器
# 4. Run > Run 'app'
```

### 命令行构建

```bash
cd android

# 调试版本
./gradlew assembleDebug
# APK 位于 app/build/outputs/apk/debug/app-debug.apk

# 安装到手机
./gradlew installDebug
```

## 架构说明

```
src/main/java/com/lingshu/
├── MainActivity.kt                主 Activity + 导航
├── api/
│   ├── ApiModels.kt              数据模型（请求/响应）
│   ├── LingshuApi.kt             Retrofit 接口定义
│   └── ApiClient.kt              API 客户端（OkHttp + 认证）
├── data/
│   └── PreferencesManager.kt     配对信息持久化
├── repository/
│   └── LingshuRepository.kt      数据仓库（API 调用封装）
└── viewmodel/
    ├── PairingViewModel.kt       配对页 ViewModel
    ├── SessionsViewModel.kt      会话列表 ViewModel
    └── SessionDetailViewModel.kt 会话详情 ViewModel（长轮询）
```

### UI 页面

- **PairingScreen**：配对页（扫码 + IP/端口/邀请码手动输入）
- **SessionsScreen**：会话列表（状态展示、切换模型、新建会话、退出）
- **SessionDetailScreen**：会话详情（事件流、任务输入、审批弹窗）

### 扫码

依赖 ZXing Embedded；需相机权限（可拒绝后改用手动输入）。解析逻辑见 `pairing/PairUri.kt`。

### 长轮询实现

```kotlin
// SessionDetailViewModel.kt
repository.observeEvents(threadId)
    .collect { newEvents ->
        // 自动追加新事件
        // 检测 approval 事件并弹窗
    }
```

每次请求 `/v1/threads/{id}/events?after={lastId}`，服务端最多阻塞 25 秒，有新事件立即返回。

## API 对接

App 对接的 HTTP API（由 `lingshu serve` 提供）：

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/v1/pair` | 配对（邀请码 → token） |
| GET | `/v1/status` | 获取状态（模型、工作目录） |
| GET | `/v1/threads` | 会话列表 |
| POST | `/v1/threads` | 创建会话 |
| GET | `/v1/threads/{id}` | 会话详情 |
| POST | `/v1/threads/{id}/messages` | 发送任务 |
| GET | `/v1/threads/{id}/events?after={id}` | 长轮询事件（≤25s） |
| POST | `/v1/approvals/{id}` | 响应审批 |
| PATCH | `/v1/settings` | 修改模型 |

**认证**：请求头 `X-Lingshu-Token: <配对时获得的 token>`

## 故障排查

### 配对失败

- 检查电脑端 `lingshu serve` 是否正在运行
- USB 连接时检查 `lingshu phone-link` 是否运行
- 检查 IP/端口是否正确（USB 用 `127.0.0.1:17820`）
- 检查邀请码是否正确（6 位大写字母+数字）

### 会话列表加载失败

- 检查配对是否有效（右上角退出重新配对）
- 检查电脑端服务是否正常
- 查看 Logcat 日志（`com.lingshu` 标签）

### 长轮询不工作

- 确认网络连接稳定
- Logcat 检查 OkHttp 日志（readTimeout 应为 30s）
- 检查电脑端防火墙是否阻止 17820 端口

## 安全说明

- **配对 token 存储**：SharedPreferences，明文保存在应用私有目录（需 root 才能访问）
- **网络传输**：HTTP 明文（局域网内），无公网中继
- **权限**：`INTERNET`；扫码需要 `CAMERA`（可选，可手动配对）
- **数据隔离**：每台设备独立 token，撤销配对清除本地 token

## 多人使用

同一邀请码可配对多台手机，每台获得独立 token。

**撤销某台设备**：
```bash
# 编辑电脑端配对文件
vi ~/.lingshu/companion.json
# 删除 devices 数组中对应设备的条目
```

## 贡献

欢迎提交 Issue 和 PR！

- 优化 UI/UX
- 添加单元测试
- 增加功能（如文件预览、历史搜索）
- 修复 bug
