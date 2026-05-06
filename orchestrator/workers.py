from __future__ import annotations

import difflib
import json
import subprocess
import sys
from pathlib import Path

from .agents import analyze_repository_task, propose_file_update
from .tools import write_file


def run_repo_analyst_worker(request: str, history: list[dict], context_files: list[dict]) -> dict:
    return analyze_repository_task(
        request=request,
        history=history,
        context_files=context_files,
    )


def run_proposal_writer_worker(
    request: str,
    history: list[dict],
    target_path: str,
    current_content: str,
    analysis: dict,
) -> dict:
    proposal = propose_file_update(
        request=request,
        history=history,
        target_path=target_path,
        current_content=current_content,
        analysis=analysis,
    )

    proposed_content = proposal.get("proposed_content", "")
    diff_lines = list(
        difflib.unified_diff(
            current_content.splitlines(),
            proposed_content.splitlines(),
            fromfile=target_path,
            tofile=target_path,
            lineterm="",
        )
    )
    proposal["target_path"] = target_path
    proposal["diff_preview"] = "\n".join(diff_lines[:80]) if diff_lines else "(no diff)"
    return proposal


def run_applier_worker(project_root_dir: Path, proposal: dict) -> dict:
    target_path = proposal.get("target_path", "")
    proposed_content = proposal.get("proposed_content", "")
    absolute_target = project_root_dir / target_path
    write_file(str(absolute_target), proposed_content)

    return {
        "summary": f"{target_path} 변경을 실제로 적용했습니다.",
        "findings": [f"제안된 {target_path} 변경 내용을 저장소에 반영했습니다."],
        "recommended_changes": ["이어서 최소 검증 결과를 확인하세요."],
        "follow_up_question": "",
    }


def run_tester_worker(project_root_dir: Path, target_path: str) -> dict:
    absolute_target = project_root_dir / target_path
    suffix = absolute_target.suffix.lower()

    if suffix == ".py":
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(absolute_target)],
            capture_output=True,
            text=True,
            cwd=str(project_root_dir),
        )
        if result.returncode == 0:
            return {
                "status": "passed",
                "summary": f"{target_path} 에 대해 py_compile 검증을 통과했습니다.",
                "findings": ["Python 구문 수준 검증에서 오류가 없었습니다."],
                "recommended_changes": ["필요하면 프로젝트 전체 테스트도 별도로 실행할 수 있습니다."],
                "follow_up_question": "",
            }
        output = (result.stdout or "") + (result.stderr or "")
        return {
            "status": "failed",
            "summary": f"{target_path} 적용 후 py_compile 검증에 실패했습니다.",
            "findings": [output.strip() or "Python 구문 검증 중 오류가 발생했습니다."],
            "recommended_changes": ["파일 내용을 다시 검토하고 수정 제안을 갱신하세요."],
            "follow_up_question": "",
        }

    if suffix == ".json":
        try:
            json.loads(absolute_target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {
                "status": "failed",
                "summary": f"{target_path} 적용 후 JSON 파싱 검증에 실패했습니다.",
                "findings": [str(exc)],
                "recommended_changes": ["JSON 문법을 수정한 뒤 다시 적용하세요."],
                "follow_up_question": "",
            }
        return {
            "status": "passed",
            "summary": f"{target_path} 에 대해 JSON 파싱 검증을 통과했습니다.",
            "findings": ["JSON 문법 오류가 없었습니다."],
            "recommended_changes": ["필요하면 의미 수준 검토를 추가로 진행하세요."],
            "follow_up_question": "",
        }

    return {
        "status": "skipped",
        "summary": f"{target_path} 에 대해 자동 검증을 실행하지 않았습니다.",
        "findings": ["현재 이 파일 형식에 연결된 자동 검증 worker가 없습니다."],
        "recommended_changes": ["필요하면 수동 검토나 형식별 검증 worker를 추가하세요."],
        "follow_up_question": "",
    }
