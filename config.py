import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # ========== 微信公众号 ==========
    WECHAT_APP_ID = os.getenv("WECHAT_APP_ID", "")
    WECHAT_APP_SECRET = os.getenv("WECHAT_APP_SECRET", "")
    WECHAT_TOKEN = os.getenv("WECHAT_TOKEN", "")
    WECHAT_API_BASE = "https://api.weixin.qq.com/cgi-bin"

    # ========== 服务 ==========
    SERVER_HOST = os.getenv("SERVER_HOST", "0.0.0.0")
    SERVER_PORT = int(os.getenv("SERVER_PORT", "8080"))
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./wechat_mp.db")

    # ========== AI ==========
    AI_ENABLED = os.getenv("AI_ENABLED", "false").lower() == "true"
    AI_API_KEY = os.getenv("AI_API_KEY", "")
    AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.anthropic.com")
    AI_MODEL = os.getenv("AI_MODEL", "claude-sonnet-4-6")

    # ========== 模板消息 ==========
    TEMPLATE_ID_TICKET_CREATED = os.getenv("TEMPLATE_ID_TICKET_CREATED", "")
    TEMPLATE_ID_TICKET_UPDATED = os.getenv("TEMPLATE_ID_TICKET_UPDATED", "")

    # ========== 工单分类 ==========
    CATEGORIES = {
        "hardware": "硬件侧",
        "software": "软件侧",
        "content": "内容侧",
        "network": "网络侧",
        "device": "设备侧",
        "other": "其他",
    }

    PRIORITIES = {
        "critical": "🔴 紧急",
        "high": "🟠 高",
        "medium": "🟡 中",
        "low": "🟢 低",
    }

    STATUSES = {
        "pending": "⏳ 待处理",
        "assigned": "👤 已指派",
        "processing": "🔧 处理中",
        "fixing": "🛠 修复中",
        "testing": "🧪 验证中",
        "resolved": "✅ 已解决",
        "closed": "📁 已关闭",
        "rejected": "❌ 已驳回",
    }


config = Config()
