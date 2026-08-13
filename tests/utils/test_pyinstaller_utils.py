from __future__ import annotations

import platform
import sys
from pathlib import Path

from inline_snapshot import snapshot


def test_pyinstaller_datas():
    from ustc_code.utils.pyinstaller import datas

    project_root = Path(__file__).parent.parent.parent
    python_version = f"{sys.version_info.major}.{sys.version_info.minor}"
    site_packages = f".venv/lib/python{python_version}/site-packages"
    rg_binary = "rg.exe" if platform.system() == "Windows" else "rg"
    has_rg_binary = (project_root / "ustc_code/deps/bin" / rg_binary).exists()
    datas = [
        (
            Path(path)
            .relative_to(project_root)
            .as_posix()
            .replace(".venv/Lib/site-packages", site_packages),
            Path(dst).as_posix(),
        )
        for path, dst in datas
    ]

    expected_datas = [
        (
            f"{site_packages}/dateparser/data/dateparser_tz_cache.pkl",
            "dateparser/data",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/INSTALLER",
            "fastmcp/../fastmcp-2.12.5.dist-info",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/METADATA",
            "fastmcp/../fastmcp-2.12.5.dist-info",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/RECORD",
            "fastmcp/../fastmcp-2.12.5.dist-info",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/REQUESTED",
            "fastmcp/../fastmcp-2.12.5.dist-info",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/WHEEL",
            "fastmcp/../fastmcp-2.12.5.dist-info",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/entry_points.txt",
            "fastmcp/../fastmcp-2.12.5.dist-info",
        ),
        (
            f"{site_packages}/fastmcp/../fastmcp-2.12.5.dist-info/licenses/LICENSE",
            "fastmcp/../fastmcp-2.12.5.dist-info/licenses",
        ),
        (
            "ustc_code/CHANGELOG.md",
            "ustc_code",
        ),
        ("ustc_code/agents/default/agent.yaml", "ustc_code/agents/default"),
        ("ustc_code/agents/default/sub.yaml", "ustc_code/agents/default"),
        ("ustc_code/agents/default/system.md", "ustc_code/agents/default"),
        ("ustc_code/prompts/compact.md", "ustc_code/prompts"),
        ("ustc_code/prompts/init.md", "ustc_code/prompts"),
        (
            "ustc_code/skills/ustc-code-help/SKILL.md",
            "ustc_code/skills/ustc-code-help",
        ),
        (
            "ustc_code/skills/skill-creator/SKILL.md",
            "ustc_code/skills/skill-creator",
        ),
        ("ustc_code/tools/ask_user/description.md", "ustc_code/tools/ask_user"),
        (
            "ustc_code/tools/dmail/dmail.md",
            "ustc_code/tools/dmail",
        ),
        ("ustc_code/tools/background/list.md", "ustc_code/tools/background"),
        ("ustc_code/tools/background/output.md", "ustc_code/tools/background"),
        ("ustc_code/tools/background/stop.md", "ustc_code/tools/background"),
        (
            "ustc_code/tools/file/glob.md",
            "ustc_code/tools/file",
        ),
        (
            "ustc_code/tools/file/grep.md",
            "ustc_code/tools/file",
        ),
        (
            "ustc_code/tools/file/read.md",
            "ustc_code/tools/file",
        ),
        (
            "ustc_code/tools/file/read_media.md",
            "ustc_code/tools/file",
        ),
        (
            "ustc_code/tools/file/replace.md",
            "ustc_code/tools/file",
        ),
        (
            "ustc_code/tools/file/write.md",
            "ustc_code/tools/file",
        ),
        ("ustc_code/tools/multiagent/create.md", "ustc_code/tools/multiagent"),
        ("ustc_code/tools/multiagent/task.md", "ustc_code/tools/multiagent"),
        ("ustc_code/tools/plan/description.md", "ustc_code/tools/plan"),
        ("ustc_code/tools/plan/enter_description.md", "ustc_code/tools/plan"),
        ("ustc_code/tools/shell/bash.md", "ustc_code/tools/shell"),
        ("ustc_code/tools/shell/powershell.md", "ustc_code/tools/shell"),
        (
            "ustc_code/tools/think/think.md",
            "ustc_code/tools/think",
        ),
        (
            "ustc_code/tools/todo/set_todo_list.md",
            "ustc_code/tools/todo",
        ),
        (
            "ustc_code/tools/web/fetch.md",
            "ustc_code/tools/web",
        ),
        (
            "ustc_code/tools/web/search.md",
            "ustc_code/tools/web",
        ),
    ]
    if has_rg_binary:
        expected_datas.append((f"ustc_code/deps/bin/{rg_binary}", "ustc_code/deps/bin"))

    assert set(expected_datas) <= set(datas)


def test_pyinstaller_hiddenimports():
    from ustc_code.utils.pyinstaller import hiddenimports

    assert sorted(hiddenimports) == snapshot(
        [
            "setproctitle",
            "ustc_code.tools",
            "ustc_code.tools.ask_user",
            "ustc_code.tools.background",
            "ustc_code.tools.code",
            "ustc_code.tools.code.find_symbol",
            "ustc_code.tools.code.models",
            "ustc_code.tools.code.python_ast",
            "ustc_code.tools.code.read_symbol",
            "ustc_code.tools.code.replace_symbol",
            "ustc_code.tools.code.service",
            "ustc_code.tools.display",
            "ustc_code.tools.dmail",
            "ustc_code.tools.file",
            "ustc_code.tools.file.glob",
            "ustc_code.tools.file.grep_local",
            "ustc_code.tools.file.plan_mode",
            "ustc_code.tools.file.read",
            "ustc_code.tools.file.read_media",
            "ustc_code.tools.file.replace",
            "ustc_code.tools.file.utils",
            "ustc_code.tools.file.write",
            "ustc_code.tools.multiagent",
            "ustc_code.tools.multiagent.create",
            "ustc_code.tools.multiagent.task",
            "ustc_code.tools.plan",
            "ustc_code.tools.plan.enter",
            "ustc_code.tools.plan.heroes",
            "ustc_code.tools.shell",
            "ustc_code.tools.test",
            "ustc_code.tools.think",
            "ustc_code.tools.todo",
            "ustc_code.tools.utils",
            "ustc_code.tools.web",
            "ustc_code.tools.web.fetch",
            "ustc_code.tools.web.search",
        ]
    )
