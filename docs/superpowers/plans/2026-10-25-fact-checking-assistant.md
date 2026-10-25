# Fact-Checking Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a DeepGuard user type a claim and get back SUPPORTED / CONTRADICTED / UNCLEAR with sources, either attached to an existing analyzed upload or standalone with its own optional media.

**Architecture:** One new backend module (`backend/fact_check.py`) wraps Brave Search (one REST call) and Claude Haiku 4.5 (forced tool-use for structured output); one new `POST /fact-check` endpoint wires auth, a 10/day cap, and media handling around it; one new DB table stores results. Two frontend entry points — a new standalone page and a new section in the existing shared result component — both call the same endpoint and render the same result component.

**Tech Stack:** FastAPI/SQLAlchemy (existing), `anthropic` Python SDK (new), Brave Search REST API via `urllib.request` (new, no SDK), React (existing).

**Spec:** `docs/superpowers/specs/2026-10-25-fact-checking-assistant-design.md`

## Global Constraints

- `FACT_CHECK_DAILY_LIMIT = 10` — single named constant, read by both the cap check and the stats aggregation. Never duplicate this number.
- UTC calendar day for the daily cap (matches this codebase's existing `datetime.utcnow()` convention everywhere — no per-user timezone handling exists).
- No confirmation/self-service-review step for fact-check results — they render directly, same as every other verdict in this app since `compute_review_status` was made unconditional.
- No numeric confidence score on the fact-check verdict — only the three categories (SUPPORTED/CONTRADICTED/UNCLEAR) plus UNCERTAIN for the no-evidence case.
- One Brave Search call per check — no agentic re-search loop (explicit cost/simplicity decision in the spec).
- `ANTHROPIC_API_KEY` / `BRAVE_API_KEY` missing locally → log what would have been sent (DEV MODE), never crash or silently no-op — same pattern as `BREVO_API_KEY`.
- Model: `claude-haiku-4-5`. No extended thinking.

---

### Task 1: `FactCheck` DB model + schema

**Files:**
- Modify: `backend/models.py`
- Modify: `backend/schemas.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Produces: `models.FactCheck` (columns: `id, user_id, upload_id (nullable FK), claim, verdict, explanation, sources (JSON, nullable), media_path (nullable), created_at`), `schemas.FactCheckOut` (mirrors the model for API responses).

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_api.py` (new section near the bottom, after the existing per-person-scoring tests):

```python
# --- Fact-checking assistant ---

def test_fact_check_model_round_trips_via_db(db_session=None):
    db = SessionLocal()
    try:
        user = models.User(email="facttest@example.com", username="facttest",
                            hashed_password="x", is_verified=True)
        db.add(user)
        db.commit()
        db.refresh(user)

        fc = models.FactCheck(
            user_id=user.id, upload_id=None, claim="The sky is blue.",
            verdict="SUPPORTED", explanation="Multiple sources confirm this.",
            sources=[{"title": "Sky color", "url": "https://example.com", "snippet": "..."}],
        )
        db.add(fc)
        db.commit()
        db.refresh(fc)

        assert fc.id is not None
        assert fc.upload_id is None
        assert fc.sources[0]["title"] == "Sky color"
        assert fc.created_at is not None
    finally:
        db.query(models.FactCheck).delete()
        db.query(models.User).filter(models.User.email == "facttest@example.com").delete()
        db.commit()
        db.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `backend/`): `../venv/Scripts/python.exe -m pytest tests/test_api.py::test_fact_check_model_round_trips_via_db -v`
Expected: FAIL — `AttributeError: module 'models' has no attribute 'FactCheck'`

- [ ] **Step 3: Write the model**

In `backend/models.py`, after the `Upload` class:

```python
class FactCheck(Base):
    __tablename__ = "fact_checks"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    upload_id = Column(Integer, ForeignKey("uploads.id"), nullable=True)
    claim = Column(String)
    verdict = Column(String)
    explanation = Column(String, nullable=True)
    sources = Column(JSON, nullable=True)
    media_path = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
```

No migration block needed — `Base.metadata.create_all(bind=engine)` (already called at `backend/main.py:31`) creates any new table defined on `Base` automatically; this only matters for adding a column to an *existing* table.

In `backend/schemas.py`, after `UploadOut`:

```python
class FactCheckOut(BaseModel):
    id: int
    upload_id: Optional[int] = None
    claim: str
    verdict: str
    explanation: Optional[str] = None
    sources: Optional[List[Dict]] = None
    created_at: datetime
    class Config:
        from_attributes = True
```

- [ ] **Step 4: Run test to verify it passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py::test_fact_check_model_round_trips_via_db -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/models.py backend/schemas.py backend/tests/test_api.py
git commit -m "Add the FactCheck table and schema"
```

---

### Task 2: Env vars, DEV MODE constants, and the `anthropic` dependency

**Files:**
- Modify: `backend/requirements.txt`
- Modify: `backend/.env.example`
- Modify: `backend/main.py`

**Interfaces:**
- Produces: `main.ANTHROPIC_API_KEY`, `main.BRAVE_API_KEY`, `main.FACT_CHECK_DAILY_LIMIT` (module-level constants, read in later tasks).

No test for this task — it's pure configuration plumbing with nothing to assert yet; Task 3 will exercise the DEV MODE path for real.

- [ ] **Step 1: Add the dependency**

In `backend/requirements.txt`, add a new line near the other feature-specific dependency blocks (after the audio block, matching that block's comment style):

```
# Fact-checking assistant: Claude Haiku 4.5 for claim verdicts (Brave
# Search is a plain REST call via urllib, no SDK needed — see
# fact_check.py).
anthropic==0.69.0
```

- [ ] **Step 2: Install it locally**

Run: `cd backend && ../venv/Scripts/python.exe -m pip install anthropic==0.69.0`

- [ ] **Step 3: Add the env var docs**

In `backend/.env.example`, after the Brevo block:

```
# Fact-checking assistant — both optional locally. Without them, a
# fact-check request logs what it would have sent instead of calling the
# real API (see backend/fact_check.py), same DEV MODE pattern as Brevo
# above.
#
# Anthropic API key (Claude Haiku 4.5 reasons over the claim + sources).
# Get one at https://console.anthropic.com
ANTHROPIC_API_KEY=

# Brave Search API key (Search Plan — $5/1000 queries, $5 free credit/mo).
# Get one at https://brave.com/search/api/
BRAVE_API_KEY=
```

- [ ] **Step 4: Add the constants to `main.py`**

In `backend/main.py`, right after the existing `BREVO_API_KEY`/`BREVO_FROM_EMAIL` lines (near line 1460):

```python
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY")
# A single source of truth for the daily cap — read by both the
# /fact-check endpoint's cap check and compute_user_stats, so the number
# is never duplicated as a magic constant in two places.
FACT_CHECK_DAILY_LIMIT = 10
```

- [ ] **Step 5: Commit**

```bash
git add backend/requirements.txt backend/.env.example backend/main.py
git commit -m "Add fact-checking assistant env vars and the anthropic dependency"
```

---

### Task 3: `fact_check.py` — Brave Search

**Files:**
- Create: `backend/fact_check.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `main.BRAVE_API_KEY` (imported by the test via monkeypatching `fact_check.BRAVE_API_KEY`).
- Produces: `fact_check.search_brave(claim: str) -> list[dict]` — each dict is `{"title": str, "url": str, "snippet": str}`; returns `[]` on no results, missing key, or any request error (never raises).

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_api.py`, in the new Fact-checking section:

```python
import fact_check  # noqa: E402


def test_search_brave_returns_empty_list_without_an_api_key(monkeypatch):
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", None)
    assert fact_check.search_brave("is the sky blue") == []


def test_search_brave_parses_real_shaped_results(monkeypatch):
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    class _FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({
                "web": {"results": [
                    {"title": "Sky Color Explained", "url": "https://example.com/sky",
                     "description": "The sky appears blue due to Rayleigh scattering."},
                    {"title": "Second result", "url": "https://example.com/2",
                     "description": "Another snippet."},
                ]}
            }).encode()

    monkeypatch.setattr(fact_check.urllib_request, "urlopen", lambda req, timeout=10: _FakeResponse())
    results = fact_check.search_brave("why is the sky blue")
    assert len(results) == 2
    assert results[0] == {
        "title": "Sky Color Explained", "url": "https://example.com/sky",
        "snippet": "The sky appears blue due to Rayleigh scattering.",
    }


def test_search_brave_returns_empty_list_on_request_failure(monkeypatch):
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    def _raise(*a, **kw):
        raise urllib_error.URLError("boom")

    monkeypatch.setattr(fact_check.urllib_request, "urlopen", _raise)
    assert fact_check.search_brave("anything") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k search_brave -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'fact_check'`

- [ ] **Step 3: Write `fact_check.py`**

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k search_brave -v`
Expected: 3 passed. (If `json`/`urllib_error` aren't already imported at the top of `test_api.py`, add `import json` and `from urllib import error as urllib_error` to its imports — check first with `grep -n "^import json\|urllib_error" backend/tests/test_api.py`.)

- [ ] **Step 5: Commit**

```bash
git add backend/fact_check.py backend/tests/test_api.py
git commit -m "Add Brave Search integration for the fact-checking assistant"
```

---

### Task 4: `fact_check.py` — Claude Haiku 4.5 verdict

**Files:**
- Modify: `backend/fact_check.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `fact_check.ANTHROPIC_API_KEY`, the `anthropic` SDK.
- Produces: `fact_check.ask_claude(claim: str, sources: list[dict], image_path: str | None = None) -> dict` — returns `{"verdict": str, "explanation": str, "cited_source_indices": list[int]}`. `verdict` is one of `SUPPORTED`/`CONTRADICTED`/`UNCLEAR`. Never raises on a key-related or API error — returns a fallback `UNCLEAR` dict with an explanation saying the check couldn't complete, so a Claude-side failure degrades gracefully instead of 500ing the endpoint.

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_api.py`:

```python
class _FakeToolUseBlock:
    def __init__(self, input_dict):
        self.type = "tool_use"
        self.input = input_dict


class _FakeMessage:
    def __init__(self, input_dict):
        self.content = [_FakeToolUseBlock(input_dict)]


class _FakeMessagesAPI:
    def __init__(self, input_dict):
        self._input_dict = input_dict
        self.last_kwargs = None

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        return _FakeMessage(self._input_dict)


class _FakeAnthropicClient:
    def __init__(self, input_dict):
        self.messages = _FakeMessagesAPI(input_dict)


def test_ask_claude_returns_structured_verdict_without_an_api_key(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", None)
    result = fact_check.ask_claude("claim", [{"title": "t", "url": "u", "snippet": "s"}])
    assert result["verdict"] == "UNCLEAR"
    assert "DEV MODE" in result["explanation"] or "not configured" in result["explanation"].lower()
    assert result["cited_source_indices"] == []


def test_ask_claude_parses_the_tool_use_response(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")
    fake_client = _FakeAnthropicClient({
        "verdict": "SUPPORTED", "explanation": "Source 1 confirms this directly.",
        "cited_source_indices": [0],
    })
    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: fake_client)

    sources = [{"title": "A", "url": "https://a.example", "snippet": "confirms it"}]
    result = fact_check.ask_claude("the claim", sources)

    assert result == {
        "verdict": "SUPPORTED", "explanation": "Source 1 confirms this directly.",
        "cited_source_indices": [0],
    }
    # No vision block when no image_path is given.
    sent_messages = fake_client.messages.last_kwargs["messages"]
    user_content = sent_messages[0]["content"]
    assert isinstance(user_content, str) or all(b["type"] != "image" for b in user_content)


def test_ask_claude_falls_back_to_unclear_on_api_error(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")

    class _RaisingMessagesAPI:
        def create(self, **kwargs):
            raise RuntimeError("simulated API failure")

    class _RaisingClient:
        messages = _RaisingMessagesAPI()

    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: _RaisingClient())
    result = fact_check.ask_claude("claim", [{"title": "t", "url": "u", "snippet": "s"}])
    assert result["verdict"] == "UNCLEAR"
    assert result["cited_source_indices"] == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k ask_claude -v`
Expected: FAIL — `AttributeError: module 'fact_check' has no attribute 'ask_claude'`

- [ ] **Step 3: Write the implementation**

Append to `backend/fact_check.py`:

```python
import base64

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
    if image_path:
        with open(image_path, "rb") as f:
            image_b64 = base64.standard_b64encode(f.read()).decode("utf-8")
        content.insert(0, {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64},
        })

    try:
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k ask_claude -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add backend/fact_check.py backend/tests/test_api.py
git commit -m "Add Claude Haiku 4.5 structured verdict to the fact-checking assistant"
```

---

### Task 5: `fact_check.py` — orchestration (`run_fact_check`)

**Files:**
- Modify: `backend/fact_check.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `fact_check.search_brave`, `fact_check.ask_claude` (monkeypatched in tests).
- Produces: `fact_check.run_fact_check(claim: str, image_path: str | None = None) -> dict` — returns `{"verdict": str, "explanation": str, "sources": list[dict] | None}`. `sources` is the *filtered* list (only the ones Claude actually cited), `None` when verdict is `UNCERTAIN`.

- [ ] **Step 1: Write the failing test**

```python
def test_run_fact_check_is_uncertain_with_no_search_results_and_never_calls_claude(monkeypatch):
    monkeypatch.setattr(fact_check, "search_brave", lambda claim: [])
    calls = []
    monkeypatch.setattr(fact_check, "ask_claude", lambda *a, **kw: calls.append(1))

    result = fact_check.run_fact_check("an unfindable claim")

    assert result == {
        "verdict": "UNCERTAIN",
        "explanation": "No relevant sources were found to check this claim against.",
        "sources": None,
    }
    assert calls == []  # Claude is never called — saves the cost on a dead end.


def test_run_fact_check_filters_sources_to_only_the_cited_ones(monkeypatch):
    sources = [
        {"title": "A", "url": "https://a.example", "snippet": "s1"},
        {"title": "B", "url": "https://b.example", "snippet": "s2"},
        {"title": "C", "url": "https://c.example", "snippet": "s3"},
    ]
    monkeypatch.setattr(fact_check, "search_brave", lambda claim: sources)
    monkeypatch.setattr(fact_check, "ask_claude", lambda claim, srcs, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "Confirmed by A and C.",
        "cited_source_indices": [0, 2],
    })

    result = fact_check.run_fact_check("some claim")

    assert result["verdict"] == "SUPPORTED"
    assert result["explanation"] == "Confirmed by A and C."
    assert result["sources"] == [sources[0], sources[2]]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k run_fact_check -v`
Expected: FAIL — `AttributeError: module 'fact_check' has no attribute 'run_fact_check'`

- [ ] **Step 3: Write the implementation**

Append to `backend/fact_check.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k run_fact_check -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add backend/fact_check.py backend/tests/test_api.py
git commit -m "Add run_fact_check orchestration to the fact-checking assistant"
```

---

### Task 6: `POST /fact-check` endpoint

**Files:**
- Modify: `backend/main.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `fact_check.run_fact_check`, `models.FactCheck`, `models.Upload`, `extract_frames_from_video` (existing), `FACT_CHECK_DAILY_LIMIT` (Task 2).
- Produces: `POST /fact-check` — multipart form (`claim: str`, `upload_id: Optional[int]`, `file: Optional[UploadFile]`), auth required, returns `schemas.FactCheckOut`. `GET /fact-checks/recent` — auth required, returns `list[schemas.FactCheckOut]` (standalone checks only, newest 10).

- [ ] **Step 1: Write the failing tests**

```python
def test_fact_check_requires_auth():
    resp = client.post("/fact-check", data={"claim": "x"})
    assert resp.status_code == 401


def test_fact_check_standalone_with_no_media(monkeypatch):
    _, headers = _signup_and_login("factstandalone")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "Confirmed.",
        "sources": [{"title": "T", "url": "https://u", "snippet": "s"}],
    })

    resp = client.post("/fact-check", headers=headers, data={"claim": "the sky is blue"})

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] == "SUPPORTED"
    assert data["upload_id"] is None
    assert data["sources"][0]["title"] == "T"


