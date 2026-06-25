"""Typed application settings, loaded from environment variables.

All configuration enters the process here. Secrets (Google OAuth credentials)
are read from the environment only — never hard-coded, never logged.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# The single OAuth scope this server requests downstream from Google.
# Do not broaden this for convenience (see CLAUDE.md → Security).
GOOGLE_YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube"


class Settings(BaseSettings):
    """Process configuration.

    Values come from environment variables (or a local ``.env`` in dev).
    Field names map to upper-cased env vars, e.g. ``google_client_id`` ->
    ``GOOGLE_CLIENT_ID``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Public identity of this server (used as OAuth issuer + resource id) ---
    # The externally reachable base URL, e.g. https://yt-mcp.up.railway.app
    server_url: AnyHttpUrl = Field(default=AnyHttpUrl("http://localhost:8000"))

    # --- Network binding ---
    host: str = "0.0.0.0"
    port: int = 8000

    # --- Downstream Google OAuth 2.0 (we act as the OAuth *client*) ---
    google_client_id: str = ""
    google_client_secret: str = ""

    # --- YouTube Data API quota ---
    youtube_quota_daily: int = 10_000
    # Refuse to start an operation that would leave less than this many units.
    youtube_quota_floor: int = 0

    # --- Search caching ---
    search_cache_ttl_seconds: int = 3_600
    search_cache_max_entries: int = 512

    # --- Security ---
    # Extra browser origins permitted to call this server, comma-separated. The
    # server's own origin (from ``server_url``) is always allowed; requests with
    # no ``Origin`` header (non-browser MCP clients) are allowed through.
    allowed_origins: str = ""
    # Per-user request budget for quota-consuming tools (token bucket).
    rate_limit_per_minute: int = 60

    # --- Observability ---
    log_level: str = "INFO"

    @property
    def google_redirect_uri(self) -> str:
        """The exact callback URL registered with Google for this server."""
        return f"{str(self.server_url).rstrip('/')}/auth/google/callback"

    @property
    def allowed_origin_set(self) -> frozenset[str]:
        """Origins permitted on browser requests (server origin + configured)."""
        origins = {self._origin_of(str(self.server_url))}
        for raw in self.allowed_origins.split(","):
            cleaned = raw.strip()
            if cleaned:
                origins.add(self._origin_of(cleaned))
        return frozenset(origins)

    @staticmethod
    def _origin_of(url: str) -> str:
        """Reduce a URL to its ``scheme://host[:port]`` origin, lower-cased."""
        from urllib.parse import urlsplit

        parts = urlsplit(url if "//" in url else f"//{url}")
        scheme = (parts.scheme or "https").lower()
        netloc = parts.netloc.lower()
        return f"{scheme}://{netloc}" if netloc else url.lower().rstrip("/")

    @property
    def oauth_configured(self) -> bool:
        """True once Google OAuth client credentials are present."""
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings()
