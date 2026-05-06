import os
import re
import subprocess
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


def _project_dir(project_name: str) -> Path:
    return PROJECTS_ROOT_DIR / _normalize_project_name(project_name)


def _run_git_command(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    command_env = os.environ.copy()
    ssh_key_path = os.environ.get("GITHUB_SSH_KEY_PATH") or str(Path.home() / ".ssh" / "id_ed25519_github")
    if Path(ssh_key_path).exists():
        command_env["GIT_SSH_COMMAND"] = (
            f"ssh -i {ssh_key_path} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
        )

    return subprocess.run(
        args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=command_env,
    )


def _git_output(result: subprocess.CompletedProcess) -> str:
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    return output or "(no output)"


def _project_git_summary(project_dir: Path) -> str:
    if not project_dir.exists():
        return "missing"
    if not (project_dir / ".git").exists():
        return "not a git repository"

    branch_result = _run_git_command(["git", "branch", "--show-current"], project_dir)
    branch = (branch_result.stdout or "").strip() or "(detached)"

    remote_result = _run_git_command(["git", "remote", "get-url", "origin"], project_dir)
    remote = (remote_result.stdout or "").strip() if remote_result.returncode == 0 else "(no origin)"

    status_result = _run_git_command(["git", "status", "--short"], project_dir)
    dirty = "clean" if not (status_result.stdout or "").strip() else "dirty"

    return f"branch={branch}, remote={remote}, worktree={dirty}"


def _set_project_remote(project_name: str, remote_url: str) -> str:
    project_dir = _project_dir(project_name)
    if not project_dir.exists():
        return f"project not found: {project_dir}"
    if not (project_dir / ".git").exists():
        return f"project is not a git repository: {project_dir}"

    existing_remote = _run_git_command(["git", "remote", "get-url", "origin"], project_dir)
    if existing_remote.returncode == 0:
        result = _run_git_command(["git", "remote", "set-url", "origin", remote_url], project_dir)
        action = "updated"
    else:
        result = _run_git_command(["git", "remote", "add", "origin", remote_url], project_dir)
        action = "added"

    if result.returncode != 0:
        return f"failed to configure origin for {project_name}\n{_git_output(result)}"

    verify = _run_git_command(["git", "remote", "get-url", "origin"], project_dir)
    return "\n".join(
        [
            f"project: {project_name}",
            f"project root: {project_dir}",
            f"origin: {action}",
            f"remote url: {(verify.stdout or '').strip()}",
        ]
    )


def _push_project(project_name: str, branch_name: str | None = None) -> str:
    project_dir = _project_dir(project_name)
    if not project_dir.exists():
        return f"project not found: {project_dir}"
    if not (project_dir / ".git").exists():
        return f"project is not a git repository: {project_dir}"

    current_branch_result = _run_git_command(["git", "branch", "--show-current"], project_dir)
    current_branch = (current_branch_result.stdout or "").strip()
    target_branch = branch_name or current_branch or "master"

    remote_result = _run_git_command(["git", "remote", "get-url", "origin"], project_dir)
    if remote_result.returncode != 0:
        return (
            f"project: {project_name}\n"
            "origin is not configured. Use `/factory remote <project-name> <repo-url>` first."
        )

    push_result = _run_git_command(["git", "push", "-u", "origin", target_branch], project_dir)
    if push_result.returncode != 0:
        return (
            f"failed to push project: {project_name}\n"
            f"branch: {target_branch}\n"
            f"remote: {(remote_result.stdout or '').strip()}\n"
            f"{_git_output(push_result)}"
        )

    return "\n".join(
        [
            f"project: {project_name}",
            f"project root: {project_dir}",
            f"branch: {target_branch}",
            f"remote: {(remote_result.stdout or '').strip()}",
            "push: ok",
            _git_output(push_result),
        ]
    )


def _parse_remote_args(raw_command: str) -> tuple[str, str] | None:
    parts = str(raw_command or "").strip().split(maxsplit=2)
    if len(parts) < 3:
        return None
    return _normalize_project_name(parts[1]), parts[2].strip()


def _parse_push_args(raw_command: str) -> tuple[str, str | None] | None:
    parts = str(raw_command or "").strip().split(maxsplit=2)
    if len(parts) < 2:
        return None
    project_name = _normalize_project_name(parts[1])
    branch_name = parts[2].strip() if len(parts) > 2 else None
    return project_name, branch_name or None


def run(command: str):
    raw_command = str(command or "").strip()
    normalized_command = raw_command.lower()
    parts = normalized_command.split()

    if not parts:
        return "usage: /factory [init <project-name> [description]|remote <project-name> <repo-url>|push <project-name> [branch]|task <project-name> <request>|status|help]"

    cmd = parts[0]

    if cmd == "help":
        return "available commands: init <project-name> [description], remote <project-name> <repo-url>, push <project-name> [branch], task <project-name> <request>, status, help"

    if cmd == "status":
        projects = _list_projects()
        project_lines = (
            [f"- {project}: {_project_git_summary(_project_dir(project))}" for project in projects]
            if projects
            else ["(none)"]
        )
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
        project_dir = _project_dir(project_name)
        raw_plan = setup_agent(
            project_name=project_name,
            task=init_task,
        )
        plan = safe_json_loads(raw_plan)
        return _apply_setup_plan(plan, project_dir)

    if cmd == "remote":
        parsed = _parse_remote_args(raw_command)
        if not parsed:
            return "usage: /factory remote <project-name> <repo-url>"
        project_name, remote_url = parsed
        return _set_project_remote(project_name, remote_url)

    if cmd == "push":
        parsed = _parse_push_args(raw_command)
        if not parsed:
            return "usage: /factory push <project-name> [branch]"
        project_name, branch_name = parsed
        return _push_project(project_name, branch_name)

    return f"unknown command: {cmd!r}"
