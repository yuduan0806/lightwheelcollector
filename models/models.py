import datetime
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Boolean, ForeignKey, Index, JSON
)
from sqlalchemy.orm import relationship
from database.db import Base


class User(Base):
    """采集人员 / 管理员"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    openid = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(100), default="")
    role = Column(String(20), default="collector")  # collector / admin / engineer
    department = Column(String(200), default="")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    tickets = relationship("Ticket", back_populates="reporter", foreign_keys="Ticket.reporter_id")


class Ticket(Base):
    """工单"""
    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_status", "status"),
        Index("ix_tickets_category", "category"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_no = Column(String(20), unique=True, nullable=False, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, default="")
    category = Column(String(30), default="other")
    priority = Column(String(20), default="medium")
    status = Column(String(20), default="pending")
    device_info = Column(Text, default="")
    location = Column(String(200), default="")
    media_urls = Column(JSON, default=list)  # 关联的图片/媒体文件路径

    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    assignee_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)

    reporter = relationship("User", back_populates="tickets", foreign_keys=[reporter_id])
    assignee = relationship("User", foreign_keys=[assignee_id])
    comments = relationship("TicketComment", back_populates="ticket", order_by="TicketComment.created_at")


class TicketComment(Base):
    """工单评论 / 跟进记录"""
    __tablename__ = "ticket_comments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    content = Column(Text, nullable=False)
    is_system = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    ticket = relationship("Ticket", back_populates="comments")
    user = relationship("User")


class FAQItem(Base):
    """FAQ 知识库条目"""
    __tablename__ = "faq_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    question = Column(String(500), nullable=False)
    answer = Column(Text, nullable=False)
    keywords = Column(Text, default="")
    category = Column(String(50), default="general")
    hit_count = Column(Integer, default=0)
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class ConversationLog(Base):
    """对话日志"""
    __tablename__ = "conversation_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    openid = Column(String(64), nullable=False, index=True)
    role = Column(String(10), nullable=False)  # user / assistant
    content = Column(Text, nullable=False)
    msg_type = Column(String(20), default="text")  # text / image / voice
    intent = Column(String(50), default="")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
