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

try:
    sys.stdout.reconfigure(line_buffering=True)  # логи видны сразу
except Exception:
    pass

# ============ НАСТРОЙКИ ============
MAX_POSTS_PER_RUN = 8       # максимум постов за один запуск
FIRST_RUN_POSTS = 3         # сколько постов в самый первый запуск
PAUSE_SECONDS = 3           # пауза между постами
SUMMARY_MAX_CHARS = 600     # длина описания новости
MAX_AGE_HOURS = 6           # новости старше этого не публикуются
RUN_TIME_BUDGET = 240       # максимум секунд работы за один запуск
FETCH_BUDGET = 100          # максимум секунд на чтение всех лент
FEED_TIMEOUT = (8, 15)      # ожидание соединения и ответа от сайта, секунд
KEYWORDS = []               # пример: ["fed", "inflation", "oil"]; пусто = все новости
ONLY_TRANSLATED = True      # не публиковать, если перевод не получился
SEND_PHOTOS = True          # прикладывать картинку из новости (если она есть в ленте)
SHOW_SOURCE = True          # строка «Источник: …» со ссылкой в конце поста
HASHTAGS_ON = True          # добавлять хэштеги по теме поста
MAX_TAGS = 3                # максимум хэштегов в посте

# Приписки для источников. Ключ: домен сайта источника, значение: текст приписки.
# Добавляйте свои строки по тому же образцу. Статус организаций меняется,
# сверяйтесь с реестрами Минюста России.
SOURCE_NOTES = {
    "meduza.io": "«Медуза» признана иноагентом и нежелательной организацией, её деятельность запрещена в РФ.",
    "dw.com": "Deutsche Welle признана иноагентом и нежелательной организацией, её деятельность запрещена в РФ.",
}

