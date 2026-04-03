"""后台管理 API — 挂载到 /admin/*"""
from __future__ import annotations
import os
import secrets
import hashlib
import logging
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy import select, func, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from config import config
from database.db import async_session
from models.models import Ticket, TicketComment, FAQItem, User, ConversationLog
from services.ticket_service import (
    update_ticket_status,
    add_comment,
    format_ticket_detail,
    get_ticket_stats,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin")

# ─── 简单 Token 鉴权 ───────────────────────────────────────────────────────────
# Admin 密码从环境变量读取；Token 存内存（重启失效，重新登录即可）
_active_tokens: set[str] = set()
security = HTTPBearer(auto_error=False)


def get_admin_password() -> str:
    return os.getenv("ADMIN_PASSWORD", "admin123")


def create_token() -> str:
    token = secrets.token_hex(32)
    _active_tokens.add(token)
    return token


def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    if not credentials or credentials.credentials not in _active_tokens:
        raise HTTPException(status_code=401, detail="未登录或 Token 已过期，请重新登录")
    return credentials.credentials


# ─── Pydantic 模型 ─────────────────────────────────────────────────────────────
class LoginReq(BaseModel):
    password: str


class TicketUpdateReq(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None
    assignee_id: Optional[int] = None
    comment: Optional[str] = None


class FAQCreateReq(BaseModel):
    question: str
    answer: str
    keywords: str = ""
    category: str = "general"


class FAQUpdateReq(BaseModel):
    question: Optional[str] = None
    answer: Optional[str] = None
    keywords: Optional[str] = None
    category: Optional[str] = None
    enabled: Optional[bool] = None


# ─── 登录 ──────────────────────────────────────────────────────────────────────
@router.post("/login")
async def login(req: LoginReq):
    if req.password != get_admin_password():
        raise HTTPException(status_code=401, detail="密码错误")
    token = create_token()
    return {"token": token, "message": "登录成功"}


@router.post("/logout")
async def logout(token: str = Depends(verify_token)):
    _active_tokens.discard(token)
    return {"message": "已退出"}


# ─── 统计概览 ──────────────────────────────────────────────────────────────────
@router.get("/stats")
async def stats_overview(token: str = Depends(verify_token)):
    async with async_session() as session:
        # 工单各状态数量
        ticket_stats = {}
        for status_key in config.STATUSES:
            result = await session.execute(
                select(func.count(Ticket.id)).where(Ticket.status == status_key)
            )
            ticket_stats[status_key] = result.scalar() or 0
        ticket_stats["total"] = sum(ticket_stats.values())

        # 今日新增工单
        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        result = await session.execute(
            select(func.count(Ticket.id)).where(Ticket.created_at >= today_start)
        )
        ticket_stats["today"] = result.scalar() or 0

        # 工单分类分布
        cat_stats = {}
        for cat_key in config.CATEGORIES:
            result = await session.execute(
                select(func.count(Ticket.id)).where(Ticket.category == cat_key)
            )
            cat_stats[cat_key] = result.scalar() or 0

        # 用户数
        result = await session.execute(select(func.count(User.id)))
        user_count = result.scalar() or 0

        # FAQ 数量
        result = await session.execute(
            select(func.count(FAQItem.id)).where(FAQItem.enabled == True)
        )
        faq_count = result.scalar() or 0

        # 近7天工单趋势
        trend = []
        for i in range(6, -1, -1):
            day_start = (datetime.utcnow() - timedelta(days=i)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            day_end = day_start + timedelta(days=1)
            result = await session.execute(
                select(func.count(Ticket.id)).where(
                    Ticket.created_at >= day_start,
                    Ticket.created_at < day_end,
                )
            )
            trend.append({
                "date": day_start.strftime("%m-%d"),
                "count": result.scalar() or 0,
            })

    return {
        "tickets": ticket_stats,
        "categories": cat_stats,
        "user_count": user_count,
        "faq_count": faq_count,
        "trend": trend,
        "status_labels": config.STATUSES,
        "category_labels": config.CATEGORIES,
    }


# ─── 工单管理 ──────────────────────────────────────────────────────────────────
@router.get("/tickets")
async def list_tickets(
    token: str = Depends(verify_token),
    status: Optional[str] = None,
    category: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
):
    async with async_session() as session:
        query = select(Ticket).order_by(Ticket.created_at.desc())
        if status:
            query = query.where(Ticket.status == status)
        if category:
            query = query.where(Ticket.category == category)

        # 总数
        count_q = select(func.count()).select_from(query.subquery())
        total = (await session.execute(count_q)).scalar() or 0

        # 分页
        query = query.offset((page - 1) * page_size).limit(page_size)
        result = await session.execute(query)
        tickets = result.scalars().all()

        items = []
        for t in tickets:
            items.append({
                "id": t.id,
                "ticket_no": t.ticket_no,
                "title": t.title,
                "category": t.category,
                "category_label": config.CATEGORIES.get(t.category, t.category),
                "priority": t.priority,
                "priority_label": config.PRIORITIES.get(t.priority, t.priority),
                "status": t.status,
                "status_label": config.STATUSES.get(t.status, t.status),
                "reporter_id": t.reporter_id,
                "assignee_id": t.assignee_id,
                "media_count": len(t.media_urls) if t.media_urls else 0,
                "created_at": t.created_at.strftime("%Y-%m-%d %H:%M") if t.created_at else "",
                "updated_at": t.updated_at.strftime("%Y-%m-%d %H:%M") if t.updated_at else "",
            })

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/tickets/{ticket_no}")
async def get_ticket(ticket_no: str, token: str = Depends(verify_token)):
    async with async_session() as session:
        from sqlalchemy.orm import selectinload
        result = await session.execute(
            select(Ticket)
            .options(selectinload(Ticket.reporter), selectinload(Ticket.comments))
            .where(Ticket.ticket_no == ticket_no.upper())
        )
        ticket = result.scalar_one_or_none()
        if not ticket:
            raise HTTPException(status_code=404, detail="工单不存在")

        comments = [
            {
                "id": c.id,
                "content": c.content,
                "is_system": c.is_system,
                "user_id": c.user_id,
                "created_at": c.created_at.strftime("%Y-%m-%d %H:%M") if c.created_at else "",
            }
            for c in ticket.comments
        ]

        return {
            "ticket_no": ticket.ticket_no,
            "title": ticket.title,
            "description": ticket.description,
            "category": ticket.category,
            "category_label": config.CATEGORIES.get(ticket.category, ticket.category),
            "priority": ticket.priority,
            "priority_label": config.PRIORITIES.get(ticket.priority, ticket.priority),
            "status": ticket.status,
            "status_label": config.STATUSES.get(ticket.status, ticket.status),
            "reporter": ticket.reporter.name if ticket.reporter else "",
            "reporter_openid": ticket.reporter.openid if ticket.reporter else "",
            "media_urls": ticket.media_urls or [],
            "comments": comments,
            "created_at": ticket.created_at.strftime("%Y-%m-%d %H:%M") if ticket.created_at else "",
            "updated_at": ticket.updated_at.strftime("%Y-%m-%d %H:%M") if ticket.updated_at else "",
            "resolved_at": ticket.resolved_at.strftime("%Y-%m-%d %H:%M") if ticket.resolved_at else "",
        }


@router.patch("/tickets/{ticket_no}")
async def patch_ticket(
    ticket_no: str,
    req: TicketUpdateReq,
    token: str = Depends(verify_token),
):
    async with async_session() as session:
        result = await session.execute(
            select(Ticket).where(Ticket.ticket_no == ticket_no.upper())
        )
        ticket = result.scalar_one_or_none()
        if not ticket:
            raise HTTPException(status_code=404, detail="工单不存在")

        old_status = ticket.status
        changes = []

        if req.status and req.status != ticket.status:
            ticket.status = req.status
            if req.status in ("resolved", "closed"):
                ticket.resolved_at = datetime.utcnow()
            sta_old = config.STATUSES.get(old_status, old_status)
            sta_new = config.STATUSES.get(req.status, req.status)
            changes.append(f"状态变更：{sta_old} → {sta_new}")

        if req.priority and req.priority != ticket.priority:
            pri_old = config.PRIORITIES.get(ticket.priority, ticket.priority)
            ticket.priority = req.priority
            pri_new = config.PRIORITIES.get(req.priority, req.priority)
            changes.append(f"优先级变更：{pri_old} → {pri_new}")

        if req.assignee_id is not None:
            ticket.assignee_id = req.assignee_id
            changes.append(f"已指派处理人")

        ticket.updated_at = datetime.utcnow()

        # 系统日志
        for change in changes:
            session.add(TicketComment(
                ticket_id=ticket.id,
                content=f"{change}（管理后台操作）",
                is_system=True,
            ))

        # 手动备注
        if req.comment:
            session.add(TicketComment(
                ticket_id=ticket.id,
                content=f"[管理员] {req.comment}",
                is_system=False,
            ))

        await session.commit()

    return {"message": "更新成功", "ticket_no": ticket_no}


# ─── FAQ 管理 ──────────────────────────────────────────────────────────────────
@router.get("/faq")
async def list_faq(
    token: str = Depends(verify_token),
    category: Optional[str] = None,
    enabled: Optional[bool] = None,
    page: int = 1,
    page_size: int = 50,
):
    async with async_session() as session:
        query = select(FAQItem).order_by(FAQItem.hit_count.desc())
        if category:
            query = query.where(FAQItem.category == category)
        if enabled is not None:
            query = query.where(FAQItem.enabled == enabled)

        count_q = select(func.count()).select_from(query.subquery())
        total = (await session.execute(count_q)).scalar() or 0

        query = query.offset((page - 1) * page_size).limit(page_size)
        result = await session.execute(query)
        items = result.scalars().all()

        return {
            "total": total,
            "items": [
                {
                    "id": f.id,
                    "question": f.question,
                    "answer": f.answer,
                    "keywords": f.keywords,
                    "category": f.category,
                    "enabled": f.enabled,
                    "hit_count": f.hit_count,
                    "created_at": f.created_at.strftime("%Y-%m-%d") if f.created_at else "",
                }
                for f in items
            ],
        }


@router.post("/faq")
async def create_faq(req: FAQCreateReq, token: str = Depends(verify_token)):
    async with async_session() as session:
        item = FAQItem(
            question=req.question,
            answer=req.answer,
            keywords=req.keywords,
            category=req.category,
        )
        session.add(item)
        await session.commit()
        await session.refresh(item)
        return {"message": "创建成功", "id": item.id}


@router.patch("/faq/{faq_id}")
async def update_faq(faq_id: int, req: FAQUpdateReq, token: str = Depends(verify_token)):
    async with async_session() as session:
        result = await session.execute(select(FAQItem).where(FAQItem.id == faq_id))
        item = result.scalar_one_or_none()
        if not item:
            raise HTTPException(status_code=404, detail="FAQ 不存在")
        if req.question is not None:
            item.question = req.question
        if req.answer is not None:
            item.answer = req.answer
        if req.keywords is not None:
            item.keywords = req.keywords
        if req.category is not None:
            item.category = req.category
        if req.enabled is not None:
            item.enabled = req.enabled
        item.updated_at = datetime.utcnow()
        await session.commit()
    return {"message": "更新成功"}


@router.delete("/faq/{faq_id}")
async def delete_faq(faq_id: int, token: str = Depends(verify_token)):
    async with async_session() as session:
        result = await session.execute(select(FAQItem).where(FAQItem.id == faq_id))
        item = result.scalar_one_or_none()
        if not item:
            raise HTTPException(status_code=404, detail="FAQ 不存在")
        await session.delete(item)
        await session.commit()
    return {"message": "删除成功"}


# ─── 用户管理 ──────────────────────────────────────────────────────────────────
@router.get("/users")
async def list_users(token: str = Depends(verify_token), page: int = 1, page_size: int = 30):
    async with async_session() as session:
        query = select(User).order_by(User.created_at.desc())
        total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
        result = await session.execute(query.offset((page - 1) * page_size).limit(page_size))
        users = result.scalars().all()

        items = []
        for u in users:
            # 查该用户工单数
            tc = (await session.execute(
                select(func.count(Ticket.id)).where(Ticket.reporter_id == u.id)
            )).scalar() or 0
            items.append({
                "id": u.id,
                "openid": u.openid[:8] + "****",  # 脱敏
                "name": u.name,
                "role": u.role,
                "department": u.department,
                "ticket_count": tc,
                "created_at": u.created_at.strftime("%Y-%m-%d") if u.created_at else "",
            })

    return {"total": total, "items": items}


# ─── 后台前端页面入口 ──────────────────────────────────────────────────────────
@router.get("/", response_class=HTMLResponse)
async def admin_index():
    html_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "admin.html")
    if os.path.exists(html_path):
        with open(html_path, encoding="utf-8") as f:
            return HTMLResponse(f.read())
    return HTMLResponse("<h1>Admin UI not found</h1>", status_code=404)
