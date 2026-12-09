import os
import re
import json
import time
import hashlib
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

CHANNEL = "@nezaconnoe"
SITE = "https://klops.ru"
FEED = "https://klops.ru/feed"
SEEN_FILE = "seen.json"
MODEL = "gemini-3.1-flash-lite"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
}

session = requests.Session()
session.headers.update(HEADERS)

def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return set(str(x) for x in data)
            if isinstance(data, dict):
                return set(str(x) for x in data.get("seen", []))
    except (OSError, ValueError):
        pass
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False)

def get_feed_articles():
    response = session.get(FEED, timeout=40)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    articles = {}
    for link in soup.select("a[href]"):
        href = urljoin(SITE, link.get("href", ""))
        title = link.get_text(" ", strip=True)

        parsed = urlparse(href)
        if parsed.netloc not in ("klops.ru", "www.klops.ru"):
            continue

        path = parsed.path.strip("/")
        if not path or path in ("feed", "search"):
            continue

        if len(title) < 15:
            continue

        if re.search(
            r"/(tag|tags|category|author|search|page)/",
            parsed.path,
            re.I
        ):
            continue

        clean_url = f"https://klops.ru/{path}"
        articles[clean_url] = title

    return list(articles.items())

def extract_article(url):
    response = session.get(url, timeout=40)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    for tag in soup.select(
        "script, style, nav, footer, header, aside, "
        ".share, .social, .comments, .advertisement"
    ):
        tag.decompose()

    title = ""
    meta_title = soup.select_one('meta[property="og:title"]')
    if meta_title:
        title = meta_title.get("content", "").strip()

    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)

    description = ""
    meta_description = soup.select_one(
        'meta[property="og:description"]'
    )
    if not meta_description:
        meta_description = soup.select_one(
            'meta[name="description"]'
        )
    if meta_description:
        description = meta_description.get("content", "").strip()

    body = ""

    selectors = [
        '[itemprop="articleBody"]',
        "article",
        ".article__text",
        ".article-body",
        ".article-content",
        ".news-detail__text",
        ".content__text",
        "main"
    ]

    for selector in selectors:
        element = soup.select_one(selector)
        if element:
            candidate = element.get_text("\n", strip=True)
            if len(candidate) > len(body):
                body = candidate

    if len(body) < 150:
        body = soup.get_text("\n", strip=True)

    body = re.sub(r"https?://\S+", "", body)
    body = re.sub(r"www\.\S+", "", body)
    body = re.sub(r"@[A-Za-z0-9_]+", "", body)
    body = re.sub(r"\n\s*\n\s*\n+", "\n\n", body)
    body = re.sub(r"[ \t]+", " ", body).strip()

    body = body[:14000]

    return {
        "title": title,
        "description": description,
        "body": body
    }

def rewrite_with_gemini(article):
    prompt = f"""
Ты — редактор самостоятельного новостного Telegram-издания.

Подготовь полноценную авторскую новость на русском языке
на основе предоставленного материала.

ЗАДАЧА:
- Сохрани все важные факты, даты, места, имена и цифры.
- Сделай текст заметно короче оригинала, но не превращай его
  в сухую короткую сводку.
- Объясни, что произошло, что известно на данный момент
  и к каким последствиям это может привести, если это
  подтверждается исходным материалом.
- Используй грамотный, ясный, живой новостной язык.
- Напиши новый текст своими словами, не копируй предложения
  из исходной публикации.
- Не придумывай факты, причины, мотивы и выводы.
- Если информация предварительная, прямо укажи это.
- Не добавляй ссылки, адреса сайтов, названия чужих каналов,
  рекламные призывы и хештеги.
- Не используй фразы «по данным Клопс» и «как сообщает сайт».
- Не превращай предположения в установленные факты.
- Не публикуй гороскопы, рецепты, рекламу, афиши,
  конкурсы, опросы и развлекательные материалы.
  Если материал не является значимой новостью,
  ответь строго: SKIP.

ФОРМАТ:
Заголовок — короткий, точный и выразительный.

Затем 2–5 содержательных абзацев.
Обычно 700–1200 знаков, но важные подробности
необходимо сохранить.

В конце при необходимости добавь отдельный абзац
«Главное:» с самым важным выводом.
Не добавляй этот блок искусственно, если вывод не нужен.

ЗАГОЛОВОК:
{article["title"]}

КРАТКОЕ ОПИСАНИЕ:
{article["description"]}

ТЕКСТ ИСТОЧНИКА:
{article["body"]}
"""

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + MODEL
        + ":generateContent"
    )

    response = requests.post(
        url,
        params={"key": GEMINI_API_KEY},
        json={
            "contents": [{
                "parts": [{"text": prompt}]
            }],
            "generationConfig": {
                "temperature": 0.35,
                "maxOutputTokens": 1200
            }
        },
        timeout=90
    )

    response.raise_for_status()
    data = response.json()

    text = data["candidates"][0]["content"]["parts"][0]["text"]
    text = text.strip()

    if text.upper().startswith("SKIP"):
        return None

    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"www\.\S+", "", text)
    text = re.sub(r"@[A-Za-z0-9_]+", "", text)

    return text.strip()

def send_telegram(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    chunks = []
    while len(text) > 4000:
        cut = text.rfind("\n", 0, 4000)
        if cut < 1000:
            cut = 4000
        chunks.append(text[:cut])
        text = text[cut:].strip()

    if text:
        chunks.append(text)

    for chunk in chunks:
        response = requests.post(
            url,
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
            raise RuntimeError(str(result))

def main():
    seen = load_seen()

    print("Проверяем ленту Клопс...")

    articles = get_feed_articles()
    print("Найдено материалов:", len(articles))

    if not articles:
        print("Лента не вернула публикаций.")
        return

    if "klops-initialized" not in seen:
        for url, title in articles:
            seen.add(url)

        seen.add("klops-initialized")
        save_seen(seen)

        print("Первичная настройка завершена.")
        print("Старые материалы запомнены.")
        print("Новые новости будут публиковаться автоматически.")
        return

    new_articles = [
        (url, title)
        for url, title in articles
        if url not in seen
    ]

    print("Новых материалов:", len(new_articles))

    for url, title in reversed(new_articles):
        try:
            print("Обрабатываем:", title)

            article = extract_article(url)

            if len(article["body"]) < 150:
                print("Недостаточно текста, попробуем позже.")
                continue

            rewritten = rewrite_with_gemini(article)

            if not rewritten:
                seen.add(url)
                save_seen(seen)
                print("Не подходит для публикации.")
                continue

            send_telegram(rewritten)

            seen.add(url)
            save_seen(seen)

            print("Опубликовано:", title)
            time.sleep(2)

        except Exception as error:
            print("Ошибка обработки:", url, error)

    print("Проверка завершена.")

if __name__ == "__main__":
    main()