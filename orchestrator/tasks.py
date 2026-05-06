from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import uuid

from .agents import plan_task_session
from .tools import ensure_dir
from .workers import (
    run_applier_worker,
    run_proposal_writer_worker,
    run_repo_analyst_worker,
    run_tester_worker,
)


BASE_DIR = Path(__file__).resolve().parent.parent
PROJECTS_DIR = BASE_DIR / "workspace" / "projects"
SESSIONS_DIR = BASE_DIR / "workspace" / "runs" / "factory_sessions"
PROJECT_FILE_SUFFIXES = {".md", ".py", ".txt", ".yml", ".yaml", ".toml", ".json", ".ini"}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _session_path(session_id: str) -> Path:
    return SESSIONS_DIR / f"{session_id}.json"


def _load_all_sessions() -> list[dict]:
    ensure_dir(str(SESSIONS_DIR))
    sessions = []
    for path in sorted(SESSIONS_DIR.glob("*.json")):
        sessions.append(json.loads(path.read_text(encoding="utf-8")))
    return sessions


def save_session(session: dict) -> dict:
    ensure_dir(str(SESSIONS_DIR))
    session["updated_at"] = _utc_now_iso()
    _session_path(session["session_id"]).write_text(
        json.dumps(session, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return session


def load_session(session_id: str) -> dict | None:
    path = _session_path(session_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def delete_session(session_id: str) -> None:
    path = _session_path(session_id)
    if path.exists():
        path.unlink()


def find_session_by_thread(channel_id: str, thread_ts: str) -> dict | None:
    for session in _load_all_sessions():
        if session.get("channel_id") == channel_id and session.get("thread_ts") == thread_ts:
            return session
    return None


def _new_history_entry(role: str, text: str) -> dict:
    return {
        "role": role,
        "text": text,
        "timestamp": _utc_now_iso(),
    }


def _format_bullets(items: list[str]) -> str:
    if not items:
        return "- 없음"
    return "\n".join(f"- {item}" for item in items)


def _worker_label(worker_name: str) -> str:
    labels = {
        "repo_analyst": "repo_analyst",
        "proposal_writer": "proposal_writer",
        "applier": "applier",
        "tester": "tester",
        "fallback_responder": "fallback_responder",
    }
    return labels.get(worker_name, worker_name)


def _normalize_project_name(project_name: str) -> str:
    normalized = str(project_name or "").strip().lower().replace("\\", "/")
    normalized = normalized.split("/")[-1]
    normalized = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in normalized)
    normalized = "-".join(part for part in normalized.split("-") if part)
    return normalized


def project_root(project_name: str) -> Path:
    return PROJECTS_DIR / _normalize_project_name(project_name)


def _looks_like_readme_request(text: str) -> bool:
    normalized = str(text or "").lower()
    keywords = ("readme", "문서", "설명", "업데이트", "정리")
    return "readme" in normalized or any(keyword in normalized for keyword in keywords)


def _looks_like_file_update_request(text: str) -> bool:
    normalized = str(text or "").lower()
    keywords = ("update", "fix", "revise", "edit", "modify", "patch", "수정", "업데이트", "고쳐", "개선", "반영", "적용")
    return any(keyword in normalized for keyword in keywords)


def _looks_like_repository_analysis_request(text: str) -> bool:
    normalized = str(text or "").lower()
    keywords = (
        "분석",
        "리뷰",
        "설명",
        "구조",
        "흐름",
        "상태",
        "점검",
        "파악",
        "검토",
        "readme",
        "코드",
        "프로젝트",
        "repository",
        "repo",
        "codebase",
        "review",
        "analy",
    )
    return any(keyword in normalized for keyword in keywords)


def _load_context_files(paths: list[Path]) -> list[dict]:
    context_files = []
    for path in paths:
        if not path.exists() or not path.is_file():
            continue
        try:
            relative_path = path.relative_to(BASE_DIR)
        except ValueError:
            relative_path = path.name
        context_files.append(
            {
                "path": str(relative_path),
                "content": path.read_text(encoding="utf-8"),
            }
        )
    return context_files


def _project_file_inventory(project_root_dir: Path) -> list[Path]:
    if not project_root_dir.exists():
        return []
    files = []
    for path in sorted(project_root_dir.rglob("*")):
        if not path.is_file():
            continue
        if ".git" in path.parts:
            continue
        if path.suffix.lower() not in PROJECT_FILE_SUFFIXES and path.name != "README.md":
            continue
        files.append(path)
    return files


def _writable_target_inventory(project_root_dir: Path) -> list[str]:
    return [str(path.relative_to(project_root_dir)) for path in _project_file_inventory(project_root_dir)]


def _resolve_writable_target(request_text: str, project_root_dir: Path) -> Path | None:
    normalized = str(request_text or "").lower()
    available = _project_file_inventory(project_root_dir)

    for path in available:
        rel = str(path.relative_to(project_root_dir)).lower()
        if rel in normalized:
            return path

    for path in available:
        name = path.name.lower()
        stem = path.stem.lower()
        if name in normalized or stem in normalized:
            return path

    if _looks_like_readme_request(normalized):
        for path in available:
            if path.name.lower() == "readme.md":
                return path

    return None


def _fallback_execution_result(request: str) -> dict:
    return {
        "summary": f"현재 요청은 planning 단계까지 지원합니다: {request}",
        "findings": [
            "이 세션은 아직 일반 코드 수정 실행까지 연결되지 않았습니다.",
            "현재는 README/문서 검토처럼 read-only 분석 요청을 우선 지원합니다.",
        ],
        "recommended_changes": [
            "요청을 README 분석, 문서 검토, 현재 구조 설명처럼 read-only 작업으로 좁혀 주세요.",
            "다음 단계에서는 승인 후 실제 파일 수정 실행을 붙이는 것이 적절합니다.",
        ],
        "follow_up_question": "우선 README나 특정 파일 분석으로 좁힐까요?",
    }


def _build_task_pipeline(request_text: str) -> list[str]:
    if _looks_like_file_update_request(request_text):
        return ["repo_analyst", "proposal_writer"]
    if _looks_like_repository_analysis_request(request_text):
        return ["repo_analyst"]
    return ["fallback_responder"]


def _run_task_worker(session: dict, worker_name: str, effective_text: str) -> dict:
    project_root_dir = Path(session["project_root"])
    request = session["request"]
    if worker_name == "repo_analyst":
        context_files = _load_context_files(_project_file_inventory(project_root_dir)[:20])
        return run_repo_analyst_worker(
            request=request,
            history=session["history"],
            context_files=context_files,
        )

    if worker_name == "proposal_writer":
        target_path = _resolve_writable_target(effective_text, project_root_dir)
        if not target_path:
            return {
                "summary": "수정 대상 파일을 특정하지 못했습니다.",
                "findings": ["프로젝트 내부 파일명이나 경로가 요청에 충분히 드러나지 않았습니다."],
                "recommended_changes": ["예: `README.md 업데이트해줘`, `simulation/core.py 주석 보강해줘`처럼 파일을 함께 적어 주세요."],
                "follow_up_question": "어느 파일을 수정할지 경로나 파일명을 함께 적어줄까요?",
            }

        analysis = (session.get("worker_results") or {}).get("repo_analyst", {})
        current_content = target_path.read_text(encoding="utf-8") if target_path.exists() else ""
        relative_target = str(target_path.relative_to(project_root_dir))
        proposal = run_proposal_writer_worker(
            request=request,
            history=session["history"],
            target_path=relative_target,
            current_content=current_content,
            analysis=analysis,
        )
        session["proposal"] = proposal
        findings = analysis.get("findings", []) or [f"{relative_target} 관련 수정 근거를 정리했습니다."]
        return {
            "summary": f"`{relative_target}` 수정 제안을 생성했습니다.",
            "findings": findings,
            "recommended_changes": [f"`{relative_target}` 제안을 검토한 뒤 `Apply Proposed Update` 로 적용할 수 있습니다."],
            "follow_up_question": "",
        }

    if worker_name == "fallback_responder":
        return _fallback_execution_result(request)

    return {
        "summary": f"알 수 없는 worker: {worker_name}",
        "findings": ["오케스트레이터에 등록되지 않은 worker가 요청되었습니다."],
        "recommended_changes": ["worker 파이프라인 정의를 확인하세요."],
        "follow_up_question": "",
    }


def _run_task_pipeline(session: dict) -> dict:
    request = session["request"]
    latest_user_text = session["history"][-1]["text"] if session.get("history") else request
    effective_text = f"{request}\n{latest_user_text}"
    pipeline = _build_task_pipeline(effective_text)

    session["pipeline"] = pipeline
    session["completed_steps"] = []
    session["current_step"] = None
    session["worker_results"] = {}

    for worker_name in pipeline:
        session["current_step"] = worker_name
        result = _run_task_worker(session, worker_name, effective_text)
        session["worker_results"][worker_name] = result
        session["execution"] = result
        session["completed_steps"].append(worker_name)

    session["current_step"] = None
    return session


def apply_task_proposal(session_id: str) -> dict | None:
    session = load_session(session_id)
    if not session:
        return None

    project_root_dir = Path(session["project_root"])
    proposal = session.get("proposal") or {}
    target_path = proposal.get("target_path", "")
    allowed_targets = set(_writable_target_inventory(project_root_dir))
    if target_path not in allowed_targets:
        return session

    session["status"] = "running"
    session["pipeline"] = ["applier", "tester"]
    session["completed_steps"] = []
    session["current_step"] = "applier"
    session["worker_results"] = {}

    apply_result = run_applier_worker(project_root_dir, proposal)
    session["worker_results"]["applier"] = apply_result
    session["completed_steps"].append("applier")
    session["applied_change"] = {
        "target_path": target_path,
        "applied_at": _utc_now_iso(),
        "summary": proposal.get("summary", "파일 업데이트 적용 완료"),
    }
    session["history"].append(_new_history_entry("assistant", f"Applied file proposal to {target_path}."))

    session["current_step"] = "tester"
    test_result = run_tester_worker(project_root_dir, target_path)
    session["worker_results"]["tester"] = test_result
    session["completed_steps"].append("tester")
    session["current_step"] = None
    session["status"] = "awaiting_reply"
    session["execution"] = {
        "summary": f"{apply_result.get('summary', '')} {test_result.get('summary', '')}".strip(),
        "findings": (apply_result.get("findings", []) or []) + (test_result.get("findings", []) or []),
        "recommended_changes": (apply_result.get("recommended_changes", []) or []) + (test_result.get("recommended_changes", []) or []),
        "follow_up_question": test_result.get("follow_up_question", ""),
    }
    return save_session(session)


def build_task_blocks(session: dict) -> list[dict]:
    plan = session["plan"]
    summary = plan.get("summary", "요약 없음")
    proposed_steps = _format_bullets(plan.get("proposed_steps", []))
    open_questions = _format_bullets(plan.get("open_questions", []))

    status_map = {
        "awaiting_approval": "승인 대기",
        "awaiting_apply_approval": "적용 승인 대기",
        "awaiting_reply": "답변 대기",
        "running": "실행 중",
        "approved": "승인됨",
        "cancelled": "취소됨",
    }
    status_label = status_map.get(session.get("status"), session.get("status", "unknown"))
    execution = session.get("execution") or {}
    execution_summary = execution.get("summary", "")
    proposal = session.get("proposal") or {}
    proposal_summary = proposal.get("summary", "")
    proposal_reasons = _format_bullets(proposal.get("reasons", []))
    diff_preview = proposal.get("diff_preview", "")
    pipeline = " -> ".join(_worker_label(item) for item in session.get("pipeline", [])) or "- 없음"
    completed_steps = _format_bullets([_worker_label(item) for item in session.get("completed_steps", [])])
    current_step = _worker_label(session.get("current_step")) if session.get("current_step") else "- 없음"

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Factory Task Session*\n"
                    f"*Session*: `{session['session_id']}`\n"
                    f"*Status*: {status_label}\n"
                    f"*Project*: `{session['project_name']}`\n"
                    f"*Request*: {session['request']}"
                ),
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Current Summary*\n{summary}\n\n"
                    f"*Proposed Steps*\n{proposed_steps}\n\n"
                    f"*Open Questions*\n{open_questions}\n\n"
                    f"*Worker Pipeline*\n`{pipeline}`\n\n"
                    f"*Current Step*\n`{current_step}`\n\n"
                    f"*Completed Steps*\n{completed_steps}"
                ),
            },
        },
    ]

    if execution_summary:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Latest Execution*\n{execution_summary}",
                },
            }
        )

    if proposal_summary:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*File Proposal*\n{proposal_summary}\n\n"
                        f"*Target*\n`{proposal.get('target_path', '')}`\n\n"
                        f"*Reasons*\n{proposal_reasons}\n\n"
                        f"*Diff Preview*\n```{diff_preview[:2800]}```"
                    ),
                },
            }
        )

    if session.get("status") == "awaiting_approval":
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve"},
                        "style": "primary",
                        "action_id": "factory_task_approve",
                        "value": session["session_id"],
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Cancel"},
                        "style": "danger",
                        "action_id": "factory_task_cancel",
                        "value": session["session_id"],
                    },
                ],
            }
        )
    elif session.get("status") == "awaiting_apply_approval":
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Apply Proposed Update"},
                        "style": "primary",
                        "action_id": "factory_task_apply_proposal",
                        "value": session["session_id"],
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Cancel"},
                        "style": "danger",
                        "action_id": "factory_task_cancel",
                        "value": session["session_id"],
                    },
                ],
            }
        )

    return blocks


