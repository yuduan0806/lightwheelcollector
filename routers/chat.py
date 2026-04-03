"""网页聊天 API"""
from __future__ import annotations
import logging
import os
import uuid
from typing import Optional

from fastapi import APIRouter, UploadFile, File, Form
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from services.faq_engine import faq_engine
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
from services.media_service import UPLOAD_DIR
from config import config

import re

logger = logging.getLogger(__name__)
router = APIRouter()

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


class ChatReq(BaseModel):
    user_id: str
    user_name: str = ""
    message: str


def detect_intent(text: str) -> dict:
    text = text.strip()
    m = re.match(r"^上报\s+(\S+)\s+(.+)$", text)
    if m:
        cat_raw, title = m.group(1), m.group(2).strip()
        return {"intent": "create_ticket", "category": CATEGORY_MAP.get(cat_raw, "other"), "title": title}

    m = re.match(r"^工单\s+(TK\d+)$", text, re.IGNORECASE)
    if m:
        return {"intent": "get_ticket", "ticket_no": m.group(1).upper()}

    m = re.match(r"^(TK\d+)\s+(.+)$", text, re.IGNORECASE)
    if m:
        ticket_no, cmd = m.group(1).upper(), m.group(2).strip()
        if cmd in STATUS_CMDS:
            return {"intent": "update_status", "ticket_no": ticket_no, "status": STATUS_CMDS[cmd]}
        return {"intent": "add_comment", "ticket_no": ticket_no, "comment": cmd}

    if text in ("我的工单", "工单列表", "我的问题"):
        return {"intent": "list_tickets"}
    if text in ("待处理", "未处理"):
        return {"intent": "list_pending"}
    if text in ("帮助", "help", "?", "？", "菜单", "功能"):
        return {"intent": "help"}
    if text in ("统计", "报表", "数据"):
        return {"intent": "stats"}
    return {"intent": "faq_or_ai"}


async def process_message(user_id: str, user_name: str, text: str) -> str:
    intent_data = detect_intent(text)
    intent = intent_data["intent"]

    if intent == "help":
        return (
            "我能帮你做这些事：\n\n"
            "🚨 上报问题\n"
            "  发：上报 分类 问题描述\n"
            "  例：上报 硬件侧 设备无法开机\n"
            "  分类：硬件侧/软件侧/网络侧/内容侧/设备侧/其他\n\n"
            "📋 查工单\n"
            "  「我的工单」— 查看我的工单\n"
            "  「工单 TK00001」— 查看工单详情\n\n"
            "✏️ 更新工单\n"
            "  「TK00001 处理中」— 更新状态\n"
            "  「TK00001 已到现场」— 添加备注\n\n"
            "📷 发图片\n"
            "  直接发图，自动关联到最近工单\n\n"
            "❓ 问问题\n"
            "  直接说你遇到的问题"
        )

    if intent == "create_ticket":
        ticket = await create_ticket(
            openid=user_id,
            title=intent_data["title"],
            category=intent_data["category"],
        )
        cat_name = config.CATEGORIES.get(ticket.category, ticket.category)
        return (
            f"工单编号：{ticket.ticket_no}\n"
            f"标题：{ticket.title}\n"
            f"分类：{cat_name}\n"
            f"状态：⏳ 待处理"
        )

    if intent == "get_ticket":
        ticket = await get_ticket_by_no(intent_data["ticket_no"])
        if not ticket:
            return f"未找到工单 {intent_data['ticket_no']}"
        return format_ticket_detail(ticket)

    if intent == "update_status":
        ticket = await update_ticket_status(intent_data["ticket_no"], intent_data["status"], operator=user_id)
        if not ticket:
            return f"未找到工单 {intent_data['ticket_no']}"
        sta = config.STATUSES.get(ticket.status, ticket.status)
        return f"✅ 工单 {ticket.ticket_no} 状态已更新为：{sta}"

    if intent == "add_comment":
        comment = await add_comment(intent_data["ticket_no"], user_id, intent_data["comment"])
        if not comment:
            return f"未找到工单 {intent_data['ticket_no']}"
        return f"✅ 备注已添加到工单 {intent_data['ticket_no']}"

    if intent == "list_tickets":
        tickets = await get_user_tickets(user_id)
        return format_ticket_list(tickets)

    if intent == "list_pending":
        tickets = await get_user_tickets(user_id, status="pending")
        return format_ticket_list(tickets)

    if intent == "stats":
        stats = await get_ticket_stats(user_id)
        lines = ["📊 我的工单统计："]
        for k, v in stats.items():
            if k == "total" or v == 0:
                continue
            lines.append(f"  {config.STATUSES.get(k, k)}：{v} 条")
        lines.append(f"\n合计：{stats.get('total', 0)} 条")
        return "\n".join(lines)

    # FAQ + AI
    faq_answer = await faq_engine.get_best_answer(text)
    if faq_answer:
        return faq_answer

    ai_answer = await ai_chat(text)
    if ai_answer:
        return ai_answer

    return (
        "抱歉暂时没找到相关答案。\n\n"
        "你可以：\n"
        "• 发「上报 分类 问题描述」上报工单\n"
        "• 直接拍张照片发过来\n"
        "• 换个方式描述问题"
    )


@router.post("/chat")
async def chat(req: ChatReq):
    reply = await process_message(req.user_id, req.user_name, req.message)
    return {"reply": reply}


@router.post("/chat/image")
async def chat_image(
    user_id: str = Form(...),
    user_name: str = Form(""),
    file: UploadFile = File(...),
):
    # 保存图片
    ext = os.path.splitext(file.filename or "")[1] or ".jpg"
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(UPLOAD_DIR, filename)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    content = await file.read()
    with open(filepath, "wb") as f:
        f.write(content)

    # 关联到最近工单
    from services.ticket_service import add_ticket_media
    tickets = await get_user_tickets(user_id)
    active = [t for t in tickets if t.status not in ("closed", "resolved", "rejected")]

    if active:
        ticket = active[0]
        await add_ticket_media(ticket.ticket_no, filename)
        reply = (
            f"📷 图片已收到，已关联到工单 {ticket.ticket_no}\n"
            f"标题：{ticket.title}\n\n"
            f"发「工单 {ticket.ticket_no}」查看详情"
        )
    else:
        reply = (
            "📷 图片已收到！\n\n"
            "暂无进行中的工单，如需上报请发送：\n"
            "上报 分类 问题描述\n"
            "例：上报 硬件侧 设备无法开机"
        )

    return {"reply": reply, "filename": filename}


@router.get("/", response_class=HTMLResponse)
async def chat_page():
    html_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "chat.html")
    with open(html_path, encoding="utf-8") as f:
        return HTMLResponse(f.read())
