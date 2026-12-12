"""阿里云 OSS：上传本地文件，换成一个云端模型能访问的 URL；没配 OSS 时落到本地。"""
import mimetypes
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from ..config import settings

try:  # 没装/没配时也不影响其他功能
    import oss2
except Exception:  # pragma: no cover
    oss2 = None


class StorageError(RuntimeError):
    pass


def _bucket():
    if not (settings.oss_ready and oss2 is not None):
        raise StorageError("OSS 未配置")
    auth = oss2.Auth(settings.oss_access_key_id, settings.oss_access_key_secret)
    return oss2.Bucket(auth, settings.oss_endpoint, settings.oss_bucket)


def _public_url(key: str) -> str:
    parsed = urlparse(settings.oss_endpoint)
    host = parsed.netloc
    return f"{parsed.scheme}://{settings.oss_bucket}.{host}/{key}"


def upload_bytes(filename: str, data: bytes) -> dict:
    """存文件并返回 {storage, key, url}。"""
    suffix = Path(filename or "").suffix or ".bin"
    key = f"model-experience/{datetime.now():%Y%m%d}/{uuid.uuid4().hex}{suffix}"

    if settings.oss_ready and oss2 is not None:
        bucket = _bucket()
        content_type = mimetypes.guess_type(filename or "")[0] or "application/octet-stream"
        bucket.put_object(key, data, headers={"Content-Type": content_type})
        if settings.oss_public_read:
            bucket.put_object_acl(key, oss2.OBJECT_ACL_PUBLIC_READ)
            url = _public_url(key)
        else:
            url = bucket.sign_url("GET", key, 3600)
        return {"storage": "oss", "key": key, "url": url}

    name = f"{uuid.uuid4().hex}{suffix}"
    target = settings.upload_dir / name
    target.write_bytes(data)
    return {
        "storage": "local",
        "key": name,
        "url": f"/files/{name}",
        "local_path": str(target),
        "note": "未配置 OSS，文件存在本机；云端模型无法直接读取 /files 地址。",
    }
