# Fact-Checking Assistant — Design Spec

**Date:** 2026-10-25
**Status:** Approved for implementation planning

## Problem

DeepGuard verifies whether media is synthetic, but says nothing about whether a *claim* attached to a piece of media is actually true. A user who uploads a video and wants to check "this shows yesterday's flooding in Karachi" currently has no way to do that inside the app.

This is the riskiest/most expensive item on the project's own feature-wishlist grading (see memory: `deepguard_advanced_feature_wishlist_gradings.md`) — it's the first feature to call an external LLM and the first to carry a real, ongoing per-use cost. Both are accepted trade-offs for this build, scoped deliberately below.

## Scope

**In scope:**
- A user types a claim and gets back SUPPORTED / CONTRADICTED / UNCLEAR with a short explanation and cited sources.
- Two entry points sharing one backend call:
  1. **Embedded** — a new section in the existing `AnalysisResult.js`, attached to an already-analyzed upload.
  2. **Standalone** — a new `/dashboard/factcheck` page, with its own optional image/video upload (does not require running a deepfake/AI-generation check first).
- When media is attached (either entry point), Claude's vision input is given the image (or one representative video frame) so it can reason about what's actually depicted, not just the claim text.
- A hard daily cap of **10 fact-checks per user**, to bound cost/abuse.

