from __future__ import annotations

from pathlib import Path

from .agents import analyze_repository_task


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ANALYSIS_PATHS = [
    BASE_DIR / "README.md",
    BASE_DIR / "slack_app" / "app.py",
    BASE_DIR / "orchestrator" / "main.py",
    BASE_DIR / "orchestrator" / "agents.py",
    BASE_DIR / "orchestrator" / "tasks.py",
    BASE_DIR / "orchestrator" / "tools.py",
    BASE_DIR / "orchestrator" / "workers.py",
]


def _normalize_target(target: str) -> str:
    return str(target or "").strip().lstrip("./")


def _resolve_target_paths(targets: list[str]) -> list[Path]:
    resolved = []
    for target in targets:
        normalized = _normalize_target(target)
        if not normalized:
            continue
        candidate = BASE_DIR / normalized
        if candidate.exists() and candidate.is_file():
            resolved.append(candidate)
            continue

        fallback = candidate.name
        for path in DEFAULT_ANALYSIS_PATHS:
            if path.name == fallback:
                resolved.append(path)
                break
    return resolved


def _load_context_files(paths: list[Path]) -> list[dict]:
    context_files = []
    for path in paths:
        if not path.exists() or not path.is_file():
            continue
        context_files.append(
            {
                "path": str(path.relative_to(BASE_DIR)),
                "content": path.read_text(encoding="utf-8"),
            }
        )
    return context_files


def repository_inventory() -> list[str]:
    return [str(path.relative_to(BASE_DIR)) for path in DEFAULT_ANALYSIS_PATHS if path.exists()]


def run_repo_analyst(request: str, history: list[dict], targets: list[str]) -> dict:
    target_paths = _resolve_target_paths(targets)
    if not target_paths:
        target_paths = [path for path in DEFAULT_ANALYSIS_PATHS if path.exists()]

    context_files = _load_context_files(target_paths)
    return analyze_repository_task(
        request=request,
        history=history,
        context_files=context_files,
    )
