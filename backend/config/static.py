"""WhiteNoise header hook for the built React app.

The HTML entry point must never be served stale. WhiteNoise answers before Django's
middleware runs, so XFrameOptionsMiddleware never sees index.html: deny framing here too,
matching the API (X_FRAME_OPTIONS = "DENY").
"""


def add_headers(headers, path: str, url: str) -> None:
    if url == "/" or url.endswith(".html"):
        headers["Cache-Control"] = "no-cache"
        headers["X-Frame-Options"] = "DENY"
