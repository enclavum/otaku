"""Web search: the top results' snippets for a query, never a full page,
under ONE key — the engine asked is the one the key belongs to, told
from the key's own shape when a search is asked (`_get_search_engine`),
so nothing outside this module names an engine."""

from dataclasses import dataclass

import httpx

from otaku.integrations.base import (
    TIMEOUT,
    Integration,
    IntegrationError,
    IntegrationSink,
    RequestRecorder,
)

_TAVILY_ENDPOINT = "https://api.tavily.com/search"
_EXA_ENDPOINT = "https://api.exa.ai/search"
_TAVILY_KEY_PREFIX = "tvly"  # what Tavily's keys start with; Exa's carry no mark


@dataclass(frozen=True)
class SearchResult:
    """One result of a web search: the page's title and the snippet the
    engine chose for the query."""

    title: str
    snippet: str


class WebSearch(Integration):
    """Web search as an integration: its section holds the one key, and
    `search` asks the engine that key belongs to."""

    id = "web_search"
    label = "Web search"

    def search(self, query: str, *, max_results: int) -> list[SearchResult]:
        """The top results for `query`. Raises IntegrationError where the
        engine could not be asked — no request at all without a key."""
        if not self.api_key:
            raise IntegrationError("the key is missing")
        if _get_search_engine(self.api_key) == "tavily":
            return _search_tavily(self.api_key, query, max_results, self._integration_sink)
        return _search_exa(self.api_key, query, max_results, self._integration_sink)


def _get_search_engine(key: str) -> str:
    """The engine `key` belongs to, told from its shape: "tavily" for a
    key carrying Tavily's mark, "exa" for any other."""
    return "tavily" if key.startswith(_TAVILY_KEY_PREFIX) else "exa"


def _search_tavily(
    key: str, query: str, max_results: int, integration_sink: IntegrationSink | None
) -> list[SearchResult]:
    """Tavily: query-focused snippets, a couple of chunks per source, no
    synthesized answer and never a full page."""
    data = _post_json(
        _TAVILY_ENDPOINT,
        {"Authorization": f"Bearer {key}"},
        {
            "query": query,
            "search_depth": "advanced",
            "max_results": max_results,
            "chunks_per_source": 2,
            "include_answer": False,
            "include_raw_content": False,
        },
        integration_sink,
    )
    return [
        SearchResult(str(r.get("title", "")), str(r.get("content") or ""))
        for r in _results_of(data)
    ]


def _search_exa(
    key: str, query: str, max_results: int, integration_sink: IntegrationSink | None
) -> list[SearchResult]:
    """Exa: extractive highlights chosen to match the query, never a full
    page; moderation off keeps a story's immersion."""
    data = _post_json(
        _EXA_ENDPOINT,
        {"x-api-key": key},
        {
            "query": query,
            "type": "auto",
            "numResults": max_results,
            "moderation": False,
            "contents": {"highlights": {"query": query, "maxCharacters": 500}},
        },
        integration_sink,
    )
    out: list[SearchResult] = []
    for r in _results_of(data):
        highlights = r.get("highlights")
        found = [str(h) for h in highlights] if isinstance(highlights, list) else []
        out.append(SearchResult(str(r.get("title", "")), " … ".join(found)))
    return out


def _post_json(
    url: str,
    headers: dict[str, str],
    body: dict[str, object],
    integration_sink: IntegrationSink | None,
) -> object:
    """POST `body` as JSON to an engine and parse its answer, the request
    and the response recorded to `integration_sink`. Raises
    IntegrationError with the sentence for each failure."""
    request: dict[str, object] = {"method": "POST", "url": url, "json": body}
    try:
        with RequestRecorder(WebSearch.id, request, integration_sink=integration_sink) as recorder:
            reply = httpx.post(url, json=body, headers=headers, timeout=TIMEOUT)
            recorder.record_response(
                reply.status_code, reply.headers.get("content-type", ""), reply.content
            )
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise IntegrationError(f"could not reach the service ({e})") from e
    # 401 is the key's verdict, whatever the engine: a key was sent (a
    # missing one never reaches it), and it is not valid.
    if reply.status_code == 401:
        raise IntegrationError("the key is not valid")
    if not reply.is_success:
        raise IntegrationError(f"the service answered {reply.status_code}")
    try:
        return reply.json()
    except ValueError as e:
        raise IntegrationError("the service's answer was not JSON") from e


def _results_of(data: object) -> list[dict[str, object]]:
    """The `results` list of an engine's answer, each a dict; raises
    IntegrationError where the answer has none."""
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise IntegrationError("the service answered without results")
    return [r for r in results if isinstance(r, dict)]
