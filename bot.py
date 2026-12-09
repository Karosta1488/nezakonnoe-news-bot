import os
import re
import json
import time
import hashlib
from datetime import datetime
from difflib import SequenceMatcher
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@nezaconnoe"
SOURCES = ["rhymesplus", "rhymestg"]
SEEN_FILE = "seen.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 Chrome/120.0 Safari/537.36"
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)
API = f"https://api.telegram.org/bot{TOKEN}"

AD_PATTERNS = [
    r"\bchannel created\b",
    r"нажми(?:те)? на ссылку",
    r"подпиш(?:ись|итесь)",
    r"сетка каналов",
    r"наши каналы",
    r"нужна реклама",
    r"купить рекламу",
    r"реклама в канале",
    r"для сотрудничества",
    r"по вопросам рекламы",
    r"прайс на рекламу",
    r"стоимость рекламы",
    r"рекламное размещение",
    r"переходи(?:те)? в наш канал",
    r"вступай(?:те)? в нашу группу",
    r"подписывайся на нас",
]

GIVEAWAY_PATTERNS = [
    r"\bконкурс\w*\b",
    r"\bрозыгрыш\w*\b",
    r"\bразыгрыва\w*\b",
    r"\bразыграем\b",
    r"\bgiveaway\b",
    r"\bпобедител\w*\b",
    r"\bучаствуй(?:те)?\b",
    r"\bусловия участия\b",
    r"\bитоги розыгрыша\b",
    r"\bполучи(?:те)? подарок\b",
    r"\bподарок за подписку\b",
    r"\bотметь(?:те)? друз\w*\b",
    r"\bрепостни(?:те)?\b",
    r"\bголосовани\w*\b",
    r"\bопрос дня\b",
]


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


def blocked_reason(text):
    value = (text or "").lower()

    for pattern in AD_PATTERNS:
        if re.search(pattern, value, re.I):
            return "реклама или служебный пост"

    for pattern in GIVEAWAY_PATTERNS:
        if re.search(pattern, value, re.I):
            return "конкурс, розыгрыш или опрос"

    return None


def normalize_text(text):
    value = (text or "").lower()
    value = re.sub(
        r"https?://\S+|www\.\S+|t\.me/\S+|@[a-z0-9_]+",
        " ",
        value
    )
    value = re.sub(r"[^a-zа-яё0-9]+", " ", value, flags=re.I)
    return re.sub(r"\s+", " ", value).strip()


def fingerprint(text):
    value = normalize_text(text)

    if len(value) < 35:
        return None

    digest = hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()

    return "fp:" + digest


def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

            if isinstance(data, list):
                return set(str(x) for x in data)

            if isinstance(data, dict):
                return set(str(x) for x in data.get("seen", []))

    except (OSError, ValueError):
        pass

    return set()


def save_seen(seen):
    values = sorted(seen)

    if len(values) > 8000:
        values = values[-8000:]

    with open(SEEN_FILE, "w", encoding="utf-8") as file:
        json.dump(values, file, ensure_ascii=False)


def get_post_id(message):
    value = message.get("data-post", "")
    return value.split("/")[-1] if "/" in value else ""


def get_post_time(message, telegram_id):
    node = message.select_one(
        ".tgme_widget_message_date time"
    )

    if node and node.get("datetime"):
        try:
            return datetime.fromisoformat(
                node["datetime"].replace("Z", "+00:00")
            ).timestamp()
        except ValueError:
            pass

    return float(telegram_id)


def get_video_url(message):
    video = message.select_one("video")

    if not video:
        return None

    url = video.get("src") or video.get("data-src")

    if not url:
        source = video.select_one("source")

        if source:
            url = source.get("src") or source.get("data-src")

    if url and not url.startswith("blob:"):
        return urljoin("https://t.me", url)

    return None


def get_photo_urls(message):
    urls = []

    for element in message.select(
        ".tgme_widget_message_photo_wrap"
    ):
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


