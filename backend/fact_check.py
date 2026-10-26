"""Fact-checking assistant: one Brave Search call for evidence, then
Claude Haiku 4.5 to weigh it against the claim. See
docs/superpowers/specs/2026-10-25-fact-checking-assistant-design.md for
the full design and the cost model that drove these choices."""
import base64
import html
import io
import json
import os
from urllib import request as urllib_request, error as urllib_error, parse as urllib_parse

from PIL import Image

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
    # text_decorations=false: Brave highlights query-matched terms in
    # snippets with <strong> markers by default, which rendered as literal
    # "<strong>" text in the UI (plain text, never parsed as HTML) — this
    # asks Brave for clean text instead rather than stripping tags after
    # the fact.
    query = urllib_parse.urlencode({"q": claim, "count": BRAVE_RESULT_COUNT, "text_decorations": "false"})
    req = urllib_request.Request(
        f"{BRAVE_SEARCH_URL}?{query}",
        headers={"Accept": "application/json", "X-Subscription-Token": BRAVE_API_KEY},
    )
    try:
        with urllib_request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except (OSError, json.JSONDecodeError) as e:
        # urllib.error.URLError is itself an OSError subclass, so this is a
        # strict widening: it additionally catches TimeoutError /
        # ConnectionResetError / etc. raised during resp.read(), which
        # otherwise escaped uncaught and produced a 500 instead of the
        # documented degrade-to-UNCERTAIN.
        print(f"WARNING: Brave Search request failed: {e}")
        return []
    results = (data.get("web") or {}).get("results") or []
    return [
        {
            "title": html.unescape(r.get("title", "")),
            "url": r.get("url", ""),
            # Brave still HTML-entity-encodes special characters (e.g. an
            # apostrophe as &#x27;) in titles/snippets even with
            # text_decorations=false, since that param only controls the
            # <strong> highlight markers — unescape so the UI shows the
            # real character instead of the literal entity.
            "snippet": html.unescape(r.get("description", "")),
        }
        for r in results
    ]


CLAUDE_MODEL = "claude-haiku-4-5"

FACT_CHECK_TOOL = {
    "name": "report_fact_check",
    "description": "Report the fact-check verdict for the claim, based only on the provided sources.",
    "input_schema": {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": ["SUPPORTED", "CONTRADICTED", "UNCLEAR"]},
            "explanation": {"type": "string", "description": "One or two sentences, plain language."},
            "cited_source_indices": {
                "type": "array", "items": {"type": "integer"},
                "description": "0-based indices into the provided source list that support this verdict.",
            },
        },
        "required": ["verdict", "explanation", "cited_source_indices"],
        "additionalProperties": False,
    },
    "strict": True,
}

_UNCLEAR_FALLBACK = {"verdict": "UNCLEAR", "explanation": None, "cited_source_indices": []}


def _get_anthropic_client():
    """Thin, monkeypatchable seam — tests replace this instead of the
    whole anthropic module, so the request/response shape stays exactly
    what the real SDK produces."""
    import anthropic
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def ask_claude(claim: str, sources: list[dict], image_path: str | None = None) -> dict:
    """Asks Claude Haiku 4.5 to weigh the claim against the given sources
    (and an optional image, for the media-upload case) and return a
    structured verdict via forced tool use. Never raises: a missing key or
    any API-side failure degrades to an honest UNCLEAR with an explanation
    saying the check couldn't complete, rather than a 500 for the
    endpoint."""
    if not ANTHROPIC_API_KEY:
        print(f"DEV MODE: ANTHROPIC_API_KEY not set — would have fact-checked: {claim!r}")
        return {**_UNCLEAR_FALLBACK, "explanation": "DEV MODE: Claude API key not configured."}

    sources_block = "\n".join(
        f"[{i}] {s['title']} ({s['url']})\n{s['snippet']}" for i, s in enumerate(sources)
    )
    content = [{
        "type": "text",
        "text": (
            f"Claim to check: {claim}\n\n"
            f"Sources found via web search:\n{sources_block}\n\n"
            "Based only on these sources (and the attached image, if any), call "
            "report_fact_check with your verdict."
        ),
    }]
    try:
        if image_path:
            # Normalize through PIL so the declared media_type always matches
            # the actual bytes regardless of source format (PNG/WEBP/etc are
            # first-class image formats elsewhere in this app) — the API
            # validates the declared type against the real bytes. Loading
            # happens inside this try so a missing/corrupt file degrades to
            # the UNCLEAR fallback below instead of raising uncaught.
            with Image.open(image_path) as img:
                img = img.convert("RGB")
                if max(img.size) > 1568:  # Anthropic's recommended max dimension for vision
                    img.thumbnail((1568, 1568))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85)
                image_b64 = base64.standard_b64encode(buf.getvalue()).decode("utf-8")
            content.insert(0, {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64},
            })

        client = _get_anthropic_client()
        response = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,
            tools=[FACT_CHECK_TOOL],
            tool_choice={"type": "tool", "name": "report_fact_check"},
            messages=[{"role": "user", "content": content}],
        )
    except Exception as e:
        print(f"WARNING: fact-check Claude call failed: {e}")
        return {**_UNCLEAR_FALLBACK, "explanation": "The fact-check could not be completed. Please try again."}

    for block in response.content:
        if block.type == "tool_use":
            return {
                "verdict": block.input["verdict"],
                "explanation": block.input["explanation"],
                "cited_source_indices": block.input["cited_source_indices"],
            }
    return {**_UNCLEAR_FALLBACK, "explanation": "The fact-check could not be completed. Please try again."}


def run_fact_check(claim: str, image_path: str | None = None) -> dict:
    """Orchestrates one full fact-check: search, then (only if there's
    something to reason about) ask Claude, then filter the source list
    down to only what was actually cited. Mirrors the quality-gate-
    before-inference pattern used everywhere else in this app — a dead
    search costs nothing beyond the one Brave call, never a Claude call
    too."""
    sources = search_brave(claim)
    if not sources:
        return {
            "verdict": "UNCERTAIN",
            "explanation": "No relevant sources were found to check this claim against.",
            "sources": None,
        }
    verdict_info = ask_claude(claim, sources, image_path)
    cited = [sources[i] for i in verdict_info["cited_source_indices"] if 0 <= i < len(sources)]
    return {
        "verdict": verdict_info["verdict"],
        "explanation": verdict_info["explanation"],
        "sources": cited,
    }
