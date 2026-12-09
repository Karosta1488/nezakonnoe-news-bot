import os
import re
import html
import json
import calendar
import difflib
import requests
import feedparser

from html.parser import HTMLParser

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@nezaconnoe"
SEEN_FILE = "seen.json"

FEEDS = [
    "https://news.google.com/rss/search?q=криминал&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=преступление+OR+задержание&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=ограбление+OR+мошенничество&hl=ru&gl=RU&ceid=RU:ru"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.paragraphs = []
        self.current = []
        self.in_p = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "meta":
            key = (
                attrs.get("property")
                or attrs.get("name")
                or ""
            ).lower()
            if key and attrs.get("content"):
                self.meta[key] = attrs["content"]

        if tag in ("script", "style", "noscript"):
            self.skip += 1

        if tag == "p" and self.skip == 0:
            self.in_p = True
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.skip = max(0, self.skip - 1)

        if tag == "p" and self.in_p:
            text = clean(self.current_text())
            if len(text) > 60:
                self.paragraphs.append(text)
            self.in_p = False
            self.current = []

    def handle_data(self, data):
        if self.skip == 0 and self.in_p:
            self.current.append(data)

    def current_text(self):
        return " ".join(self.current)


def clean(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"&nbsp;?", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize(value):
    value = clean(value).lower()
    value = re.sub(r"[^\w\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def remove_title_repeat(title, description):
    title_norm = normalize(title)
    desc_norm = normalize(description)

    if not desc_norm:
        return ""

    # Полное совпадение или почти полное совпадение.
    similarity = difflib.SequenceMatcher(
        None, title_norm, desc_norm
    ).ratio()

    if similarity > 0.78:
        return ""

    # Удаляем заголовок в начале описания.
    if desc_norm.startswith(title_norm):
        description = clean(description)[len(clean(title)):].strip(
            " .,:;—–-"
        )

    # Проверяем, не повторяется ли заголовок в начале.
    words = clean(description).split()
    title_words = clean(title).split()

    if len(words) >= len(title_words) and len(title_words) >= 4:
        beginning = " ".join(words[:len(title_words)])
        ratio = difflib.SequenceMatcher(
            None,
            normalize(title),
            normalize(beginning)
        ).ratio()

        if ratio > 0.78:
            description = " ".join(words[len(title_words):])

    return clean(description)


def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False)


def get_description(item, link, title):
    rss_text = clean(item.get("summary", ""))
    rss_text = remove_title_repeat(title, rss_text)

    if len(rss_text) >= 180:
        return rss_text[:1000]

    try:
        response = requests.get(
            link,
            headers=HEADERS,
            timeout=20,
            allow_redirects=True
        )

        if response.status_code != 200:
            return ""

        if "html" not in response.headers.get(
            "Content-Type", ""
        ).lower():
            return ""

        parser = ArticleParser()
        parser.feed(response.text)

        for key in (
            "og:description",
            "description",
            "twitter:description"
        ):
            description = clean(parser.meta.get(key, ""))
            description = remove_title_repeat(title, description)

            if len(description) >= 180:
                return description[:1000]

        paragraphs = parser.paragraphs
        description = " ".join(paragraphs[:5])
        description = remove_title_repeat(title, description)

        if len(description) >= 180:
            return description[:1000]

    except requests.RequestException as error:
        print("Ошибка чтения статьи:", error)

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
    title = clean(item.get("title", ""))

    if not title:
        return False

    description = get_description(item, link, title)

    if len(description) < 180:
        print("Пропуск: описание пустое или повторяет заголовок:", title)
        return False

    # Убираем повторяющиеся предложения.
    sentences = re.split(r"(?<=[.!?])\s+", description)
    unique_sentences = []
    seen_sentences = set()

    for sentence in sentences:
        key = normalize(sentence)
        if key and key not in seen_sentences:
            unique_sentences.append(sentence)
            seen_sentences.add(key)

    description = " ".join(unique_sentences).strip()

    if len(description) < 180:
        print("Пропуск: после очистки мало информации:", title)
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
        return send_text(message)

    except (requests.RequestException, ValueError) as error:
        print("Ошибка отправки:", error)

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

    def get_date(pair):
        published = pair[1].get("published_parsed")
        if published:
            return calendar.timegm(published)
        return 0

    sorted_articles = sorted(
        articles.items(),
        key=get_date,
        reverse=True
    )

    for link, item in sorted_articles:
        if link in seen:
            continue

        if publish(item, link):
            seen.add(link)
            print("Опубликовано:", item.get("title"))
            break

    save_seen(seen)


if __name__ == "__main__":
    main()