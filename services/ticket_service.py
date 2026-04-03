"""工单服务：创建、查询、状态流转"""
from __future__ import annotations
import datetime
import logging
from typing import Optional, List

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import config
from models.models import Ticket, TicketComment, User
from database.db import async_session

logger = logging.getLogger(__name__)


async def get_or_create_user(openid: str, name: str = "") -> User:
    """获取或创建用户"""
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.openid == openid)
        )
        user = result.scalar_one_or_none()
        if user:
            return user
        user = User(openid=openid, name=name)
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


async def generate_ticket_no() -> str:
    """生成工单编号 TK00001"""
    async with async_session() as session:
        result = await session.execute(select(func.count(Ticket.id)))
        count = result.scalar() or 0
        return f"TK{count + 1:05d}"


async def create_ticket(
    openid: str,
    title: str,
    category: str = "other",
    priority: str = "medium",
    description: str = "",
    device_info: str = "",
    location: str = "",
    media_urls: list[str] = None,
) -> Ticket:
    """创建工单"""
    user = await get_or_create_user(openid)
    ticket_no = await generate_ticket_no()

    async with async_session() as session:
        ticket = Ticket(
            ticket_no=ticket_no,
            title=title,
            category=category,
            priority=priority,
            description=description,
            device_info=device_info,
            location=location,
            media_urls=media_urls or [],
            reporter_id=user.id,
        )
        session.add(ticket)
        comment = TicketComment(
            ticket=ticket,
            content=f"工单由 {user.name or openid} 创建",
            is_system=True,
        )
        session.add(comment)
        await session.commit()
        await session.refresh(ticket)
        return ticket


async def get_ticket_by_no(ticket_no: str) -> Optional[Ticket]:
    """根据工单号查询"""
    async with async_session() as session:
        result = await session.execute(
            select(Ticket)
            .options(selectinload(Ticket.reporter), selectinload(Ticket.comments))
            .where(Ticket.ticket_no == ticket_no.upper())
        )
        return result.scalar_one_or_none()


async def get_user_tickets(openid: str, status: str = None) -> list[Ticket]:
    """查询用户的工单列表"""
    user = await get_or_create_user(openid)
    async with async_session() as session:
        query = select(Ticket).where(Ticket.reporter_id == user.id)
        if status:
            query = query.where(Ticket.status == status)
        query = query.order_by(Ticket.created_at.desc()).limit(20)
        result = await session.execute(query)
        return list(result.scalars().all())


async def update_ticket_status(ticket_no: str, new_status: str, operator: str = "system") -> Optional[Ticket]:
    """更新工单状态"""
    async with async_session() as session:
        result = await session.execute(
            select(Ticket).where(Ticket.ticket_no == ticket_no.upper())
        )
        ticket = result.scalar_one_or_none()
        if not ticket:
            return None

        old_status = ticket.status
        ticket.status = new_status
        ticket.updated_at = datetime.datetime.utcnow()

        if new_status in ("resolved", "closed"):
            ticket.resolved_at = datetime.datetime.utcnow()

        status_names = config.STATUSES
        comment = TicketComment(
            ticket_id=ticket.id,
            content=f"状态变更：{status_names.get(old_status, old_status)} → {status_names.get(new_status, new_status)}（操作人：{operator}）",
            is_system=True,
        )
        session.add(comment)
        await session.commit()
        await session.refresh(ticket)
        return ticket


async def add_ticket_media(ticket_no: str, filename: str) -> Optional[Ticket]:
    """给工单添加媒体文件"""
    async with async_session() as session:
        result = await session.execute(
            select(Ticket).where(Ticket.ticket_no == ticket_no.upper())
        )
        ticket = result.scalar_one_or_none()
        if not ticket:
            return None

        media_list = ticket.media_urls or []
        media_list.append(filename)
        ticket.media_urls = media_list
        ticket.updated_at = datetime.datetime.utcnow()
        await session.commit()
        await session.refresh(ticket)
        return ticket


async def add_comment(ticket_no: str, openid: str, content: str) -> Optional[TicketComment]:
    """给工单添加评论"""
    user = await get_or_create_user(openid)
    async with async_session() as session:
        result = await session.execute(
            select(Ticket).where(Ticket.ticket_no == ticket_no.upper())
        )
        ticket = result.scalar_one_or_none()
        if not ticket:
            return None
        comment = TicketComment(
            ticket_id=ticket.id,
            user_id=user.id,
            content=content,
        )
        session.add(comment)
        await session.commit()
        await session.refresh(comment)
        return comment


async def get_ticket_stats(openid: str = None) -> dict:
    """工单统计"""
    async with async_session() as session:
        stats = {}
        for status_key in config.STATUSES:
            query = select(func.count(Ticket.id)).where(Ticket.status == status_key)
            if openid:
                user = await get_or_create_user(openid)
                query = query.where(Ticket.reporter_id == user.id)
            result = await session.execute(query)
            stats[status_key] = result.scalar() or 0
        stats["total"] = sum(stats.values())
        return stats


def format_ticket_detail(ticket: Ticket) -> str:
    """格式化工单详情为文本"""
    cat = config.CATEGORIES.get(ticket.category, ticket.category)
    pri = config.PRIORITIES.get(ticket.priority, ticket.priority)
    sta = config.STATUSES.get(ticket.status, ticket.status)
    reporter_name = ticket.reporter.name if ticket.reporter else "未知"
    created = ticket.created_at.strftime("%Y-%m-%d %H:%M") if ticket.created_at else ""

    text = (
        f"工单详情 【{ticket.ticket_no}】\n"
        f"━━━━━━━━━━━━━━━\n"
        f"标题：{ticket.title}\n"
        f"分类：{cat}\n"
        f"优先级：{pri}\n"
        f"状态：{sta}\n"
        f"上报人：{reporter_name}\n"
        f"创建时间：{created}\n"
    )
    if ticket.description:
        text += f"描述：{ticket.description}\n"
    if ticket.media_urls:
        text += f"附件：{len(ticket.media_urls)} 张图片\n"
    if ticket.comments:
        text += f"\n最近动态（{len(ticket.comments)} 条）：\n"
        for c in ticket.comments[-3:]:
            prefix = "[系统]" if c.is_system else "[用户]"
            text += f"  {prefix} {c.content}\n"
    return text


def format_ticket_list(tickets: list[Ticket]) -> str:
    """格式化工单列表"""
    if not tickets:
        return "暂无工单记录"
    lines = ["工单列表：\n━━━━━━━━━━━━━━━"]
    for t in tickets:
        sta = config.STATUSES.get(t.status, t.status)
        cat = config.CATEGORIES.get(t.category, t.category)
        lines.append(f"  {t.ticket_no} | {sta} | {cat} | {t.title}")
    lines.append(f"\n共 {len(tickets)} 条，发送「工单 编号」查看详情")
    return "\n".join(lines)