def read_posts(source):
    response = SESSION.get(
        f"https://t.me/s/{source}",
        timeout=35
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    posts = []

    for wrapper in soup.select(
        ".tgme_widget_message_wrap"
    ):
        message = wrapper.select_one(
            ".tgme_widget_message"
        )

        if not message:
            continue

        telegram_id = get_post_id(message)

        if not telegram_id or not telegram_id.isdigit():
            continue

        text_element = message.select_one(
            ".tgme_widget_message_text"
        )

        raw_text = (
            text_element.get_text("\n", strip=True)
            if text_element else ""
        )

        posts.append({
            "id": f"{source}:{telegram_id}",
            "telegram_id": int(telegram_id),
            "source": source,
            "text": clean_text(raw_text),
            "video": get_video_url(message),
            "video_marker": bool(message.select_one(
                ".tgme_widget_message_video, "
                ".tgme_widget_message_video_player"
            )),
            "photos": get_photo_urls(message),
            "timestamp": get_post_time(message, telegram_id),
        })

    return sorted(
        posts,
        key=lambda post: post["timestamp"]
    )


def telegram_request(method, data=None, files=None):
    response = SESSION.post(
        f"{API}/{method}",
        data=data,
        files=files,
        timeout=120
    )

    try:
        result = response.json()
    except ValueError:
        print("Telegram вернул неверный ответ:", response.text[:300])
        return False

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
    response = SESSION.get(url, timeout=90)
    response.raise_for_status()

    if len(response.content) > 49 * 1024 * 1024:
        raise ValueError("Файл слишком большой")

    return (
        response.content,
        response.headers.get(
            "Content-Type",
            "application/octet-stream"
        )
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
                    "photo": (
                        "photo.jpg",
                        content,
                        content_type
                    )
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

    if not text and not post["video"] and not post["photos"]:
        return False

    if post["video"]:
        try:
            content, content_type = download_media(
                post["video"]
            )

            if telegram_request(
                "sendVideo",
                {
                    "chat_id": CHANNEL,
                    "caption": text[:1024]
                },
                {
                    "video": (
                        "video.mp4",
                        content,
                        content_type
                    )
                }
            ):
                if len(text) > 1024:
                    return send_text(text[1024:])

                return True

        except Exception as error:
            print(
                "Видео недоступно, пробую отправить текст:",
                post["id"],
                error
            )

    if post["photos"]:
        try:
            if send_photo_group(post["photos"], text):
                if len(text) > 1024:
                    return send_text(text[1024:])

                return True

        except Exception as error:
            print(
                "Фото недоступно, пробую отправить текст:",
                post["id"],
                error
            )

    if text:
        return send_text(text)

    print("Нет доступного текста или медиа:", post["id"])
    return False


def main():
    seen = load_seen()
    all_posts = []

    print("Проверяем два источника...")

    for source in SOURCES:
        try:
            posts = read_posts(source)

            print(
                source,
                "- найдено публикаций:",
                len(posts)
            )

            all_posts.extend(posts)

        except Exception as error:
            print("Ошибка чтения", source, ":", error)

    if not all_posts:
        print("Публикаций не получено.")
        return

    # Однократная настройка новой версии:
    # запоминаем текущую историю, не пересылая старые посты.
    if "dedup-v2-initialized" not in seen:
        for post in all_posts:
            seen.add(post["id"])

            fp = fingerprint(post["text"])

            if fp:
                seen.add(fp)

        seen.add("dedup-v2-initialized")
        save_seen(seen)

        print("Первичная настройка завершена.")
        print("Старые публикации запомнены.")
        print("Новые новости будут проверяться автоматически.")
        return

    # Восстанавливаем отпечатки уже известных публикаций.
    for post in all_posts:
        if post["id"] in seen:
            fp = fingerprint(post["text"])

            if fp:
                seen.add(fp)

    known_texts = [
        item[5:]
        for item in seen
        if item.startswith("txt:")
    ]

    new_posts = [
        post for post in all_posts
        if post["id"] not in seen
    ]

    new_posts.sort(
        key=lambda post: (
            post["timestamp"],
            post["source"],
            post["telegram_id"]
        )
    )

    print("Новых публикаций:", len(new_posts))

    for post in new_posts:
        text_value = normalize_text(post["text"])
        fp = fingerprint(post["text"])

        # Защита от одинаковых новостей из двух каналов.
        duplicate = bool(fp and fp in seen)

        if not duplicate and len(text_value) >= 60:
            for old_text in known_texts:
                if SequenceMatcher(
                    None,
                    text_value,
                    old_text
                ).ratio() >= 0.88:
                    duplicate = True
                    break

        if duplicate:
            seen.add(post["id"])
            print("ДУБЛЬ пропущен:", post["id"])
            continue

        reason = blocked_reason(post["text"])

        if reason:
            seen.add(post["id"])

            if fp:
                seen.add(fp)

            print(
                "ПРОПУСК:",
                reason,
                "|",
                post["id"]
            )
            continue

        if post["video_marker"] and not post["video"]:
            print(
                "Видео недоступно в превью:",
                post["id"],
                "- отправляю текст/фото, если доступны"
            )

        if publish(post):
            seen.add(post["id"])

            if fp:
                seen.add(fp)

            if len(text_value) >= 60:
                seen.add("txt:" + text_value[:1500])
                known_texts.append(text_value[:1500])
                known_texts = known_texts[-500:]

            save_seen(seen)

            print(
                "ОПУБЛИКОВАНО:",
                post["id"],
                "из",
                post["source"]
            )

        else:
            print(
                "Не удалось опубликовать:",
                post["id"],
                "- повторим при следующей проверке"
            )

        time.sleep(1)

    save_seen(seen)
    print("Проверка завершена.")


if __name__ == "__main__":
    main()