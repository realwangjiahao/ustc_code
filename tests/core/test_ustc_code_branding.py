from __future__ import annotations

import tomllib
from pathlib import Path

from ustc_code.constant import NAME, get_user_agent


ROOT = Path(__file__).resolve().parents[2]


def test_product_identity_is_ustc_code() -> None:
    assert NAME == "USTC Code"
    assert get_user_agent().startswith("USTCCode/")


def test_project_scripts_expose_ustc_code_commands() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = pyproject["project"]["scripts"]

    assert pyproject["project"]["name"] == "ustc-code"
    assert scripts["ustc-code"] == "ustc_code.__main__:main"
    assert scripts["ustc_code"] == "ustc_code.__main__:main"
    assert set(scripts) == {"ustc-code", "ustc_code"}
