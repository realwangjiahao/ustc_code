from __future__ import annotations

from ustc_code.auth.oauth import DEFAULT_OAUTH_HOST, _oauth_host
from ustc_code.auth.platforms import _managed_base_url


def test_managed_base_url_prefers_kimi_env(monkeypatch):
    monkeypatch.setenv("USTC_CODE_BASE_URL", "https://ustc.test/v1")
    monkeypatch.setenv("KIMI_BASE_URL", "https://kimi.test/v1")

    assert _managed_base_url() == "https://kimi.test/v1"


def test_managed_base_url_falls_back_to_ustc_code_env(monkeypatch):
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)
    monkeypatch.setenv("USTC_CODE_BASE_URL", "https://ustc.test/v1")

    assert _managed_base_url() == "https://ustc.test/v1"


def test_oauth_host_prefers_kimi_env(monkeypatch):
    monkeypatch.setenv("USTC_CODE_OAUTH_HOST", "https://auth.ustc-code.test")
    monkeypatch.setenv("KIMI_CODE_OAUTH_HOST", "https://auth.kimi-code.test")
    monkeypatch.setenv("KIMI_OAUTH_HOST", "https://auth.kimi.test")

    assert _oauth_host() == "https://auth.kimi-code.test"


def test_oauth_host_falls_back_to_default(monkeypatch):
    monkeypatch.delenv("USTC_CODE_OAUTH_HOST", raising=False)
    monkeypatch.delenv("KIMI_CODE_OAUTH_HOST", raising=False)
    monkeypatch.delenv("KIMI_OAUTH_HOST", raising=False)

    assert _oauth_host() == DEFAULT_OAUTH_HOST