# Темы: (хэштег, шаблон поиска по тексту на русском и английском)
TOPIC_TAGS = [
    ("#нефть", r"\boil\b|\bcrude\b|\bbrent\b|\bwti\b|нефт|баррел"),
    ("#газ", r"\blng\b|natural gas|\bgas\b|\bспг\b|\bлнг\b|\bгаз(а|у|ом|е)?\b|газов"),
    ("#золото", r"\bgold\b|золот"),
    ("#акции", r"\bstocks?\b|wall street|s&p ?500|nasdaq|dow jones|акци[йяиюе]|мосбирж|фондов\w+ (рынок|бирж)"),
    ("#фрс", r"\bfed\b|federal reserve|\bfomc\b|powell|\bфрс\b|пауэлл|федеральн\w+ резерв"),
    ("#ставки", r"interest rates?|rate (cut|hike)s?|процентн\w+ ставк|ключев\w+ ставк|(повысил|снизил|сохранил)\w* ставк"),
    ("#цб", r"central bank|\becb\b|bank of (england|japan)|\bцб\b|центробанк|центральн\w+ банк|ключев\w+ ставк"),
    ("#инфляция", r"inflation|\bcpi\b|инфляц"),
    ("#валюта", r"\bdollar\b|\beuro\b|currenc|forex|\bрубл|доллар|\bевро\b|\bюан|курс валют"),
    ("#крипто", r"bitcoin|crypto|ethereum|\bbtc\b|биткоин|биткойн|крипт|эфириум"),
    ("#санкции", r"sanction|embargo|санкци|эмбарго"),
    ("#пошлины", r"tariff|trade war|пошлин|торгов\w+ войн"),
    ("#ии", r"artificial intelligence|\bai\b|chatgpt|openai|nvidia|нейросет|искусственн\w+ интеллект|нвидиа|нвидия"),
    ("#авто", r"\bcars?\b|automaker|electric vehicle|\bev\b|tesla|автомоб|электрокар|автопроизвод|тесла"),
    ("#недвижимость", r"real estate|mortgage|housing market|недвижим|ипотек"),
    ("#экономика", r"\bgdp\b|recession|economy|economic|\bввп\b|экономик|рецесси"),
    ("#дивиденды", r"dividend|дивиденд"),
    ("#энергетика", r"\bopec\b|electricity|power grid|energy|энерг|опек"),
    ("#технологии", r"\bapple\b|google|microsoft|samsung|semiconductor|\bchip|технолог|смартфон|чип|полупроводник"),
    ("#кибербезопасность", r"\bhack|cyber|ransomware|хакер|кибер|утечк\w+ данных"),
    ("#выборы", r"election|referendum|parliament|выбор(ы|ов|ах)\b|референдум|парламент"),
    ("#космос", r"\bnasa\b|spacex|космос|космическ|роскосмос"),
    ("#здоровье", r"vaccine|virus|\bhealth|вакцин|вирус|медицин|здравоохранен"),
    ("#спорт", r"football|olympic|\bfifa\b|\buefa\b|\bnba\b|\bnfl\b|футбол|олимпи|хоккей|теннис"),
    ("#происшествия", r"earthquake|flood|wildfire|explosion|землетрясени|наводнени|взрыв|крушени"),
]
# Страны и регионы
GEO_TAGS = [
    ("#сша", r"\bu\.s\.|united states|\bamerican?\b|white house|washington|trump|biden|\bсша\b|америк|трамп|байден|белый дом|белого дома"),
    ("#китай", r"\bchina\b|chinese|beijing|xi jinping|китай|пекин|си цзиньпин"),
    ("#россия", r"\brussia|moscow|kremlin|putin|росси|москв|кремл|путин"),
    ("#украина", r"ukrain|kyiv|zelensk|украин|киев|зеленск"),
    ("#европа", r"\beu\b|european union|\beurope|brussels|евросоюз|европ|брюссел"),
    ("#германия", r"german|berlin|германи|берлин|\bфрг\b"),
    ("#британия", r"britain|\buk\b|london|british|великобритани|лондон|британск"),
    ("#израиль", r"israel|\bgaza\b|hamas|израил|сектор_газа|хамас"),
    ("#ближнийвосток", r"middle east|\biran|\biraq|\bsyria|yemen|lebanon|ближн\w+ восток|\bиран|\bирак|\bсири|\bйемен|\bливан"),
    ("#япония", r"\bjapan|tokyo|япони|токио"),
    ("#индия", r"\bindia\b|\bindian\b|new delhi|\bинди[яиюей]\b|индийск|нью-дели"),
]
# Смайлики к хэштегам (можно менять и добавлять свои)
TAG_EMOJI = {
    "#нефть": "🛢", "#газ": "🔥", "#золото": "🥇", "#акции": "📈", "#фрс": "🏛", "#ставки": "📉",
    "#цб": "🏦", "#инфляция": "💸", "#валюта": "💱", "#крипто": "🪙", "#санкции": "🚫", "#пошлины": "🛃",
    "#ии": "🤖", "#авто": "🚗", "#недвижимость": "🏠", "#экономика": "📊", "#дивиденды": "💰",
    "#энергетика": "⚡", "#технологии": "💻", "#кибербезопасность": "⚠️", "#выборы": "🗳",
    "#космос": "🚀", "#здоровье": "🩺", "#спорт": "⚽", "#происшествия": "🚨",
    "#сша": "🇺🇸", "#китай": "🇨🇳", "#россия": "🇷🇺", "#украина": "🇺🇦", "#европа": "🇪🇺",
    "#германия": "🇩🇪", "#британия": "🇬🇧", "#израиль": "🇮🇱", "#ближнийвосток": "🌍",
    "#япония": "🇯🇵", "#индия": "🇮🇳",
}
TOPIC_RX = [(t, re.compile(p, re.I)) for t, p in TOPIC_TAGS]
GEO_RX = [(t, re.compile(p, re.I)) for t, p in GEO_TAGS]
GEMINI_MODEL = "gemini-3.5-flash-lite"
GLOSSARY = {                # исправления перевода
    "Федеральная резервная система": "ФРС",
    "Федеральная резервная служба": "ФРС",
    "Федеральный резерв": "ФРС",
    "Федеральный комитет по открытым рынкам": "FOMC",
}
# ===================================

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHANNEL_ID = os.environ.get("CHANNEL_ID", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
STATE_FILE = "posted.json"
SOURCES_FILE = "sources.txt"
USER_AGENT = "Mozilla/5.0 (compatible; NewsBot/1.0)"

START = time.time()
gemini_down = False   # включается при первой ошибке Gemini и действует до конца запуска
google_down = False


def load_sources():
    urls = []
    if not os.path.exists(SOURCES_FILE):
        return urls
    with open(SOURCES_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                url, _, label = line.partition(" | ")   # необязательно: «ссылка | Название»
                urls.append((url.strip(), label.strip() or None))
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


def apply_glossary(text):
    for wrong, right in GLOSSARY.items():
        text = text.replace(wrong, right)
    return text


def translate_gemini(title, summary):
    """Возвращает (заголовок, текст) или None. При ошибке лимита больше не пытается до конца запуска."""
    global gemini_down
    prompt = (
        "Переведи новость на русский язык для Telegram-канала о мировых событиях и рынках. "
        "Переводи точно, ничего не добавляй от себя, названия компаний и имена оставляй узнаваемыми. "
        "Названия стран, городов и регионов пиши с большой буквы (Россия, США, Китай, Европа). "
        "Ответ строго в формате:\n"
        "ЗАГОЛОВОК: <перевод заголовка>\n"
        "ТЕКСТ: <перевод текста, либо пусто, если текста нет>\n\n"
        f"Заголовок: {title}\nТекст: {summary}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    for attempt in range(2):
        try:
            r = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
                },
                timeout=25,
            )
        except Exception as e:
            print(f"gemini network error: {str(e)[:100]}")
            gemini_down = True
            return None
        if r.status_code == 200:
            try:
                cand = r.json()["candidates"][0]
                out = cand["content"]["parts"][0]["text"]
                if cand.get("finishReason") not in (None, "STOP"):
                    print(f"gemini: ответ оборван ({cand.get('finishReason')})")
                    return None
            except Exception:
                print("gemini: пустой ответ")
                return None
            if "ЗАГОЛОВОК:" not in out:
                return None
            head, _, body = out.partition("ТЕКСТ:")
            new_title = head.replace("ЗАГОЛОВОК:", "").strip()
            # перевод заголовка подозрительно короче оригинала: считаем оборванным
            if len(title) > 30 and len(new_title) < 0.4 * len(title):
                print(f"gemini: заголовок обрезан: {new_title[:60]}")
                return None
            return new_title, body.strip()
        if r.status_code == 429 and attempt == 0:
            print("gemini 429, одна короткая повторная попытка")
            time.sleep(6)
            continue
        print(f"gemini error {r.status_code}: {r.text[:200]}")
        gemini_down = True
        return None
    return None


def translate_google(text):
    global google_down
    if not text:
        return ""
    if google_down:
        return text
    try:
        return GoogleTranslator(source="auto", target="ru").translate(text) or text
    except Exception as e:
        print(f"google translate error: {str(e)[:80]}")
        google_down = True
        return text


def translate_post(title, summary):
    """Возвращает (заголовок, текст, удалось_ли_перевести)."""
    if is_russian(title):
        return title, summary, True
    if GEMINI_KEY and not gemini_down:
        res = translate_gemini(title, summary)
        if res and is_russian(res[0]):
            return apply_glossary(res[0]), apply_glossary(res[1]), True
    if google_down:
        return title, summary, False
    t = translate_google(title)
    s = translate_google(summary) if summary else ""
    return apply_glossary(t), apply_glossary(s), is_russian(t)


def esc(text):
    return html.escape(text, quote=True)


def pick_image(e):
    """Ищет картинку новости в разных полях ленты. Возвращает URL или None."""
    cands = []
    for m in (e.get("media_content") or []):
        if m.get("url") and (m.get("medium") == "image" or str(m.get("type", "")).startswith("image") or not m.get("type")):
            cands.append(m["url"])
    for m in (e.get("media_thumbnail") or []):
        if m.get("url"):
            cands.append(m["url"])
    for l in (e.get("links") or []):
        if l.get("rel") == "enclosure" and str(l.get("type", "")).startswith("image") and l.get("href"):
            cands.append(l["href"])
    raw = (e.get("summary") or e.get("description") or "")
    for c in (e.get("content") or []):
        raw += " " + (c.get("value") or "")
    m = re.search(r"<img[^>]+src=[\"']([^\"']+)", raw)
    if m:
        cands.append(html.unescape(m.group(1)))
    for u in cands:
        if u.startswith("http"):
            return u
    return None


def fetch_entries(url, label=None):
    result = []
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=FEED_TIMEOUT)
        r.raise_for_status()
    except Exception as e:
        print(f"Не удалось прочитать: {url} ({str(e)[:80]})")
        return result
    feed = feedparser.parse(r.content)
    if feed.bozo and not feed.entries:
        print(f"Не удалось разобрать ленту: {url}")
        return result
    source = label or clean(feed.feed.get("title", "")) or urlparse(url).netloc
    source = trim(source, 40)
    is_gnews = urlparse(url).netloc.lower() == "news.google.com"
    for e in feed.entries:
        link = e.get("link")
        title = clean(e.get("title", ""))
        if not link or not title:
            continue
        if is_gnews:   # у Google News заголовок кончается на « - Название издания»
            title = re.sub(r"\s+-\s+[^-]+$", "", title)
            # страницы-разделы сайтов (счета матчей, рубрики), а не новости, пропускаем
            if " | " in title or re.search(
                    r"\b(scores?|standings|stats|schedule|latest news|live updates|odds)\b", title, re.I):
                continue
        summary = clean(e.get("summary") or e.get("description") or "")
        if is_gnews:
            summary = ""  # у Google News в описании только мусор
        if summary.lower().startswith(title.lower()):   # описание не должно повторять заголовок
            summary = summary[len(title):].lstrip(" \u00a0-—:·.!?")
            if len(summary) < 40:
                summary = ""
        ts_struct = e.get("published_parsed") or e.get("updated_parsed")
        ts = time.mktime(ts_struct) if ts_struct else time.time()
        result.append(
            {"id": link, "title": title, "summary": summary, "source": source, "link": link, "ts": ts,
             "image": pick_image(e), "feed_host": urlparse(url).netloc.lower()}
        )
    return result


