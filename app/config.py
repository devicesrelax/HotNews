import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = BASE_DIR

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "hotnews.db"
STATIC_DIR = BUNDLE_DIR / "app" / "static"
ICON_PATH = DATA_DIR / "hotnews.ico"

DEFAULT_SETTINGS = {
    "refresh_interval_minutes": "20",
    "enable_notifications": "true",
    "notification_threshold": "75",
    "theme": "dark",
    "font_size": "medium",
    "ai_provider": "gemini",  # gemini | openai | ollama
    "ai_api_key": "",
    "ai_model": "gemini-2.5-flash",
    "ai_base_url": "http://localhost:11434/v1",
    "max_articles_per_source": "25",
    "minimize_to_tray": "true",
    "proxy_mode": "auto",  # auto | none | custom
    "proxy_url": "",       # e.g. http://user:pass@host:port
}

DEFAULT_SOURCES = [
    # Thời sự & Báo chí Việt Nam
    {
        "name": "VnExpress - Tin nổi bật",
        "type": "rss",
        "url": "https://vnexpress.net/rss/tin-noi-bat.rss",
        "category": "Thời sự VN",
        "weight": 15.0,
    },
    {
        "name": "VnExpress - Tin mới nhất",
        "type": "rss",
        "url": "https://vnexpress.net/rss/tin-moi-nhat.rss",
        "category": "Thời sự VN",
        "weight": 12.0,
    },
    {
        "name": "Tuổi Trẻ - Tin mới nhất",
        "type": "rss",
        "url": "https://tuoitre.vn/rss/tin-moi-nhat.rss",
        "category": "Thời sự VN",
        "weight": 13.0,
    },
    {
        "name": "Thanh Niên - Thời sự",
        "type": "rss",
        "url": "https://thanhnien.vn/rss/thoi-su.rss",
        "category": "Thời sự VN",
        "weight": 12.0,
    },
    {
        "name": "Dân Trí - Sự kiện",
        "type": "rss",
        "url": "https://dantri.com.vn/rss/su-kien.rss",
        "category": "Thời sự VN",
        "weight": 12.0,
    },
    # Kinh tế & Tài chính
    {
        "name": "VnExpress - Kinh doanh",
        "type": "rss",
        "url": "https://vnexpress.net/rss/kinh-doanh.rss",
        "category": "Kinh tế & Tài chính",
        "weight": 13.0,
    },
    {
        "name": "CafeF - Kinh tế & Thị trường",
        "type": "rss",
        "url": "https://cafef.vn/home.rss",
        "category": "Kinh tế & Tài chính",
        "weight": 14.0,
    },
    {
        "name": "VnEconomy - Tin mới",
        "type": "rss",
        "url": "https://vneconomy.vn/tin-moi.rss",
        "category": "Kinh tế & Tài chính",
        "weight": 13.0,
    },
    # Công nghệ & AI (VN + Quốc tế)
    {
        "name": "VnExpress - Số hóa & Công nghệ",
        "type": "rss",
        "url": "https://vnexpress.net/rss/so-hoa.rss",
        "category": "Công nghệ & AI",
        "weight": 14.0,
    },
    {
        "name": "Hacker News (Top Stories)",
        "type": "hackernews",
        "url": "https://hacker-news.firebaseio.com/v0/topstories.json",
        "category": "Công nghệ & AI",
        "weight": 16.0,
    },
    {
        "name": "TechCrunch",
        "type": "rss",
        "url": "https://techcrunch.com/feed/",
        "category": "Công nghệ & AI",
        "weight": 14.0,
    },
    {
        "name": "The Verge",
        "type": "rss",
        "url": "https://www.theverge.com/rss/index.xml",
        "category": "Công nghệ & AI",
        "weight": 13.0,
    },
    {
        "name": "MIT Technology Review",
        "type": "rss",
        "url": "https://www.technologyreview.com/feed/",
        "category": "Công nghệ & AI",
        "weight": 15.0,
    },
    {
        "name": "Ars Technica",
        "type": "rss",
        "url": "https://feeds.arstechnica.com/arstechnica/index",
        "category": "Công nghệ & AI",
        "weight": 13.0,
    },
    # Xu hướng & Thế giới
    {
        "name": "Google News - Nổi bật Việt Nam",
        "type": "rss",
        "url": "https://news.google.com/rss?hl=vi&gl=VN&ceid=VN:vi",
        "category": "Xu hướng & Quốc tế",
        "weight": 16.0,
    },
    {
        "name": "VnExpress - Thế giới",
        "type": "rss",
        "url": "https://vnexpress.net/rss/the-gioi.rss",
        "category": "Xu hướng & Quốc tế",
        "weight": 12.0,
    },
]

DEFAULT_KEYWORD_RULES = [
    {"keyword": "AI", "action": "boost", "score_delta": 12.0},
    {"keyword": "trí tuệ nhân tạo", "action": "boost", "score_delta": 12.0},
    {"keyword": "chứng khoán", "action": "boost", "score_delta": 8.0},
    {"keyword": "lãi suất", "action": "boost", "score_delta": 8.0},
    {"keyword": "bán dẫn", "action": "boost", "score_delta": 10.0},
]
