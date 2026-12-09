import os
import re
import html
import feedparser
import requests
from urllib.parse import quote

TOKEN = os.environ["8638822916:AAFzDNjW2KHgGznng37GoV-4PQqglcpq-1o"]
CHANNEL = "@nezaconnoe"

URL = (
    "https://news.google.com/rss/search?q="
    + quote("криминал OR преступление OR задержание OR суд")
    + "&hl=ru&gl=RU&ceid=RU:ru"
)

feed = feedparser.parse(URL)

for item in reversed(feed.entries[:20]):
    title = html.unescape(item.get("title", ""))
    link = item.get("link", "")
    summary = re.sub("<.*?>", "", item.get("summary", ""))
    summary = html.unescape(summary)[:500]

    if not title or not link:
        continue

    text = (
        "🚨 <b>НЕЗАКОННОЕ | КРИМИНАЛЬНЫЕ НОВОСТИ</b>\n\n"
        f"<b>{title}</b>\n\n"
        f"{summary}\n\n"
        f"📰 <a href='{link}'>Источник новости</a>"
    )

    requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={
            "chat_id": CHANNEL,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False
        },
        timeout=30
    )