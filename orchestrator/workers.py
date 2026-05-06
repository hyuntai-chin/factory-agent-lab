from __future__ import annotations

import difflib
import importlib.util
import json
import subprocess
import sys
import tomllib
import traceback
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


def _run_python_compile_check(project_root_dir: Path, absolute_target: Path, target_path: str) -> dict:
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
            "recommended_changes": [],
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


def _run_json_check(absolute_target: Path, target_path: str) -> dict:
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
        "recommended_changes": [],
        "follow_up_question": "",
    }


def _run_toml_check(absolute_target: Path, target_path: str) -> dict:
    try:
        tomllib.loads(absolute_target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return {
            "status": "failed",
            "summary": f"{target_path} 적용 후 TOML 파싱 검증에 실패했습니다.",
            "findings": [str(exc)],
            "recommended_changes": ["TOML 문법을 수정한 뒤 다시 적용하세요."],
            "follow_up_question": "",
        }

    return {
        "status": "passed",
        "summary": f"{target_path} 에 대해 TOML 파싱 검증을 통과했습니다.",
        "findings": ["TOML 문법 오류가 없었습니다."],
        "recommended_changes": [],
        "follow_up_question": "",
    }


def _run_yaml_check(project_root_dir: Path, absolute_target: Path, target_path: str) -> dict:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, yaml; "
                "yaml.safe_load(open(sys.argv[1], encoding='utf-8').read())"
            ),
            str(absolute_target),
        ],
        capture_output=True,
        text=True,
        cwd=str(project_root_dir),
    )
    if result.returncode == 0:
        return {
            "status": "passed",
            "summary": f"{target_path} 에 대해 YAML 파싱 검증을 통과했습니다.",
            "findings": ["YAML 문법 오류가 없었습니다."],
            "recommended_changes": [],
            "follow_up_question": "",
        }

    output = (result.stdout or "") + (result.stderr or "")
    if "No module named 'yaml'" in output:
        return {
            "status": "skipped",
            "summary": f"{target_path} 에 대한 YAML 검증을 건너뛰었습니다.",
            "findings": ["현재 환경에 PyYAML 이 없어 YAML 파싱 검증을 실행할 수 없습니다."],
            "recommended_changes": ["YAML 검증이 중요하면 PyYAML 설치나 별도 validator 연결이 필요합니다."],
            "follow_up_question": "",
        }

    return {
        "status": "failed",
        "summary": f"{target_path} 적용 후 YAML 파싱 검증에 실패했습니다.",
        "findings": [output.strip() or "YAML 검증 중 오류가 발생했습니다."],
        "recommended_changes": ["YAML 문법을 수정한 뒤 다시 적용하세요."],
        "follow_up_question": "",
    }


def _run_file_validation(project_root_dir: Path, absolute_target: Path, target_path: str) -> dict:
    suffix = absolute_target.suffix.lower()

    if suffix == ".py":
        return _run_python_compile_check(project_root_dir, absolute_target, target_path)
    if suffix == ".json":
        return _run_json_check(absolute_target, target_path)
    if suffix == ".toml":
        return _run_toml_check(absolute_target, target_path)
    if suffix in {".yml", ".yaml"}:
        return _run_yaml_check(project_root_dir, absolute_target, target_path)

    return {
        "status": "skipped",
        "summary": f"{target_path} 에 대한 형식 검증을 건너뛰었습니다.",
        "findings": ["현재 이 파일 형식에 연결된 형식 검증 worker가 없습니다."],
        "recommended_changes": [],
        "follow_up_question": "",
    }


def _has_python_tests(project_root_dir: Path) -> bool:
    tests_dir = project_root_dir / "tests"
    if not tests_dir.is_dir():
        return False
    return any(tests_dir.rglob("test*.py"))


def _pytest_available() -> bool:
    return importlib.util.find_spec("pytest") is not None


def _run_simple_test_functions(project_root_dir: Path) -> dict:
    test_files = sorted((project_root_dir / "tests").rglob("test*.py"))
    failures: list[str] = []
    executed = 0
    original_sys_path = list(sys.path)

    try:
        if str(project_root_dir) not in sys.path:
            sys.path.insert(0, str(project_root_dir))

        for test_file in test_files:
            module_name = f"_factory_test_{test_file.stem}"
            spec = importlib.util.spec_from_file_location(module_name, test_file)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            for attr_name in dir(module):
                if not attr_name.startswith("test_"):
                    continue
                candidate = getattr(module, attr_name)
                if not callable(candidate):
                    continue
                executed += 1
                try:
                    candidate()
                except Exception:
                    failures.append(
                        f"{test_file.relative_to(project_root_dir)}::{attr_name}\n{traceback.format_exc().strip()}"
                    )
    finally:
        sys.path[:] = original_sys_path

    if failures:
        return {
            "status": "failed",
            "summary": "프로젝트 테스트에 실패했습니다.",
            "findings": failures,
            "recommended_changes": ["실패한 테스트 함수 기준으로 제안 내용을 다시 조정하세요."],
            "follow_up_question": "",
        }

    if executed == 0:
        return {
            "status": "skipped",
            "summary": "프로젝트 테스트를 실행하지 않았습니다.",
            "findings": ["실행 가능한 `test_*` 함수도 찾지 못했습니다."],
            "recommended_changes": [],
            "follow_up_question": "",
        }

    return {
        "status": "passed",
        "summary": f"프로젝트 테스트를 통과했습니다. ({executed}개 함수 실행)",
        "findings": [f"pytest 없이 `test_*` 함수 {executed}개를 직접 실행했습니다."],
        "recommended_changes": ["필요하면 추후 pytest 기반 실행도 연결할 수 있습니다."],
        "follow_up_question": "",
    }


