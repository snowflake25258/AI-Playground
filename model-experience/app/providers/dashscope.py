"""百炼（DashScope）OpenAI 兼容接口：文本 / 视觉 / 全模态，统一走流式返回。"""
import asyncio
import json
from typing import AsyncIterator

import httpx

from ..config import settings

TEXT_MODELS = [
    {"id": "qwen-plus", "label": "qwen-plus（均衡）"},
    {"id": "qwen-max", "label": "qwen-max（最强）"},
    {"id": "qwen-flash", "label": "qwen-flash（快）"},
    {"id": "qwen3.7-plus", "label": "qwen3.7-plus（新版）"},
    {"id": "qwen3.8-max", "label": "qwen3.8-max（旗舰）"},
]
VISION_MODELS = [
    {"id": "qwen3-vl-plus", "label": "qwen3-vl-plus（视觉）"},
    {"id": "qwen-vl-ocr", "label": "qwen-vl-ocr（OCR 专用）"},
]
OMNI_MODELS = [
    {"id": "qwen3-omni-flash", "label": "qwen3-omni-flash"},
    {"id": "qwen3.5-omni-plus", "label": "qwen3.5-omni-plus"},
]


class ProviderError(RuntimeError):
    pass


def _payload(model: str, messages: list[dict], params: dict, stream: bool) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "stream": stream,
    }
    for key in ("temperature", "top_p", "max_tokens", "presence_penalty", "frequency_penalty"):
        value = params.get(key)
        if value is not None and value != "":
            payload[key] = value
    if "omni" in model:
        payload["modalities"] = ["text"]
    return payload


async def _post_stream(payload: dict) -> AsyncIterator[dict]:
    headers = {
        "Authorization": f"Bearer {settings.dashscope_api_key}",
        "Content-Type": "application/json",
    }
    url = f"{settings.dashscope_base_url}/chat/completions"
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code != 200:
                body = (await resp.aread()).decode("utf-8", "ignore")
                raise ProviderError(f"百炼返回 {resp.status_code}: {body[:300]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    yield json.loads(data)
                except json.JSONDecodeError:
                    continue


async def stream_chat(
    model: str, messages: list[dict], params: dict
) -> AsyncIterator[str]:
    """逐段吐出模型输出；没有配置 Key 时进入演示模式。"""
    if not settings.dashscope_ready:
        async for chunk in _mock_stream(model, messages, params):
            yield chunk
        return

    async for event in _post_stream(_payload(model, messages, params, stream=True)):
        choice = (event.get("choices") or [{}])[0]
        delta = choice.get("delta") or {}
        content = delta.get("content")
        if isinstance(content, str) and content:
            yield content


async def _mock_stream(
    model: str, messages: list[dict], params: dict
) -> AsyncIterator[str]:
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    last_user = next(
        (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
    )
    if isinstance(last_user, list):
        last_user = " ".join(
            part.get("text", "") for part in last_user if isinstance(part, dict)
        )
    text = (
        "【演示模式】当前没有配置 DASHSCOPE_API_KEY，所以这里返回的是本地生成的占位内容，"
        "用来验证页面、流式输出和参数面板是否正常。\n\n"
        f"模型：{model}\n"
        f"参数：temperature={params.get('temperature', '默认')}，"
        f"top_p={params.get('top_p', '默认')}，max_tokens={params.get('max_tokens', '默认')}\n"
        f"系统提示词：{system or '（空）'}\n"
        f"你的输入：{last_user or '（空）'}\n\n"
        "配置好 .env 里的 Key 后重启服务，这里就会变成真实的百炼输出。"
    )
    for i in range(0, len(text), 3):
        yield text[i : i + 3]
        await asyncio.sleep(0.008)