def passes_filter(entry):
    if not KEYWORDS:
        return True
    haystack = (entry["title"] + " " + entry["summary"]).lower()
    return any(k.lower() in haystack for k in KEYWORDS)


def tg(method, data):
    """Запрос к Telegram с повтором при лимите. Возвращает ответ или None."""
    for _ in range(3):
        try:
            r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", data=data, timeout=30)
        except Exception as e:
            print(f"Telegram network error: {str(e)[:100]}")
            return None
        if r.status_code == 429:
            try:
                wait = r.json().get("parameters", {}).get("retry_after", 10)
            except Exception:
                wait = 10
            time.sleep(min(wait, 30) + 1)
            continue
        return r
    return None


def make_tags(title_text, body_text):
    """До MAX_TAGS хэштегов: темы (до двух) и страна/регион (один)."""
    t, b = title_text.lower(), body_text.lower()
    # «сектор Газа» (в любом падеже) это не про газ
    t = re.sub(r"сектор\w*\s+газ\w*", " сектор_газа ", t)
    b = re.sub(r"сектор\w*\s+газ\w*", " сектор_газа ", b)

    def found(rx_list):
        res = []
        for tag, rx in rx_list:
            m = rx.search(t)
            if m:
                res.append((0, m.start(), tag))
                continue
            m = rx.search(b)
            if m:
                res.append((1, m.start(), tag))
        res.sort()
        return [tag for _, _, tag in res]

    topics, geos = found(TOPIC_RX), found(GEO_RX)
    tags = topics[:2] + geos[:1]
    for extra in topics[2:] + geos[1:]:
        if len(tags) >= MAX_TAGS:
            break
        tags.append(extra)
    return tags[:MAX_TAGS]


