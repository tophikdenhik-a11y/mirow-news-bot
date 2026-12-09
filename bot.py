import os
import re
import sys
import json
import time
import html
from urllib.parse import urlparse

import feedparser
import requests
from deep_translator import GoogleTranslator

# ============ НАСТРОЙКИ ============
MAX_POSTS_PER_RUN = 8       # максимум постов за один запуск
FIRST_RUN_POSTS = 3         # сколько постов в самый первый запуск (остальное считается старым)
PAUSE_SECONDS = 3           # пауза между постами (защита от лимитов Telegram)
SUMMARY_MAX_CHARS = 600     # длина описания новости
KEYWORDS = []               # пример: ["fed", "inflation", "oil"]; пусто = все новости
GLOSSARY = {                # исправления машинного перевода
    "Федеральная резервная система": "ФРС",
    "Федеральная резервная служба": "ФРС",
    "Федеральный резерв": "ФРС",
    "Федеральный комитет по открытым рынкам": "FOMC",
}
# ===================================

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHANNEL_ID = os.environ.get("CHANNEL_ID", "").strip()
STATE_FILE = "posted.json"
SOURCES_FILE = "sources.txt"
USER_AGENT = "Mozilla/5.0 (compatible; NewsBot/1.0)"


def load_sources():
    urls = []
    if not os.path.exists(SOURCES_FILE):
        return urls
    with open(SOURCES_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                urls.append(line)
    return urls


def load_state():
    if not os.path.exists(STATE_FILE):
        return None
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_state(seen_list):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(seen_list[-10000:], f, ensure_ascii=False)


def clean(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def trim(text, limit):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    pos = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if pos > limit // 2:
        return cut[: pos + 1]
    return cut.rstrip() + "…"


def is_russian(text):
    letters = re.findall(r"[A-Za-zА-Яа-яЁё]", text)
    if not letters:
        return True
    cyr = re.findall(r"[А-Яа-яЁё]", text)
    return len(cyr) / len(letters) > 0.5


def translate(text):
    if not text or is_russian(text):
        return text
    for _ in range(3):
        try:
            result = GoogleTranslator(source="auto", target="ru").translate(text)
            if result:
                for wrong, right in GLOSSARY.items():
                    result = result.replace(wrong, right)
                return result
        except Exception as e:
            print(f"translate error: {e}")
            time.sleep(2)
    return text  # не вышло перевести, постим как есть


def esc(text):
    return html.escape(text, quote=True)


def fetch_entries(url):
    result = []
    feed = feedparser.parse(url, agent=USER_AGENT)
    if feed.bozo and not feed.entries:
        print(f"Не удалось прочитать: {url}")
        return result
    source = clean(feed.feed.get("title", "")) or urlparse(url).netloc
    source = trim(source, 40)
    for e in feed.entries:
        link = e.get("link")
        title = clean(e.get("title", ""))
        if not link or not title:
            continue
        summary = clean(e.get("summary") or e.get("description") or "")
        ts_struct = e.get("published_parsed") or e.get("updated_parsed")
        ts = time.mktime(ts_struct) if ts_struct else time.time()
        result.append(
            {"id": link, "title": title, "summary": summary, "source": source, "link": link, "ts": ts}
        )
    return result


def passes_filter(entry):
    if not KEYWORDS:
        return True
    haystack = (entry["title"] + " " + entry["summary"]).lower()
    return any(k.lower() in haystack for k in KEYWORDS)


def send(entry):
    title = translate(entry["title"])
    summary = trim(entry["summary"], SUMMARY_MAX_CHARS)
    summary = translate(summary) if summary else ""
    if summary.strip().lower() == title.strip().lower():
        summary = ""

    parts = [f"<b>{esc(title)}</b>"]
    if summary:
        parts.append(esc(summary))
    parts.append(f'<a href="{esc(entry["link"])}">Источник: {esc(entry["source"])}</a>')
    text = "\n\n".join(parts)

    for _ in range(3):
        r = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={"chat_id": CHANNEL_ID, "text": text, "parse_mode": "HTML"},
            timeout=30,
        )
        if r.status_code == 200:
            return True
        if r.status_code == 429:
            wait = r.json().get("parameters", {}).get("retry_after", 10)
            time.sleep(wait + 1)
            continue
        print(f"Telegram error {r.status_code}: {r.text[:200]}")
        return False
    return False


def main():
    if not BOT_TOKEN or not CHANNEL_ID:
        print("Не заданы секреты BOT_TOKEN и CHANNEL_ID")
        sys.exit(1)

    sources = load_sources()
    if not sources:
        print("В sources.txt нет источников")
        return

    state = load_state()
    first_run = state is None
    seen_list = state or []
    seen = set(seen_list)

    entries = {}
    for url in sources:
        try:
            for e in fetch_entries(url):
                entries.setdefault(e["id"], e)
        except Exception as ex:
            print(f"Ошибка источника {url}: {ex}")

    fresh = [e for e in entries.values() if e["id"] not in seen]
    candidates = sorted([e for e in fresh if passes_filter(e)], key=lambda x: x["ts"], reverse=True)
    limit = FIRST_RUN_POSTS if first_run else MAX_POSTS_PER_RUN
    to_post = candidates[:limit]

    failed = set()
    for entry in reversed(to_post):  # публикуем от старых к новым
        if send(entry):
            print(f"Опубликовано: {entry['title'][:80]}")
        else:
            failed.add(entry["id"])
        time.sleep(PAUSE_SECONDS)

    for e in fresh:
        if e["id"] not in failed:
            seen_list.append(e["id"])
    save_state(seen_list)
    print(f"Готово. Опубликовано: {len(to_post) - len(failed)}, новых найдено: {len(fresh)}")


if __name__ == "__main__":
    main()
