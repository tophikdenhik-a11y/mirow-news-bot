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
FIRST_RUN_POSTS = 3         # сколько постов в самый первый запуск
PAUSE_SECONDS = 4           # пауза между постами
SUMMARY_MAX_CHARS = 600     # длина описания новости
KEYWORDS = []               # пример: ["fed", "inflation", "oil"]; пусто = все новости
ONLY_TRANSLATED = True      # не публиковать, если перевод не получился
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
