"""集中读取环境变量，顺便告诉前端哪些能力已经可用。"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


class Settings:
    # 访问口令（留空 = 不启用登录；局域网共享时建议设置）
    app_password = _env("APP_PASSWORD")
    app_secret = _env("APP_SECRET") or _env("APP_PASSWORD")

    # 百炼（DashScope，OpenAI 兼容接口）：文本 / 视觉 / 全模态
    dashscope_api_key = _env("DASHSCOPE_API_KEY")
    dashscope_base_url = _env(
        "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    ).rstrip("/")

    # 讯飞开放平台：语音听写 ASR + 在线语音合成 TTS
    iflytek_appid = _env("IFLYTEK_APPID")
    iflytek_api_key = _env("IFLYTEK_API_KEY")
    iflytek_api_secret = _env("IFLYTEK_API_SECRET")

    # 火山方舟（Ark，OpenAI 兼容接口）：豆包系列文本模型
    ark_api_key = _env("ARK_API_KEY")
    ark_base_url = _env("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
    ark_models = [
        item.strip()
        for item in _env("ARK_MODELS", "doubao-seed-1-6-250615").split(",")
        if item.strip()
    ]

    # 阿里云 OSS：本地文件转成云端可访问的 URL
    oss_endpoint = _env("OSS_ENDPOINT", "https://oss-cn-beijing.aliyuncs.com")
    oss_access_key_id = _env("OSS_ACCESS_KEY_ID")
    oss_access_key_secret = _env("OSS_ACCESS_KEY_SECRET")
    oss_bucket = _env("OSS_BUCKET_NAME")
    oss_region = _env("OSS_REGION", "oss-cn-beijing")
    oss_public_read = _env("OSS_PUBLIC_READ", "1") == "1"

    # 本地兜底：没配 OSS 时文件先落这里
    data_dir = BASE_DIR / "data"
    upload_dir = data_dir / "uploads"

    def ensure_dirs(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    @property
    def dashscope_ready(self) -> bool:
        return bool(self.dashscope_api_key)

    @property
    def iflytek_ready(self) -> bool:
        return bool(
            self.iflytek_appid and self.iflytek_api_key and self.iflytek_api_secret
        )

    @property
    def ark_ready(self) -> bool:
        return bool(self.ark_api_key)

    @property
    def oss_ready(self) -> bool:
        return bool(
            self.oss_access_key_id
            and self.oss_access_key_secret
            and self.oss_bucket
            and self.oss_endpoint
        )

    @property
    def auth_enabled(self) -> bool:
        return bool(self.app_password)

    def status(self) -> dict:
        return {
            "dashscope": self.dashscope_ready,
            "ark": self.ark_ready,
            "iflytek": self.iflytek_ready,
            "oss": self.oss_ready,
            "oss_public_read": self.oss_public_read,
            "storage": "oss" if self.oss_ready else "local",
            "auth": self.auth_enabled,
        }


settings = Settings()
settings.ensure_dirs()
