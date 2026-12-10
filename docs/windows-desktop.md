# Windows 电脑端桌面 App

灵枢电脑端第一版：在 Windows 上打开图形界面，Agent 仍在本机运行；手机通过局域网或 USB 遥控同一批会话。

## 分工（对齐 Codex）

| 端 | 职责 |
|----|------|
| **Windows 电脑端** | 跑 Agent、改文件、持有密钥；三栏界面（项目/会话、对话、审阅）；开启手机遥控并显示二维码 |
| **安卓手机端** | 遥控同伴：扫码配对、会话列表、下任务、看进度、批准/拒绝危险命令、切换模型 |

不做：公网中继、OpenAI 账号、操作 Windows 桌面应用（Computer Use）、iOS / macOS 桌面。

## 安装

```bat
git clone https://github.com/yangweijie-ywj/lingshu.git
cd lingshu
python -m venv .venv
.venv\Scripts\activate
pip install -e .
rem 可选：原生窗口（否则用系统浏览器打开界面）
pip install -e ".[desktop]"
```

配置 API Key（任选）：

```bat
set LINGSHU_API_KEY=sk-...
set LINGSHU_BASE_URL=https://api.openai.com/v1
set LINGSHU_MODEL=gpt-4o
```

也可复制 `lingshu.toml.example` 为 `lingshu.toml`。

## 启动

```bat
rem 在项目目录启动（推荐）
lingshu desktop -w .

rem 无密钥联调
lingshu desktop --mock

rem 只起服务、不自动开窗口
lingshu desktop --no-open
```

浏览器或桌面窗口会打开 `http://127.0.0.1:17820/app/`。

界面说明：

- **左侧**：工作目录与会话列表（运行中 / 待批准 / 空闲）
- **中间**：当前会话对话，发送任务，查看回复与工具调用；运行中可点「中断」
- **右侧**：审阅面板 — 按文件列出工作区改动并展开 diff（含未跟踪新文件）；下方可展开工具与审批记录
- **手机遥控**：显示局域网地址、端口、6 位邀请码与二维码（内容为 `lingshu://pair?host=...&port=...&invite=...`）；手机「改动」页与电脑端共用 `/v1/workspace/diff`

电脑端窗口与手机 App 共用同一 `lingshu` 同伴服务与会话。

## 手机扫码配对

1. 电脑端点击「手机遥控」，保持二维码可见；电脑需醒着、程序在线。
2. 安卓 App 打开配对页 → **扫描二维码**（也可手动填 IP / 端口 / 邀请码）。
3. 办公室 Wi-Fi 常隔离设备时，插 USB 并另开终端：

```bat
lingshu phone-link
```

手机填 `127.0.0.1` / `17820`，或直接扫码（扫码里的 host 若是局域网 IP，USB 场景请改成 `127.0.0.1` 再配对）。

## 仅 CLI 同伴服务

若不需要图形界面，仍可用：

```bat
lingshu serve
```

桌面 UI 同样挂在 `/app/`。

## 故障排查

- **窗口没弹出**：安装 `pip install pywebview`，或手动访问 `http://127.0.0.1:17820/app/`
- **中文乱码**：Windows Terminal 下执行 `chcp 65001`
- **手机连不上**：确认防火墙放行 17820；优先 USB + `phone-link`