def build_task_text(session: dict) -> str:
    return f"Factory task session {session['session_id']} [{session['project_name']}]: {session['request']}"


def start_task_session(project_name: str, request: str, channel_id: str, user_id: str) -> dict:
    normalized_project_name = _normalize_project_name(project_name)
    root = project_root(normalized_project_name)
    inventory = _writable_target_inventory(root)
    plan = plan_task_session(request=request, history=[])
    session = {
        "session_id": uuid.uuid4().hex[:10],
        "channel_id": channel_id,
        "user_id": user_id,
        "project_name": normalized_project_name,
        "project_root": str(root),
        "request": request,
        "status": "awaiting_approval",
        "thread_ts": None,
        "created_at": _utc_now_iso(),
        "updated_at": _utc_now_iso(),
        "history": [
            _new_history_entry("system", f"project_root: {root}"),
            _new_history_entry("system", f"project_inventory: {', '.join(inventory)}"),
            _new_history_entry("user", request),
        ],
        "plan": plan,
        "pipeline": [],
        "current_step": None,
        "completed_steps": [],
        "worker_results": {},
    }
    return save_session(session)


def attach_thread(session_id: str, thread_ts: str) -> dict | None:
    session = load_session(session_id)
    if not session:
        return None
    session["thread_ts"] = thread_ts
    return save_session(session)


