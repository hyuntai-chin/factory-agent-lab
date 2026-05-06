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

- 전면적인 planner/worker 구조 리팩터링
- 자유로운 임의 파일 수정 전면 지원
- 장시간 병렬 worker orchestration

## Rule-Based Strategy

초기에는 요청 유형을 명시 규칙으로 나눈다.

- 분석/설명/리뷰/구조 파악
  - read-only 분석 실행
- README/문서 업데이트
  - 수정 제안 생성
  - 승인 후 실제 파일 수정
- 그 외 요청
  - planning 또는 clarification 단계 유지

## Execution Stages

### Stage 1

- 현재 구현 수준
- Slack 세션 생성
- 승인 버튼
- read-only 분석 결과 게시

### Stage 2

- README/문서 수정 제안 생성
- Slack thread에 변경 요약과 승인 요청 표시

### Stage 3

- 승인 후 실제 파일 수정
- 결과 요약 게시

### Stage 4

- 관련 테스트 또는 최소 검증
- 필요 시 커밋 제안

## Safety

- 실제 수정 대상은 allowlist 기반 텍스트 파일로 제한
- 현재 allowlist 예시:
  - `README.md`
  - `docs/*.md`
  - `orchestrator/*.py`
  - `slack_app/*.py`
  - `docker/Dockerfile`
  - `docker/docker-compose.yml`
- destructive action 금지
- 승인 전 파일 쓰기 금지
- 모든 결과는 세션 파일에 기록

## Near-Term Implementation

1. 세션 상태에 `proposal` 필드 추가
2. 일반 파일 수정 제안 생성 함수 추가
3. 승인 버튼을 분석 승인과 수정 승인으로 구분
4. allowlist 대상 파일 패치 적용 함수 추가
5. Slack thread에서 제안/적용 결과를 명확히 구분해서 표시