# Хэштеги показываем с заглавной буквы: #Нефть, #Россия, #БлижнийВосток.
# Аббревиатуры пишем целиком большими: #ФРС, #ЦБ, #ИИ, #США.
TAG_SHOW = {
    "#сша": "#США", "#фрс": "#ФРС", "#цб": "#ЦБ", "#ии": "#ИИ",
    "#ближнийвосток": "#БлижнийВосток",
}


def show_tag(tag):
    if tag in TAG_SHOW:
        return TAG_SHOW[tag]
    return "#" + tag[1:2].upper() + tag[2:]


def tags_line(tags):
    """Смайлики подряд, затем хэштеги: «🛢🇷🇺 #Нефть #Россия»."""
    if not tags:
        return ""
    return "".join(TAG_EMOJI.get(t, "") for t in tags) + " " + " ".join(show_tag(t) for t in tags)


def source_note(entry):
    hosts = [entry.get("feed_host", ""), urlparse(entry.get("link", "")).netloc.lower()]
    for domain, note in SOURCE_NOTES.items():
        for h in hosts:
            if h == domain or h.endswith("." + domain):
                return note
    return ""


def build_text(title, summary, entry, tags=(), limit=None):
    tagline = tags_line(tags)
    head = f"<b>{esc(title)}</b>"
    tail = ""
    if SHOW_SOURCE:
        tail = f'<a href="{esc(entry["link"])}">Источник: {esc(entry["source"])}</a>'
    note = source_note(entry)
    note_html = f"⚠️ <i>{esc(note)}</i>" if note else ""
    if limit and summary:
        room = limit - len(tagline) - len(head) - len(tail) - len(note_html) - 16
        if room < 80:
            summary = ""
        else:
            while summary and len(esc(summary)) > room:
                summary = trim(summary, max(40, int(len(summary) * 0.8)))
                if len(summary) <= 40:
                    break
    parts = []
    if tagline:
        parts.append(tagline)
    parts.append(head)
    if summary:
        parts.append(esc(summary))
    if tail:
        parts.append(tail)
    if note_html:
        parts.append(note_html)
    return "\n\n".join(parts)


