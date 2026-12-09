import os
import re
import html
import json
import time
import feedparser
import requests

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@nezaconnoe"
SEEN_FILE = "seen.json"

FEEDS = [
    "https://news.google.com/rss/search?q=криминал&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=преступление+OR+задержание&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=ограбление+OR+мошенничество&hl=ru&gl=RU&ceid=RU:ru"
]

seen = set()

if os.path.exists(SEEN_FILE):
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            seen = set(json.load(f))
    except (json.JSONDecodeError, OSError):
        seen = set()

def get_media(item):
    for media in item.get("media_content", []):
        url = media.get("url", "")
        media_type = media.get("type", "").lower()
        if url and media_type.startswith("image/"):
            return "photo", url
        if url and media_type.startswith("video/"):
            return "video", url

    for enclosure in item.get("enclosures", []):
        url = enclosure.get("href") or enclosure.get("url", "")
        media_type = enclosure.get("type", "").lower()
        if url and media_type.startswith("image/"):
            return "photo", url
        if url and media_type.startswith("video/"):
            return "video", url

    return None, None

items = {}

for feed_url in FEEDS:
    feed = feedparser.parse(feed_url)
    for item in feed.entries:
        link = item.get("link", "")
        title = item.get("title", "")
        if link and title:
            items[link] = item

def published_time(item):
    published = item.get("published_parsed")
    if published:
        return time.mktime(published)
    return 0

new_items = sorted(
    items.items(),
    key=lambda pair: published_time(pair[1]),
    reverse=True
)

for link, item in new_items:
    if link in seen:
        continue

    title = html.escape(item.get("title", ""))
    summary = re.sub(r"<[^>]+>", "", item.get("summary", ""))
    summary = html.escape(summary[:650])

    message = (
        "🚨 <b>НЕЗАКОННОЕ</b>\n\n"
        f"<b>{title}</b>\n\n"
        f"{summary}\n\n"
        f"📰 <a href='{html.escape(link, quote=True)}'>Источник</a>"
    )

    media_type, media_url = get_media(item)

    try:
        if media_type == "photo":
            response = requests.post(
                f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
                data={
                    "chat_id": CHANNEL,
                    "photo": media_url,
                    "caption": message[:1024],
                    "parse_mode": "HTML"
                },
                timeout=40
            )
        elif media_type == "video":
            response = requests.post(
                f"https://api.telegram.org/bot{TOKEN}/sendVideo",
                data={
                    "chat_id": CHANNEL,
                    "video": media_url,
                    "caption": message[:1024],
                    "parse_mode": "HTML"
                },
                timeout=60
            )
        else:
            response = requests.post(
                f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                json={
                    "chat_id": CHANNEL,
                    "text": message,
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": False}
                },
                timeout=40
            )

        result = response.json()

        if response.ok and result.get("ok"):
            seen.add(link)
            break
        else:
            print("Telegram error:", result)

    except requests.RequestException as error:
        print("Sending error:", error)

with open(SEEN_FILE, "w", encoding="utf-8") as f:
    json.dump(list(seen), f, ensure_ascii=False)