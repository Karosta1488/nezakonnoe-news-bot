
import os
import re
import html
import json
import calendar
import requests
import feedparser

from html.parser import HTMLParser
from urllib.parse import urlparse

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@nezaconnoe"
SEEN_FILE = "seen.json"

FEEDS = [
    "https://news.google.com/rss/search?q=криминал&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=преступление+OR+задержание&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=ограбление+OR+мошенничество&hl=ru&gl=RU&ceid=RU:ru"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NewsBot/1.0)"
}


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.paragraphs = []
        self.current = []
        self.in_paragraph = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "meta":
            key = (
                attrs.get("property")
                or attrs.get("name")
                or ""
            ).lower()

            value = attrs.get("content", "")

            if key and value:
                self.meta[key] = value

        if tag in ("script", "style", "noscript"):
            self.skip += 1

        if tag == "p" and self.skip == 0:
            self.in_paragraph = True
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.skip = max(0, self.skip - 1)

        if tag == "p" and self.in_paragraph:
            paragraph = clean_text(" ".join(self.current))

            if len(paragraph) > 60:
                self.paragraphs.append(paragraph)

            self.in_paragraph = False
            self.current = []

    def handle_data(self, data):
        if self.skip == 0 and self.in_paragraph:
            self.current.append(data)


def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"&nbsp;?", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False)


def get_article_description(item, link):
    # Сначала пробуем описание из RSS.
    rss_description = clean_text(
        item.get("summary", "")
    )

    title = clean_text(item.get("title", ""))

    if rss_description.lower().startswith(title.lower()):
        rss_description = rss_description[len(title):].strip(" -–—:|")

    if len(rss_description) >= 180:
        return rss_description[:900]

    # Если RSS не дал нормального описания,
    # пробуем получить его со страницы статьи.
    try:
        response = requests.get(
            link,
            headers=HEADERS,
            timeout=15,
            allow_redirects=True
        )

        if response.status_code != 200:
            return ""

        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        if "html" not in content_type:
            return ""

        parser = PageParser()
        parser.feed(response.text)

        for key in (
            "og:description",
            "description",
            "twitter:description"
        ):
            description = clean_text(parser.meta.get(key, ""))

            if len(description) >= 180:
                return description[:900]

        paragraphs = parser.paragraphs

        if paragraphs:
            description = " ".join(paragraphs[:4])
            description = clean_text(description)

            if len(description) >= 180:
                return description[:900]

    except requests.RequestException as error:
        print("Не удалось прочитать статью:", error)

    return ""


def get_media(item):
    candidates = []

    candidates.extend(item.get("media_content", []))
    candidates.extend(item.get("enclosures", []))

    for media in candidates:
        url = media.get("url") or media.get("href", "")
        media_type = media.get("type", "").lower()

        if not url.startswith(("https://", "http://")):
            continue

        if media_type.startswith("image/"):
            return "photo", url

        if media_type.startswith("video/"):
            return "video", url

    return None, None


def send_text(message):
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

    return response.ok and response.json().get("ok", False)


def publish(item, link):
    title = clean_text(item.get("title", ""))

    if not title:
        return False

    description = get_article_description(item, link)

    # Не публикуем короткие и пустые новости.
    if len(description) < 180:
        print("Пропуск: нет содержательного описания:", title)
        return False

    # Убираем повтор заголовка в начале описания.
    if description.lower().startswith(title.lower()):
        description = description[len(title):].strip(" -–—:|")

    if len(description) < 180:
        print("Пропуск: описание слишком короткое:", title)
        return False

    message = (
        "🚨 <b>НЕЗАКОННОЕ</b>\n\n"
        f"<b>{html.escape(title)}</b>\n\n"
        f"{html.escape(description[:750])}\n\n"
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
            return send_text(message)

        result = response.json()

        if response.ok and result.get("ok"):
            return True

        print("Ошибка медиа:", result)

        # Если медиа не отправилось, пробуем отправить текст.
        return send_text(message)

    except (requests.RequestException, ValueError) as error:
        print("Ошибка публикации:", error)

        if media_type:
            try:
                return send_text(message)
            except requests.RequestException:
                pass

    return False


def main():
    seen = load_seen()
    articles = {}

    for feed_url in FEEDS:
        try:
            feed = feedparser.parse(feed_url)

            for item in feed.entries:
                link = item.get("link", "")
                title = item.get("title", "")

                if link and title:
                    articles[link] = item

        except Exception as error:
            print("Ошибка RSS:", error)

    def publication_date(pair):
        published = pair[1].get("published_parsed")

        if published:
            return calendar.timegm(published)

        return 0

    sorted_articles = sorted(
        articles.items(),
        key=publication_date,
        reverse=True
    )

    for link, item in sorted_articles:
        if link in seen:
            continue

        if publish(item, link):
            seen.add(link)
            print("Новость опубликована:", item.get("title"))
            break

    save_seen(seen)


if __name__ == "__main__":
    main()
