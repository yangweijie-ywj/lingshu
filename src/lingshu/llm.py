"""OpenAI 兼容 Chat Completions + 工具调用。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from lingshu.config import Settings


class LLMError(Exception):
    """LLM 请求失败。"""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class ChatResult:
    content: str
    tool_calls: list[ToolCall]


class LLMClient(Protocol):
    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> ChatResult: ...


class OpenAICompatClient:
    """OpenAI 兼容接口客户端（官方 / Azure 反代 / Ollama / vLLM 等）。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = httpx.Client(timeout=120.0)

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> ChatResult:
        url = f"{self.settings.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools

        try:
            with self.client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code != 200:
                    error_text = resp.text
                    raise LLMError(f"HTTP {resp.status_code}: {error_text}")
                content_chunks: list[str] = []
                tool_calls_data: dict[int, dict] = {}

                for line in resp.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    choices = chunk.get("choices", [])
                    if not choices:
                        continue
                    delta = choices[0].get("delta", {})

                    if "content" in delta and delta["content"]:
                        piece = delta["content"]
                        content_chunks.append(piece)
                        if on_text:
                            on_text(piece)

                    if "tool_calls" in delta:
                        for tc_delta in delta["tool_calls"]:
                            idx = tc_delta.get("index", 0)
                            if idx not in tool_calls_data:
                                tool_calls_data[idx] = {
                                    "id": "",
                                    "name": "",
                                    "arguments": "",
                                }
                            if "id" in tc_delta:
                                tool_calls_data[idx]["id"] = tc_delta["id"]
                            if "function" in tc_delta:
                                func = tc_delta["function"]
                                if "name" in func:
                                    tool_calls_data[idx]["name"] = func["name"]
                                if "arguments" in func:
                                    tool_calls_data[idx]["arguments"] += func["arguments"]

        except httpx.HTTPError as exc:
            raise LLMError(f"请求失败: {exc}") from exc

        content = "".join(content_chunks)
        tool_calls = [
            ToolCall(id=data["id"], name=data["name"], arguments=data["arguments"])
            for data in tool_calls_data.values()
        ]
        return ChatResult(content=content, tool_calls=tool_calls)


def scripted_write_hello() -> LLMClient:
    """Mock 模型：脚本化返回 write_file hello.txt。"""

    class ScriptedClient:
        def chat(
            self,
            messages: list[dict[str, Any]],
            tools: list[dict[str, Any]] | None = None,
            on_text: Callable[[str], None] | None = None,
        ) -> ChatResult:
            # 以最后一条是否为用户消息判断是否首次调工具，避免第二次任务不再写文件
            last = messages[-1] if messages else {}
            if last.get("role") == "user":
                args = json.dumps({"path": "hello.txt", "content": "你好，世界！\n"}, ensure_ascii=False)
                return ChatResult(
                    content="",
                    tool_calls=[ToolCall(id="call_mock_1", name="write_file", arguments=args)],
                )
            text = "已创建 hello.txt。"
            if on_text:
                on_text(text)
            return ChatResult(content=text, tool_calls=[])

    return ScriptedClient()
