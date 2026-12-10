# 灵枢（Lingshu）

中文优先的 **AI 编程助手**，分工对齐 OpenAI Codex：电脑端跑 Agent，手机端遥控。

> 电脑端：Windows 桌面 App（本地 Web UI）+ 原有 CLI。文件、密钥、权限留在电脑。  
> 手机端：安卓同伴 App — 扫码配对、开会话、下任务、看进度、批准危险命令。无公网中继，局域网或 USB 即可。

```
灵枢> 把 foo.py 里的 off-by-one 修掉，并跑一下测试
  ▸ read_file  {"path":"foo.py"}
  ▸ str_replace  ...
  ▸ run_shell  {"command":"python -m pytest"}
已修好边界条件，pytest 全部通过。
```

## 功能（版本 0.5.0）

- **Windows 电脑端桌面 App**：`lingshu desktop` — 三栏界面（项目/会话、对话、审阅），危险命令本机批准，开启手机遥控并显示二维码与邀请码
- 交互 REPL（提示符 `灵枢>`）与一次性命令 `lingshu "任务"`
- OpenAI 兼容 Chat Completions + 工具调用（可指向官方、Azure 反代、Ollama / vLLM 等）
- 工具：`read_file` / `write_file` / `str_replace` / `glob` / `grep` / `run_shell` / `git_status` / `git_diff`
- Shell 在项目目录内执行；`rm -rf /` 等毁灭性命令直接拒绝；删除/硬重置等需确认
- 日志与会话记录会脱敏，避免把 `.env` 密钥打到终端
- `--mock` 与内置冒烟测试**不需要**真实 API Key
- **安卓同伴 App**：扫码或手动配对；会话列表、实时事件、切换模型、批准/拒绝危险命令（与电脑端共用会话）
- **云端模式**：`lingshu cloud` 多用户服务，账号注册/登录、用户自配模型 Key、GitHub OAuth、任务执行与 PR 创建

## 环境要求

- Python 3.11+
- 可选：git（用于 `git_status` / `git_diff`）

## 安装

```bash
# 克隆仓库
git clone https://github.com/yangweijie-ywj/lingshu.git
cd lingshu

# 创建虚拟环境并安装
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e .

# 验证安装
lingshu --version
python -m lingshu.smoke
```

Windows 终端若中文乱码，可先执行 `chcp 65001`，或在 Windows Terminal 中使用 UTF-8。灵枢启动时也会尽量把标准输出切到 UTF-8。

## 配置

任选其一（优先级：命令行参数 > 环境变量 > `lingshu.toml` > `~/.lingshu/config.toml`）：

| 变量 | 说明 |
|------|------|
| `LINGSHU_API_KEY` 或 `OPENAI_API_KEY` | API 密钥 |
| `LINGSHU_BASE_URL` | 接口根路径，默认 `https://api.openai.com/v1` |
| `LINGSHU_MODEL` | 模型名，默认 `gpt-4o` |
| `LINGSHU_WORKDIR` | 工作目录，默认当前目录 |

项目级配置示例见 `lingshu.toml.example`，可复制为 `lingshu.toml`：

```toml
model = "gpt-4o"
base_url = "https://api.openai.com/v1"
confirm_shell = true
save_sessions = false
max_iterations = 20
```

本地兼容端点示例：

```bash
export LINGSHU_API_KEY="ollama"
export LINGSHU_BASE_URL="http://127.0.0.1:11434/v1"
export LINGSHU_MODEL="qwen2.5-coder"
lingshu "给这个仓库加一个 README 章节"
```

没有密钥时，CLI **仍然可以启动**，并打印配置说明。单元测试与冒烟脚本不访问网络。

## 使用

```bash
# 交互
lingshu
# 或
python -m lingshu

# 一次性
lingshu "修复 foo.py 里的 bug"
lingshu -w /path/to/project "补测试"

# 不连网演示（脚本化模型）
lingshu --mock "写一个 hello"

# 自动批准需确认的 shell（CI / 你明确信任时）
lingshu -y "运行测试并按失败信息修改"

# 将会话记到 .lingshu/sessions/*.jsonl（已脱敏）
lingshu --save-session "解释 main.py"
```

REPL 内命令：`/help` `/config` `/tools` `/clear` `/exit`

## Windows 电脑端桌面 App

```bash
# 安装（Windows）
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pip install -e ".[desktop]"   # 可选：原生窗口，否则用浏览器打开

# 启动图形界面（同伴服务 + 三栏 UI）
lingshu desktop -w .
# 无密钥联调：lingshu desktop --mock
```

界面打开 `http://127.0.0.1:17820/app/`：左侧项目与会话、中间对话、右侧按文件审阅改动（含未跟踪）；运行中可中断任务。点「手机遥控」显示二维码与 6 位邀请码；安卓会话详情有「改动」页与中断按钮，共用 `/v1/workspace/diff`。

完整说明见 [`docs/windows-desktop.md`](docs/windows-desktop.md)。

## 安卓 App（Codex 同伴模式）

核心是：**电脑执行，手机遥控**。电脑端窗口与手机看到同一批会话。

### 电脑端（二选一）

```bash
# 推荐：桌面 App（含 /app 界面与手机遥控二维码）
lingshu desktop

# 或仅 HTTP 服务
lingshu serve
# 可选：--host 0.0.0.0 --port 17820 --mock

# USB 连接时另开窗口，保持 adb reverse
lingshu phone-link
```

