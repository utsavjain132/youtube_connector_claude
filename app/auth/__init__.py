"""OAuth 2.1 + PKCE for the MCP side, bridged to Google OAuth 2.0 downstream.

Two OAuth roles run here:

* **Authorization Server** — to the MCP client (Claude). The ``mcp`` SDK hosts
  the ``/authorize`` and ``/token`` endpoints and verifies PKCE; we implement
  :class:`~app.auth.provider.YouTubeOAuthProvider` to issue codes/tokens.
* **Client** — to Google. We send the user to Google for consent, exchange the
  returned code for Google tokens, and store them per user.

Per-user isolation: every MCP access token carries a ``subject`` (the Google
user id); Google credentials are keyed by that subject and never shared.
"""
