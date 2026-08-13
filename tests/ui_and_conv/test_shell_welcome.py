from __future__ import annotations

import importlib.util
from io import StringIO

from rich.console import Console

import ustc_code.ui.shell as shell_module


def test_print_welcome_info_omits_logo_and_panel(monkeypatch) -> None:
    buffer = StringIO()
    test_console = Console(file=buffer, force_terminal=False, width=100)

    monkeypatch.setattr(shell_module, "console", test_console)

    shell_module._print_welcome_info("USTC Code", [])

    output = buffer.getvalue()
    assert importlib.util.find_spec("ustc_code.logo") is None
    assert "Welcome to USTC Code!" in output
    assert "Send /help for help information." in output
    assert "╭" not in output
    assert "╰" not in output
    assert "│" not in output
