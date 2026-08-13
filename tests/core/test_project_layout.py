from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_application_package_uses_flat_layout() -> None:
    assert (ROOT / "ustc_code" / "__init__.py").is_file()
    assert not (ROOT / "src" / "ustc_code").exists()
    assert (ROOT / "ustc_code" / "constant.py").is_file()


def test_repository_has_no_non_cli_application_modes_or_plugins() -> None:
    assert not (ROOT / "ustc_code" / "vis").exists()
    assert not (ROOT / "ustc_code" / "cli" / "vis.py").exists()
    assert not (ROOT / "web").exists()
    assert not (ROOT / "vis").exists()
    assert not (ROOT / "sdks").exists()
    assert not (ROOT / "packages" / "ustc-code-compat").exists()
    assert not (ROOT / "ustc_code" / "plugin").exists()
    assert not (ROOT / "ustc_code" / "plugins").exists()
    assert not (ROOT / "ustc_code" / "cli" / "plugin.py").exists()