# --- защита от повторов одной новости из разных источников ---
DEDUPE_ON = True
DEDUPE_RATIO = 0.6      # доля общих слов, начиная с которой считаем новость повтором
DEDUPE_MIN_COMMON = 3   # и не меньше стольких общих слов
recent_sigs = []        # подписи уже опубликованных заголовков


def title_sig(title):
    """Набор «основ» слов заголовка (первые 5 букв слов от 4 букв)."""
    words = re.findall(r"[a-zа-яё0-9]+", title.lower().replace("ё", "е"))
    return frozenset(w[:5] for w in words if len(w) >= 4)


def is_duplicate(sig):
    if len(sig) < DEDUPE_MIN_COMMON:
        return False
    for old in recent_sigs:
        common = len(sig & old)
        if common >= DEDUPE_MIN_COMMON and common / min(len(sig), len(old)) >= DEDUPE_RATIO:
            return True
    return False


def send(entry):
    summary = trim(entry["summary"], SUMMARY_MAX_CHARS)
    title, summary, ok = translate_post(entry["title"], summary)
    if not ok and ONLY_TRANSLATED:
        print(f"Перевод недоступен, жду следующего запуска: {entry['title'][:60]}")
        return False
    if summary.strip().lower() == title.strip().lower():
        summary = ""

    sig = title_sig(title)
    entry["sig"] = sig
    if DEDUPE_ON and is_duplicate(sig):
        print(f"Повтор уже опубликованной новости, пропускаю: {title[:70]}")
        return "dup"

    tags = []
    if HASHTAGS_ON:
        tags = make_tags(f"{title} {entry['title']}", f"{summary} {entry['summary']}")

    image = entry.get("image")
    if SEND_PHOTOS and image:
        text = build_text(title, summary, entry, tags, limit=950)
        r = tg("sendPhoto", {"chat_id": CHANNEL_ID, "photo": image, "caption": text, "parse_mode": "HTML"})
        if r is not None and r.status_code == 200:
            return True
        print(f"Фото не отправилось, шлю текстом ({'нет ответа' if r is None else r.status_code})")

    text = build_text(title, summary, entry, tags)
    r = tg("sendMessage", {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": json.dumps({"is_disabled": True}),  # без карточки-превью ссылки
    })
    if r is not None and r.status_code == 200:
        return True
    if r is not None:
        print(f"Telegram error {r.status_code}: {r.text[:200]}")
    return False


