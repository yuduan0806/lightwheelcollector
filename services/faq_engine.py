"""FAQ 规则引擎：关键词匹配 + jieba 模糊搜索"""
from __future__ import annotations
import re
import logging
from typing import Optional

import jieba
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import FAQItem
from database.db import async_session

logger = logging.getLogger(__name__)

# 预置 FAQ（首次启动时写入数据库）
DEFAULT_FAQ = [
    {
        "question": "设备无法开机怎么办？",
        "answer": "请按以下步骤排查：\n1. 长按电源键 10 秒强制重启\n2. 检查电量是否充足，尝试充电 15 分钟后再开机\n3. 检查充电线和适配器是否正常\n4. 如仍无法开机，请上报工单：发送「上报 硬件侧 设备无法开机」",
        "keywords": "开机,无法开机,开不了机,黑屏,启动不了,死机",
        "category": "hardware",
    },
    {
        "question": "画面卡顿/掉帧怎么办？",
        "answer": "请尝试：\n1. 关闭后台多余应用\n2. 重启设备\n3. 检查 WiFi 信号强度\n4. 如持续卡顿请上报：发送「上报 软件侧 画面卡顿」",
        "keywords": "卡顿,掉帧,卡,延迟,不流畅,帧率低,lag",
        "category": "software",
    },
    {
        "question": "WiFi 连不上怎么办？",
        "answer": "请排查：\n1. 确认 WiFi 密码正确\n2. 重启路由器和设备\n3. 在设置中忘记网络后重新连接\n4. 尝试连接手机热点测试\n5. 如仍无法连接请上报：发送「上报 网络侧 WiFi 无法连接」",
        "keywords": "wifi,网络,连不上,断网,没网,信号差,连接失败",
        "category": "network",
    },
    {
        "question": "手柄/手势不灵敏怎么办？",
        "answer": "请尝试：\n1. 检查手柄电量\n2. 重新配对手柄\n3. 清洁设备摄像头（手势追踪依赖摄像头）\n4. 在光线充足的环境下使用\n5. 如仍有问题请上报：发送「上报 硬件侧 手柄不灵敏」",
        "keywords": "手柄,手势,不灵敏,追踪,漂移,失灵,配对",
        "category": "hardware",
    },
    {
        "question": "内容加载失败怎么办？",
        "answer": "请排查：\n1. 检查网络连接是否正常\n2. 清除应用缓存后重试\n3. 检查存储空间是否充足\n4. 卸载重装对应应用\n5. 如仍失败请上报：发送「上报 内容侧 内容加载失败」",
        "keywords": "加载失败,加载不出来,内容,资源,下载失败,打不开",
        "category": "content",
    },
    {
        "question": "如何上报问题？",
        "answer": "发送以下格式即可快速上报：\n\n「上报  问题标题」\n\n例如：\n• 上报 硬件侧 设备无法开机\n• 上报 软件侧 应用闪退\n• 上报 网络侧 WiFi 断连\n\n分类可选：硬件侧、软件侧、内容侧、网络侧、设备侧、其他\n\n也可以直接发送图片，我会帮你关联到工单。",
        "keywords": "上报,怎么上报,提交问题,报问题,工单,反馈",
        "category": "general",
    },
    {
        "question": "如何查看我的工单？",
        "answer": "发送以下命令查看工单：\n• 「我的工单」— 查看你提交的所有工单\n• 「工单 TK00001」— 查看指定工单详情\n• 「待处理」— 查看所有待处理工单",
        "keywords": "查看工单,我的工单,工单状态,工单列表,查询",
        "category": "general",
    },
]


async def init_default_faq():
    """初始化默认 FAQ 到数据库"""
    async with async_session() as session:
        result = await session.execute(select(FAQItem).limit(1))
        if result.scalar_one_or_none() is not None:
            return
        for item in DEFAULT_FAQ:
            session.add(FAQItem(**item))
        await session.commit()
        logger.info("已初始化 %d 条默认 FAQ", len(DEFAULT_FAQ))


class FAQEngine:
    """FAQ 匹配引擎"""

    async def search(self, query: str, top_k: int = 3) -> list[dict]:
        """搜索 FAQ，返回匹配结果列表"""
        query_lower = query.lower().strip()
        query_words = set(jieba.cut(query_lower))

        async with async_session() as session:
            result = await session.execute(
                select(FAQItem).where(FAQItem.enabled == True)
            )
            all_faq = result.scalars().all()

        scored = []
        for faq in all_faq:
            score = self._calc_score(query_lower, query_words, faq)
            if score > 0:
                scored.append({"faq": faq, "score": score})

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]

    def _calc_score(self, query: str, query_words: set, faq: FAQItem) -> float:
        score = 0.0
        keywords = [k.strip().lower() for k in faq.keywords.split(",") if k.strip()]

        for kw in keywords:
            if kw in query:
                score += 10.0

        faq_words = set(jieba.cut(faq.question.lower()))
        faq_words.update(keywords)
        overlap = query_words & faq_words
        if overlap:
            score += len(overlap) * 2.0

        if query in faq.question.lower():
            score += 5.0

        return score

    async def get_best_answer(self, query: str) -> Optional[str]:
        """返回最佳匹配的答案，无匹配返回 None"""
        results = await self.search(query, top_k=1)
        if results and results[0]["score"] >= 4.0:
            faq = results[0]["faq"]
            async with async_session() as session:
                await session.execute(
                    update(FAQItem)
                    .where(FAQItem.id == faq.id)
                    .values(hit_count=FAQItem.hit_count + 1)
                )
                await session.commit()
            return faq.answer
        return None


faq_engine = FAQEngine()
