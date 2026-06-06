# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**youtube-music-mcp** — a remote MCP server that lets Claude create and manage a user's YouTube playlists (search tracks, create playlists, add tracks). Author / maintainer: **Utsav Jain**.

**Status: greenfield.** The planned layout below does not yet exist on disk. Build it from scratch following the contracts in this file.

---

## Tech stack

- **Language:** Python 3.12+
- **MCP framework:** `mcp` SDK (≥1.27.0) — `from mcp.server.fastmcp import FastMCP`
- **Transport:** Streamable HTTP only (`stateless_http=True`, `json_response=True`). **No stdio transport** — this is a remote server.
- **External API:** YouTube Data API v3
- **Auth:** OAuth 2.1 + PKCE (S256) on the MCP side; Google OAuth 2.0 (`youtube` scope) downstream
- **Validation:** Pydantic for all tool I/O
- **HTTP client:** `httpx` (async)
- **Config:** environment variables via a typed `Settings` object
- **Lint/format:** `ruff`; **types:** `mypy --strict`; **tests:** `pytest`
- **Hosting:** Railway (Docker)

---

## Planned repository layout

```
youtube-music-mcp/
├── app/
│   ├── server.py          # FastMCP entrypoint + tool registration
│   ├── config.py          # typed Settings loaded from env
│   ├── models.py          # Pydantic request/response schemas
│   ├── auth/              # OAuth 2.1 + PKCE, token storage, per-user isolation
│   ├── youtube/
│   │   ├── client.py      # async YouTube Data API wrapper
│   │   └── quota.py       # quota accounting + guards
│   └── tools/             # one module per tool group, thin handlers
├── tests/                 # mirrors app/; unit + contract tests
├── Dockerfile
├── pyproject.toml
├── .env.example
├── README.md
├── PRIVACY.md
└── CLAUDE.md
```

Keep tool handlers **thin**: validate input → call `youtube/` client → shape response. Business logic lives in `youtube/`, not in `tools/`.

---

## Commands

```bash
# Setup (PowerShell on Windows)
python -m venv .venv
.venv\Scripts\Activate.ps1          # PowerShell
# source .venv/Scripts/activate     # Git Bash

pip install -e ".[dev]"

# Run locally
python -m app.server                # Streamable HTTP at /mcp on $PORT (default 8000)

# Manually test tools — do this before every merge that touches a tool
npx @modelcontextprotocol/inspector # Transport: Streamable HTTP → http://localhost:8000/mcp

# Quality gates (all must pass before commit)
ruff check . && ruff format --check .
mypy --strict app
pytest -q

# Run a single test
pytest tests/path/to/test_file.py::test_function_name -v
```

If you add a dependency, update `pyproject.toml` in the same change.

---

## Tool contract

| Tool | Purpose | Quota cost |
|---|---|---|
| `search_tracks(query, max_results=5)` | Find videos for a song/artist | **100/call** (`search.list`) |
| `create_playlist(title, description="", privacy="private")` | Create an empty playlist | 50 |
| `add_tracks_to_playlist(playlist_id, video_ids)` | Append videos | 50 **per item** |
| `list_my_playlists(max_results=25)` | List user's playlists | 1 (cheap) |
| `find_and_build_playlist(seed_songs, name, count)` | Convenience: search + create + add | **Very high** — estimate before executing |

- `readOnlyHint=True` on `search_tracks` and `list_my_playlists`.
- `add_tracks_to_playlist` must de-dupe so re-runs don't create duplicate entries.
- Hard-cap `max_results` at 25; reject empty/oversized batches.
- Partial-failure shape: `{"added": [...], "failed": [{"id": ..., "reason": ...}]}`.
- Never raise raw exceptions to the model — return a clear, actionable error string.

---

## YouTube Data API quota

Default quota: **~10,000 units/day**.

- `search.list` = **100** (the expensive one)
- `playlists.insert` = 50; `playlistItems.insert` = 50 **each**
- `playlists.list` = 1; `playlistItems.list` = 1

A 20-song playlist ≈ `20×100 + 50 + 20×50` = **~3,050 units** (~3 builds/day on default quota).

Rules:
- Cache search results (in-memory TTL) keyed by normalized query.
- Prefer `playlistItems.list` (1 unit) over re-searching.
- Track consumption in `youtube/quota.py`; refuse early with a clear message rather than failing mid-operation.
- `find_and_build_playlist` must estimate and report quota cost before executing.

---

## Security (non-negotiable)

- Secrets via env only. `.env` is gitignored; provide `.env.example` with empty values.
- Never log access tokens, refresh tokens, OAuth codes, or user PII.
- OAuth 2.1 + PKCE (S256) on the MCP side. Host Protected Resource Metadata for Claude discovery. Register exact callback URLs.
- Request only the `youtube` scope — do not broaden for convenience.
- Per-user token isolation: map MCP user → Google identity; never reuse tokens across users.
- HTTPS only; validate `Origin` header; apply per-user rate limiting.

---

## Error handling & observability

- Structured JSON logging with a correlation ID per request. No secrets in logs.
- Error classes to distinguish: `QuotaExceeded`, `AuthExpired` (signal re-auth), `NotFound`, `RateLimited` (back off with jitter), upstream 5xx (retry with jitter).
- Retry only on transient errors (429/5xx) with exponential backoff + jitter. Never retry auth or validation errors.
- Emit quota-consumed metric per request.

---

## Definition of done (per change)

`mypy --strict` passes · `ruff` clean · tests green · tool docstrings updated · error paths handled · quota accounted · no secret leakage · tool verified in the Inspector.

---

## Attribution

Keep credit intact in:
- The FastMCP server `name` and `instructions` fields (e.g. `"Built by Utsav Jain"`).
- The `about` tool's returned metadata.
- `README.md` and `LICENSE` (MIT) copyright line.
- The **publisher** field on the Connectors Directory submission.