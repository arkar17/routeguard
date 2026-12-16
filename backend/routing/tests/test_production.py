"""G6 production configuration: API 404s, compression, startup safety checks."""

import gzip
import json
import os
import subprocess
import sys

import pytest
from django.test import Client


def test_unknown_api_path_is_json_404():
    r = Client().get("/api/does-not-exist")
    assert r.status_code == 404 and r["Content-Type"] == "application/json"
    assert r.json()["code"] == "not_found"


def test_api_json_is_gzipped_only_when_accepted():
    plain = Client().get("/api/demo/scenario")
    assert "Content-Encoding" not in plain and "Accept-Encoding" in plain["Vary"]
    zipped = Client().get("/api/demo/scenario", HTTP_ACCEPT_ENCODING="gzip, br")
    assert zipped["Content-Encoding"] == "gzip"
    body = json.loads(gzip.decompress(zipped.content))
    assert body["recommended_route_id"] == plain.json()["recommended_route_id"]
    assert len(zipped.content) < len(plain.content) / 4


def _import_settings(env: dict) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "TOMTOM"))}
    clean.update({"DJANGO_SETTINGS_MODULE": "config.settings", **env})
    # Run from a temp cwd so backend/.env is still read only via BASE_DIR (override=False
    # keeps explicit values); TOMTOM_API_KEY is blanked so the real key is never loaded.
    clean["TOMTOM_API_KEY"] = ""
    return subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        env=clean,
        capture_output=True,
        text=True,
        cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    )


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": ""}, "DJANGO_SECRET_KEY must be set"),
        ({"DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "short"}, "at least 32"),
        (
            {"DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "x" * 50, "DJANGO_ALLOWED_HOSTS": "*"},
            "explicit host names",
        ),
    ],
)
def test_production_settings_refuse_unsafe_configuration(env, message):
    result = _import_settings(env)
    assert result.returncode != 0 and message in result.stderr


def test_production_settings_accept_safe_configuration():
    env = {"DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "x" * 50, "DJANGO_ALLOWED_HOSTS": "a.test"}
    assert _import_settings(env).returncode == 0


def test_render_external_hostname_is_allowed():
    env = {
        "DJANGO_DEBUG": "false",
        "DJANGO_SECRET_KEY": "x" * 50,
        "RENDER_EXTERNAL_HOSTNAME": "routeguard-test.onrender.com",
    }
    probe = "from django.conf import settings; print(settings.ALLOWED_HOSTS)"
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "TOMTOM"))}
    clean.update({"DJANGO_SETTINGS_MODULE": "config.settings", "TOMTOM_API_KEY": "", **env})
    result = subprocess.run(
        [sys.executable, "-c", f"import django; django.setup(); {probe}"],
        env=clean,
        capture_output=True,
        text=True,
        cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    )
    assert result.returncode == 0, result.stderr
    assert "routeguard-test.onrender.com" in result.stdout and "*" not in result.stdout


def test_html_entry_point_is_revalidated_and_cannot_be_framed():
    # WhiteNoise serves index.html before XFrameOptionsMiddleware runs (found on the G7 host).
    from wsgiref.headers import Headers

    from config.static import add_headers

    for url in ("/", "/index.html"):
        headers = Headers([])
        add_headers(headers, "/dist/index.html", url)
        assert headers["Cache-Control"] == "no-cache" and headers["X-Frame-Options"] == "DENY"
    asset = Headers([])
    add_headers(asset, "/dist/assets/index-AAAAAAAA.js", "/assets/index-AAAAAAAA.js")
    assert "X-Frame-Options" not in asset and "Cache-Control" not in asset
