"""微信公众号智能客服 + 工单系统 — FastAPI 入口"""
from __future__ import annotations
import logging
import re
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from config import config
from database.db import init_db
from routers.admin import router as admin_router
from routers.chat import router as chat_router
from services.faq_engine import init_default_faq, faq_engine
from services.ai_service import ai_chat
from services.ticket_service import (
    create_ticket,
    get_ticket_by_no,
    get_user_tickets,
    update_ticket_status,
    add_comment,
    format_ticket_detail,
    format_ticket_list,
    get_ticket_stats,
)
from services.media_service import save_media
from services.wechat_api import verify_signature

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ─── 分类关键词映射 ────────────────────────────────────────────────────────────
CATEGORY_MAP = {
    "硬件侧": "hardware", "硬件": "hardware",
    "软件侧": "software", "软件": "software",
    "内容侧": "content", "内容": "content",
    "网络侧": "network", "网络": "network",
    "设备侧": "device", "设备": "device",
    "其他": "other",
}

STATUS_CMDS = {
    "处理中": "processing", "修复中": "fixing",
    "验证中": "testing", "已解决": "resolved",
    "关闭": "closed", "驳回": "rejected",
}


# ─── 生命周期 ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await init_default_faq()
    logger.info("服务启动完成，端口 %s", config.SERVER_PORT)
    yield


app = FastAPI(title="微信公众号智能客服", lifespan=lifespan)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(admin_router)
app.include_router(chat_router)


# ─── 工具函数 ──────────────────────────────────────────────────────────────────
def xml_reply(to_user: str, from_user: str, content: str) -> str:
    """构造微信被动回复 XML"""
    import time
    content = content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        f"<xml>"
        f"<ToUserName><![CDATA[{to_user}]]></ToUserName>"
        f"<FromUserName><![CDATA[{from_user}]]></FromUserName>"
        f"<CreateTime>{int(time.time())}</CreateTime>"
        f"<MsgType><![CDATA[text]]></MsgType>"
        f"<Content><![CDATA[{content}]]></Content>"
        f"</xml>"
    )


def parse_wechat_xml(body: bytes) -> dict:
    """解析微信消息 XML"""
    root = ET.fromstring(body)
    return {child.tag: (child.text or "") for child in root}


# ─── 意图识别 ──────────────────────────────────────────────────────────────────
def detect_intent(text: str) -> dict:
    """简单规则意图识别，返回 {intent, params}"""
    text = text.strip()

    # 上报工单：「上报 硬件侧 设备开不了机」
    m = re.match(r"^上报\s+(\S+)\s+(.+)$", text)
    if m:
        cat_raw, title = m.group(1), m.group(2).strip()
        category = CATEGORY_MAP.get(cat_raw, "other")
        return {"intent": "create_ticket", "category": category, "title": title}

    # 查工单详情：「工单 TK00001」
    m = re.match(r"^工单\s+(TK\d+)$", text, re.IGNORECASE)
    if m:
        return {"intent": "get_ticket", "ticket_no": m.group(1).upper()}

    # 更新状态：「TK00001 处理中」
    m = re.match(r"^(TK\d+)\s+(.+)$", text, re.IGNORECASE)
    if m:
        ticket_no, cmd = m.group(1).upper(), m.group(2).strip()
        if cmd in STATUS_CMDS:
            return {"intent": "update_status", "ticket_no": ticket_no, "status": STATUS_CMDS[cmd]}
        # 加备注
        return {"intent": "add_comment", "ticket_no": ticket_no, "comment": cmd}

    # 我的工单列表
    if text in ("我的工单", "工单列表", "我的问题"):
        return {"intent": "list_tickets"}

    # 待处理工单
    if text in ("待处理", "未处理", "所有工单"):
        return {"intent": "list_pending"}

    # 帮助
    if text in ("帮助", "help", "?", "？", "菜单", "功能"):
        return {"intent": "help"}

    # 统计
    if text in ("统计", "报表", "数据"):
        return {"intent": "stats"}

    return {"intent": "faq_or_ai"}


