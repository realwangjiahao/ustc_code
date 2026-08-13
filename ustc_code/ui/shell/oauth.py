from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from rich.status import Status

from ustc_code.auth import USTC_CODE_PLATFORM_ID
from ustc_code.auth.oauth import login_ustc_code, logout_ustc_code
from ustc_code.auth.platforms import is_managed_provider_key, parse_managed_provider_key
from ustc_code.cli import Reload
from ustc_code.config import save_config
from ustc_code.soul.ustc_soul import UstcCodeSoul
from ustc_code.ui.shell.console import console
from ustc_code.ui.shell.setup import select_platform, setup_platform
from ustc_code.ui.shell.slash import ensure_ustc_code_soul, registry

if TYPE_CHECKING:
    from ustc_code.ui.shell import Shell


async def _login_ustc_code(soul: UstcCodeSoul) -> bool:
    status: Status | None = None
    ok = True
    try:
        async for event in login_ustc_code(soul.runtime.config):
            if event.type == "waiting":
                if status is None:
                    status = console.status("[cyan]Waiting for user authorization...[/cyan]")
                    status.start()
                continue
            if status is not None:
                status.stop()
                status = None
            match event.type:
                case "error":
                    style = "red"
                case "success":
                    style = "green"
                case _:
                    style = None
            console.print(event.message, markup=False, style=style)
            if event.type == "error":
                ok = False
    finally:
        if status is not None:
            status.stop()
    return ok


def _current_model_key(soul: UstcCodeSoul) -> str | None:
    config = soul.runtime.config
    curr_model_cfg = soul.runtime.llm.model_config if soul.runtime.llm else None
    if curr_model_cfg is not None:
        for name, model_cfg in config.models.items():
            if model_cfg == curr_model_cfg:
                return name
    return config.default_model or None


@registry.command(aliases=["setup"])
async def login(app: Shell, args: str) -> None:
    """Login or setup a platform."""
    soul = ensure_ustc_code_soul(app)
    if soul is None:
        return
    platform = await select_platform()
    if platform is None:
        return
    if platform.id == USTC_CODE_PLATFORM_ID:
        ok = await _login_ustc_code(soul)
    else:
        ok = await setup_platform(platform)
    if not ok:
        return
    await asyncio.sleep(1)
    console.clear()
    raise Reload


@registry.command
async def logout(app: Shell, args: str) -> None:
    """Logout from the current platform."""
    soul = ensure_ustc_code_soul(app)
    if soul is None:
        return
    config = soul.runtime.config
    if not config.is_from_default_location:
        console.print(
            "[red]Logout requires the default config file; "
            "restart without --config/--config-file.[/red]"
        )
        return
    model_key = _current_model_key(soul)
    if not model_key:
        console.print("[yellow]No model selected; nothing to logout.[/yellow]")
        return
    model_cfg = config.models.get(model_key)
    if model_cfg is None:
        console.print("[yellow]Current model not found; nothing to logout.[/yellow]")
        return
    provider_key = model_cfg.provider
    if not is_managed_provider_key(provider_key):
        console.print("[yellow]Current provider is not managed; nothing to logout.[/yellow]")
        return
    platform_id = parse_managed_provider_key(provider_key)
    if not platform_id:
        console.print("[yellow]Current provider is not managed; nothing to logout.[/yellow]")
        return

    if platform_id == USTC_CODE_PLATFORM_ID:
        ok = True
        async for event in logout_ustc_code(config):
            match event.type:
                case "error":
                    style = "red"
                case "success":
                    style = "green"
                case _:
                    style = None
            console.print(event.message, markup=False, style=style)
            if event.type == "error":
                ok = False
        if not ok:
            return
    else:
        if provider_key in config.providers:
            del config.providers[provider_key]
        removed_default = False
        for key, model in list(config.models.items()):
            if model.provider != provider_key:
                continue
            del config.models[key]
            if config.default_model == key:
                removed_default = True
        if removed_default:
            config.default_model = ""
        save_config(config)
        console.print("[green]✓[/green] Logged out successfully.")

    await asyncio.sleep(1)
    console.clear()
    raise Reload
