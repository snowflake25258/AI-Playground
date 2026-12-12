"""讯飞开放平台：语音听写（ASR）与在线语音合成（TTS），走 WebSocket 接口。"""
import asyncio
import base64
import hashlib
import hmac
import json
from datetime import datetime
from email.utils import formatdate
from urllib.parse import quote

import websockets

from ..config import settings

IAT_HOST = "iat-api.xfyun.cn"
IAT_PATH = "/v2/iat"
TTS_HOST = "tts-api.xfyun.cn"
TTS_PATH = "/v2/tts"

# 常用音色（讯飞控制台里可以试听、开通更多 x4 系列音色）
VOICES = [
    {"vcn": "xiaoyan", "label": "小燕（女声，默认）"},
    {"vcn": "aisjiuxu", "label": "许久（男声）"},
    {"vcn": "aisxping", "label": "小萍（女声）"},
    {"vcn": "aisjinger", "label": "小婧（女声）"},
    {"vcn": "aisbabyxu", "label": "许小宝（童声）"},
    {"vcn": "x4_yezi", "label": "叶子（x4，需开通）"},
]


class ProviderError(RuntimeError):
    pass


def _require_ready() -> None:
    if not settings.iflytek_ready:
        raise ProviderError(
            "未配置讯飞密钥：请在 .env 里填 IFLYTEK_APPID / IFLYTEK_API_KEY / IFLYTEK_API_SECRET"
        )


def _signed_url(host: str, path: str) -> str:
    date = formatdate(timeval=None, localtime=False, usegmt=True)
    origin = f"host: {host}\ndate: {date}\nGET {path} HTTP/1.1"
    signature = base64.b64encode(
        hmac.new(
            settings.iflytek_api_secret.encode("utf-8"),
            origin.encode("utf-8"),
            hashlib.sha256,
        ).digest()
    ).decode("utf-8")
    authorization_origin = (
        f'api_key="{settings.iflytek_api_key}", algorithm="hmac-sha256", '
        f'headers="host date request-line", signature="{signature}"'
    )
    authorization = base64.b64encode(authorization_origin.encode("utf-8")).decode(
        "utf-8"
    )
    return (
        f"wss://{host}{path}?authorization={quote(authorization)}"
        f"&date={quote(date)}&host={host}"
    )


async def asr_pcm(pcm: bytes) -> str:
    """把 16k/16bit/单声道裸 PCM 转成文字。"""
    _require_ready()
    if not pcm:
        raise ProviderError("音频为空")

    url = _signed_url(IAT_HOST, IAT_PATH)
    text_parts: list[str] = []
    chunk_size = 1280  # 40ms

    async with websockets.connect(url, max_size=None) as ws:
        chunks = [pcm[i : i + chunk_size] for i in range(0, len(pcm), chunk_size)]
        for index, chunk in enumerate(chunks):
            if index == 0:
                status = 0
            elif index == len(chunks) - 1:
                status = 2
            else:
                status = 1
            frame = {
                "data": {
                    "status": status,
                    "format": "audio/L16;rate=16000",
                    "encoding": "raw",
                    "audio": base64.b64encode(chunk).decode("utf-8"),
                }
            }
            if index == 0:
                frame["common"] = {"app_id": settings.iflytek_appid}
                frame["business"] = {
                    "language": "zh_cn",
                    "domain": "iat",
                    "accent": "mandarin",
                    "vad_eos": 3000,
                }
            await ws.send(json.dumps(frame))
            await asyncio.sleep(0.01)

        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=30)
            message = json.loads(raw)
            code = message.get("code", 0)
            if code != 0:
                raise ProviderError(
                    f"讯飞 ASR 错误 {code}: {message.get('message', '')}"
                )
            data = message.get("data") or {}
            result = data.get("result")
            if result:
                for ws_item in result.get("ws", []):
                    for candidate in ws_item.get("cw", []):
                        text_parts.append(candidate.get("w", ""))
            if data.get("status") == 2:
                break

    return "".join(text_parts)


async def tts(text: str, voice: str = "xiaoyan", speed: int = 50, volume: int = 50, pitch: int = 50) -> bytes:
    """合成 mp3 音频。"""
    _require_ready()
    text = (text or "").strip()
    if not text:
        raise ProviderError("要合成的文本为空")
    if len(text) > 1000:
        text = text[:1000]

    url = _signed_url(TTS_HOST, TTS_PATH)
    audio = bytearray()

    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(
            json.dumps(
                {
                    "common": {"app_id": settings.iflytek_appid},
                    "business": {
                        "aue": "lame",
                        "sfl": 1,
                        "auf": "audio/L16;rate=16000",
                        "vcn": voice,
                        "speed": speed,
                        "volume": volume,
                        "pitch": pitch,
                        "tte": "UTF8",
                    },
                    "data": {
                        "status": 2,
                        "text": base64.b64encode(text.encode("utf-8")).decode("utf-8"),
                    },
                }
            )
        )
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=30)
            message = json.loads(raw)
            code = message.get("code", 0)
            if code != 0:
                raise ProviderError(
                    f"讯飞 TTS 错误 {code}: {message.get('message', '')}"
                )
            data = message.get("data") or {}
            if data.get("audio"):
                audio.extend(base64.b64decode(data["audio"]))
            if data.get("status") == 2:
                break

    if not audio:
        raise ProviderError("讯飞 TTS 没有返回音频")
    return bytes(audio)
