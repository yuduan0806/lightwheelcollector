"""多媒体服务：图片下载、存储"""
import os
import uuid
import logging
from typing import Optional

from services.wechat_api import download_media

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


async def save_media(media_id: str, suffix: str = ".jpg") -> Optional[str]:
    """下载并保存媒体文件，返回本地文件名"""
    data = await download_media(media_id)
    if not data:
        return None

    filename = f"{uuid.uuid4().hex}{suffix}"
    filepath = os.path.join(UPLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        f.write(data)

    logger.info("媒体文件已保存: %s (%d bytes)", filename, len(data))
    return filename


async def save_image_from_url(pic_url: str) -> Optional[str]:
    """从 URL 下载并保存图片"""
    import httpx

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(pic_url)
            if resp.status_code != 200:
                return None

        filename = f"{uuid.uuid4().hex}.jpg"
        filepath = os.path.join(UPLOAD_DIR, filename)

        with open(filepath, "wb") as f:
            f.write(resp.content)

        logger.info("图片已保存: %s (%d bytes)", filename, len(resp.content))
        return filename
    except Exception as e:
        logger.error("下载图片失败: %s", e)
        return None
