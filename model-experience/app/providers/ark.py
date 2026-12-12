"""火山方舟（Ark）OpenAI 兼容接口：豆包系列文本模型。"""
import asyncio
import json
from typing import AsyncIterator

import httpx

from ..config import settings


class ProviderError(RuntimeError):
    pass


def models() -> list[dict]:
    return [{"id": m, "label": f"方舟 · {m}"} for m in settings.ark_models]


def _payload(model: str, messages: list[dict], params: dict) -> dict:
    payload = {"model": model, "messages": messages, "stream": True}
    for key in ("temperature", "top_p", "max_tokens"):
        value = params.get(key)
        if value not in (None, ""):
            payload[key] = value
    return payload


async def stream_chat(model: str, messages: list[dict], params: dict) -> AsyncIterator[str]:
    if not settings.ark_ready:
        async for chunk in _mock_stream(model, messages):
            yield chunk
        return

    headers = {
        "Authorization": f"Bearer {settings.ark_api_key}",
        "Content-Type": "application/json",
    }
    url = f"{settings.ark_base_url}/chat/completions"
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", url, headers=headers, json=_payload(model, messages, params)) as resp:
            if resp.status_code != 200:
                body = (await resp.aread()).decode("utf-8", "ignore")
                raise ProviderError(f"火山方舟返回 {resp.status_code}: {body[:300]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                delta = (event.get("choices") or [{}])[0].get("delta") or {}
                content = delta.get("content")
                if isinstance(content, str) and content:
                    yield content


async def _mock_stream(model: str, messages: list[dict]) -> AsyncIterator[str]:
    last_user = next(
        (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
    )
    text = (
        "【演示模式】当前没有配置 ARK_API_KEY，这条是火山方舟分支的占位输出。\n"
        f"模型：{model}\n你的输入：{last_user}\n"
        "在 .env 里填 ARK_API_KEY（以及正确的 ARK_MODELS 模型 ID）后重启即可真实调用。"
    )
    for i in range(0, len(text), 3):
        yield text[i : i + 3]
        await asyncio.sleep(0.008)
