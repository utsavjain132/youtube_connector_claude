# youtube-music-mcp

A remote [MCP](https://modelcontextprotocol.io) server that lets Claude search
YouTube and manage your playlists — search tracks, create playlists, add videos,
or build a whole playlist from a few seed songs.

Built by **Utsav Jain**.

- **Transport:** Streamable HTTP only (remote server, no stdio)
- **Auth:** OAuth 2.1 + PKCE on the MCP side, bridged to Google OAuth 2.0 (the
  `youtube` scope only)
- **Backed by:** the YouTube Data API v3, with built-in quota accounting

## Tools

| Tool | What it does | Quota cost |
|---|---|---|
| `about` | Server info + remaining quota + auth status | 0 |
| `search_tracks(query, max_results=5)` | Find videos for a song/artist | 100 / call |
| `list_my_playlists(max_results=25)` | List your playlists | 1 |
| `create_playlist(title, description="", privacy="private")` | Create an empty playlist | 50 |
| `add_tracks_to_playlist(playlist_id, video_ids)` | Append videos (de-duped) | 50 / new item |
| `find_and_build_playlist(seed_songs, name, count=10)` | Search + create + add | very high (estimated first) |

`search_tracks` and `list_my_playlists` are read-only. `add_tracks_to_playlist`
de-duplicates against the playlist and within the batch, so re-runs are safe and
return a `{added, skipped_duplicates, failed}` shape. `find_and_build_playlist`
estimates its quota cost up front and refuses if today's budget can't cover it.

## Setup (local)

Requires **Python 3.12+**.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1          # PowerShell
pip install -e ".[dev]"

copy .env.example .env              # then fill in the values below
python -m app.server                # Streamable HTTP at http://localhost:8000/mcp
```

### Google OAuth credentials

1. In the [Google Cloud Console](https://console.cloud.google.com/), create a
   project and **enable the YouTube Data API v3**.
2. Configure the OAuth consent screen; add yourself as a test user.
3. Create an **OAuth client ID** of type *Web application*. Set the authorized
   redirect URI to exactly:
   ```
   <SERVER_URL>/auth/google/callback
   ```
   (e.g. `http://localhost:8000/auth/google/callback` for local dev).
4. Put the client id/secret and your `SERVER_URL` into `.env`.

### Try the tools

```bash
npx @modelcontextprotocol/inspector
# Transport: Streamable HTTP  →  http://localhost:8000/mcp
```

## Connect from Claude

In Claude: **Settings → Connectors → Add custom connector**, and point it at
your deployed `https://<your-host>/mcp`. Claude discovers the OAuth endpoints
automatically (Protected Resource Metadata is served at
`/.well-known/oauth-protected-resource`), registers itself, and walks you
through the Google consent screen.

## Deploy (Railway CLI)

The included `Dockerfile` + `railway.json` (which sets the `/healthz`
healthcheck) make this a one-shot deploy. Railway injects `$PORT`.

```bash
railway login                  # interactive; run as `!railway login` in Claude Code
railway init --name youtube-music-mcp
railway up --ci                # builds the Dockerfile, deploys, waits for healthcheck
railway domain                 # generates the public URL

# Point the server at its own public URL (triggers a redeploy):
railway variables --set "SERVER_URL=https://<your-app>.up.railway.app"

# Google OAuth credentials — set the secret via the Railway dashboard or `!`,
# not by pasting it into a shared session:
railway variables --set "GOOGLE_CLIENT_ID=<id>"
railway variables --set "GOOGLE_CLIENT_SECRET=<secret>"
```

Then add `<SERVER_URL>/auth/google/callback` to the Google OAuth client's
authorized redirect URIs. Handy `make` targets: `railway-up`, `railway-domain`,
`railway-vars`, `railway-logs`.

## Quota notes

The Data API grants ~10,000 units/day and `search.list` costs 100. A 20-song
build is ≈ `20×100 + 50 + 20×50` ≈ **3,050 units** (~3 builds/day). The server
accounts for every call locally and refuses an operation it can't finish rather
than failing midway.

> **v0.1 storage note:** OAuth tokens are kept in process memory only. A server
> restart clears them and users reconnect; multi-replica deployments need a
> shared store (a documented future step).

## Development

```bash
ruff check . && ruff format --check .
mypy --strict app
pytest -q
```

## License

[MIT](LICENSE) © 2026 Utsav Jain
