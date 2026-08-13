from __future__ import annotations

import pytest
from inline_snapshot import snapshot

from ustc_code.config import (
    Config,
    get_config_file,
    get_default_config,
    load_config,
    load_config_from_string,
)
from ustc_code.exception import ConfigError
from ustc_code.share import get_share_dir


def test_default_config():
    config = get_default_config()
    assert config == snapshot(Config())


def test_default_config_dump():
    config = get_default_config()
    assert config.model_dump() == snapshot(
        {
            "default_model": "",
            "default_thinking": False,
            "default_yolo": False,
            "default_editor": "",
            "models": {},
            "providers": {},
            "loop_control": {
                "max_steps_per_turn": 100,
                "max_retries_per_step": 3,
                "max_ralph_iterations": 0,
                "reserved_context_size": 50000,
                "compaction_trigger_ratio": 0.85,
                "context_scope_enabled": True,
                "context_scope_trigger_steps": 3,
                "context_scope_max_scopes_per_turn": 2,
                "context_scope_context_char_limit": 6000,
                "context_scope_result_char_limit": 1200,
                "context_scope_max_steps": 12,
            },
            "background": {
                "max_running_tasks": 4,
                "read_max_bytes": 30000,
                "notification_tail_lines": 20,
                "notification_tail_chars": 3000,
                "wait_poll_interval_ms": 500,
                "worker_heartbeat_interval_ms": 5000,
                "worker_stale_after_ms": 15000,
                "kill_grace_period_ms": 2000,
                "keep_alive_on_exit": False,
            },
            "notifications": {
                "claim_stale_after_ms": 15000,
            },
            "services": {"moonshot_search": None, "moonshot_fetch": None},
            "mcp": {"client": {"tool_call_timeout_ms": 60000}},
        }
    )


def test_load_config_text_toml():
    config = load_config_from_string('default_model = ""\n')
    assert config == get_default_config()


def test_load_config_text_json():
    config = load_config_from_string('{"default_model": ""}')
    assert config == get_default_config()


def test_load_config_sets_source_file(tmp_path):
    config_file = tmp_path / "custom.toml"

    config = load_config(config_file)

    assert config.source_file == config_file.resolve()
    assert not config.is_from_default_location


def test_load_config_text_has_no_source_file():
    config = load_config_from_string('{"default_model": ""}')

    assert config.source_file is None


def test_load_config_text_invalid():
    with pytest.raises(ConfigError, match="Invalid configuration text"):
        load_config_from_string("not valid {")


def test_load_config_invalid_ralph_iterations():
    with pytest.raises(ConfigError, match="max_ralph_iterations"):
        load_config_from_string('{"loop_control": {"max_ralph_iterations": -2}}')


def test_load_config_reserved_context_size():
    config = load_config_from_string('{"loop_control": {"reserved_context_size": 30000}}')
    assert config.loop_control.reserved_context_size == 30000


def test_load_config_max_steps_per_turn():
    config = load_config_from_string("[loop_control]\nmax_steps_per_turn = 42\n")
    assert config.loop_control.max_steps_per_turn == 42


def test_load_config_max_steps_per_run():
    config = load_config_from_string('{"loop_control": {"max_steps_per_run": 7}}')
    assert config.loop_control.max_steps_per_turn == 7


def test_load_config_reserved_context_size_too_low():
    with pytest.raises(ConfigError, match="reserved_context_size"):
        load_config_from_string('{"loop_control": {"reserved_context_size": 500}}')


def test_load_config_compaction_trigger_ratio():
    config = load_config_from_string('{"loop_control": {"compaction_trigger_ratio": 0.8}}')
    assert config.loop_control.compaction_trigger_ratio == 0.8


def test_load_config_compaction_trigger_ratio_default():
    config = load_config_from_string("{}")
    assert config.loop_control.compaction_trigger_ratio == 0.85


def test_load_config_compaction_trigger_ratio_too_low():
    with pytest.raises(ConfigError, match="compaction_trigger_ratio"):
        load_config_from_string('{"loop_control": {"compaction_trigger_ratio": 0.3}}')


def test_load_config_compaction_trigger_ratio_too_high():
    with pytest.raises(ConfigError, match="compaction_trigger_ratio"):
        load_config_from_string('{"loop_control": {"compaction_trigger_ratio": 1.0}}')


def test_default_share_and_config_paths_use_ustc_code_home(monkeypatch, tmp_path):
    monkeypatch.delenv("USTC_CODE_SHARE_DIR", raising=False)
    monkeypatch.delenv("KIMI_CODE_SHARE_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    assert get_share_dir() == tmp_path / ".ustc_code"
    assert get_config_file() == tmp_path / ".ustc_code" / "config.toml"


def test_ustc_code_share_dir_env_takes_precedence(monkeypatch, tmp_path):
    ustc_share = tmp_path / "ustc-share"
    legacy_share = tmp_path / "legacy-share"
    monkeypatch.setenv("USTC_CODE_SHARE_DIR", str(ustc_share))
    monkeypatch.setenv("KIMI_CODE_SHARE_DIR", str(legacy_share))

    assert get_share_dir() == ustc_share


def test_legacy_share_dir_env_is_supported(monkeypatch, tmp_path):
    monkeypatch.delenv("USTC_CODE_SHARE_DIR", raising=False)
    legacy_share = tmp_path / "legacy-share"
    monkeypatch.setenv("KIMI_CODE_SHARE_DIR", str(legacy_share))

    assert get_share_dir() == legacy_share
