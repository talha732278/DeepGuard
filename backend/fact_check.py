"""Fact-checking assistant: one Brave Search call for evidence, then
Claude Haiku 4.5 to weigh it against the claim. See
docs/superpowers/specs/2026-10-25-fact-checking-assistant-design.md for
the full design and the cost model that drove these choices."""
import json
import os
from urllib import request as urllib_request, error as urllib_error, parse as urllib_parse

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY")

BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
BRAVE_RESULT_COUNT = 5


def search_brave(claim: str) -> list[dict]:
    """One Brave Search call for the claim text. Returns a list of
    {"title", "url", "snippet"} dicts, or an empty list on a missing key,
    no results, or any request failure — the caller (run_fact_check)
    treats an empty list as "no evidence found", not an error, so a
    transient Brave outage degrades to an honest UNCERTAIN rather than a
    hard failure."""
    if not BRAVE_API_KEY:
        print(f"DEV MODE: BRAVE_API_KEY not set — would have searched for: {claim!r}")
        return []
    query = urllib_parse.urlencode({"q": claim, "count": BRAVE_RESULT_COUNT})
    req = urllib_request.Request(
        f"{BRAVE_SEARCH_URL}?{query}",
        headers={"Accept": "application/json", "X-Subscription-Token": BRAVE_API_KEY},
    )
    try:
        with urllib_request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except (urllib_error.URLError, json.JSONDecodeError) as e:
        print(f"WARNING: Brave Search request failed: {e}")
        return []
    results = (data.get("web") or {}).get("results") or []
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
        for r in results
    ]
