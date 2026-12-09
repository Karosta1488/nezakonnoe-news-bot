import os
import re
import json
import time
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

CHANNEL = "@nezaconnoe"
MODEL = "gemini-2.5-flash"
SEEN_FILE = "seen.json"

FEED = "https://news.google.com/rss/search?q=site%3Aklops.ru&hl=ru&gl=RU&ceid=RU:ru"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
}

s = requests.Session()
s.headers.update(HEADERS)


def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False, indent=2)


def get_articles():
    print("Получаем новости Клопс через Google News RSS...")
    r = s.get(FEED, timeout=30)
    r.raise_for_status()

    soup = BeautifulSoup(r.content, "xml")
    items = soup.find_all("item")
    result = {}

    print("Записей в ленте:", len(items))

    for item in items[:40]:
        link = item.find("link")
        title = item.find("title")

        if not link or not title:
            continue

        google_url = link.get_text(strip=True)
        headline = title.get_text(" ", strip=True)

        try:
            page = s.get(
                google_url,
                timeout=25,
                allow_redirects=True
            )
            final_url = page.url
            host = urlparse(final_url).netloc.lower()

            if host not in ("klops.ru", "www.klops.ru"):
                continue

            final_url = final_url.split("?")[0].split("#")[0]
            result[final_url] = headline
            print("Найдена:", headline)

        except Exception as e:
            print("Не удалось открыть ссылку:", str(e)[:200])

    print("Новостей Клопс найдено:", len(result))
    return list(result.items())


def extract_article(url):
    r = s.get(url, timeout=35)
    r.raise_for_status()

    soup = BeautifulSoup(r.text, "html.parser")

    title = ""
    description = ""

    tag = soup.select_one('meta[property="og:title"]')
    if tag:
        title = tag.get("content", "")

    if not title and soup.h1:
        title = soup.h1.get_text(" ", strip=True)

    tag = soup.select_one('meta[property="og:description"]')
    if tag:
        description = tag.get("content", "")

    for x in soup.select(
        "script,style,nav,footer,header,aside,form,iframe"
    ):
        x.decompose()

    body = ""

    for selector in [
        '[itemprop="articleBody"]',
        "article",
        "main"
    ]:
        el = soup.select_one(selector)
        if el:
            candidate = el.get_text("\n", strip=True)
            if len(candidate) > len(body):
                body = candidate

    body = re.sub(r"https?://\S+", "", body)
    body = re.sub(r"www\.\S+", "", body)
    body = re.sub(r"@[A-Za-z0-9_]+", "", body)
    body = re.sub(r"\n{3,}", "\n\n", body)

    return {
        "title": title,
        "description": description,
        "body": body[:16000]
    }


def rewrite(article):
    prompt = f"""
Ты профессиональный редактор новостного Telegram-канала.

Напиши полноценную самостоятельную новость на русском языке.

Требования:
- Не сухой краткий пересказ.
- Сохрани важные факты, даты, имена, цифры и подробности.
- Объясни, что произошло и что известно.
- Пиши грамотно, живо и понятно.
- Не копируй предложения оригинала.
- Ничего не выдумывай.
- Не выдавай предположения за факты.
- Не добавляй ссылки, адреса сайтов и чужие аккаунты.
- Не упоминай источник.
- Не добавляй рекламу и призывы подписаться.

Не публикуй рекламу, гороскопы, рецепты, афиши,
конкурсы, опросы и развлекательные подборки.
Если материал не новость — ответь только SKIP.

Формат:
Точный выразительный заголовок.
Затем 2–5 полноценных абзацев.
Ориентир 700–1200 знаков.
Если деталей много, можно больше.

ЗАГОЛОВОК:
{article["title"]}

ОПИСАНИЕ:
{article["description"]}

ТЕКСТ:
{article["body"]}
"""

    url = (
        "https://generativelanguage.googleapis.com/"
        f"v1beta/models/{MODEL}:generateContent"
    )

    r = requests.post(
        url,
        params={"key": GEMINI_API_KEY},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.35,
                "maxOutputTokens": 1800
            }
        },
        timeout=100
    )

    if not r.ok:
        raise RuntimeError(
            f"Gemini HTTP {r.status_code}: {r.text[:500]}"
        )

    data = r.json()
    candidates = data.get("candidates", [])

    if not candidates:
        raise RuntimeError("Gemini не вернул ответ")

    parts = candidates[0].get("content", {}).get("parts", [])
    text = "\n".join(p.get("text", "") for p in parts).strip()

    if not text:
        raise RuntimeError("Пустой ответ Gemini")

    if text.upper().startswith("SKIP"):
        return None

    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"www\.\S+", "", text)
    text = re.sub(r"@[A-Za-z0-9_]+", "", text)

    return text.strip()


def send_telegram(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    while text:
        part = text[:4000]

        if len(text) > 4000:
            cut = part.rfind("\n")
            if cut > 1000:
                part = part[:cut]

        r = requests.post(
            url,
            json={
                "chat_id": CHANNEL,
                "text": part,
                "disable_web_page_preview": True
            },
            timeout=40
        )

        r.raise_for_status()

        if not r.json().get("ok"):
            raise RuntimeError("Telegram не принял сообщение")

        text = text[len(part):].strip()


def main():
    print("=== ЗАПУСК БОТА КЛОПС ===")

    seen = load_seen()
    articles = get_articles()

    if not articles:
        print("Новостей не найдено. История не изменена.")
        return

    if "initialized" not in seen:
        for url, title in articles:
            seen.add(url)

        seen.add("initialized")
        save_seen(seen)

        print("Первичная настройка завершена.")
        print("Старые новости пропущены.")
        return

    new_items = [
        (url, title)
        for url, title in articles
        if url not in seen
    ]

    print("Новых публикаций:", len(new_items))

    for url, headline in reversed(new_items):
        try:
            print("Обрабатываем:", headline)

            article = extract_article(url)

            if len(article["body"]) < 150:
                print("Недостаточно текста, пропускаем.")
                continue

            result = rewrite(article)

            if not result:
                seen.add(url)
                save_seen(seen)
                print("Не подходит для публикации.")
                continue

            send_telegram(result)

            seen.add(url)
            save_seen(seen)

            print("ОПУБЛИКОВАНО:", headline)
            time.sleep(2)

        except Exception as e:
            print("Ошибка:", str(e)[:500])

    print("=== ПРОВЕРКА ЗАВЕРШЕНА ===")


if __name__ == "__main__":
    main()