import os
import re
import json
import time
import requests

from bs4 import BeautifulSoup
from urllib.parse import urljoin

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@nezaconnoe"
SOURCE_URL = "https://t.me/s/rhymesplus"
SEEN_FILE = "seen.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
}

API = f"https://api.telegram.org/bot{TOKEN}"


def clean_text(text):
    text = text or ""

    # Убираем упоминание и ссылки исходного канала
    patterns = [
        r"(?i)@rhymesplus\b",
        r"(?i)(?:https?://)?t\.me/(?:s/)?rhymesplus(?:/\d+)?/?",
        r"(?i)Рифмы\s*(?:и|&)\s*Панчи",
    ]

    for pattern in patterns:
        text = re.sub(pattern, "", text)

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)

    return text.strip()


def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return set(data)
    except (OSError, ValueError):
        return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as file:
        json.dump(sorted(seen), file, ensure_ascii=False)


def get_post_id(message):
    value = message.get("data-post", "")
    return value.split("/")[-1] if "/" in value else ""


def get_video_url(message):
    video = message.select_one("video")

    if video:
        url = video.get("src") or video.get("data-src")

        if not url:
            source = video.select_one("source")
            if source:
                url = source.get("src")

        if url:
            return urljoin("https://t.me", url)

    return None


def get_photo_urls(message):
    urls = []

    for element in message.select(".tgme_widget_message_photo_wrap"):
        style = element.get("style", "")
        match = re.search(
            r"""url\(['"]?(.*?)['"]?\)""",
            style
        )

        if match:
            url = urljoin("https://t.me", match.group(1))
            if url not in urls:
                urls.append(url)

    return urls


def read_posts():
    response = requests.get(
        SOURCE_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    posts = {}

    for wrapper in soup.select(".tgme_widget_message_wrap"):
        message = wrapper.select_one(".tgme_widget_message")

        if not message:
            continue

        post_id = get_post_id(message)

        if not post_id:
            continue

        text_element = message.select_one(
            ".tgme_widget_message_text"
        )

        text = ""

        if text_element:
            # Убираем ссылки на сам исходный паблик
            for link in text_element.select("a[href]"):
                href = link.get("href", "")
                if "rhymesplus" in href.lower():
                    link.decompose()

            text = text_element.get_text("\n", strip=True)

        text = clean_text(text)

        video_url = get_video_url(message)
        photo_urls = get_photo_urls(message)

        video_marker = message.select_one(
            ".tgme_widget_message_video, "
            ".tgme_widget_message_video_player"
        )

        if video_marker and not video_url:
            print("Видео недоступно через публичную страницу:", post_id)
            continue

        posts[post_id] = {
            "id": post_id,
            "text": text,
            "video": video_url,
            "photos": photo_urls
        }

    return sorted(
        posts.values(),
        key=lambda post: int(post["id"])
    )


def telegram_request(method, data=None, files=None):
    response = requests.post(
        f"{API}/{method}",
        data=data,
        files=files,
        timeout=120
    )

    result = response.json()

    if not response.ok or not result.get("ok"):
        print("Ошибка Telegram:", result)
        return False

    return True


def send_text(text):
    if not text:
        return True

    # Telegram ограничивает длину одного сообщения
    chunks = [
        text[i:i + 4000]
        for i in range(0, len(text), 4000)
    ]

    for chunk in chunks:
        if not telegram_request(
            "sendMessage",
            {
                "chat_id": CHANNEL,
                "text": chunk
            }
        ):
            return False

    return True


def download_media(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=90
    )
    response.raise_for_status()

    if len(response.content) > 49 * 1024 * 1024:
        raise ValueError("Файл слишком большой для отправки ботом")

    return response.content, response.headers.get(
        "Content-Type", "application/octet-stream"
    )


def send_photo_group(photo_urls, caption):
    for start in range(0, len(photo_urls), 10):
        batch = photo_urls[start:start + 10]

        if len(batch) == 1:
            content, content_type = download_media(batch[0])

            ok = telegram_request(
                "sendPhoto",
                {
                    "chat_id": CHANNEL,
                    "caption": caption[:1024]
                },
                {
                    "photo": ("photo.jpg", content, content_type)
                }
            )

        else:
            media = []
            files = {}

            for index, url in enumerate(batch):
                content, content_type = download_media(url)
                key = f"photo{index}"

                item = {
                    "type": "photo",
                    "media": f"attach://{key}"
                }

                if start == 0 and index == 0 and caption:
                    item["caption"] = caption[:1024]

                media.append(item)
                files[key] = (
                    f"{key}.jpg",
                    content,
                    content_type
                )

            ok = telegram_request(
                "sendMediaGroup",
                {
                    "chat_id": CHANNEL,
                    "media": json.dumps(media)
                },
                files
            )

        if not ok:
            return False

    return True


def publish(post):
    text = post["text"]
    video_url = post["video"]
    photo_urls = post["photos"]

    if not text and not video_url and not photo_urls:
        print("Пустая публикация:", post["id"])
        return False

    try:
        if video_url:
            content, content_type = download_media(video_url)

            if not telegram_request(
                "sendVideo",
                {
                    "chat_id": CHANNEL,
                    "caption": text[:1024]
                },
                {
                    "video": ("video.mp4", content, content_type)
                }
            ):
                return False

            if len(text) > 1024:
                if not send_text(text[1024:]):
                    return False

            return True

        if photo_urls:
            if not send_photo_group(photo_urls, text):
                return False

            if len(text) > 1024:
                if not send_text(text[1024:]):
                    return False

            return True

        return send_text(text)

    except Exception as error:
        print("Ошибка публикации", post["id"], error)
        return False


def main():
    seen = load_seen()

    print("Проверяем публичный канал...")

    try:
        posts = read_posts()
    except Exception as error:
        print("Ошибка чтения канала:", error)
        return

    new_posts = [
        post for post in posts
        if post["id"] not in seen
    ]

    print("Новых публикаций:", len(new_posts))

    for post in new_posts:
        if publish(post):
            seen.add(post["id"])
            save_seen(seen)
            print("Опубликовано:", post["id"])
        else:
            print("Не опубликовано, повторим при следующей проверке:",
                  post["id"])

        time.sleep(2)

    save_seen(seen)
    print("Проверка завершена.")


if __name__ == "__main__":
    main()