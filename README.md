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

## 功能（版本 0.3.0）

- 交互 REPL（提示符 `灵枢>`）与一次性命令 `lingshu "任务"`
- OpenAI 兼容 Chat Completions + 工具调用（可指向官方、Azure 反代、Ollama / vLLM 等）
- 工具：`read_file` / `write_file` / `str_replace` / `glob` / `grep` / `run_shell` / `git_status` / `git_diff`
- Shell 在项目目录内执行；`rm -rf /` 等毁灭性命令直接拒绝；删除/硬重置等需确认
- 日志与会话记录会脱敏，避免把 `.env` 密钥打到终端
- `--mock` 与内置冒烟测试**不需要**真实 API Key
- 安卓同伴 App：`lingshu serve` + 局域网配对口令；会话列表、实时事件、切换模型、批准/拒绝危险命令（v0.4.0 计划实现）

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

> 计划在 v0.4.0 实现完整功能。当前版本提供命令占位。

Codex 手机端的核心是：**电脑执行，手机遥控**。灵枢同样拆成两段：

1. 电脑保持唤醒，开两个窗口：

```bash
# 窗口 1：启动 HTTP 服务
lingshu serve

# 窗口 2：USB 连着手机时必须开着，断了会自动恢复转发
lingshu phone-link
```

终端打印 **6 位邀请码**（会保存在用户目录，重启不变）。App 里填 `127.0.0.1`、`17820`、邀请码。每人用自己的手机配对一次，会生成独立口令，**不用注册登录**。

2. 用 Android Studio 打开 `android/` 安装，或使用已安装的灵枢 App。

App 可以：浏览会话、发任务、看输出、批准命令、换模型。不能在手机上直接改电脑文件。

详见 `android/README.md`。

## 云端模式（lingshu cloud）

> 计划在 v0.4.0 实现完整功能。当前版本提供命令占位。

用户自配模型 Key，账号数据存服务器上的 SQLite，工作目录按用户隔离。

```bash
pip install -e ".[cloud]"
export LINGSHU_SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
lingshu cloud --host 127.0.0.1 --port 17800
```

功能包括：
- `POST /api/auth/register` / `POST /api/auth/login`：邮箱注册与登录，返回 JWT（7 天）
- `GET /api/me`：当前用户
- `GET` / `PUT /api/model-config`：配置自己的模型接口（Key 用 AES-GCM 加密落库，接口只返回掩码）
- `POST /api/tasks`：提交任务，服务端用该用户的 Key 运行 Agent
- GitHub OAuth 集成，支持自动克隆仓库、创建分支、开 PR
- Docker 沙箱隔离（可选）

详见 `.env.example` 配置说明。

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
