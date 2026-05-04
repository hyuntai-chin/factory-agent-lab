import re
from pathlib import Path

from .agents import setup_agent
from .tools import ensure_dir, run_cmd, safe_json_loads, write_file


BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_APP_DIR = BASE_DIR / "workspace" / "app"
ALLOWED_COMMANDS = {"git init"}


def _normalize_relative_path(rel_path: str) -> str:
    normalized = str(rel_path or "").strip().replace("\\", "/")
    normalized = re.sub(r"^\./", "", normalized)

    prefixes = (
        "workspace/app/",
        "workspace/app",
        "/workspace/app/",
        "/workspace/app",
    )

    for prefix in prefixes:
        if normalized == prefix:
            return ""
        if normalized.startswith(prefix + "/"):
            normalized = normalized[len(prefix) + 1:]
            break
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):].lstrip("/")
            break

    return normalized.strip("/")


def _normalize_command(command: str) -> str:
    normalized = str(command or "").strip()
    if normalized.startswith("git init"):
        return "git init"
    return normalized


def _normalize_plan(plan: dict) -> dict:
    directories = []
    for rel_dir in plan.get("directories", []):
        normalized = _normalize_relative_path(rel_dir)
        if normalized:
            directories.append(normalized)

    files = []
    for file_spec in plan.get("files", []):
        if not isinstance(file_spec, dict):
            continue
        normalized_path = _normalize_relative_path(file_spec.get("path", ""))
        if not normalized_path:
            continue
        files.append(
            {
                "path": normalized_path,
                "content": file_spec.get("content", ""),
            }
        )

    commands = []
    for command in plan.get("commands", []):
        normalized = _normalize_command(command)
        if normalized:
            commands.append(normalized)

    return {
        "directories": directories,
        "files": files,
        "commands": commands,
    }


def _apply_setup_plan(plan: dict) -> str:
    normalized_plan = _normalize_plan(plan)
    created = []

    for rel_dir in normalized_plan["directories"]:
        target = WORKSPACE_APP_DIR / rel_dir
        created.append(ensure_dir(str(target)))

    for file_spec in normalized_plan["files"]:
        target = WORKSPACE_APP_DIR / file_spec["path"]
        created.append(write_file(str(target), file_spec["content"]))

    command_results = []
    for command in normalized_plan["commands"]:
        if command not in ALLOWED_COMMANDS:
            command_results.append(f"skipped disallowed command: {command}")
            continue

        output = run_cmd(command, cwd=str(WORKSPACE_APP_DIR)).strip()
        command_results.append(f"$ {command}" if not output else f"$ {command}\n{output}")

    result_lines = [
        f"workspace root: {WORKSPACE_APP_DIR}",
        "",
        "created:",
        *(created or ["nothing created"]),
    ]

    if command_results:
        result_lines += ["", "commands:", *command_results]

    return "\n".join(result_lines)


def run(command: str):
    normalized_command = str(command or "").strip().lower()
    parts = normalized_command.split()

    if not parts:
        return "usage: /factory [init|status|help]"

    cmd = parts[0]

    if cmd == "help":
        return "available commands: init, status, help"

    if cmd == "status":
        return f"status: ok\nworkspace: {WORKSPACE_APP_DIR}"

    if cmd == "init":
        raw_plan = setup_agent("initialize a minimal Python simulation project")
        plan = safe_json_loads(raw_plan)
        return _apply_setup_plan(plan)

    return f"unknown command: {cmd!r}"