def test_fact_check_embedded_reuses_an_existing_uploads_file(monkeypatch):
    _, headers = _signup_and_login("factembed")
    with open(SAMPLE_IMAGE, "rb") as f:
        upload_resp = client.post("/analyze/image", headers=headers,
                                   files={"file": ("fake_10.jpg", f, "image/jpeg")})
    upload_id = upload_resp.json()["id"]

    captured = {}
    def _fake_run(claim, image_path=None):
        captured["image_path"] = image_path
        return {"verdict": "UNCLEAR", "explanation": "Mixed evidence.", "sources": []}
    monkeypatch.setattr(main.fact_check, "run_fact_check", _fake_run)

    resp = client.post("/fact-check", headers=headers,
                        data={"claim": "this is AI-generated", "upload_id": str(upload_id)})

    assert resp.status_code == 200, resp.text
    assert resp.json()["upload_id"] == upload_id
    assert captured["image_path"] is not None  # reused the existing file, no new upload needed


def test_fact_check_rejects_another_users_upload_id(monkeypatch):
    _, headers_a = _signup_and_login("factowner")
    with open(SAMPLE_IMAGE, "rb") as f:
        upload_resp = client.post("/analyze/image", headers=headers_a,
                                   files={"file": ("fake_10.jpg", f, "image/jpeg")})
    upload_id = upload_resp.json()["id"]

    _, headers_b = _signup_and_login("factintruder")
    resp = client.post("/fact-check", headers=headers_b,
                        data={"claim": "x", "upload_id": str(upload_id)})
    assert resp.status_code == 404


