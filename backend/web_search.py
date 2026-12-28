"""Small, explicit DuckDuckGo search adapter used only after external consent."""

from __future__ import annotations

from html.parser import HTMLParser
import hashlib
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
from urllib.request import Request, urlopen
from typing import Any

DEFAULT_LIMIT = 5
DEFAULT_TIMEOUT = 8.0
MAX_QUERY_CHARS = 500
MAX_SNIPPET_CHARS = 1200


class WebSearchError(RuntimeError):
    """A safe, user-facing web-search failure without query or secret data."""


class _DuckHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._part: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if tag == "a" and "result__a" in classes:
            self._current = {"url": attributes.get("href") or "", "title": "", "snippet": ""}
            self._part = "title"
        elif self._current is not None and tag in {"a", "div"} and "result__snippet" in classes:
            self._part = "snippet"

    def handle_endtag(self, tag: str) -> None:
        if self._current is None:
            return
        if tag == "a" and self._part == "title":
            self._part = None
        elif tag == "div" and self._part == "snippet":
            self.results.append(self._current)
            self._current = None
            self._part = None

    def handle_data(self, data: str) -> None:
        if self._current is not None and self._part:
            self._current[self._part] += data


def _normalise_url(value: str) -> str:
    value = unquote(str(value or "")).strip()
    parsed = urlparse(value)
    if parsed.netloc.lower().endswith("duckduckgo.com") and parsed.path == "/l/":
        value = parse_qs(parsed.query).get("uddg", [""])[0]
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return value


def _clean_result(title: Any, url: Any, snippet: Any) -> dict[str, str] | None:
    title = " ".join(str(title or "").split()).strip()
    snippet = " ".join(str(snippet or "").split()).strip()[:MAX_SNIPPET_CHARS]
    url = _normalise_url(str(url or ""))
    if not title or not snippet or not url:
        return None
    return {"title": title[:300], "url": url[:2000], "snippet": snippet, "source": "DuckDuckGo"}


def _normalise_results(raw: Any, limit: int) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        clean = _clean_result(item.get("title"), item.get("href") or item.get("url"), item.get("body") or item.get("snippet"))
        if not clean or clean["url"] in seen:
            continue
        seen.add(clean["url"])
        results.append(clean)
        if len(results) >= limit:
            break
    return results


def _library_search(query: str, limit: int, timeout: float) -> list[dict[str, str]] | None:
    try:
        from duckduckgo_search import DDGS  # type: ignore
    except ImportError:
        return None
    try:
        with DDGS(timeout=timeout) as client:
            return _normalise_results(client.text(query, max_results=limit), limit)
    except Exception as error:
        raise WebSearchError("DuckDuckGo 网页检索失败") from error


def _html_search(query: str, limit: int, timeout: float) -> list[dict[str, str]]:
    url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    request = Request(url, headers={"User-Agent": "LawWorkbench/1.0"})
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise WebSearchError("DuckDuckGo 网页检索暂不可用")
            payload = response.read(2_000_000).decode("utf-8", errors="replace")
    except WebSearchError:
        raise
    except Exception as error:
        raise WebSearchError("DuckDuckGo 网页检索失败") from error
    lowered = payload.lower()
    if "anomaly" in lowered or "captcha" in lowered or "challenge" in lowered:
        raise WebSearchError("DuckDuckGo 要求人工验证，已停止网页检索")
    parser = _DuckHtmlParser()
    parser.feed(payload)
    return _normalise_results(parser.results, limit)


def search_web(query: str, *, limit: int = DEFAULT_LIMIT, timeout: float = DEFAULT_TIMEOUT) -> list[dict[str, str]]:
    query = str(query or "").strip()
    if not query:
        raise WebSearchError("网页检索问题不能为空")
    query = query[:MAX_QUERY_CHARS]
    limit = max(1, min(int(limit), 10))
    library_results = _library_search(query, limit, timeout)
    if library_results is not None:
        return library_results
    return _html_search(query, limit, timeout)


def stable_result_id(result: dict[str, str]) -> str:
    raw = "\0".join((result.get("url", ""), result.get("title", ""), result.get("snippet", "")))
    return "web_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


__all__ = ["WebSearchError", "search_web", "stable_result_id"]
