"""Web search inside BridgeLink (client request): Google-style results from the internet without an API key.

The backend asks a self-hosted SearXNG (SEARXNG_URL, internal network only), which collects results from public engines
(Bing, Brave, DuckDuckGo). The ERP never stores what people search; identical searches are cached for 10 minutes.
Every internal user may search the web; external portal users may not.
"""
import hashlib
import json
import logging
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from iam.authz import Authz
from iam.modules import EXTERNAL

log = logging.getLogger(__name__)
CATEGORIES = {"all": "general", "images": "images", "videos": "videos", "news": "news"}
TIME_RANGES = {"", "day", "week", "month", "year"}
CACHE_SECONDS = 600


class WebSearchThrottle(UserRateThrottle):
    scope = "websearch"


def _err(code, message, http=status.HTTP_400_BAD_REQUEST, retryable=False):
    return Response({"code": code, "message": message, "fieldErrors": {}, "retryable": retryable}, status=http)


def _https(url):
    """Only plain web links are passed to the browser (no javascript:, data: or file: links from a result)."""
    url = (url or "").strip()
    ok = url.lower().startswith(("https://", "http://")) and urllib.parse.urlsplit(url).hostname
    return url if ok else ""  # an engine sometimes returns a broken redirect without a host: drop it


def _host(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def _clean(text, limit=320):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _fetch(q, category, page, time_range):
    params = {"q": q, "format": "json", "categories": category, "pageno": page, "safesearch": 1, "language": "en-IN"}
    if time_range: params["time_range"] = time_range
    req = urllib.request.Request(f"{settings.SEARXNG_URL.rstrip('/')}/search?{urllib.parse.urlencode(params)}",
                                 headers={"Accept": "application/json", "X-Real-IP": "127.0.0.1"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _shape(data, category):
    items, seen = [], set()
    for r in data.get("results", []):
        url = _https(r.get("url"))
        if not url or url in seen: continue
        seen.add(url)
        item = {"title": _clean(r.get("title"), 160) or _host(url), "url": url, "site": _host(url),
                "snippet": _clean(r.get("content")), "published": r.get("publishedDate") or None}
        if category == "images":
            img = _https(r.get("img_src")); thumb = _https(r.get("thumbnail_src")) or img
            if not img: continue
            item.update(image=img, thumb=thumb, size=r.get("resolution") or "")
        elif category == "videos":
            item.update(thumb=_https(r.get("thumbnail")) or _https(r.get("thumbnail_src")), length=_clean(r.get("length"), 12),
                        author=_clean(r.get("author"), 60))
        else:
            item["thumb"] = _https(r.get("thumbnail")) if category == "news" else ""
        items.append(item)
    box = None
    for ib in data.get("infoboxes", [])[:1]:
        facts = [{"label": _clean(a.get("label"), 40), "value": _clean(a.get("value"), 120)} for a in ib.get("attributes", [])
                 if a.get("label") and isinstance(a.get("value"), str) and a.get("value").strip()][:8]
        links = [{"label": _clean(u.get("title"), 60), "url": _https(u.get("url"))} for u in ib.get("urls", [])
                 if _https(u.get("url")) and not str(u.get("title") or "").startswith("P")][:5]
        box = {"title": _clean(ib.get("infobox"), 120), "text": _clean(ib.get("content"), 600), "image": _https(ib.get("img_src")),
               "facts": facts, "links": links}
    answers = [_clean(a if isinstance(a, str) else a.get("answer"), 700) for a in data.get("answers", [])]
    if box:  # Wikipedia's summary belongs in the side panel, like Google's knowledge panel, not as a big answer
        for a in list(answers):
            if a.endswith("More at Wikipedia"):
                answers.remove(a)
                if len(a) > len(box["text"]): box["text"] = _clean(a[:-len("More at Wikipedia")], 600)
    return {"items": items, "infobox": box, "total": int(data.get("number_of_results") or 0),
            "answers": [_clean(a, 400) for a in answers][:2],
            "suggestions": [_clean(s, 80) for s in data.get("suggestions", [])][:6],
            "corrections": [_clean(c, 80) for c in data.get("corrections", [])][:1]}


def _staff_only(request):
    roles = Authz(request.user).roles()
    if roles and not (roles - EXTERNAL):
        return _err("FORBIDDEN", "Web search is for Apicon staff.", status.HTTP_403_FORBIDDEN)
    return None


def _complete(q):
    req = urllib.request.Request(f"{settings.SEARXNG_URL.rstrip('/')}/autocompleter?{urllib.parse.urlencode({'q': q})}",
                                 headers={"Accept": "application/json", "X-Real-IP": "127.0.0.1"})
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read().decode("utf-8"))


class SuggestThrottle(UserRateThrottle):
    scope = "websuggest"


@api_view(["GET"])
@throttle_classes([SuggestThrottle])
def web_suggest(request):
    """Type-ahead suggestions while typing (like Google). Never an error page: on any problem the list is just empty."""
    if (denied := _staff_only(request)): return denied
    q = " ".join((request.query_params.get("q") or "").split())[:120]
    if len(q) < 2 or not getattr(settings, "SEARXNG_URL", ""): return Response({"q": q, "items": []})
    key = "websuggest:" + hashlib.sha256(q.lower().encode()).hexdigest()
    items = cache.get(key)
    if items is None:
        try:
            data = _complete(q)
            raw = data[1] if isinstance(data, list) and len(data) > 1 else data
            items = [_clean(s, 100) for s in raw if isinstance(s, str) and s.strip()][:8]
        except Exception as e:
            log.info("web suggest failed: %s", type(e).__name__)
            return Response({"q": q, "items": []})
        cache.set(key, items, 3600)
    return Response({"q": q, "items": items})


@api_view(["GET"])
@throttle_classes([WebSearchThrottle])
def web_search(request):
    if (denied := _staff_only(request)): return denied
    q = " ".join((request.query_params.get("q") or "").split())
    if len(q) < 2: return Response({"code": "VALIDATION", "message": "Type at least 2 characters.", "fieldErrors": {"q": ["Type at least 2 characters."]}}, status=422)
    if len(q) > 200: return Response({"code": "VALIDATION", "message": "Search text is too long.", "fieldErrors": {"q": ["Keep it under 200 characters."]}}, status=422)
    tab = request.query_params.get("tab") or "all"
    if tab not in CATEGORIES: return _err("VALIDATION", "Unknown tab.", 422)
    time_range = request.query_params.get("time") or ""
    if time_range not in TIME_RANGES: return _err("VALIDATION", "Unknown time range.", 422)
    try: page = max(1, min(int(request.query_params.get("page") or 1), 5))
    except ValueError: page = 1
    if not getattr(settings, "SEARXNG_URL", ""):
        return _err("SEARCH_OFF", "Web search is not switched on for this server.", status.HTTP_503_SERVICE_UNAVAILABLE)
    key = "websearch:" + hashlib.sha256(f"{tab}|{time_range}|{page}|{q.lower()}".encode()).hexdigest()
    out = cache.get(key)
    if out is None:
        try:
            out = _shape(_fetch(q, CATEGORIES[tab], page, time_range), tab)
        except Exception as e:  # engine down or slow: say so, never a 500
            log.warning("web search failed: %s", type(e).__name__)
            return _err("SEARCH_UNAVAILABLE", "Web search is not answering right now. Try again in a minute.", status.HTTP_503_SERVICE_UNAVAILABLE, True)
        if out["items"]: cache.set(key, out, CACHE_SECONDS)
    return Response({"q": q, "tab": tab, "page": page, "hasMore": len(out["items"]) >= 8 and page < 5, **out})
