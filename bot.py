
import os
import re
import json
import time
import requests

from bs4 import BeautifulSoup
from urllib.parse import urljoin

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@nezaconnoe"

SOURCES = ["rhymesplus", "rhymestg"]
SEEN_FILE = "seen.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 Chrome/120.0 Safari/537.36"
}

API = f"https://api.telegram.org/bot{TOKEN}"


def clean_text(text):
    text = text or ""

    patterns = [
        r"(?i)\bhttps?://\S+",
        r"(?i)\bwww\.\S+",
        r"(?i)\b(?:t\.me|telegram\.me)/\S+",
        r"(?<![\w])@[A-Za-z0-9_]{3,}",
        r"(?i)\b[a-z0-9][a-z0-9.-]*\.(?:com|ru|net|org|io|me|рф)(?:/\S*)?",
    ]

    for pattern in patterns:
        text = re.sub(pattern, "", text)

    text = re.sub(
        r"(?i)Рифмы\s*(?:и|&)\s*Панчи",
        "",
        text
    )

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)

    return text.strip(" \n\t|—–-")


def is_ad_or_service_post(text):
    value = (text or "").lower()

    blocked_phrases = [
        "channel created",
        "нажми на ссылку",
        "подпишись на канал",
        "подпишитесь на канал",
        "сетка наших каналов",
        "наши каналы",
        "нужна реклама",
        "купить рекламу",
        "реклама в канале",
        "для сотрудничества",
        "по вопросам рекламы",
        "прайс на рекламу",
        "стоимость рекламы",
        "рекламное размещение",
        "переходи в наш канал",
        "вступай в нашу группу",
        "подписывайся на нас",
    ]

    return any(phrase in value for phrase in blocked_phrases)


def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return set(data) if isinstance(data, list) else set()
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
        match = re.search(r"""url\(['"]?(.*?)['"]?\)""", style)

        if match:
            url = urljoin("https://t.me", match.group(1))
            if url not in urls:
                urls.append(url)

    return urls


def read_posts(source):
    source_url = f"https://t.me/s/{source}"

    response = requests.get(
        source_url,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    posts = []

    for wrapper in soup.select(".tgme_widget_message_wrap"):
        message = wrapper.select_one(".tgme_widget_message")

        if not message:
            continue

        telegram_id = get_post_id(message)

        if not telegram_id:
            continue

        text_element = message.select_one(
            ".tgme_widget_message_text"
        )

        text = ""

        if text_element:
            text = text_element.get_text("\n", strip=True)

        text = clean_text(text)

        video_url = get_video_url(message)
        photo_urls = get_photo_urls(message)

        video_marker = message.select_one(
            ".tgme_widget_message_video, "
            ".tgme_widget_message_video_player"
        )

        if video_marker and not video_url:
            print("Видео недоступно:", source, telegram_id)
            continue

        posts.append({
            "id": f"{source}:{telegram_id}",
            "telegram_id": int(telegram_id),
            "source": source,
            "text": text,
            "video": video_url,
            "photos": photo_urls
        })

    return sorted(posts, key=lambda post: post["telegram_id"])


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
        raise ValueError("Файл слишком большой")

    return response.content, response.headers.get(
        "Content-Type",
        "application/octet-stream"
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
                return send_text(text[1024:])

            return True

        if photo_urls:
            if not send_photo_group(photo_urls, text):
                return False

            if len(text) > 1024:
                return send_text(text[1024:])

            return True

        return send_text(text)

    except Exception as error:
        print("Ошибка публикации:", post["id"], error)
        return False


def main():
    seen = load_seen()
    all_posts = []

    print("Проверяем два источника...")

    for source in SOURCES:
        try:
            posts = read_posts(source)
            print(source, "- найдено публикаций:", len(posts))
            all_posts.extend(posts)
        except Exception as error:
            print("Ошибка чтения", source, ":", error)

    if not all_posts:
        print("Публикаций не получено.")
        return

    # Первый запуск новой версии: запоминаем старые публикации,
    # чтобы не пересылать историю повторно.
    if not any(":" in item for item in seen):
        for post in all_posts:
            seen.add(post["id"])

        save_seen(seen)
        print("Первичная настройка завершена.")
        print("Существующие публикации запомнены.")
        print("Новые новости начнут отправляться со следующей проверки.")
        return

    new_posts = [
        post for post in all_posts
        if post["id"] not in seen
    ]

    new_posts.sort(
        key=lambda post: post["telegram_id"]
    )

    print("Новых публикаций:", len(new_posts))

    for post in new_posts:
        if is_ad_or_service_post(post["text"]):
            seen.add(post["id"])
            print("Пропущена реклама:", post["id"])
            continue

        if not post["text"] and not post["video"] and not post["photos"]:
            seen.add(post["id"])
            print("Пропущена пустая публикация:", post["id"])
            continue

        if publish(post):
            seen.add(post["id"])
            save_seen(seen)
            print("Опубликовано:", post["id"])
        else:
            print("Ошибка публикации:", post["id"])

        time.sleep(2)

    save_seen(seen)
    print("Проверка завершена.")


if __name__ == "__main__":
    main()
