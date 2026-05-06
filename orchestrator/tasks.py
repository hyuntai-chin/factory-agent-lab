from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import uuid

from .agents import plan_task_session
from .tools import ensure_dir
from .workers import repository_inventory, run_repo_analyst


BASE_DIR = Path(__file__).resolve().parent.parent
SESSIONS_DIR = BASE_DIR / "workspace" / "runs" / "factory_sessions"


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


def _fallback_execution_result(request: str) -> dict:
    return {
        "summary": f"현재 planner가 실행 경로를 확정하지 못했습니다: {request}",
        "findings": [
            "현재 worker 실행은 `repo_analyst` 중심으로 연결되어 있습니다.",
            "planner가 적절한 실행 액션 대신 대기 또는 추가 질문이 필요한 상태로 판단했습니다.",
        ],
        "recommended_changes": [
            "요청 범위를 더 구체화하거나 특정 대상 파일을 함께 지정해 주세요.",
            "다음 단계에서는 coder/tester worker를 추가해 실행 범위를 넓히는 것이 적절합니다.",
        ],
        "follow_up_question": "분석 대상을 파일이나 디렉터리 단위로 좁힐까요?",
    }


def _plan_session(request: str, history: list[dict]) -> dict:
    plan = plan_task_session(request=request, history=history)
    plan.setdefault("summary", "요약 없음")
    plan.setdefault("next_action", "ask_clarification")
    plan.setdefault("worker", "none")
    plan.setdefault("targets", [])
    plan.setdefault("needs_approval", True)
    plan.setdefault("needs_clarification", False)
    plan.setdefault("question", "")
    plan.setdefault("success_criteria", [])
    return plan


def _execute_task(session: dict) -> dict:
    plan = session.get("plan", {})
    next_action = plan.get("next_action", "")
    worker = plan.get("worker", "none")
    targets = plan.get("targets", [])
    request = session["request"]

    if next_action == "ask_clarification":
        question = plan.get("question") or "세부 범위를 조금 더 알려주세요."
        return {
            "summary": "추가 확인이 필요합니다.",
            "findings": ["현재 요청만으로는 정확한 실행 범위를 확정하기 어렵습니다."],
            "recommended_changes": ["아래 질문에 답하면 다음 단계 실행 품질이 좋아집니다."],
            "follow_up_question": question,
        }

    if next_action == "analyze_repository" and worker == "repo_analyst":
        return run_repo_analyst(
            request=request,
            history=session["history"],
            targets=targets,
        )

    return _fallback_execution_result(request)


def build_task_blocks(session: dict) -> list[dict]:
    plan = session["plan"]
    summary = plan.get("summary", "요약 없음")
    success_criteria = _format_bullets(plan.get("success_criteria", []))
    targets = _format_bullets(plan.get("targets", []))
    question = plan.get("question", "") or "- 없음"
    next_action = plan.get("next_action", "unknown")
    worker = plan.get("worker", "none")

    status_map = {
        "awaiting_approval": "승인 대기",
        "awaiting_reply": "답변 대기",
        "running": "실행 중",
        "approved": "승인됨",
        "cancelled": "취소됨",
    }
    status_label = status_map.get(session.get("status"), session.get("status", "unknown"))
    execution = session.get("execution") or {}
    execution_summary = execution.get("summary", "")

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Factory Task Session*\n"
                    f"*Session*: `{session['session_id']}`\n"
                    f"*Status*: {status_label}\n"
                    f"*Request*: {session['request']}\n"
                    f"*Next Action*: `{next_action}`\n"
                    f"*Worker*: `{worker}`"
                ),
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Current Summary*\n{summary}\n\n"
                    f"*Targets*\n{targets}\n\n"
                    f"*Success Criteria*\n{success_criteria}\n\n"
                    f"*Planner Question*\n{question}"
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

    return blocks


def build_task_text(session: dict) -> str:
    return f"Factory task session {session['session_id']}: {session['request']}"


def start_task_session(request: str, channel_id: str, user_id: str) -> dict:
    plan = _plan_session(
        request=request,
        history=[_new_history_entry("system", f"repository inventory: {', '.join(repository_inventory())}")],
    )
    session = {
        "session_id": uuid.uuid4().hex[:10],
        "channel_id": channel_id,
        "user_id": user_id,
        "request": request,
        "status": "awaiting_approval",
        "thread_ts": None,
        "created_at": _utc_now_iso(),
        "updated_at": _utc_now_iso(),
        "history": [
            _new_history_entry("system", f"repository inventory: {', '.join(repository_inventory())}"),
            _new_history_entry("user", request),
        ],
        "plan": plan,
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
    session["execution"] = _execute_task(session)
    session["status"] = "awaiting_reply"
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
    updated_plan = _plan_session(
        request=session["request"],
        history=session["history"],
    )
    session["plan"] = updated_plan
    session["execution"] = _execute_task(session)
    session["status"] = "awaiting_reply"
    return save_session(session)
