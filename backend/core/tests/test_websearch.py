"""Web search inside BridgeLink: staff get Google-style results from the self-hosted engine; unsafe links are dropped, results
are cached, a slow engine gives a clear 503 (never a 500), and vendor portal users cannot search the web."""
import pytest
from django.core.cache import cache
from django.test import override_settings

from core import websearch

pytestmark = pytest.mark.django_db

FAKE = {
    "results": [
        {"title": "Cable-stayed bridge", "url": "https://en.wikipedia.org/wiki/Cable-stayed_bridge", "content": "A cable-stayed bridge has towers…"},
        {"title": "Bad link", "url": "javascript:alert(1)", "content": "x"},
        {"title": "No host", "url": "http:///go/v1/AX1TU", "content": "broken engine redirect"},
        {"title": "Duplicate", "url": "https://en.wikipedia.org/wiki/Cable-stayed_bridge", "content": "same url"},
        {"title": "NHAI tenders", "url": "https://www.nhai.gov.in/tenders", "content": "Current tenders", "publishedDate": "2026-12-20"},
    ],
    "infoboxes": [{"infobox": "Cable-stayed bridge", "content": "Bridge type", "img_src": "https://upload.wikimedia.org/x.jpg",
                   "urls": [{"title": "Wikipedia", "url": "https://en.wikipedia.org/wiki/Cable-stayed_bridge"}]}],
    "suggestions": ["cable stayed bridge design"], "answers": [], "corrections": [],
}


@pytest.fixture(autouse=True)
def _clear():
    cache.clear()
    yield
    cache.clear()


@override_settings(SEARXNG_URL="http://searxng:8080")
def test_staff_search_shapes_results_and_caches(client_for, monkeypatch):
    calls = []
    monkeypatch.setattr(websearch, "_fetch", lambda q, cat, page, t: calls.append((q, cat, page, t)) or FAKE)
    c = client_for("eng.sky")
    r = c.get("/api/v1/web-search", {"q": "  cable   stayed bridge "})
    assert r.status_code == 200
    d = r.data
    assert d["q"] == "cable stayed bridge" and [i["url"] for i in d["items"]] == ["https://en.wikipedia.org/wiki/Cable-stayed_bridge", "https://www.nhai.gov.in/tenders"]
    assert d["items"][1]["site"] == "nhai.gov.in" and d["items"][1]["published"] == "2026-12-20"
    assert d["infobox"]["title"] == "Cable-stayed bridge" and d["suggestions"] == ["cable stayed bridge design"]
    assert calls == [("cable stayed bridge", "general", 1, "")]
    c.get("/api/v1/web-search", {"q": "Cable stayed bridge"})  # same words, other case: from cache
    assert len(calls) == 1
    c.get("/api/v1/web-search", {"q": "cable stayed bridge", "tab": "news", "time": "week"})
    assert calls[-1] == ("cable stayed bridge", "news", 1, "week")


@override_settings(SEARXNG_URL="http://searxng:8080")
def test_images_need_an_image_and_bad_input_is_refused(client_for, monkeypatch):
    monkeypatch.setattr(websearch, "_fetch", lambda *a: {"results": [
        {"title": "Bridge photo", "url": "https://example.org/p", "img_src": "https://example.org/a.jpg", "thumbnail_src": "https://example.org/t.jpg", "resolution": "1200 x 800"},
        {"title": "No image", "url": "https://example.org/q"}]})
    c = client_for("eng.sky")
    d = c.get("/api/v1/web-search", {"q": "steel truss bridge", "tab": "images"}).data
    assert [(i["image"], i["thumb"], i["size"]) for i in d["items"]] == [("https://example.org/a.jpg", "https://example.org/t.jpg", "1200 x 800")]
    assert c.get("/api/v1/web-search", {"q": "a"}).status_code == 422
    assert c.get("/api/v1/web-search", {"q": "x" * 201}).status_code == 422
    assert c.get("/api/v1/web-search", {"q": "bridge", "tab": "videos"}).status_code == 422


@override_settings(SEARXNG_URL="http://searxng:8080")
def test_engine_failure_is_a_clear_503(client_for, monkeypatch):
    def boom(*a): raise TimeoutError("slow")
    monkeypatch.setattr(websearch, "_fetch", boom)
    r = client_for("eng.sky").get("/api/v1/web-search", {"q": "bridge bearing"})
    assert r.status_code == 503 and r.data["code"] == "SEARCH_UNAVAILABLE" and r.data["retryable"] is True


@override_settings(SEARXNG_URL="")
def test_switched_off_server_and_vendor_portal(client_for, monkeypatch):
    assert client_for("eng.sky").get("/api/v1/web-search", {"q": "bridge"}).data["code"] == "SEARCH_OFF"
    with override_settings(SEARXNG_URL="http://searxng:8080"):
        monkeypatch.setattr(websearch, "_fetch", lambda *a: FAKE)
        assert client_for("vendor.ganesh").get("/api/v1/web-search", {"q": "bridge"}).status_code == 403
