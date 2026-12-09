# 灵枢（Lingshu）

中文优先的**终端 AI 编程助手**，交互方式接近 OpenAI Codex CLI：在终端里描述任务，灵枢会思考、调用工具、改文件、跑命令，再把结果告诉你。

> 这是独立产品。电脑端是 CLI Agent；安卓 App 作为 Codex 风格的远程同伴：配对后开会话、下任务、看工具输出并批准命令。文件和密钥仍留在电脑上。

```
灵枢> 把 foo.py 里的 off-by-one 修掉，并跑一下测试
  ▸ read_file  {"path":"foo.py"}
  ▸ str_replace  ...
  ▸ run_shell  {"command":"python -m pytest"}
已修好边界条件，pytest 全部通过。
```

## 功能（版本 0.4.0）

- 交互 REPL（提示符 `灵枢>`）与一次性命令 `lingshu "任务"`
- OpenAI 兼容 Chat Completions + 工具调用（可指向官方、Azure 反代、Ollama / vLLM 等）
- 工具：`read_file` / `write_file` / `str_replace` / `glob` / `grep` / `run_shell` / `git_status` / `git_diff`
- Shell 在项目目录内执行；`rm -rf /` 等毁灭性命令直接拒绝；删除/硬重置等需确认
- 日志与会话记录会脱敏，避免把 `.env` 密钥打到终端
- `--mock` 与内置冒烟测试**不需要**真实 API Key
- **安卓同伴 App**：`lingshu serve` + 局域网配对口令；会话列表、实时事件、切换模型、批准/拒绝危险命令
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

## 安卓 App（Codex 同伴模式）

Codex 手机端的核心是：**电脑执行，手机遥控**。灵枢同样拆成两段：

### 电脑端

在电脑上打开两个终端窗口：

```bash
# 窗口 1：启动 HTTP 服务（端口 17820）
lingshu serve
# 可选参数：--host 0.0.0.0 --port 17820 --mock

# 窗口 2：USB 连接时必需，保持 adb reverse 转发
lingshu phone-link
# 可选参数：--port 17820 --interval 3.0
```

**配对说明**：
- `serve` 启动时打印 **6 位邀请码**（保存在 `~/.lingshu/companion.json`，重启不变）
- 每台手机用邀请码配对后，获得独立的 token，**无需注册账号**
- 多人使用：把邀请码发给同事，各自配对即可
- 办公室 Wi-Fi 通常隔离设备，推荐用 USB + `127.0.0.1`；若局域网互通也可填电脑 IP

### Android App

使用 Android Studio 打开 `android/` 目录构建并安装（需要 Android 7.0+）。

**配对步骤**：
1. IP：`127.0.0.1`（USB）或电脑局域网 IP
2. 端口：`17820`
3. 邀请码：电脑终端打印的 6 位
4. 设备名称：可选，如"小明的手机"

**已实现**：
- ✅ HTTP 服务：配对、会话管理、事件流、命令审批、切换模型（`PATCH /v1/settings`）
- ✅ phone-link 自动保活
- ✅ Android 同伴 App（Kotlin + Compose）：配对、会话列表、实时事件、任务输入、危险命令批准/拒绝、切换电脑端当前模型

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

- 图形 IDE / VS Code 插件 / 完整 Cursor 克隆
- 上架 Google Play；目前用 Android Studio 安装
- 多 Agent、长期记忆、自动开 PR（部分功能计划在 cloud 模式实现）
- 沙箱虚拟机 / 完整容器级隔离（目前是目录级 + 命令策略；cloud 模式可选 Docker）
- Anthropic 原生 Messages API（可用兼容网关）
- 补全式「行内编辑」，目前是对话 + 整段补丁

## 名称

**灵枢** / **lingshu** — 终端里的编程之枢。

## 许可

MIT License