**Explicitly out of scope (not this build):**
- No confirmation/self-service-review step — matches this app's product-wide decision (see memory: `deepguard_self_service_verdict_confirmation.md`) to never ask an uploader to confirm a result.
- No numeric confidence score on the verdict — an LLM's self-reported confidence would be fake precision next to this app's calibrated CNN confidences; only the three flat categories.
- No agentic re-search loop. Claude gets exactly one Brave Search call's worth of results per check. If a user finds the result thin, they re-run the check themselves (optionally rephrasing the claim) rather than Claude deciding on its own to search again. This was an explicit cost/simplicity trade-off (see Cost Model below).
- No claim auto-extraction from video audio/captions (speech transcription isn't built yet — the user always types the claim).
- No History-page integration — standalone checks get their own lightweight "recent checks" list within the Fact Check page itself, not a change to the existing upload-shaped History table/schema.

## Architecture & Data Flow

```
Entry point 1 (embedded)          Entry point 2 (standalone)
AnalysisResult.js                 FactCheck.js
  claim box, upload_id set          claim box + optional file upload
         \                                /
          \--------- POST /fact-check ---/
                          |
                 1. Daily-cap check: count today's fact_checks rows
                    (UTC calendar day) for current_user.id; if already
                    10, reject (this would-be 11th check) with a
                    clear message, before any external call is made.
                 2. Resolve media:
                    - upload_id given -> reuse that Upload's existing
                      file_path, no new upload needed.
                    - file given (standalone) -> validate (same
                      Pillow/OpenCV content check as /analyze/image
                      and /analyze/video) and save it.
                    - video -> extract one representative frame via
                      the existing extract_frames_from_video (10
                      sampled frames; use the middle one, index 4-5,
                      for a deterministic, simple choice), since
                      Claude's vision input takes a single image.
                 3. Brave Search(claim) -> top 5 results (title, url,
                    snippet). One call. No re-search loop.
                 4. Zero results -> verdict = UNCERTAIN ("no relevant
                    sources found"), skip the Claude call entirely.
                    Mirrors the quality-gate-before-inference pattern
                    used everywhere else in this app.
                 5. Otherwise: call Claude Haiku 4.5 with the claim,
                    the 5 snippets, and the image (if any), requesting
                    strict structured JSON output: verdict, a short
                    explanation, and which source indices were used.
                 6. Store the full record to fact_checks; return the
                    result to the frontend.
```

## Data Model

New table `fact_checks`:

| Field | Type | Notes |
|---|---|---|
| `id` | Integer (PK) | |
| `user_id` | Integer (FK -> users) | |
| `upload_id` | Integer (FK -> uploads), nullable | Null = standalone check |
| `claim` | String | The user-typed claim |
| `verdict` | String | `SUPPORTED` / `CONTRADICTED` / `UNCLEAR` / `UNCERTAIN` (no-evidence-found case) |
| `explanation` | String | Claude's short reasoning, or the UNCERTAIN reason |
| `sources` | JSON, nullable | `[{title, url, snippet}]` of the sources actually cited; null when UNCERTAIN |
| `media_path` | String, nullable | Set only for a standalone check with a fresh upload; null when `upload_id` is set (reuse that upload's own file) or when no media was given at all |
| `created_at` | DateTime | |

## Backend

- **New endpoint** `POST /fact-check` — multipart form, matching the existing `/analyze/*` convention: `claim` (required), `upload_id` (optional int), `file` (optional UploadFile). Auth required (JWT).
- **New env vars**: `ANTHROPIC_API_KEY`, `BRAVE_API_KEY`. Both get the same DEV MODE fallback already used for `BREVO_API_KEY` — if unset, log what would have been sent instead of making the real call, so local dev and the test suite never need real keys or real network access.
- **New dependency**: `anthropic` (official Python SDK) added to `backend/requirements.txt`. Brave Search is a plain REST GET call — no SDK needed, use the same lightweight `urllib.request` pattern already used for the Brevo email integration rather than adding a new HTTP library.
- **Structured output**: the Claude call uses `output_config.format` (JSON schema) to guarantee a parseable `{verdict, explanation, cited_source_indices}` response rather than parsing free text — avoids a whole class of "the model almost formatted it right" bugs.
- **Model**: `claude-haiku-4-5`, no extended thinking (this is a classification/extraction-shaped task, not multi-step reasoning), low/medium effort.
- **Daily cap**: a single `FACT_CHECK_DAILY_LIMIT = 10` constant (same file, same pattern as every other tunable threshold in `main.py`, e.g. `BLUR_VARIANCE_THRESHOLD`) — read by both the `/fact-check` endpoint's cap check and `compute_user_stats` (below), so the limit is never duplicated as a magic number in two places. The endpoint counts today's `fact_checks` rows (UTC calendar day, matching this app's existing `datetime.utcnow()` convention everywhere else — no per-user timezone handling exists in this codebase) for `current_user.id`; the request that would create the 11th row today is rejected with HTTP 429 before any external call is made.

## Frontend

- **New page** `frontend/src/pages/dashboard/FactCheck.js` — claim textarea, optional file input (reusing the existing upload-input styling), "Check Claim" button, a short "your recent checks" list below (queries `fact_checks` scoped to `upload_id IS NULL` for this user).
- **New sidebar nav item** "Fact Check", route `/dashboard/factcheck`.
- **New shared component** `frontend/src/components/FactCheckResult.js` — verdict badge (green/red/amber, reusing existing `--green`/`--red`/`--amber` tokens), explanation text, a clickable source list, and a disclaimer ("AI-assisted analysis — check the sources yourself, not a definitive verdict"). Used by both `FactCheck.js` and the embedded section.
- **`AnalysisResult.js`** gets a new collapsible section — "Fact-check a claim about this [image/video]" — empty claim box + button, rendering the same `FactCheckResult` inline when a result exists, scoped to that upload's `id`.
- **`api.js`**: one new `factCheck(claim, uploadId, file)` call.

## Error Handling

- Daily cap exceeded -> HTTP 429, specific message, surfaced in the UI without a stack trace.
- Brave Search API failure/timeout -> treated the same as zero results: honest UNCERTAIN, not a hard error, so a transient third-party outage doesn't break the feature for the user.
- Claude API failure (rate limit, timeout, refusal) -> HTTP 503-style "fact-check temporarily unavailable, try again," matching this app's existing defensive-load/graceful-degradation pattern for every other model.
- Malformed/unreadable uploaded file on the standalone path -> HTTP 400 with the same specific-reason messaging as `/analyze/image` and `/analyze/video`.

## Cost Model (measured, not assumed — see conversation that produced this spec)

- Claude Haiku 4.5: $1.00 / $5.00 per 1M input/output tokens.
- Brave Search API (Search Plan): $5 per 1,000 requests ($0.005/search), $5 free credit/month (~first 1,000 searches free).
- **Per check: ~$0.01** (one Brave call + Claude tokens for claim + 5 snippets + optional image + short structured output).
- At 100 checks/day (~3,000/month): ~$24/month (first 1,000 Brave searches free).
- At 1,000 checks/day (~30,000/month): ~$286/month.
- The daily cap of 10/user bounds worst-case single-account cost to ~$0.10/day regardless of traffic elsewhere.

## Testing

Same conventions as the rest of this codebase:
- Backend: Brave and Claude calls monkeypatched/stubbed in `backend/tests/test_api.py` (no real network calls, no real keys required to run the suite) — a `_FakeAnthropicClient`/`_FakeBraveResponse` test-double pattern, matching the existing `_FakeAudioModel`/`_BrightnessStubModel` precedent in this file. Cases to cover: happy path with sources, zero-search-results -> UNCERTAIN with no Claude call made (assert the stub was never invoked), daily-cap rejection at the 11th check, ownership check on `upload_id` (404 for another user's upload), video path extracts and sends exactly one frame, malformed-file rejection.
- Frontend: `factCheck` mocked at the API boundary in Jest, same pattern as every other API call in this app. Cases: standalone page submit + render, embedded section submit + render inline, recent-checks list, daily-cap error message rendering.
- `compute_user_stats`: extend the existing unit tests (it's already standalone-tested, no DB needed) with cases for the new `fact_check` verdict-breakdown key, `fact_checks_today` counting only today's UTC rows (not older ones), and the zero-fact-checks case (empty breakdown, not a crash). `Overview.js`: new test asserting the 4th row only renders when `fact_checks_total > 0`, and that the "X/10 today" tile renders the real numbers from the stats response.

## Profile Stats Card Integration

The existing "Your Profile" stats card (`compute_user_stats` in `backend/main.py`, rendered by `frontend/src/pages/dashboard/Overview.js`) already shows a verdict-badge row per analysis category (Images / Deepfake-Face-Swap / AI-Generated Video, each gated on `video_checks_by_type.X > 0`, iterating `stats.verdict_breakdown.X` with `badgeClass(verdict)` for the pill color). This feature adds to the same card rather than a separate UI:

- **Daily usage counter**: a new `fact_checks_today` / `fact_checks_daily_limit` pair in the `GET /me/stats` response, rendered as "X/10 fact-checks today" near the top stat tiles (alongside Total Scans / Images / Videos / Avg. Confidence).
- **A 4th verdict-badge row**, "Fact Checks", following the exact same pattern as the three existing rows — gated on `stats.fact_checks_total > 0`, iterating `stats.verdict_breakdown.fact_check` (counts of `SUPPORTED` / `CONTRADICTED` / `UNCLEAR` / `UNCERTAIN`).

**Backend changes**, grounded in the real existing code:
- `compute_user_stats(user, uploads)` becomes `compute_user_stats(user, uploads, fact_checks)` — still a pure function over an already-fetched list (no new DB-dialect-specific SQL), matching its own docstring's stated reasoning for every existing field. Adds `verdict_breakdown["fact_check"] = verdict_counts(fact_checks)`, `fact_checks_total = len(fact_checks)`, `fact_checks_today = len([f for f in fact_checks if f.created_at.date() == datetime.utcnow().date()])`, `fact_checks_daily_limit = FACT_CHECK_DAILY_LIMIT` (the same constant the `/fact-check` endpoint's cap check uses — one source of truth, not a duplicated magic number).
- `get_my_stats` (the `GET /me/stats` endpoint) additionally queries `db.query(models.FactCheck).filter(models.FactCheck.user_id == current_user.id).all()` and passes it through.
- `schemas.UserStatsOut` gains the new fields.

**Frontend changes**:
- `badgeClass` (`frontend/src/utils/dashboardHelpers.js`) gains three cases: `supported` -> `'real'` (green, reusing the existing class), `contradicted` -> `'fake'` (red, reusing the existing class), `unclear` -> `'uncertain'` (amber, reusing the existing class) — no new CSS, same reuse-don't-invent pattern as every other verdict type already mapped here.
- `Overview.js` gets the new stat tile and the 4th conditional row, copy-pasted from the existing three with `fact_check`/`Fact Checks` substituted in — no new component needed for this part.

## Open Items / Explicit Follow-ups (not blocking this build)

- The daily cap (10) and the number of search snippets fed to Claude (5) are both easy to tune later; no admin UI for adjusting them is in scope now.
- No admin/aggregate cost dashboard — if usage needs monitoring, that's a separate follow-up.
