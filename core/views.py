from django.shortcuts import render
import feedparser
import requests


NEWS_FEEDS = [
    ("РБК", "https://rssexport.rbc.ru/rbcnews/news/20/full.rss"),
    ("Ведомости", "https://www.vedomosti.ru/rss/news"),
    ("Т—Ж", "https://journal.tinkoff.ru/feed/"),
]


def fetch_news(max_items: int = 8):
    items = []
    for source_name, url in NEWS_FEEDS:
        try:
            resp = requests.get(url, timeout=5)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:max_items // len(NEWS_FEEDS) + 1]:
                items.append({
                    "title": entry.get("title"),
                    "link": entry.get("link"),
                    "source": source_name,
                })
        except Exception:
            continue
    return items[:max_items]


def home(request):
    news = fetch_news()
    return render(request, 'core/home.html', {"news": news, "title": "Fincontrol"})

# Create your views here.