def approve_task_session(session_id: str) -> dict | None:
    session = load_session(session_id)
    if not session:
        return None
    session["status"] = "running"
    session["history"].append(_new_history_entry("assistant", "User approved the task session."))
    session["plan"]["summary"] = (
        f"{session['plan'].get('summary', '')}\n\n승인되었습니다. "
        "이제 이 thread에서 추가 제약이나 확인 사항을 주고받을 수 있습니다."
    ).strip()
    session = save_session(session)
    session = _run_task_pipeline(session)
    session["status"] = "awaiting_apply_approval" if session.get("proposal") else "awaiting_reply"
    return save_session(session)


def cancel_task_session(session_id: str) -> dict | None:
    session = load_session(session_id)
    if not session:
        return None
    session["status"] = "cancelled"
    session["history"].append(_new_history_entry("assistant", "User cancelled the task session."))
    return save_session(session)


def add_task_reply(session_id: str, text: str) -> dict | None:
    session = load_session(session_id)
    if not session or session.get("status") == "cancelled":
        return session

    session["history"].append(_new_history_entry("user", text))
    session.pop("proposal", None)
    updated_plan = plan_task_session(
        request=session["request"],
        history=session["history"],
    )
    session["plan"] = updated_plan
    session = _run_task_pipeline(session)
    session["status"] = "awaiting_apply_approval" if session.get("proposal") else "awaiting_reply"
    return save_session(session)
