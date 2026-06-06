# Privacy Policy — youtube-music-mcp

_Last updated: 2026-06-06 · Maintainer: Utsav Jain_

**youtube-music-mcp** is a remote [Model Context Protocol](https://modelcontextprotocol.io)
server that lets an AI assistant (such as Claude) search YouTube and manage
**your** YouTube playlists on your behalf.

## What it accesses

When you connect your account, you authorize the server — via Google OAuth 2.0,
using only the `https://www.googleapis.com/auth/youtube` scope — to:

- search public YouTube videos;
- read the list of your playlists and their contents;
- create playlists and add videos to them.

It does **not** request access to your email, contacts, profile details, watch
history, or any other Google service.

## What it stores

- **OAuth tokens.** Your Google access and refresh tokens are held **in server
  memory only**, keyed to your YouTube channel id, so the assistant can act
  during your session. They are not written to disk or a database in this
  version, and are lost when the server restarts (you simply reconnect).
- **No content logging.** We do not log your access tokens, refresh tokens,
  OAuth codes, or personal information. Operational logs contain only
  non-identifying events and a per-request correlation id.
- **No analytics, no third-party sharing, no sale of data.**

## Data flow

Your requests go from the AI assistant to this server to the YouTube Data API.
The server is a pass-through actor: it holds your tokens only to call YouTube
for the actions you ask for.

## Revoking access

You can disconnect at any time:

1. Remove the connector in your AI assistant's settings, and/or
2. Revoke access at <https://myaccount.google.com/permissions>.

Revoking immediately ends the server's ability to act on your account.

## Contact

Questions about this policy: open an issue on the project repository or contact
the maintainer, **Utsav Jain**.