def main():
    if not BOT_TOKEN or not CHANNEL_ID:
        print("Не заданы секреты BOT_TOKEN и CHANNEL_ID")
        sys.exit(1)
    if not GEMINI_KEY:
        print("Внимание: GEMINI_API_KEY не задан, перевод через Google может не работать")

    sources = load_sources()
    if not sources:
        print("В sources.txt нет источников")
        return

    state = load_state()
    first_run = state is None
    seen_list = state or []
    seen = set(seen_list)
    for item in seen_list[-400:]:
        if isinstance(item, str) and item.startswith("T:"):
            recent_sigs.append(frozenset(item[2:].split()))

    entries = {}
    for url, label in sources:
        if time.time() - START > FETCH_BUDGET:
            print("Время на чтение лент вышло, остальные источники в следующий раз")
            break
        try:
            for e in fetch_entries(url, label):
                entries.setdefault(e["id"], e)
        except Exception as ex:
            print(f"Ошибка источника {url}: {ex}")

    fresh = [e for e in entries.values() if e["id"] not in seen]
    now = time.time()
    # слишком старые новости не публикуем и больше к ним не возвращаемся
    recent = [e for e in fresh if now - e["ts"] <= MAX_AGE_HOURS * 3600]
    candidates = sorted([e for e in recent if passes_filter(e)], key=lambda x: x["ts"], reverse=True)
    limit = FIRST_RUN_POSTS if first_run else MAX_POSTS_PER_RUN

    posted = 0
    retry_later = set()
    for entry in candidates:
        if posted >= limit:
            break
        if time.time() - START > RUN_TIME_BUDGET:
            print("Время запуска вышло, остальное в следующий раз")
            retry_later.update(e["id"] for e in candidates if e["id"] not in seen)
            break
        res = send(entry)
        if res == "dup":
            seen.add(entry["id"])
            seen_list.append(entry["id"])
        elif res:
            posted += 1
            seen.add(entry["id"])
            seen_list.append(entry["id"])
            sig = entry.get("sig") or frozenset()
            if sig:
                recent_sigs.append(sig)
                seen_list.append("T:" + " ".join(sorted(sig)))
            print(f"Опубликовано: {entry['title'][:80]}")
            save_state(seen_list)  # сразу запоминаем, чтобы не повторить пост при сбое
            time.sleep(PAUSE_SECONDS)
        else:
            retry_later.add(entry["id"])

    # всё остальное свежее считаем просмотренным, кроме тех, что ждут перевода
    for e in fresh:
        if e["id"] not in seen and e["id"] not in retry_later:
            seen.add(e["id"])
            seen_list.append(e["id"])
    save_state(seen_list)
    print(f"Готово. Опубликовано: {posted}, новых найдено: {len(fresh)}, ждут перевода: {len(retry_later)}")


if __name__ == "__main__":
    main()