# ─── 消息处理核心 ──────────────────────────────────────────────────────────────
async def handle_text(openid: str, text: str) -> str:
    intent_data = detect_intent(text)
    intent = intent_data["intent"]

    if intent == "help":
        return (
            "你好！我能帮你做这些事：\n\n"
            "📋 上报问题\n"
            "  发送：上报 分类 问题描述\n"
            "  例：上报 硬件侧 设备无法开机\n"
            "  分类：硬件侧/软件侧/内容侧/网络侧/设备侧/其他\n\n"
            "🔍 查工单\n"
            "  「我的工单」— 查看我的工单列表\n"
            "  「工单 TK00001」— 查看工单详情\n\n"
            "✏️ 更新工单\n"
            "  「TK00001 处理中」— 更新状态\n"
            "  「TK00001 已到现场排查」— 添加备注\n"
            "  状态可选：处理中/修复中/验证中/已解决/关闭\n\n"
            "❓ 问问题\n"
            "  直接发送问题，我来回答\n\n"
            "📷 发图片\n"
            "  直接发图片，我会帮你关联到最近的工单"
        )

    if intent == "create_ticket":
        ticket = await create_ticket(
            openid=openid,
            title=intent_data["title"],
            category=intent_data["category"],
        )
        cat_name = config.CATEGORIES.get(ticket.category, ticket.category)
        return (
            f"✅ 工单已创建！\n"
            f"━━━━━━━━━━━━━━━\n"
            f"工单编号：{ticket.ticket_no}\n"
            f"标题：{ticket.title}\n"
            f"分类：{cat_name}\n"
            f"状态：⏳ 待处理\n\n"
            f"发送「工单 {ticket.ticket_no}」可查看详情"
        )

    if intent == "get_ticket":
        ticket = await get_ticket_by_no(intent_data["ticket_no"])
        if not ticket:
            return f"未找到工单 {intent_data['ticket_no']}，请确认编号是否正确"
        return format_ticket_detail(ticket)

    if intent == "update_status":
        ticket = await update_ticket_status(
            intent_data["ticket_no"], intent_data["status"], operator=openid
        )
        if not ticket:
            return f"未找到工单 {intent_data['ticket_no']}"
        sta = config.STATUSES.get(ticket.status, ticket.status)
        return f"✅ 工单 {ticket.ticket_no} 状态已更新为：{sta}"

    if intent == "add_comment":
        comment = await add_comment(intent_data["ticket_no"], openid, intent_data["comment"])
        if not comment:
            return f"未找到工单 {intent_data['ticket_no']}"
        return f"✅ 备注已添加到工单 {intent_data['ticket_no']}"

    if intent == "list_tickets":
        tickets = await get_user_tickets(openid)
        return format_ticket_list(tickets)

    if intent == "list_pending":
        tickets = await get_user_tickets(openid, status="pending")
        return format_ticket_list(tickets)

    if intent == "stats":
        stats = await get_ticket_stats(openid)
        lines = ["📊 我的工单统计：\n━━━━━━━━━━━━━━━"]
        for k, v in stats.items():
            if k == "total":
                continue
            name = config.STATUSES.get(k, k)
            if v > 0:
                lines.append(f"  {name}：{v} 条")
        lines.append(f"\n合计：{stats.get('total', 0)} 条")
        return "\n".join(lines)

    # FAQ + AI 兜底
    faq_answer = await faq_engine.get_best_answer(text)
    if faq_answer:
        return faq_answer

    ai_answer = await ai_chat(text)
    if ai_answer:
        return ai_answer

    return (
        "抱歉，我暂时不太明白这个问题。\n\n"
        "你可以：\n"
        "• 发送「帮助」查看所有功能\n"
        "• 发送「上报 分类 问题描述」上报问题\n"
        "• 换个方式描述你的问题"
    )


async def handle_image(openid: str, media_id: str, pic_url: str) -> str:
    """处理图片消息：下载保存，关联到最近工单"""
    filename = await save_media(media_id)
    if not filename:
        from services.media_service import save_image_from_url
        filename = await save_image_from_url(pic_url)

    if not filename:
        return "图片接收失败，请重试"

    # 关联到用户最近一条未关闭工单
    from services.ticket_service import add_ticket_media
    tickets = await get_user_tickets(openid)
    active = [t for t in tickets if t.status not in ("closed", "resolved", "rejected")]

    if active:
        ticket = active[0]
        await add_ticket_media(ticket.ticket_no, filename)
        return (
            f"📷 图片已收到并关联到工单 {ticket.ticket_no}\n"
            f"标题：{ticket.title}\n\n"
            f"发送「工单 {ticket.ticket_no}」查看详情"
        )

    return (
        "📷 图片已收到！\n\n"
        "暂无进行中的工单，如需上报问题请发送：\n"
        "上报 分类 问题描述\n"
        "例：上报 硬件侧 设备无法开机"
    )


# ─── 路由 ──────────────────────────────────────────────────────────────────────
@app.get("/wechat")
async def wechat_verify(
    signature: str = "",
    timestamp: str = "",
    nonce: str = "",
    echostr: str = "",
):
    """微信服务器验证"""
    if verify_signature(signature, timestamp, nonce):
        return Response(content=echostr, media_type="text/plain")
    return Response(content="验证失败", status_code=403)


@app.post("/wechat")
async def wechat_message(request: Request):
    """接收微信消息"""
    body = await request.body()
    try:
        msg = parse_wechat_xml(body)
    except Exception as e:
        logger.error("XML 解析失败: %s", e)
        return Response(content="success", media_type="text/plain")

    openid = msg.get("FromUserName", "")
    to_user = msg.get("ToUserName", "")
    msg_type = msg.get("MsgType", "")

    reply_text = ""

    if msg_type == "text":
        content = msg.get("Content", "").strip()
        if content:
            reply_text = await handle_text(openid, content)

    elif msg_type == "image":
        media_id = msg.get("MediaId", "")
        pic_url = msg.get("PicUrl", "")
        reply_text = await handle_image(openid, media_id, pic_url)

    elif msg_type == "event":
        event = msg.get("Event", "").lower()
        if event == "subscribe":
            reply_text = (
                "欢迎关注采集团队智能助手！👋\n\n"
                "我可以帮你：\n"
                "• 回答设备使用问题\n"
                "• 上报和跟踪问题工单\n"
                "• 查看工单进度\n\n"
                "发送「帮助」查看详细功能"
            )
        elif event == "unsubscribe":
            logger.info("用户取消关注: %s", openid)

    if reply_text:
        xml = xml_reply(openid, to_user, reply_text)
        return Response(content=xml, media_type="application/xml")

    return Response(content="success", media_type="text/plain")


@app.get("/health")
async def health():
    return {"status": "ok", "ai_enabled": config.AI_ENABLED}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=config.SERVER_HOST, port=config.SERVER_PORT, reload=False)
