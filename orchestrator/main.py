import re
from pathlib import Path

from .agents import setup_agent
from .tools import ensure_dir, run_cmd, safe_json_loads, write_file


BASE_DIR = Path(__file__).resolve().parent.parent
PROJECTS_ROOT_DIR = BASE_DIR / "workspace" / "projects"
DEFAULT_PROJECT_NAME = "app"
DEFAULT_INIT_TASK = "initialize a minimal Python simulation project"


def _normalize_relative_path(rel_path: str) -> str:
    normalized = str(rel_path or "").strip().replace("\\", "/")
    normalized = re.sub(r"^\./", "", normalized)

    prefixes = (
        "workspace/projects/",
        "workspace/projects",
        "/workspace/projects/",
        "/workspace/projects",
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


def _normalize_project_name(project_name: str) -> str:
    normalized = str(project_name or "").strip().lower()
    normalized = normalized.replace("\\", "/")
    normalized = normalized.split("/")[-1]
    normalized = re.sub(r"[^a-z0-9_-]+", "-", normalized)
    normalized = re.sub(r"-{2,}", "-", normalized).strip("-_")
    return normalized or DEFAULT_PROJECT_NAME


def _normalize_command(command: str) -> str:
    normalized = str(command or "").strip()
    if normalized == "git init":
        return normalized
    if normalized == "git add .":
        return normalized

    commit_match = re.fullmatch(r'git commit -m "([^"\n]+)"', normalized)
    if commit_match:
        return normalized

    return ""


def _get_git_identity_env() -> dict[str, str]:
    name = run_cmd("git config --get user.name", cwd=str(BASE_DIR)).strip()
    email = run_cmd("git config --get user.email", cwd=str(BASE_DIR)).strip()

    git_env = {}
    if name:
        git_env["GIT_AUTHOR_NAME"] = name
        git_env["GIT_COMMITTER_NAME"] = name
    if email:
        git_env["GIT_AUTHOR_EMAIL"] = email
        git_env["GIT_COMMITTER_EMAIL"] = email

    return git_env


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


def _apply_setup_plan(plan: dict, project_dir: Path) -> str:
    normalized_plan = _normalize_plan(plan)
    created = []
    git_env = _get_git_identity_env()

    created.append(ensure_dir(str(project_dir)))

    for rel_dir in normalized_plan["directories"]:
        target = project_dir / rel_dir
        created.append(ensure_dir(str(target)))

    for file_spec in normalized_plan["files"]:
        target = project_dir / file_spec["path"]
        created.append(write_file(str(target), file_spec["content"]))

    command_results = []
    for command in normalized_plan["commands"]:
        output = run_cmd(command, cwd=str(project_dir), env=git_env).strip()
        command_results.append(f"$ {command}" if not output else f"$ {command}\n{output}")

    result_lines = [
        f"projects root: {PROJECTS_ROOT_DIR}",
        f"project root: {project_dir}",
        "",
        "created:",
        *(created or ["nothing created"]),
    ]

    if command_results:
        result_lines += ["", "commands:", *command_results]

    return "\n".join(result_lines)


def _parse_init_args(raw_command: str) -> tuple[str, str]:
    parts = str(raw_command or "").strip().split(maxsplit=2)
    if len(parts) < 2:
        return DEFAULT_PROJECT_NAME, DEFAULT_INIT_TASK

    project_name = _normalize_project_name(parts[1])
    description = parts[2].strip() if len(parts) > 2 else ""
    return project_name, description or DEFAULT_INIT_TASK


def _list_projects() -> list[str]:
    if not PROJECTS_ROOT_DIR.exists():
        return []
    return sorted(path.name for path in PROJECTS_ROOT_DIR.iterdir() if path.is_dir())


def run(command: str):
    raw_command = str(command or "").strip()
    normalized_command = raw_command.lower()
    parts = normalized_command.split()

    if not parts:
        return "usage: /factory [init <project-name> [description]|task <project-name> <request>|status|help]"

    cmd = parts[0]

    if cmd == "help":
        return "available commands: init <project-name> [description], task <project-name> <request>, status, help"

    if cmd == "status":
        projects = _list_projects()
        project_lines = projects or ["(none)"]
        return "\n".join(
            [
                "status: ok",
                f"projects root: {PROJECTS_ROOT_DIR}",
                "projects:",
                *project_lines,
            ]
        )

    if cmd == "init":
        project_name, init_task = _parse_init_args(raw_command)
        project_dir = PROJECTS_ROOT_DIR / project_name
        raw_plan = setup_agent(
            project_name=project_name,
            task=init_task,
        )
        plan = safe_json_loads(raw_plan)
        return _apply_setup_plan(plan, project_dir)

    return f"unknown command: {cmd!r}"