def test_fact_check_enforces_the_daily_cap(monkeypatch):
    _, headers = _signup_and_login("factcap")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "UNCLEAR", "explanation": "e", "sources": [],
    })
    monkeypatch.setattr(main, "FACT_CHECK_DAILY_LIMIT", 2)

    for _ in range(2):
        resp = client.post("/fact-check", headers=headers, data={"claim": "x"})
        assert resp.status_code == 200, resp.text

    resp = client.post("/fact-check", headers=headers, data={"claim": "one too many"})
    assert resp.status_code == 429


def test_recent_fact_checks_lists_only_this_users_standalone_checks(monkeypatch):
    _, headers = _signup_and_login("factrecent")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "e", "sources": [],
    })
    # A standalone check (upload_id=None) for this user.
    client.post("/fact-check", headers=headers, data={"claim": "standalone claim"})
    # An embedded check (upload_id set) for this same user — must NOT appear.
    with open(SAMPLE_IMAGE, "rb") as f:
        upload_resp = client.post("/analyze/image", headers=headers,
                                   files={"file": ("fake_10.jpg", f, "image/jpeg")})
    client.post("/fact-check", headers=headers,
                data={"claim": "embedded claim", "upload_id": str(upload_resp.json()["id"])})
    # Another user's standalone check — must NOT appear.
    _, other_headers = _signup_and_login("factrecentother")
    client.post("/fact-check", headers=other_headers, data={"claim": "someone else's claim"})

    resp = client.get("/fact-checks/recent", headers=headers)
    assert resp.status_code == 200, resp.text
    claims = [fc["claim"] for fc in resp.json()]
    assert claims == ["standalone claim"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k fact_check -v`
Expected: FAIL — `404 Not Found` on every request (the route doesn't exist yet).

- [ ] **Step 3: Write the endpoint**

Add `import fact_check` near the top of `backend/main.py`, alongside the other local-module imports (`import models, schemas, auth`). Then add the endpoint, placed after `/check-duplicate` and before `/analyze/image` (same ordering logic as the existing cheap-check-before-expensive-check endpoints):

```python
@app.post("/fact-check", response_model=schemas.FactCheckOut)
def fact_check_endpoint(
    claim: str = Form(...), upload_id: int = Form(None), file: UploadFile = File(None),
    db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user),
):
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_count = db.query(models.FactCheck).filter(
        models.FactCheck.user_id == current_user.id, models.FactCheck.created_at >= today_start,
    ).count()
    if today_count >= FACT_CHECK_DAILY_LIMIT:
        raise HTTPException(
            status_code=429,
            detail=f"You've reached today's limit of {FACT_CHECK_DAILY_LIMIT} fact-checks. Try again tomorrow.",
        )

    media_path = None
    saved_media_path = None  # only set (and persisted) for a fresh standalone upload
    if upload_id is not None:
        upload = db.query(models.Upload).filter(
            models.Upload.id == upload_id, models.Upload.user_id == current_user.id,
        ).first()
        if not upload:
            raise HTTPException(status_code=404, detail="Upload not found")
        media_path = upload.file_path
    elif file is not None:
        file_path = os.path.join(UPLOAD_DIR, file.filename)
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        try:
            if file.content_type and file.content_type.startswith("video"):
                frames = extract_frames_from_video(file_path, max_frames=10)
                if not frames:
                    raise ValueError("no frames")
                mid_frame = frames[len(frames) // 2][0]
                media_path = os.path.join(UPLOAD_DIR, f"factcheck_frame_{file.filename}.jpg")
                mid_frame.convert("RGB").save(media_path, quality=90)
            else:
                pil_image = Image.open(file_path)
                pil_image.verify()
                media_path = file_path
        except Exception:
            os.remove(file_path)
            raise HTTPException(
                status_code=400,
                detail="This doesn't look like a valid image or video file.",
            )
        saved_media_path = media_path

    result = fact_check.run_fact_check(claim, image_path=media_path)

    record = models.FactCheck(
        user_id=current_user.id, upload_id=upload_id, claim=claim,
        verdict=result["verdict"], explanation=result["explanation"],
        sources=result["sources"], media_path=saved_media_path,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@app.get("/fact-checks/recent", response_model=list[schemas.FactCheckOut])
def recent_fact_checks(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Feeds the standalone Fact Check page's "your recent checks" list —
    standalone checks only (upload_id is null); a check attached to a
    specific upload already shows up on that upload's own result/history
    instead, so it's not duplicated here."""
    return (
        db.query(models.FactCheck)
        .filter(models.FactCheck.user_id == current_user.id, models.FactCheck.upload_id.is_(None))
        .order_by(models.FactCheck.created_at.desc())
        .limit(10)
        .all()
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k "fact_check or recent_fact_checks" -v`
Expected: all pass (7 new tests in this task, plus the ones from Tasks 1/3/4/5 still passing). Then run the full suite once to confirm no regressions: `../venv/Scripts/python.exe -m pytest tests/ -q` — expect only the pre-existing 3 skips (missing local ffmpeg/sample-video fixture), everything else green.

- [ ] **Step 5: Commit**

```bash
git add backend/main.py backend/tests/test_api.py
git commit -m "Add the POST /fact-check and GET /fact-checks/recent endpoints"
```

---

### Task 7: Profile-stats-card integration (backend)

**Files:**
- Modify: `backend/main.py`
- Modify: `backend/schemas.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Modifies: `compute_user_stats(user, uploads)` → `compute_user_stats(user, uploads, fact_checks)`.
- Produces: new `UserStatsOut` fields `fact_checks_total: int`, `fact_checks_today: int`, `fact_checks_daily_limit: int`.

- [ ] **Step 1: Write the failing test**

```python
def test_compute_user_stats_includes_fact_check_breakdown():
    user = type("U", (), {"email": "e", "username": "u", "created_at": datetime.utcnow()})()
    today = datetime.utcnow()
    yesterday = today - timedelta(days=1)
    fact_checks = [
        type("F", (), {"verdict": "SUPPORTED", "created_at": today})(),
        type("F", (), {"verdict": "SUPPORTED", "created_at": today})(),
        type("F", (), {"verdict": "CONTRADICTED", "created_at": yesterday})(),
    ]
    stats = main.compute_user_stats(user, [], fact_checks)

    assert stats["verdict_breakdown"]["fact_check"] == {"SUPPORTED": 2, "CONTRADICTED": 1}
    assert stats["fact_checks_total"] == 3
    assert stats["fact_checks_today"] == 2  # only today's rows
    assert stats["fact_checks_daily_limit"] == main.FACT_CHECK_DAILY_LIMIT


def test_compute_user_stats_handles_zero_fact_checks():
    user = type("U", (), {"email": "e", "username": "u", "created_at": datetime.utcnow()})()
    stats = main.compute_user_stats(user, [], [])
    assert stats["verdict_breakdown"]["fact_check"] == {}
    assert stats["fact_checks_total"] == 0
    assert stats["fact_checks_today"] == 0


def test_get_my_stats_includes_fact_check_fields(monkeypatch):
    _, headers = _signup_and_login("factstats")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "e", "sources": [],
    })
    client.post("/fact-check", headers=headers, data={"claim": "x"})

    resp = client.get("/me/stats", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["fact_checks_total"] == 1
    assert data["fact_checks_today"] == 1
    assert data["verdict_breakdown"]["fact_check"]["SUPPORTED"] == 1
```

(If `timedelta` isn't already imported at the top of `test_api.py`, add it to the existing `from datetime import ...` line.)

- [ ] **Step 2: Run test to verify it fails**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k "compute_user_stats_includes_fact_check or compute_user_stats_handles_zero or get_my_stats_includes_fact_check" -v`
Expected: FAIL — `TypeError: compute_user_stats() missing 1 required positional argument: 'fact_checks'`

- [ ] **Step 3: Update `compute_user_stats` and `get_my_stats`**

In `backend/main.py`, change the signature and body of `compute_user_stats`:

```python
def compute_user_stats(user, uploads, fact_checks):
```

Inside the function, right before the `return {` line, add:

```python
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    fact_check_today_count = sum(1 for f in fact_checks if f.created_at >= today_start)
```

Inside the `return {` dict, add two entries: one to the existing `"verdict_breakdown": {...}` block, and two new top-level keys:

```python
        "verdict_breakdown": {
            "image": verdict_counts(images),
            "deepfake_faceswap": verdict_counts(deepfake_videos),
            "ai_generated_video": verdict_counts(ai_gen_videos),
            "fact_check": verdict_counts(fact_checks),
        },
```

```python
        "fact_checks_total": len(fact_checks),
        "fact_checks_today": fact_check_today_count,
        "fact_checks_daily_limit": FACT_CHECK_DAILY_LIMIT,
```

Update `get_my_stats` to fetch and pass fact checks:

```python
@app.get("/me/stats", response_model=schemas.UserStatsOut)
def get_my_stats(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    uploads = db.query(models.Upload).filter(models.Upload.user_id == current_user.id).all()
    fact_checks = db.query(models.FactCheck).filter(models.FactCheck.user_id == current_user.id).all()
    return compute_user_stats(current_user, uploads, fact_checks)
```

In `backend/schemas.py`, add to `UserStatsOut`:

```python
    fact_checks_total: int
    fact_checks_today: int
    fact_checks_daily_limit: int
```

- [ ] **Step 4: Run test to verify it passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api.py -k "compute_user_stats or get_my_stats" -v`
Expected: all pass, including the pre-existing `compute_user_stats`/`get_my_stats` tests (their calls now need a third `fact_checks` argument — check for any other call sites with `grep -n "compute_user_stats(" backend/` and update them to pass `[]` or real data as appropriate).

- [ ] **Step 5: Run the full backend suite, then commit**

Run: `../venv/Scripts/python.exe -m pytest tests/ -q` — expect only the pre-existing 3 skips.

```bash
git add backend/main.py backend/schemas.py backend/tests/test_api.py
git commit -m "Add fact-check stats to the profile stats card (backend)"
```

---

### Task 8: `api.js` — `factCheck()` call

**Files:**
- Modify: `frontend/src/api.js`
- Test: `frontend/src/api.test.js`

**Interfaces:**
- Produces: `factCheck(claim: string, uploadId?: number, file?: File) -> Promise<AxiosResponse>`, `getRecentFactChecks() -> Promise<AxiosResponse>`.

- [ ] **Step 1: Write the failing test**

Add to `frontend/src/api.test.js` (check the existing file's mocking setup first — it mocks `axios` via `jest.mock('axios')`, follow that exact pattern):

```javascript
describe('factCheck', () => {
  it('posts a multipart form with the claim and optional upload_id/file', async () => {
    axios.post.mockResolvedValueOnce({ data: { id: 1, verdict: 'SUPPORTED' } });
    localStorage.setItem('token', 'test-token');

    const result = await factCheck('the sky is blue', 42, null);

    expect(axios.post).toHaveBeenCalledWith(
      `${API_URL}/fact-check`,
      expect.any(FormData),
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer test-token' }) }),
    );
    expect(result.data.verdict).toBe('SUPPORTED');
  });
});

describe('getRecentFactChecks', () => {
  it("gets the current user's standalone fact-check history", async () => {
    axios.get.mockResolvedValueOnce({ data: [{ id: 1, claim: 'x', verdict: 'SUPPORTED' }] });
    localStorage.setItem('token', 'test-token');

    const result = await getRecentFactChecks();

    expect(axios.get).toHaveBeenCalledWith(
      `${API_URL}/fact-checks/recent`,
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer test-token' }) }),
    );
    expect(result.data).toHaveLength(1);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- --watchAll=false api.test.js`
Expected: FAIL — `factCheck is not a function` / import error.

- [ ] **Step 3: Write the implementation**

In `frontend/src/api.js`, after `analyzeAudio`:

```javascript
export const factCheck = (claim, uploadId, file) => {
  const formData = new FormData();
  formData.append('claim', claim);
  if (uploadId != null) formData.append('upload_id', uploadId);
  if (file) formData.append('file', file);
  return axios.post(`${API_URL}/fact-check`, formData, authHeader());
};

export const getRecentFactChecks = () =>
  axios.get(`${API_URL}/fact-checks/recent`, authHeader());
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- --watchAll=false api.test.js`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/src/api.js frontend/src/api.test.js
git commit -m "Add the factCheck API call"
```

---

### Task 9: `dashboardHelpers.js` — verdict badge colors

**Files:**
- Modify: `frontend/src/utils/dashboardHelpers.js`
- Test: a new `describe` block in whichever existing test file covers `dashboardHelpers.js` (check with `grep -rn "badgeClass" frontend/src --include=*.test.js` first — add alongside the existing `badgeClass` tests if a dedicated test file exists, otherwise add to `App.test.js` next to its other helper-function tests).

**Interfaces:**
- Modifies: `badgeClass(verdict: string) -> string` — adds three new verdict strings.

- [ ] **Step 1: Write the failing test**

```javascript
describe('badgeClass — fact-check verdicts', () => {
  it('maps SUPPORTED to the real (green) class', () => {
    expect(badgeClass('SUPPORTED')).toBe('real');
  });
  it('maps CONTRADICTED to the fake (red) class', () => {
    expect(badgeClass('CONTRADICTED')).toBe('fake');
  });
  it('maps UNCLEAR to the uncertain (amber) class', () => {
    expect(badgeClass('UNCLEAR')).toBe('uncertain');
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- --watchAll=false -t "fact-check verdicts"`
Expected: FAIL — `expect(received).toBe(expected)` with `received = ''`.

- [ ] **Step 3: Write the implementation**

In `frontend/src/utils/dashboardHelpers.js`, inside `badgeClass`, add three lines before the final `return '';`:

```javascript
  if (v === 'supported') return 'real';
  if (v === 'contradicted') return 'fake';
  if (v === 'unclear') return 'uncertain';
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- --watchAll=false -t "fact-check verdicts"`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/src/utils/dashboardHelpers.js
git commit -am "Map fact-check verdicts to existing badge colors"
```

---

### Task 10: `FactCheckResult.js` — shared result component

**Files:**
- Create: `frontend/src/components/FactCheckResult.js`
- Test: `frontend/src/components/FactCheckResult.test.js`

**Interfaces:**
- Consumes: `badgeClass` (Task 9).
- Produces: `<FactCheckResult result={factCheckObject} />` — `result` matches the `FactCheckOut` schema shape (`verdict`, `explanation`, `sources`). Renders `null` when `result` is falsy.

- [ ] **Step 1: Write the failing test**

```javascript
import { render, screen } from '@testing-library/react';
import FactCheckResult from './FactCheckResult';

describe('FactCheckResult', () => {
  it('renders nothing when there is no result', () => {
    const { container } = render(<FactCheckResult result={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders the verdict badge, explanation, and sources', () => {
    render(<FactCheckResult result={{
      verdict: 'SUPPORTED',
      explanation: 'Multiple sources confirm this.',
      sources: [{ title: 'Example Source', url: 'https://example.com', snippet: 'snippet text' }],
    }} />);

    expect(screen.getByText('SUPPORTED')).toBeInTheDocument();
    expect(screen.getByText('Multiple sources confirm this.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Example Source' })).toHaveAttribute('href', 'https://example.com');
    expect(screen.getByText(/not a definitive verdict/i)).toBeInTheDocument();
  });

  it('renders with no sources for an UNCERTAIN result', () => {
    render(<FactCheckResult result={{
      verdict: 'UNCERTAIN', explanation: 'No relevant sources were found.', sources: null,
    }} />);
    expect(screen.getByText('UNCERTAIN')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- --watchAll=false FactCheckResult`
Expected: FAIL — cannot find module `./FactCheckResult`.

- [ ] **Step 3: Write the component**

```javascript
import { badgeClass } from '../utils/dashboardHelpers';

function FactCheckResult({ result }) {
  if (!result) return null;

  return (
    <div className="fact-check-result">
      <div className={`verdict-badge ${badgeClass(result.verdict)}`}>{result.verdict}</div>
      {result.explanation && <p className="fact-check-explanation">{result.explanation}</p>}
      {result.sources && result.sources.length > 0 && (
        <ul className="fact-check-sources">
          {result.sources.map((s, i) => (
            <li key={i}>
              <a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a>
              {s.snippet && <span className="fact-check-source-snippet"> — {s.snippet}</span>}
            </li>
          ))}
        </ul>
      )}
      <p className="fact-check-disclaimer">
        AI-assisted analysis — check the sources yourself, not a definitive verdict.
      </p>
    </div>
  );
}

export default FactCheckResult;
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- --watchAll=false FactCheckResult`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/FactCheckResult.js frontend/src/components/FactCheckResult.test.js
git commit -m "Add the shared FactCheckResult component"
```

---

### Task 11: Embed the fact-check section into `AnalysisResult.js`

**Files:**
- Modify: `frontend/src/components/AnalysisResult.js`
- Modify: `frontend/src/pages/dashboard/ImageCheck.test.js`

**Interfaces:**
- Consumes: `factCheck` (Task 8), `FactCheckResult` (Task 10).
- Produces: a new section inside `AnalysisResult`, scoped to `result.id` as the `upload_id`.

- [ ] **Step 1: Write the failing test**

`AnalysisResult` is rendered by `ImageCheck.js` (and `VideoCheck.js`/`AudioCheck.js` identically), which already has a working render-to-populated-result test (`ImageCheck.test.js:71`, "a matching file enables Analyze..."). Add this test to `ImageCheck.test.js`, following that exact same setup:

```javascript
import { factCheck } from '../../api';  // add to the existing api import list at the top of the file

test('a result can be fact-checked, and the verdict renders inline', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 1, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });
  factCheck.mockResolvedValueOnce({
    data: { verdict: 'SUPPORTED', explanation: 'Confirmed by multiple sources.', sources: [] },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  const claimBox = screen.getByPlaceholderText(/claim about this/i);
  fireEvent.change(claimBox, { target: { value: 'this is AI-generated' } });
  fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

  expect(await screen.findByText('SUPPORTED')).toBeInTheDocument();
  expect(factCheck).toHaveBeenCalledWith('this is AI-generated', 1, undefined);
});
```

`factCheck` needs adding to the existing `jest.mock('../../api')` auto-mock's imported names at the top of `ImageCheck.test.js` (it already imports and uses `analyzeImage`, `checkDuplicate`, etc. from the same module — add `factCheck` to that same `import { ... } from '../../api'` line).

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- --watchAll=false ImageCheck.test.js`
Expected: FAIL — placeholder text `/claim about this/i` not found.

- [ ] **Step 3: Add the section**

In `frontend/src/components/AnalysisResult.js`:

Add to the imports:
```javascript
import { factCheck } from '../api';
import FactCheckResult from './FactCheckResult';
```

Add state near the top of the component body (alongside the existing `useState` calls):
```javascript
  const [claimText, setClaimText] = useState('');
  const [factCheckResult, setFactCheckResult] = useState(null);
  const [factCheckSubmitting, setFactCheckSubmitting] = useState(false);
  const [factCheckError, setFactCheckError] = useState('');
```

Reset it alongside the existing `selectedFrame` reset effect:
```javascript
  useEffect(() => {
    setSelectedFrame(null);
    setClaimText('');
    setFactCheckResult(null);
    setFactCheckError('');
  }, [result?.id]);
```

Add a handler function near `onDownload`:
```javascript
  const onFactCheck = async () => {
    setFactCheckError('');
    setFactCheckSubmitting(true);
    try {
      const res = await factCheck(claimText, result.id, undefined);
      setFactCheckResult(res.data);
    } catch (err) {
      setFactCheckError(getErrorMessage(err, 'Could not check this claim. Please try again.'));
    } finally {
      setFactCheckSubmitting(false);
    }
  };
```

Add the JSX section — place it after the `report-detail` block (right before that block's closing `)}`), matching the existing "gated section" style used throughout this file:

```jsx
          <div className="fact-check-section">
            <h3>Fact-check a claim about this {result.media_type}</h3>
            <textarea
              className="fact-check-claim-input"
              placeholder="e.g. 'this video shows yesterday's flooding in Karachi' — claim about this upload"
              value={claimText}
              onChange={(e) => setClaimText(e.target.value)}
            />
            <button
              className="btn analyze-btn"
              onClick={onFactCheck}
              disabled={!claimText.trim() || factCheckSubmitting}
            >
              {factCheckSubmitting ? 'Checking…' : 'Check Claim'}
            </button>
            {factCheckError && <p className="error-text">{factCheckError}</p>}
            <FactCheckResult result={factCheckResult} />
          </div>
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- --watchAll=false ImageCheck.test.js`
Expected: all pass, including the pre-existing tests in that file.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/AnalysisResult.js frontend/src/pages/dashboard/ImageCheck.test.js
git commit -m "Embed a fact-check section into AnalysisResult"
```

---

### Task 12: Standalone `FactCheck.js` page, route, and sidebar nav item

**Files:**
- Create: `frontend/src/pages/dashboard/FactCheck.js`
- Create: `frontend/src/pages/dashboard/FactCheck.test.js`
- Modify: `frontend/src/components/Sidebar.js`
- Modify: `frontend/src/App.js`

**Interfaces:**
- Consumes: `factCheck`, `getRecentFactChecks` (Task 8), `FactCheckResult` (Task 10).
- Produces: route `/dashboard/factcheck`.

- [ ] **Step 1: Write the failing test**

```javascript
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import FactCheck from './FactCheck';
import { factCheck, getRecentFactChecks } from '../../api';

jest.mock('../../api');

function renderPage() {
  return render(<MemoryRouter><FactCheck /></MemoryRouter>);
}

beforeEach(() => {
  getRecentFactChecks.mockResolvedValue({ data: [] });
});

describe('FactCheck standalone page', () => {
  it('submits a typed claim with no media and renders the result', async () => {
    factCheck.mockResolvedValueOnce({
      data: { verdict: 'CONTRADICTED', explanation: 'Debunked.', sources: [] },
    });
    renderPage();

    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'the moon is made of cheese' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    await waitFor(() => expect(screen.getByText('CONTRADICTED')).toBeInTheDocument());
    expect(factCheck).toHaveBeenCalledWith('the moon is made of cheese', undefined, undefined);
  });

  it('includes an uploaded file in the request when one is attached', async () => {
    factCheck.mockResolvedValueOnce({ data: { verdict: 'UNCLEAR', explanation: 'e', sources: [] } });
    renderPage();

    const file = new File(['fake-bytes'], 'photo.jpg', { type: 'image/jpeg' });
    fireEvent.change(screen.getByLabelText(/attach an image or video/i), { target: { files: [file] } });
    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'claim about the photo' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    await waitFor(() => expect(factCheck).toHaveBeenCalledWith('claim about the photo', undefined, file));
  });

  it('loads and renders recent standalone checks on mount', async () => {
    getRecentFactChecks.mockResolvedValue({
      data: [{ id: 5, claim: 'an earlier claim', verdict: 'SUPPORTED', explanation: 'e', sources: [] }],
    });
    renderPage();
    expect(await screen.findByText('an earlier claim')).toBeInTheDocument();
  });

  it('prepends a new check to the recent list after submitting', async () => {
    factCheck.mockResolvedValueOnce({
      data: { id: 9, claim: 'brand new claim', verdict: 'SUPPORTED', explanation: 'e', sources: [] },
    });
    renderPage();

    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'brand new claim' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    expect(await screen.findByText('brand new claim', { selector: '.recent-fact-check-claim' })).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- --watchAll=false FactCheck.test.js`
Expected: FAIL — cannot find module `./FactCheck`.

- [ ] **Step 3: Write the page, add the route, add the nav item**

`frontend/src/pages/dashboard/FactCheck.js`:

```javascript
import { useEffect, useState } from 'react';
import { factCheck, getRecentFactChecks, getErrorMessage } from '../../api';
import FactCheckResult from '../../components/FactCheckResult';

function FactCheck() {
  const [claim, setClaim] = useState('');
  const [file, setFile] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [recent, setRecent] = useState([]);

  useEffect(() => {
    getRecentFactChecks().then((res) => setRecent(res.data)).catch(() => {});
  }, []);

  const onSubmit = async () => {
    setError('');
    setSubmitting(true);
    try {
      const res = await factCheck(claim, undefined, file || undefined);
      setResult(res.data);
      setRecent((prev) => [res.data, ...prev]);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not check this claim. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="dashboard-page">
      <h1>Fact Check</h1>
      <textarea
        className="fact-check-claim-input"
        placeholder="Enter a claim to fact-check"
        value={claim}
        onChange={(e) => setClaim(e.target.value)}
      />
      <label htmlFor="fact-check-file">Attach an image or video (optional)</label>
      <input
        id="fact-check-file"
        type="file"
        accept="image/*,video/*"
        onChange={(e) => setFile(e.target.files[0] || null)}
      />
      <button
        className="btn analyze-btn"
        onClick={onSubmit}
        disabled={!claim.trim() || submitting}
      >
        {submitting ? 'Checking…' : 'Check Claim'}
      </button>
      {error && <p className="error-text">{error}</p>}
      <FactCheckResult result={result} />

      {recent.length > 0 && (
        <div className="recent-fact-checks">
          <h3>Your recent checks</h3>
          <ul>
            {recent.map((fc) => (
              <li key={fc.id} className="recent-fact-check-row">
                <span className={`badge ${badgeClass(fc.verdict)}`}>{fc.verdict}</span>
                <span className="recent-fact-check-claim">{fc.claim}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default FactCheck;
```

`badgeClass` needs importing too — add `import { badgeClass } from '../../utils/dashboardHelpers';` alongside the other imports.

In `frontend/src/App.js`, add the import near the other dashboard page imports and the route inside the `/dashboard` nested routes (after `audio`):

```javascript
<Route path="factcheck" element={<FactCheck />} />
```

In `frontend/src/components/Sidebar.js`, add `CircleCheck` (or another already-available `lucide-react` icon — check `grep -n "from 'lucide-react'" frontend/src/components/Sidebar.js` for what's already imported and pick a distinct, available one) to the import line, and a new entry to `NAV_ITEMS` after `audio`:

```javascript
{ to: '/dashboard/factcheck', label: 'Fact Check', icon: CircleCheck },
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- --watchAll=false FactCheck.test.js`
Expected: PASS. Then run the full frontend suite: `cd frontend && npm test -- --watchAll=false` — expect everything green (no prior tests reference the old `NAV_ITEMS` length directly; if `Sidebar.test.js` does assert an exact nav-item count, update that one assertion).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/dashboard/FactCheck.js frontend/src/pages/dashboard/FactCheck.test.js frontend/src/App.js frontend/src/components/Sidebar.js
git commit -m "Add the standalone Fact Check page, route, and sidebar nav item"
```

---

### Task 13: Profile-stats-card integration (frontend)

**Files:**
- Modify: `frontend/src/pages/dashboard/Overview.js`
- Modify: `frontend/src/pages/dashboard/Overview.test.js`

**Interfaces:**
- Consumes: `stats.fact_checks_today`, `stats.fact_checks_daily_limit`, `stats.fact_checks_total`, `stats.verdict_breakdown.fact_check` (Task 7).

- [ ] **Step 1: Write the failing test**

Check `Overview.test.js` first for its existing stats-fixture shape (likely an `emptyStats`/mock-stats object from `test-utils/renderWithProviders.js`) and extend that fixture with the new fields, then add:

```javascript
Add to `frontend/src/pages/dashboard/Overview.test.js`, matching its existing `getMyStats`/`emptyStats`/`renderWithProviders` pattern exactly (see e.g. the test at line 42, "shows real totals, verdict breakdown, and trust signals from the API"):

```javascript
test('shows the daily fact-check usage counter', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, fact_checks_today: 3, fact_checks_daily_limit: 10 } });
  renderWithProviders(<Overview />);
  expect(await screen.findByText('3/10')).toBeInTheDocument();
  expect(screen.getByText(/fact-checks today/i)).toBeInTheDocument();
});

test('shows the Fact Checks row only when at least one exists', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, fact_checks_total: 0 } });
  renderWithProviders(<Overview />);
  await screen.findByText(/fact-checks today/i);  // wait for stats to finish loading
  expect(screen.queryByText('Fact Checks')).not.toBeInTheDocument();
});

test('renders fact-check verdict badges when checks exist', async () => {
  getMyStats.mockResolvedValue({
    data: {
      ...emptyStats, total_scans: 1, fact_checks_total: 2,
      verdict_breakdown: { ...emptyStats.verdict_breakdown, fact_check: { SUPPORTED: 1, UNCLEAR: 1 } },
    },
  });
  renderWithProviders(<Overview />);
  expect(await screen.findByText('Fact Checks')).toBeInTheDocument();
  expect(screen.getByText('SUPPORTED 1')).toBeInTheDocument();
  expect(screen.getByText('UNCLEAR 1')).toBeInTheDocument();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- --watchAll=false Overview.test.js`
Expected: FAIL — text not found.

- [ ] **Step 3: Add the stat tile and the 4th row**

In `frontend/src/pages/dashboard/Overview.js`, add a new stat tile right after the existing `Avg. Confidence` tile (which ends at line 65, closing the `profile-stat` div that also wraps Total Scans/Images/Videos):

```jsx
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.fact_checks_today}/{stats.fact_checks_daily_limit}</div>
          <div className="profile-stat-label">Fact-checks today</div>
        </div>
```

And a 4th conditional verdict row, copied exactly from the existing "AI-Generated Video" row's structure (lines 90-99), placed right after it, still inside the same `{stats.total_scans > 0 && (...)}` wrapper:

```jsx
          {stats.fact_checks_total > 0 && (
            <div className="profile-breakdown-row">
              <span className="profile-breakdown-label">Fact Checks</span>
              <span className="profile-breakdown-values">
                {Object.entries(stats.verdict_breakdown.fact_check).map(([v, c]) => (
                  <span key={v} className={`badge ${badgeClass(v)}`}>{v} {c}</span>
                ))}
              </span>
            </div>
          )}
```

One real design choice here: this 4th row is gated on `stats.fact_checks_total > 0`, independently of `stats.total_scans` (uploads) — a user could have fact-checks with zero uploads (an all-standalone user), so it must not be nested inside any upload-count-only condition beyond the existing outer `total_scans > 0` wrapper... but that outer wrapper is itself gated on *uploads*, which would hide this row for an all-standalone-fact-check user with zero uploads. Fix: change the outer wrapper's condition from `{stats.total_scans > 0 && (` to `{(stats.total_scans > 0 || stats.fact_checks_total > 0) && (` so the breakdown section shows up for either kind of activity.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- --watchAll=false Overview.test.js`
Expected: PASS. Then the full frontend suite once more: `cd frontend && npm test -- --watchAll=false`

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/dashboard/Overview.js frontend/src/pages/dashboard/Overview.test.js
git commit -m "Add fact-check stats to the profile stats card (frontend)"
```

---

### Task 14: Full-suite verification and MODEL_CARD/README note

**Files:**
- Modify: `MODEL_CARD.md` or `README.md` (whichever this project's convention uses for a new-feature summary — check which one documents the shareable-certificate/QR-verification features, via `grep -ln "QR verification\|shareable certificate" MODEL_CARD.md README.md`, and add to that same one)

- [ ] **Step 1: Run the full backend suite**

Run (from `backend/`): `../venv/Scripts/python.exe -m pytest tests/ -q`
Expected: all green except the pre-existing 3 skips (missing local ffmpeg/sample-video fixture — unrelated to this feature).

- [ ] **Step 2: Run the full frontend suite**

Run (from `frontend/`): `npm test -- --watchAll=false`
Expected: all green.

- [ ] **Step 3: Add a short entry to the project's feature-documentation file**

Follow the exact structure of the existing QR-verification or shareable-certificate entry in that file (section heading, what it does, the cost model, the daily cap, what was deliberately left out of scope per the spec) — write real prose, not a placeholder, matching that file's established voice (honest about limitations, specific numbers).

- [ ] **Step 4: Commit**

```bash
git add MODEL_CARD.md  # or README.md, whichever was chosen in Step 3
git commit -m "Document the fact-checking assistant feature"
```
