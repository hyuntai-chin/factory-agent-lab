# Planner/Worker Refactor

## Goal

Slack에서 받은 요청을 단순 키워드 분기 대신 계획 에이전트가 해석하고, 역할별 worker가 실행하는 구조로 전환한다.

목표 아키텍처:

- `Slack Gateway`
  - slash command, 버튼, thread reply 수신
  - 세션 상태 저장
  - 결과 렌더링
- `Planner Agent`
  - 사용자 요청 해석
  - 다음 액션 선택
  - worker, targets, 승인 필요 여부 결정
- `Worker Agents`
  - `repo_analyst`
  - `coder`
  - `tester`
  - `data_researcher`
  - `data_analyst`
- `Orchestrator`
  - planner 결과를 보고 worker 호출
  - 승인 게이트 관리
  - 결과 누적 및 재계획

## Why

현재 구현은 다음 한계가 있다.

- 요청 유형을 키워드로 분기한다.
- README/문서 계열 요청만 실제 read-only 분석으로 연결된다.
- planner가 다음 행동을 선택하지 않고 단순 요약 중심이다.
- worker 역할 분리가 없어 확장성이 낮다.

원하는 방향은 Codex CLI처럼 현재 상태와 요청을 보고 다음 행동을 선택하는 구조다.

## First Slice

첫 번째 리팩터링 슬라이스는 아래 범위만 다룬다.

1. planner 출력 스키마 확장
2. 키워드 기반 분기 제거
3. `repo_analyst` worker 도입
4. `analyze_repository` 액션 실행
5. Slack thread에는 planner 상태와 worker 실행 결과를 분리해서 표시

이 단계에서는 아직 실제 파일 수정은 하지 않는다.

## Planner Output

planner는 최소한 아래 구조를 반환한다.

```json
{
  "summary": "현재 요청과 상태 요약",
  "next_action": "analyze_repository",
  "worker": "repo_analyst",
  "targets": ["README.md", "orchestrator/main.py"],
  "needs_approval": true,
  "needs_clarification": false,
  "question": "",
  "success_criteria": ["문서-코드 차이 식별", "업데이트 필요 여부 판단"]
}
```

허용 액션의 초기 범위:

- `analyze_repository`
- `ask_clarification`
- `wait_for_approval`

## Worker Contract

worker는 planner가 선택한 액션을 입력으로 받고 구조화된 결과를 반환한다.

```json
{
  "summary": "실행 결과 요약",
  "findings": ["핵심 발견 1", "핵심 발견 2"],
  "recommended_changes": ["권장 변경 1", "권장 변경 2"],
  "follow_up_question": ""
}
```

## Execution Loop

1. Slack 요청 수신
2. planner 호출
3. planner 결과를 세션에 저장
4. 승인 필요 시 Slack 버튼 표시
5. 승인 후 orchestrator가 worker 실행
6. worker 결과를 세션에 저장
7. 필요하면 planner를 다시 호출해 다음 액션 선택

## Near-Term Follow-ups

- `coder` worker 추가
- 수정안 제안과 승인 단계 분리
- 실제 패치 적용
- 테스트/린트 worker 추가
- long-running job runner 분리
