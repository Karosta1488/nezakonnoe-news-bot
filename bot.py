import os
import re
import html
import json
import time
import calendar
from html.parser import HTMLParser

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

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def get_text(self):
        return " ".join(self.parts)


def clean_text(value):
    value = html.unescape(value or "")
    parser = TextExtractor()

    try:
        parser.feed(value)
        value = parser.get_text()
    except Exception:
        value = re.sub(r"<[^>]*>", " ", value)

    value = html.unescape(value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return set()

    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as file:
            return set(json.load(file))
    except (OSError, ValueError):
        return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as file:
        json.dump(sorted(seen), file, ensure_ascii=False)


def get_media(item):
    candidates = []

    for media in item.get("media_content", []):
        candidates.append(media)

    for media in item.get("media_thumbnail", []):
        candidates.append(media)

    for media in item.get("enclosures", []):
        candidates.append(media)

    for media in candidates:
        url = media.get("url") or media.get("href", "")
        media_type = media.get("type", "").lower()

        if not url.startswith("https://") and not url.startswith("http://"):
            continue

        if media_type.startswith("image/"):
            return "photo", url

        if media_type.startswith("video/"):
            return "video", url

    return None, None


def send_message(text):
    return requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={
            "chat_id": CHANNEL,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": False}
        },
        timeout=40
    )


def send_news(item, link):
    title = clean_text(item.get("title", ""))
    summary = clean_text(item.get("summary", ""))

    if not title:
        return False

    # Убираем повтор заголовка в начале описания.
    if summary.lower().startswith(title.lower()):
        summary = summary[len(title):].strip(" -–—:|")

    title_html = html.escape(title)
    summary_html = html.escape(summary[:550])
    link_html = html.escape(link, quote=True)

    message = (
        "🚨 <b>НЕЗАКОННОЕ</b>\n\n"
        f"<b>{title_html}</b>"
    )

    if summary_html:
        message += f"\n\n{summary_html}"

    message += f"\n\n📰 <a href='{link_html}'>Источник</a>"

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
                timeout=60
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
                timeout=90
            )

        else:
            response = send_message(message)

        result = response.json()

        if response.ok and result.get("ok"):
            return True

        print("Ошибка отправки медиа:", result)

        # Если медиа не удалось отправить, пробуем отправить текст.
        if media_type:
            fallback = send_message(message)
            return fallback.ok and fallback.json().get("ok", False)

    except (requests.RequestException, ValueError) as error:
        print("Ошибка Telegram:", error)

        if media_type:
            try:
                fallback = send_message(message)
                return fallback.ok and fallback.json().get("ok", False)
            except requests.RequestException as fallback_error:
                print("Ошибка текстовой отправки:", fallback_error)

    return False


def main():
    seen = load_seen()
    items = {}

    for feed_url in FEEDS:
        try:
            feed = feedparser.parse(feed_url)

            for item in feed.entries:
                link = item.get("link", "")
                title = item.get("title", "")

                if link and title:
                    items[link] = item

        except Exception as error:
            print("Ошибка RSS:", error)

    def sort_time(pair):
        published = pair[1].get("published_parsed")

        if published:
            return calendar.timegm(published)

        return 0

    new_items = sorted(
        items.items(),
        key=sort_time,
        reverse=True
    )

    published_count = 0

    for link, item in new_items:
        if link in seen:
            continue

        if send_news(item, link):
            seen.add(link)
            published_count += 1
            break

    save_seen(seen)
    print("Новых публикаций:", published_count)


if __name__ == "__main__":
    main()