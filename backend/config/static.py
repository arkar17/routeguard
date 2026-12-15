"""WhiteNoise header hook: the HTML entry point must never be served stale."""


def add_headers(headers, path: str, url: str) -> None:
    if url == "/" or url.endswith(".html"):
        headers["Cache-Control"] = "no-cache"