**配对说明**：
- 邀请码 6 位（`~/.lingshu/companion.json`，重启不变）；二维码内容为 `lingshu://pair?host=...&port=...&invite=...`
- 每台手机配对后获得独立 token，**无需注册账号**
- 无公网中继：局域网或 USB（`phone-link`）即可
- 办公室 Wi-Fi 通常隔离设备，推荐 USB + `127.0.0.1`

### Android App

使用 Android Studio 打开 `android/` 目录构建并安装（需要 Android 7.0+）。

**配对步骤**：
1. 打开 App → **扫描二维码**（电脑端「手机遥控」），或手动填写
2. 手动时：IP `127.0.0.1`（USB）或电脑局域网 IP；端口 `17820`；邀请码 6 位
3. 设备名称可选

**已实现**：
- ✅ Windows 桌面 Web UI + `lingshu desktop`
- ✅ HTTP 服务：配对、会话管理、事件流、命令审批、切换模型 / 工作目录
- ✅ phone-link 自动保活
- ✅ Android 同伴 App：扫码/手动配对、会话列表、实时事件、任务输入、批准/拒绝、切换模型

详见 `android/README.md`。

## 云端模式（lingshu cloud）

多用户 Web 服务，用户自配模型 Key，账号数据存 SQLite，工作目录按用户隔离。

### 安装与启动

```bash
pip install -e ".[cloud]"

# 生成 32+ 字节的密钥（必需）
export LINGSHU_SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")

# 启动服务
lingshu cloud --host 127.0.0.1 --port 17800

# 可选参数
# --data-dir ~/.lingshu/cloud  # 数据库和工作目录位置
# --mock                        # 使用脚本模型测试
# --no-sandbox                  # 关闭 Docker 沙箱（仅本机调试）
```

### API 端点

**认证**：
- `POST /api/auth/register`：邮箱 + 密码注册，返回 JWT（7 天有效期）
- `POST /api/auth/login`：登录，返回 JWT
- `GET /api/me`：获取当前用户信息

**模型配置**（需认证）：
- `GET /api/model-config`：查看配置（API Key 显示为掩码 `sk-ab…xy`）
- `PUT /api/model-config`：设置模型接口（Key 用 AES-GCM 加密存储）

**任务执行**（需认证）：
- `POST /api/tasks`：提交任务，参数：`prompt`、`repo`（可选）、`base_branch`、`create_pr`
- `GET /api/tasks`：列出自己的任务
- `GET /api/tasks/{id}`：查看任务详情与事件流

**GitHub 集成**（需认证，可选）：
- `GET /api/github/status`：授权状态
- `GET /api/github/login`：获取 OAuth 授权 URL
- `GET /api/github/callback`：OAuth 回调（由 GitHub 重定向）
- `POST /api/github/unlink`：解除授权
- `GET /api/github/repos`：列出可访问的仓库

### 功能特性

- **安全隔离**：每个用户独立工作目录，模型 Key 加密存储，永不进入 Docker 容器
- **GitHub 集成**：自动克隆仓库 → 创建 `lingshu/<task_id>` 分支 → 运行任务 → commit → push → 开 PR
- **Docker 沙箱**：默认在容器中执行 `run_shell`（无网络、512MB 内存、1 CPU、128 进程上限）
- **并发控制**：每用户最多 2 个并发任务

### 环境变量（GitHub OAuth 可选）

```bash
export LINGSHU_GITHUB_CLIENT_ID="..."
export LINGSHU_GITHUB_CLIENT_SECRET="..."
export LINGSHU_GITHUB_REDIRECT_URI="http://your-domain/api/github/callback"

# 本机调试允许 http:// 模型接口（生产环境必须 https://）
export LINGSHU_ALLOW_INSECURE_MODEL_URL=1  # 仅调试
```

## 开发与测试

```bash
# 安装开发依赖
pip install -e ".[dev]"

# 运行冒烟测试
python -m lingshu.smoke

# 运行单元测试
pytest

# 查看帮助
lingshu --help
```

`python -m lingshu.smoke` 会在临时目录里走一遍 **mock 模型 → write_file / read_file / str_replace / glob / 拒绝 rm -rf /**，证明工具调用链路可用。

## 安全说明

- 文件工具不能读写工作目录之外的路径
- `run_shell` 的 cwd 固定为工作目录
- 明显毁灭性命令（如 `rm -rf /`、`format C:`、`mkfs`、fork 炸弹）一律拒绝
- 删除文件、`git reset --hard` 等会先确认（除非 `--yes`）
- 子进程环境会去掉 `LINGSHU_API_KEY` / `OPENAI_API_KEY`；终端日志会把密钥打成 `***`

## 刻意未做（后续）

- 公网中继、OpenAI 账号体系、Computer Use（操控 Windows 桌面应用）
- macOS 桌面 / iOS；上架 Google Play（目前用 Android Studio 安装）
- 插件/MCP 市场、git worktree 并行沙箱、内置浏览器
- 完整 Cursor / VS Code 插件克隆
- 多 Agent、长期记忆（cloud 模式已有部分 GitHub PR 能力）
- Anthropic 原生 Messages API（可用兼容网关）

## 名称

**灵枢** / **lingshu** — 终端里的编程之枢。

## 许可

MIT License