def _run_project_tests(project_root_dir: Path) -> dict:
    if not _has_python_tests(project_root_dir):
        return {
            "status": "skipped",
            "summary": "프로젝트 테스트를 실행하지 않았습니다.",
            "findings": ["`tests/` 아래에서 실행 가능한 Python 테스트 파일을 찾지 못했습니다."],
            "recommended_changes": [],
            "follow_up_question": "",
        }

    if _pytest_available():
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            capture_output=True,
            text=True,
            cwd=str(project_root_dir),
        )
        output = ((result.stdout or "") + (result.stderr or "")).strip()
        if result.returncode == 0:
            findings = ["프로젝트 `pytest -q` 검증을 통과했습니다."]
            if output:
                findings.append(output)
            return {
                "status": "passed",
                "summary": "프로젝트 테스트를 통과했습니다.",
                "findings": findings,
                "recommended_changes": ["필요하면 더 넓은 통합 테스트나 린트도 이어서 실행할 수 있습니다."],
                "follow_up_question": "",
            }
        return {
            "status": "failed",
            "summary": "프로젝트 테스트에 실패했습니다.",
            "findings": [output or "pytest 실행 중 오류가 발생했습니다."],
            "recommended_changes": ["실패한 테스트를 기준으로 제안 내용을 다시 조정하세요."],
            "follow_up_question": "",
        }

    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        capture_output=True,
        text=True,
        cwd=str(project_root_dir),
    )
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    if result.returncode != 0 and "Ran 0 tests" in output:
        return _run_simple_test_functions(project_root_dir)
    if result.returncode == 0:
        findings = ["프로젝트 `unittest discover -s tests` 검증을 통과했습니다."]
        if output:
            findings.append(output)
        return {
            "status": "passed",
            "summary": "프로젝트 테스트를 통과했습니다.",
            "findings": findings,
            "recommended_changes": ["필요하면 더 넓은 통합 테스트나 린트도 이어서 실행할 수 있습니다."],
            "follow_up_question": "",
        }

    if "Ran 0 tests" in output:
        return _run_simple_test_functions(project_root_dir)

    return {
        "status": "failed",
        "summary": "프로젝트 테스트에 실패했습니다.",
        "findings": [output or "unittest 실행 중 오류가 발생했습니다."],
        "recommended_changes": ["실패한 테스트를 기준으로 제안 내용을 다시 조정하세요."],
        "follow_up_question": "",
    }


def run_tester_worker(project_root_dir: Path, target_path: str) -> dict:
    absolute_target = project_root_dir / target_path
    file_validation = _run_file_validation(project_root_dir, absolute_target, target_path)

    if file_validation["status"] == "failed":
        return file_validation

    project_tests = _run_project_tests(project_root_dir)
    findings = (file_validation.get("findings", []) or []) + (project_tests.get("findings", []) or [])
    recommended_changes = (file_validation.get("recommended_changes", []) or []) + (
        project_tests.get("recommended_changes", []) or []
    )

    if file_validation["status"] == "passed" and project_tests["status"] == "passed":
        summary = f"{target_path} 형식 검증과 프로젝트 테스트를 모두 통과했습니다."
        status = "passed"
    elif project_tests["status"] == "failed":
        summary = f"{file_validation.get('summary', '')} {project_tests.get('summary', '')}".strip()
        status = "failed"
    elif file_validation["status"] == "passed":
        summary = f"{file_validation.get('summary', '')} {project_tests.get('summary', '')}".strip()
        status = "passed"
    else:
        summary = f"{file_validation.get('summary', '')} {project_tests.get('summary', '')}".strip()
        status = project_tests["status"]

    return {
        "status": status,
        "summary": summary,
        "findings": findings,
        "recommended_changes": recommended_changes,
        "follow_up_question": project_tests.get("follow_up_question", "") or file_validation.get("follow_up_question", ""),
    }
