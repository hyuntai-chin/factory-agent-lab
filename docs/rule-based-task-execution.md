# Rule-Based Task Execution

## Goal

`master` 에 있는 규칙 기반 Slack task 플로우를 유지한 채, planning 단계에서 멈추지 않고 실제 작업까지 이어지게 만든다.

이 브랜치는 구조 리팩터링보다 안정적인 기능 확장을 우선한다.

## Branch Policy

- `master`
  - stable / release 성격 유지
  - 검증된 기능만 반영
- `rule-based-task-execution`
  - 규칙 기반 planner를 실제 실행까지 확장
- `planner-worker-refactor`
  - 장기적인 planner/worker 구조 실험

## Scope

이 브랜치에서 우선 구현할 범위:

1. read-only 분석 요청을 실제 저장소 분석으로 연결
2. README/문서/선택된 텍스트 파일 요청에 대해 수정 제안 생성
3. 사용자 승인 후 제한된 파일에 실제 패치 적용
4. 가능하면 관련 테스트 또는 최소 검증 수행

## Non-Goals

- 모델 주도 planner/worker 리팩터링
- 자유로운 임의 파일 수정 전면 지원
- 장시간 병렬 worker orchestration

## Rule-Based Strategy

초기에는 요청 유형을 명시 규칙으로 나누고, 그 결과에 따라 worker 파이프라인을 고정 선택한다.

- 분석/설명/리뷰/구조 파악
  - `repo_analyst`
- 선택된 파일 업데이트
  - `repo_analyst -> proposal_writer`
  - 승인 후 `applier -> tester`
- 그 외 요청
  - `fallback_responder`

## Execution Stages

- `repo_analyst`
  - 프로젝트 내부 파일 컨텍스트 수집
  - read-only 분석 결과 생성
- `proposal_writer`
  - 특정 파일 대상 수정 제안 생성
  - full-file content + diff preview 저장
- `applier`
  - 승인된 제안을 실제 파일에 반영
- `tester`
  - 적용 직후 최소 검증 실행
  - 현재는 `.py` 에 `py_compile`, `.json` 에 JSON 파싱, `.toml` 에 TOML 파싱, `.yml/.yaml` 에 YAML 파싱 검증
  - 프로젝트 `tests/` 가 있으면 `pytest` 또는 fallback runner 로 테스트 실행

## Safety

- 실제 수정 대상은 `workspace/projects/<project-name>` 내부 allowlist 텍스트 파일로 제한
- 현재 allowlist 예시:
  - `README.md`
  - `*.py`
  - `*.md`
  - `*.txt`
  - `*.yml`, `*.yaml`
  - `*.toml`
  - `*.json`
  - `*.ini`
- destructive action 금지
- 승인 전 파일 쓰기 금지
- 모든 결과는 세션 파일에 기록

## Near-Term Implementation

1. 세션 상태에 `pipeline`, `current_step`, `completed_steps`, `worker_results` 기록
2. `repo_analyst`, `proposal_writer`, `applier`, `tester` worker 분리
3. 승인 후 `dispatcher -> worker pipeline` 실행
4. Slack block에서 worker pipeline 상태 표시
5. 형식별 tester 확장
