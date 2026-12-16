"""Gunicorn settings for the single-service deployment.

One worker process on purpose: rate limits and provider budgets are in-process
(routing/services/budget.py), so more workers would multiply them. Threads give
concurrency for slow upstream calls (TomTom routing takes ~3 s) while health checks and
static files stay responsive.
"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers = 1
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "8"))
# Longest legitimate request: TomTom (20 s + one retry) then Open-Meteo batches.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "90"))
graceful_timeout = 30
keepalive = 5
accesslog = "-"  # request paths only; provider keys never appear in inbound URLs
errorlog = "-"
# Gunicorn 27's control socket (for gunicornc) is unused here, and its default location
# ($HOME/.gunicorn) does not exist for the non-root, home-less container user.
control_socket_disable = True
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1")
