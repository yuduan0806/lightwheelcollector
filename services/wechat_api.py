"""微信公众号 API 服务：token 管理、消息发送、模板消息、自定义菜单"""
import time
import hashlib
import logging
from typing import Optional

import httpx

from config import config

logger = logging.getLogger(__name__)


class TokenManager:
    """access_token 缓存管理（2小时有效期）"""

    def __init__(self):
        self._token: str = ""
        self._expires_at: float = 0

    async def get_token(self) -> str:
        if self._token and time.time() < self._expires_at:
            return self._token

        url = f"{config.WECHAT_API_BASE}/token"
        params = {
            "grant_type": "client_credential",
            "appid": config.WECHAT_APP_ID,
            "secret": config.WECHAT_APP_SECRET,
        }
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params=params)
            data = resp.json()

        if "access_token" in data:
            self._token = data["access_token"]
            self._expires_at = time.time() + data.get("expires_in", 7200) - 300
            logger.info("获取 access_token 成功")
            return self._token
        else:
            logger.error("获取 access_token 失败: %s", data)
            raise Exception(f"获取 access_token 失败: {data.get('errmsg', '未知错误')}")


token_manager = TokenManager()


def verify_signature(signature: str, timestamp: str, nonce: str) -> bool:
    """验证微信服务器签名"""
    tmp_list = sorted([config.WECHAT_TOKEN, timestamp, nonce])
    tmp_str = "".join(tmp_list)
    hash_str = hashlib.sha1(tmp_str.encode("utf-8")).hexdigest()
    return hash_str == signature


async def send_customer_message(openid: str, content: str, msg_type: str = "text"):
    """通过客服消息接口发送消息（需要用户 48 小时内有过互动）"""
    token = await token_manager.get_token()
    url = f"{config.WECHAT_API_BASE}/message/custom/send?access_token={token}"

    if msg_type == "text":
        data = {
            "touser": openid,
            "msgtype": "text",
            "text": {"content": content},
        }
    elif msg_type == "image":
        data = {
            "touser": openid,
            "msgtype": "image",
            "image": {"media_id": content},
        }
    else:
        data = {
            "touser": openid,
            "msgtype": "text",
            "text": {"content": content},
        }

    async with httpx.AsyncClient() as client:
        resp = await client.post(url, json=data)
        result = resp.json()

    if result.get("errcode", 0) != 0:
        logger.error("发送客服消息失败: %s", result)
    return result


async def send_template_message(
    openid: str,
    template_id: str,
    data: dict,
    url: str = "",
) -> dict:
    """发送模板消息"""
    if not template_id:
        logger.warning("模板 ID 为空，跳过发送")
        return {}

    token = await token_manager.get_token()
    api_url = f"{config.WECHAT_API_BASE}/message/template/send?access_token={token}"

    payload = {
        "touser": openid,
        "template_id": template_id,
        "data": data,
    }
    if url:
        payload["url"] = url

    async with httpx.AsyncClient() as client:
        resp = await client.post(api_url, json=payload)
        result = resp.json()

    if result.get("errcode", 0) != 0:
        logger.error("发送模板消息失败: %s", result)
    else:
        logger.info("模板消息发送成功: openid=%s, template=%s", openid, template_id)
    return result


async def create_menu(menu_data: dict) -> dict:
    """创建自定义菜单"""
    token = await token_manager.get_token()
    url = f"{config.WECHAT_API_BASE}/menu/create?access_token={token}"

    async with httpx.AsyncClient() as client:
        resp = await client.post(url, json=menu_data)
        result = resp.json()

    if result.get("errcode", 0) != 0:
        logger.error("创建菜单失败: %s", result)
    else:
        logger.info("自定义菜单创建成功")
    return result


async def get_menu() -> dict:
    """查询当前菜单"""
    token = await token_manager.get_token()
    url = f"{config.WECHAT_API_BASE}/get_current_selfmenu_info?access_token={token}"

    async with httpx.AsyncClient() as client:
        resp = await client.get(url)
        return resp.json()


async def download_media(media_id: str) -> Optional[bytes]:
    """通过 media_id 下载临时素材"""
    token = await token_manager.get_token()
    url = f"{config.WECHAT_API_BASE}/media/get?access_token={token}&media_id={media_id}"

    async with httpx.AsyncClient() as client:
        resp = await client.get(url)
        content_type = resp.headers.get("content-type", "")

        if "json" in content_type or "text" in content_type:
            logger.error("下载媒体失败: %s", resp.text)
            return None

        return resp.content
