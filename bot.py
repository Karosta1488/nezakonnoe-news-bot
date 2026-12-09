import os
import re
import html
import hashlib
import json
import feedparser
import requests

TOKEN = os.environ["8638822916:AAFzDNjW2KHgGznng37GoV-4PQqglcpq-1o"]
CHANNEL = "@nezaconnoe"
SEEN_FILE = "seen.json"

FEEDS = [
    "https://news.google.com/rss/search?q=криминал&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=преступление+OR+задержание&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=ограбление+OR+мошенничество&hl=ru&gl=RU&ceid=RU:ru"
]

seen = set()
if os.path.exists(SEEN_FILE):
    with open(SEEN_FILE, "r") as f:
        seen = set(json.load(f))

items = {}

for url in FEEDS:
    feed = feedparser.parse(url)
    for item in feed.entries[:15]:
        link = item.get("link", "")
        title = item.get("title", "")
        if link and title:
            items[link] = item

for link, item in sorted(
    items.items(),
    key=lambda x: x[1].get("published_parsed") or (0,),
    reverse=True
):
    if link in seen:
        continue

    title = html.escape(item.get("title", ""))
    summary = re.sub(
        r"<[^>]+>", "",
        item.get("summary", "")
    )
    summary = html.escape(summary[:700])

    text = (
        "🚨 <b>НЕЗАКОННОЕ</b>\n\n"
        f"<b>{title}</b>\n\n"
        f"{summary}\n\n"
        f"📰 <a href='{html.escape(link, quote=True)}'>Источник</a>"
    )

    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={
            "chat_id": CHANNEL,
            "text": text,
            "parse_mode": "HTML"
        },
        timeout=30
    )

    if response.ok and response.json().get("ok"):
        seen.add(link)
        break

with open(SEEN_FILE, "w") as f:
    json.dump(list(seen), f)