"""AI 智能对话服务：Claude 大模型 + FAQ RAG 增强"""
from __future__ import annotations
import logging
from typing import Optional, List

from config import config
from services.faq_engine import faq_engine

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个 PICO VR 设备采集团队的智能客服助手。你的职责：

1. 回答采集人员关于设备使用、故障排查的问题
2. 帮助采集人员上报和跟踪问题工单
3. 提供友好、专业、简洁的回答

回答规则：
- 用中文回答，语气友好专业
- 如果有 FAQ 参考信息，优先基于 FAQ 回答
- 如果问题需要上报工单，引导用户发送「上报 分类 问题描述」
- 分类包括：硬件侧、软件侧、内容侧、网络侧、设备侧、其他
- 如果无法确定答案，诚实告知并建议上报工单
- 回答尽量简洁，不超过 200 字
- 用户也可以发送图片来上报问题"""


async def ai_chat(user_message: str, history: list[dict] = None) -> Optional[str]:
    """调用 AI 大模型进行对话，FAQ 结果作为上下文注入"""
    if not config.AI_ENABLED or not config.AI_API_KEY:
        return None

    try:
        import anthropic

        faq_results = await faq_engine.search(user_message, top_k=3)
        faq_context = ""
        if faq_results:
            faq_context = "\n\n【FAQ 参考信息】\n"
            for r in faq_results:
                faq = r["faq"]
                faq_context += f"Q: {faq.question}\nA: {faq.answer}\n---\n"

        messages = []
        if history:
            for h in history[-12:]:
                messages.append({"role": h["role"], "content": h["content"]})

        user_content = user_message
        if faq_context:
            user_content += faq_context

        messages.append({"role": "user", "content": user_content})

        client = anthropic.Anthropic(
            api_key=config.AI_API_KEY,
            base_url=config.AI_BASE_URL if config.AI_BASE_URL else None,
        )
        response = client.messages.create(
            model=config.AI_MODEL,
            max_tokens=512,
            system=SYSTEM_PROMPT,
            messages=messages,
        )
        return response.content[0].text

    except Exception as e:
        logger.error("AI 对话失败: %s", e)
        return None
