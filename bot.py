import os
import re
import json
import time
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse, urldefrag

# =========================
# НАСТРОЙКИ
# =========================

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

CHANNEL = "@nezaconnoe"
SITE = "https://klops.ru"
FEED = "https://klops.ru/feed"

SEEN_FILE = "seen.json"
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/rss+xml,application/xml,*/*"
}

session = requests.Session()
session.headers.update(HEADERS)


# =========================
# ИСТОРИЯ ПУБЛИКАЦИЙ
# =========================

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
    with open(SEEN_FILE, "w", encoding="utf-8") as file:
        json.dump(
            sorted(seen),
            file,
            ensure_ascii=False,
            indent=2
        )


# =========================
# ОЧИСТКА ССЫЛОК
# =========================

def clean_url(url, base=SITE):
    url = urljoin(base, url.strip())
    url, _ = urldefrag(url)

    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        return None

    if parsed.netloc.lower() not in ("klops.ru", "www.klops.ru"):
        return None

    path = parsed.path.strip("/")

    if not path:
        return None

    excluded = (
        "feed",
        "search",
        "login",
        "register",
        "about",
        "contacts",
        "privacy",
        "terms"
    )

    if path.lower() in excluded:
        return None

    if re.search(
        r"/(tag|tags|category|author|search|page|afisha)/",
        "/" + path + "/",
        re.I
    ):
        return None

    return "https://klops.ru/" + path


# =========================
# ЧТЕНИЕ RSS И HTML
# =========================

def get_feed_articles():
    articles = {}

    pages = [
        FEED,
        SITE + "/"
    ]

    for page_url in pages:
        try:
            print("Загружаем:", page_url)

            response = session.get(
                page_url,
                timeout=35
            )

            response.raise_for_status()

            print(
                "HTTP:",
                response.status_code,
                "Тип:",
                response.headers.get("Content-Type", "")
            )

            content = response.text

            # Сначала пробуем прочитать RSS/XML
            try:
                xml = BeautifulSoup(content, "xml")

                entries = xml.find_all(["item", "entry"])

                for entry in entries:
                    title_tag = entry.find("title")
                    link_tag = entry.find("link")

                    title = ""

                    if title_tag:
                        title = title_tag.get_text(
                            " ",
                            strip=True
                        )

                    link = ""

                    if link_tag:
                        link = (
                            link_tag.get("href")
                            or link_tag.get_text(strip=True)
                        )

                    if not link:
                        continue

                    url = clean_url(link, page_url)

                    if url and len(title) >= 15:
                        articles[url] = title

                if entries:
                    print(
                        "Материалов в RSS/XML:",
                        len(entries)
                    )

            except Exception as error:
                print("Ошибка разбора XML:", error)

            # Дополнительно ищем ссылки в HTML
            soup = BeautifulSoup(
                content,
                "html.parser"
            )

            for link in soup.select("a[href]"):
                title = re.sub(
                    r"\s+",
                    " ",
                    link.get_text(" ", strip=True)
                ).strip()

                if len(title) < 20:
                    continue

                url = clean_url(
                    link.get("href", ""),
                    page_url
                )

                if url:
                    articles[url] = title

            print(
                "Всего найдено после проверки:",
                len(articles)
            )

        except Exception as error:
            print(
                "Ошибка загрузки",
                page_url,
                error
            )

    result = list(articles.items())

    # Не обрабатываем бесконечное количество ссылок
    result = result[:60]

    print("ИТОГО материалов:", len(result))

    return result


# =========================
# ИЗВЛЕЧЕНИЕ ТЕКСТА НОВОСТИ
# =========================

def extract_article(url):
    response = session.get(
        url,
        timeout=40
    )

    response.raise_for_status()

    soup = BeautifulSoup(
        response.text,
        "html.parser"
    )

    title = ""
    description = ""
    body = ""

    # Заголовок
    for selector in [
        'meta[property="og:title"]',
        'meta[name="twitter:title"]'
    ]:
        tag = soup.select_one(selector)

        if tag and tag.get("content"):
            title = tag["content"].strip()
            break

    if not title:
        tag = soup.find("h1")

        if tag:
            title = tag.get_text(" ", strip=True)

    # Описание
    for selector in [
        'meta[property="og:description"]',
        'meta[name="description"]'
    ]:
        tag = soup.select_one(selector)

        if tag and tag.get("content"):
            description = tag["content"].strip()
            break

    # Удаляем ненужные элементы
    for tag in soup.select(
        "script, style, nav, footer, header, "
        "aside, form, iframe, "
        ".comments, .share, .social, "
        ".advertisement, .ads"
    ):
        tag.decompose()

    # Ищем основной текст
    selectors = [
        '[itemprop="articleBody"]',
        ".article__text",
        ".article-body",
        ".article-content",
        ".news-detail__text",
        ".content__text",
        "article",
        "main"
    ]

    for selector in selectors:
        element = soup.select_one(selector)

        if element:
            candidate = element.get_text(
                "\n",
                strip=True
            )

            if len(candidate) > len(body):
                body = candidate

    # Запасной вариант
    if len(body) < 150:
        body = soup.get_text(
            "\n",
            strip=True
        )

    # Убираем ссылки и лишние символы
    body = re.sub(
        r"https?://\S+",
        "",
        body
    )

    body = re.sub(
        r"www\.\S+",
        "",
        body
    )

    body = re.sub(
        r"@[A-Za-z0-9_]+",
        "",
        body
    )

    body = re.sub(
        r"\n\s*\n\s*\n+",
        "\n\n",
        body
    )

    body = re.sub(
        r"[ \t]+",
        " ",
        body
    ).strip()

    return {
        "title": title,
        "description": description,
        "body": body[:16000]
    }


# =========================
# ПЕРЕСКАЗ ЧЕРЕЗ GEMINI
# =========================

def rewrite_with_gemini(article):

    prompt = f"""
Ты — профессиональный редактор новостного Telegram-канала.

Твоя задача — написать качественную самостоятельную
новость на русском языке по исходному материалу.

ВАЖНО:

1. Не делай короткий сухой пересказ.
2. Сохрани важные подробности, факты, даты,
имена, цифры и обстоятельства.
3. Объясни, что произошло и что известно на данный момент.
4. Пиши естественно, грамотно и интересно.
5. Не копируй предложения из оригинала.
6. Не придумывай факты, мотивы, причины и последствия.
7. Не выдавай предположения за подтверждённые сведения.
8. Если информация предварительная — укажи это.
9. Не добавляй ссылки, адреса сайтов и чужие аккаунты.
10. Не упоминай источник публикации.
11. Не добавляй рекламу и призывы подписаться.

Не публикуй:
- рекламу;
- гороскопы;
- рецепты;
- афиши;
- конкурсы;
- опросы;
- развлекательные подборки;
- материалы, которые не являются новостями.

Если материал не подходит, ответь строго:
SKIP

ФОРМАТ НОВОСТИ:

Сначала выразительный, но точный заголовок.

Затем 2–5 полноценных абзацев.

Ориентир — 700–1200 знаков.
Если в исходнике много важных деталей,
можно написать немного больше.

Текст должен быть содержательным,
понятным и хорошо сформулированным.

Не добавляй вступления от себя.
Сразу выдавай готовую новость.

ЗАГОЛОВОК:
{article["title"]}

ОПИСАНИЕ:
{article["description"]}

ИСХОДНЫЙ ТЕКСТ:
{article["body"]}
"""

    api_url = (
        "https://generativelanguage.googleapis.com/"
        "v1beta/models/"
        + MODEL
        + ":generateContent"
    )

    response = requests.post(
        api_url,
        params={"key": GEMINI_API_KEY},
        json={
            "contents": [
                {
                    "parts": [
                        {"text": prompt}
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.35,
                "maxOutputTokens": 1800
            }
        },
        timeout=100
    )

    if not response.ok:
        raise RuntimeError(
            "Ошибка Gemini "
            + str(response.status_code)
            + ": "
            + response.text[:1000]
        )

    data = response.json()

    candidates = data.get("candidates", [])

    if not candidates:
        raise RuntimeError(
            "Gemini не вернул готовый текст: "
            + str(data)[:1000]
        )

    parts = (
        candidates[0]
        .get("content", {})
        .get("parts", [])
    )

    result = "\n".join(
        part.get("text", "")
        for part in parts
    ).strip()

    if not result:
        raise RuntimeError(
            "Gemini вернул пустой ответ"
        )

    if result.upper().startswith("SKIP"):
        return None

    result = re.sub(
        r"https?://\S+",
        "",
        result
    )

    result = re.sub(
        r"www\.\S+",
        "",
        result
    )

    result = re.sub(
        r"@[A-Za-z0-9_]+",
        "",
        result
    )

    return result.strip()


# =========================
# ПУБЛИКАЦИЯ В TELEGRAM
# =========================

def send_telegram(text):
    api_url = (
        "https://api.telegram.org/bot"
        + BOT_TOKEN
        + "/sendMessage"
    )

    # Telegram ограничивает сообщение 4096 символами
    chunks = []

    while len(text) > 4000:
        cut = text.rfind("\n", 0, 4000)

        if cut < 1000:
            cut = 4000

        chunks.append(text[:cut].strip())
        text = text[cut:].strip()

    if text:
        chunks.append(text)

    for chunk in chunks:
        response = requests.post(
            api_url,
            json={
                "chat_id": CHANNEL,
                "text": chunk,
                "disable_web_page_preview": True
            },
            timeout=40
        )

        response.raise_for_status()

        result = response.json()

        if not result.get("ok"):
            raise RuntimeError(
                "Telegram не принял сообщение: "
                + str(result)
            )


# =========================
# ОСНОВНАЯ ПРОВЕРКА
# =========================

def main():

    seen = load_seen()

    print("=" * 45)
    print("ЗАПУСК НОВОСТНОГО БОТА")
    print("Источник:", SITE)
    print("Канал:", CHANNEL)
    print("=" * 45)

    articles = get_feed_articles()

    if not articles:
        print(
            "ОШИБКА: не удалось найти материалы. "
            "История не изменена."
        )
        return

    print("Найдено материалов:", len(articles))

    # Первый успешный запуск:
    # запоминаем старые новости, чтобы не публиковать архив
    if "klops-initialized" not in seen:

        for url, title in articles:
            seen.add(url)

        seen.add("klops-initialized")
        save_seen(seen)

        print("Первичная настройка завершена.")
        print("Старые новости запомнены.")
        print("Ожидаем новые публикации.")
        return

    new_articles = [
        (url, title)
        for url, title in articles
        if url not in seen
    ]

    print("Новых материалов:", len(new_articles))

    if not new_articles:
        print("Новых новостей пока нет.")
        return

    # Сначала публикуем более старые из новых,
    # чтобы сохранить порядок выхода
    for url, title in reversed(new_articles):

        try:
            print("-" * 40)
            print("Обрабатываем:", title)
            print("Ссылка:", url)

            article = extract_article(url)

            if len(article["body"]) < 150:
                print(
                    "Текст слишком короткий. "
                    "Попробуем прочитать позже."
                )
                continue

            rewritten = rewrite_with_gemini(article)

            if not rewritten:
                print("Материал не подходит для канала.")

                seen.add(url)
                save_seen(seen)
                continue

            send_telegram(rewritten)

            # Записываем новость только после успешной отправки
            seen.add(url)
            save_seen(seen)

            print("УСПЕШНО ОПУБЛИКОВАНО:", title)

            time.sleep(2)

        except Exception as error:
            print("ОШИБКА:", url)
            print(str(error))
            print("Материал не отмечен как опубликованный.")

    print("=" * 45)
    print("ПРОВЕРКА ЗАВЕРШЕНА")
    print("=" * 45)


if __name__ == "__main__":
    main()