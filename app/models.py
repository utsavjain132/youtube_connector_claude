"""Pydantic request/response schemas for every tool.

Validation lives here so tool handlers stay thin: they validate input against
these models, call the ``youtube/`` client, and shape a response model back.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

# Hard ceiling on any "max_results"-style parameter (CLAUDE.md → Tool contract).
MAX_RESULTS_CAP = 25
# Upper bound on a single add-tracks batch, to keep quota cost bounded/legible.
MAX_BATCH_SIZE = 50

Privacy = Literal["private", "unlisted", "public"]


class Track(BaseModel):
    """A YouTube video surfaced as a playable track."""

    video_id: str
    title: str
    channel: str
    url: str
    duration: str | None = None  # ISO-8601 (e.g. "PT3M52S"), when available
    thumbnail: str | None = None


class Playlist(BaseModel):
    """A YouTube playlist owned by the authenticated user."""

    playlist_id: str
    title: str
    description: str = ""
    privacy: Privacy = "private"
    item_count: int | None = None
    url: str


class FailedItem(BaseModel):
    """One item that could not be processed, with a human-readable reason."""

    id: str
    reason: str


class AddTracksResult(BaseModel):
    """Partial-success result for appending tracks to a playlist."""

    playlist_id: str
    added: list[str] = Field(default_factory=list)
    skipped_duplicates: list[str] = Field(default_factory=list)
    failed: list[FailedItem] = Field(default_factory=list)


class QuotaEstimate(BaseModel):
    """A pre-flight cost estimate for an operation."""

    estimated_units: int
    remaining_today: int
    affordable: bool
    note: str = ""


class BuildPlaylistResult(BaseModel):
    """Result of the convenience search+create+add flow."""

    playlist: Playlist | None = None
    added: list[Track] = Field(default_factory=list)
    failed: list[FailedItem] = Field(default_factory=list)
    quota: QuotaEstimate


class SearchResult(BaseModel):
    """Tracks returned by a search, plus a quota note for the model."""

    query: str
    tracks: list[Track] = Field(default_factory=list)


class PlaylistList(BaseModel):
    """The authenticated user's playlists."""

    playlists: list[Playlist] = Field(default_factory=list)


class AboutInfo(BaseModel):
    """Server metadata surfaced by the ``about`` tool."""

    name: str
    version: str
    author: str
    description: str
    quota_remaining_today: int
    authenticated: bool


# --- Validated input aliases (reused by tool signatures) -------------------

MaxResults = Annotated[int, Field(ge=1, le=MAX_RESULTS_CAP)]
NonEmptyStr = Annotated[str, Field(min_length=1, max_length=500)]
