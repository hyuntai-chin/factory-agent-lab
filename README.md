# Factory Agent Lab

Slack 슬래시 커맨드로 OpenAI 기반 스캐폴딩을 호출하고, 생성 계획을 작업용 프로젝트 디렉터리에 반영하는 작은 실험용 저장소입니다.

현재 구조는 크게 3개로 나뉩니다.

- `slack_app`: Slack Socket Mode 앱 진입점
- `orchestrator`: 명령 해석, OpenAI 호출, 파일/디렉터리 생성
- `workspace/projects`: 생성된 프로젝트가 놓이는 작업 공간이며, 각 프로젝트를 별도 Git 저장소로 유지할 수 있음

## 전체 구조

```text
factory-agent-lab/
├── docker/
│   ├── Dockerfile
│   └── docker-compose.yml
├── orchestrator/
│   ├── agents.py
│   ├── main.py
│   ├── tools.py
│   └── workers.py
├── slack_app/
│   └── app.py
└── workspace/
    ├── projects/
    │   └── amr-mini-sim/
    ├── runs/
    │   └── factory_sessions/
```

## 코드 분석

### 1. Slack 앱 계층

[slack_app/app.py](/home/chinhyuntai/projects/factory-agent-lab/slack_app/app.py) 는 Slack Socket Mode 앱의 엔트리포인트입니다.

주요 역할:

- 루트 `.env`를 읽어서 `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`을 로드
- `/factory` 슬래시 커맨드 등록
- 커맨드 텍스트를 `orchestrator.main.run()` 에 전달
- 결과 문자열을 Slack 응답으로 반환
- `/factory task <project-name> ...` 는 별도 task 세션 생성 후 thread 기반으로 이어감

핵심 흐름:

1. 사용자가 Slack에서 `/factory status` 같은 명령 실행
2. `handle_command()` 가 텍스트를 읽음
3. 일반 명령은 `run(text)` 호출
4. `task` 명령은 channel 메시지와 thread 세션 생성
5. 버튼 클릭과 thread 답장으로 후속 상호작용

### 2. Orchestrator 계층

[orchestrator/main.py](/home/chinhyuntai/projects/factory-agent-lab/orchestrator/main.py) 가 실제 제어 중심입니다.

핵심 기능:

- `/factory help`, `/factory status`, `/factory init <project-name> [description]`, `/factory remote`, `/factory push` 처리
- OpenAI가 반환한 JSON 계획을 정규화
- 생성 대상 경로를 `workspace/projects/<project-name>` 내부로 제한
- 허용된 명령만 실행
- Slack task 세션은 `orchestrator/tasks.py` 에서 별도 관리

주요 내부 함수:

- `_normalize_relative_path()`
  - `workspace/projects/...` 또는 예전 `workspace/app/...` 형태로 들어온 경로를 상대 경로로 보정
  - 절대경로나 루트 작업공간 중복 접두사를 제거
- `_normalize_command()`
  - 현재는 `git init`, `git add .`, `git commit -m "..."` 만 허용 대상으로 정규화
- `_normalize_plan()`
  - OpenAI 응답 JSON에서 `directories`, `files`, `commands`를 정리
- `_apply_setup_plan()`
  - 디렉터리 생성
  - 파일 생성
  - 허용된 명령 실행
  - 최종 결과 문자열 조합
- `run(command)`
  - 외부에서 호출하는 진입 함수
  - `help`, `status`, `init` 명령 분기

현재 지원 명령:

- `help`: 사용 가능한 명령 목록 반환
- `status`: 워크스페이스 경로와 상태 반환
- `init <project-name> [description]`: OpenAI에 프로젝트 설명을 포함한 초기 스켈레톤 생성 계획 요청 후 반영
- `remote <project-name> <repo-url>`: 프로젝트 Git 저장소의 `origin` 설정 또는 갱신
- `push <project-name> [branch]`: 프로젝트 저장소의 현재 브랜치 또는 지정 브랜치를 원격으로 push
- `task <project-name> <request>`: 선택한 프로젝트 내부를 대상으로 Slack thread 기반 상호작용 세션 시작

### 3. OpenAI 호출 계층

[orchestrator/agents.py](/home/chinhyuntai/projects/factory-agent-lab/orchestrator/agents.py) 는 모델 호출만 담당합니다.

동작 방식:

- `OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))` 로 클라이언트 생성
- `setup_agent(project_name, task)` 에서 긴 프롬프트를 만들어 모델에 전달
- 모델이 아래 스키마의 JSON만 반환하도록 강제

```json
{
  "directories": ["relative/path"],
  "files": [
    {
      "path": "relative/path/to/file",
      "content": "..."
    }
  ],
  "commands": ["git init", "git add .", "git commit -m \"Initial commit\""]
}
```

프롬프트에서 강제하는 제약:

- 경로는 반드시 상대 경로
- `workspace/projects/<project-name>` 접두사 금지
- 최소한의 파일만 생성
- 명령은 안전한 최소 명령만 포함
- Git 초기화가 필요하면 에이전트가 `git init`, `git add .`, `git commit -m "..."` 를 선택 가능
- 생성 프로젝트의 첫 커밋이 필요하면 오케스트레이터가 바깥 저장소의 Git 사용자 정보를 환경변수로 전달

### 4. Task Worker 계층

[orchestrator/workers.py](/home/chinhyuntai/projects/factory-agent-lab/orchestrator/workers.py) 는 규칙 기반 task 실행을 worker 단위로 나눕니다.

현재 worker 구성:

- `repo_analyst`
  - 프로젝트 내부 파일 컨텍스트를 읽고 read-only 분석 수행
- `proposal_writer`
  - 선택된 파일에 대한 수정 제안과 diff preview 생성
- `applier`
  - 승인된 제안을 실제 파일에 반영
- `tester`
  - 적용 직후 최소 검증 실행
  - 현재는 `.py` 에 `py_compile`, `.json` 에 JSON 파싱, `.toml` 에 TOML 파싱, `.yml/.yaml` 에 YAML 파싱 검증 지원
  - 프로젝트 `tests/` 가 있으면 `pytest` 또는 fallback runner 로 테스트도 함께 실행

`orchestrator/tasks.py` 는 여전히 규칙 기반 dispatcher 역할을 하고, 요청 유형에 따라 고정 worker pipeline 을 선택합니다.

예:

- 분석 요청: `repo_analyst`
- 수정 제안 요청: `repo_analyst -> proposal_writer`
- 적용 승인 후: `applier -> tester`

### 5. 파일 시스템/유틸 계층

[orchestrator/tools.py](/home/chinhyuntai/projects/factory-agent-lab/orchestrator/tools.py) 는 저수준 유틸리티를 제공합니다.

포함 기능:

- `ensure_dir(path)`: 디렉터리 생성
- `write_file(path, content)`: 파일 생성
- `read_file(path)`: 파일 읽기
- `run_cmd(cmd, cwd)`: 셸 명령 실행
- `safe_json_loads(text)`: 코드 펜스가 섞인 JSON도 정리 후 파싱

주의할 점:

- `run_cmd()` 는 `shell=True` 를 사용합니다.
- 다만 상위 로직에서 명령 화이트리스트를 두고 있어서 현재는 제한된 Git 명령만 실제 실행됩니다.

### 6. 실제 작업 공간

현재 실제 작업 대상은 `workspace/projects/<project-name>` 입니다.

운영 의도:

- 바깥 저장소는 Slack 앱, 오케스트레이터, Docker, 문서 같은 인프라 코드 관리
- `workspace/projects/<name>` 은 생성 결과물 또는 실험 프로젝트 이력 관리
- 향후에는 `workspace/projects/<name>` 같은 구조로 확장 가능

[workspace/projects/amr-mini-sim](/home/chinhyuntai/projects/factory-agent-lab/workspace/projects/amr-mini-sim) 은 현재 남겨둔 대표 생성 프로젝트입니다.

현재 확인되는 핵심 파일:

- [workspace/projects/amr-mini-sim/README.md](/home/chinhyuntai/projects/factory-agent-lab/workspace/projects/amr-mini-sim/README.md)
- [workspace/projects/amr-mini-sim/amr_mini_sim/simulator.py](/home/chinhyuntai/projects/factory-agent-lab/workspace/projects/amr-mini-sim/amr_mini_sim/simulator.py)
- [workspace/projects/amr-mini-sim/tests/test_simulator.py](/home/chinhyuntai/projects/factory-agent-lab/workspace/projects/amr-mini-sim/tests/test_simulator.py)

## 동작 흐름

`/factory init amr-mini-sim small indoor warehouse AMR simulator` 기준 전체 흐름은 아래와 같습니다.

1. Slack 사용자가 `/factory init amr-mini-sim small indoor warehouse AMR simulator` 실행
2. Slack 앱이 커맨드를 수신
3. `orchestrator.main.run("init amr-mini-sim small indoor warehouse AMR simulator")` 호출
4. `setup_agent("amr-mini-sim", "small indoor warehouse AMR simulator")` 실행
5. OpenAI가 JSON 계획 반환
6. Orchestrator가 경로/명령을 정규화
7. `workspace/projects/amr-mini-sim` 아래에 디렉터리/파일 생성
8. 에이전트가 계획에 포함한 허용 Git 명령이 있으면 프로젝트 디렉터리에서 실행
9. 생성 결과를 Slack 응답으로 반환

## 사용법

Slack에서 `/factory`를 쓰려면 코드만 있는 것으로는 부족하고, 아래 준비가 모두 필요합니다.

1. Python 실행 환경 준비
2. OpenAI API 키 준비
3. Slack 앱 생성 및 토큰 발급
4. Slack 앱에서 `/factory` 슬래시 커맨드 등록
5. Socket Mode 활성화
6. 로컬에서 `slack_app/app.py` 실행
7. Slack 워크스페이스에 앱 설치 후 명령 실행

### 1. 가상환경 준비

이 저장소에는 이미 `.venv` 가 있지만, 새 환경에서 다시 구성하려면 다음 순서로 진행하면 됩니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install openai openai-agents pandas python-dotenv slack-bolt
```

### 2. 환경 변수 설정

루트에 `.env` 파일을 두고 아래 값을 설정합니다.

```env
SLACK_BOT_TOKEN=your-slack-bot-token
SLACK_APP_TOKEN=your-slack-app-token
OPENAI_API_KEY=your-openai-api-key
```

주의:

- 현재 작업 트리의 `.env` 에는 실제 토큰 값이 들어 있으므로 바로 교체 또는 로테이션하는 것이 안전합니다.
- `orchestrator/agents.py` 는 import 시점에 `OPENAI_API_KEY` 를 읽으므로, Slack 앱 밖에서 직접 `orchestrator.main` 을 사용할 때도 환경변수가 먼저 잡혀 있어야 합니다.
- 루트 Git에서는 `workspace/projects/` 를 추적하지 않도록 설정되어 있으므로, 생성 프로젝트는 별도 저장소로 관리하는 전제를 권장합니다.

### 3. Slack 앱 생성

Slack API 페이지에서 새 앱을 만든 뒤, 이 프로젝트는 다음 구성이 필요합니다.

- Bot Token 발급
- App-Level Token 발급
- Socket Mode 활성화
- Slash Command `/factory` 등록

필수 권한과 설정:

- `SLACK_BOT_TOKEN`
  - Bot User OAuth Token (`xoxb-...`)
- `SLACK_APP_TOKEN`
  - App-Level Token (`xapp-...`)
  - Socket Mode 용도로 발급되어야 함

### 4. Slack 앱 설정

Slack 앱 관리 화면에서 최소한 아래 작업이 필요합니다.

1. `Socket Mode` 를 `Enabled` 로 켭니다.
2. `App-Level Tokens` 에서 Socket Mode 용 토큰을 생성합니다.
3. `Slash Commands` 에서 `/factory` 를 등록합니다.
4. 앱을 워크스페이스에 설치 또는 재설치합니다.

이 프로젝트는 Socket Mode를 사용하므로, 일반적인 퍼블릭 HTTP 엔드포인트나 별도 웹서버 URL 설정은 현재 코드상 필요하지 않습니다.

### 5. Slack 앱 실행

```bash
./.venv/bin/python -m slack_app.app
```

정상 시작 시:

```text
Starting Slack app in Socket Mode...
```

이후 Slack에서 `/factory` 명령을 사용할 수 있습니다.

실행 중이어야 하는 것:

- 로컬에서 `slack_app/app.py` 프로세스가 살아 있어야 함
- `.env` 에 Slack/OpenAI 토큰이 모두 있어야 함
- Slack 앱이 현재 워크스페이스에 설치되어 있어야 함

직접 파일 실행도 가능합니다.

```bash
./.venv/bin/python slack_app/app.py
```

실행하지 않으면 발생하는 문제:

- 프로세스가 꺼져 있으면 Slack 명령에 응답하지 않음
- `SLACK_BOT_TOKEN` 또는 `SLACK_APP_TOKEN` 이 없으면 앱 시작 시 예외 발생
- `OPENAI_API_KEY` 가 없으면 현재 구조상 Slack 앱 import 단계에서 실패할 수 있어 `/factory help`, `/factory status`, `/factory init <project-name> [description]`, `/factory task <project-name> <request>` 모두 사용 불가

### 6. Slack 명령 사용

```text
/factory help
/factory status
/factory init amr-mini-sim small indoor warehouse AMR simulator with a 2D grid and A* path planning
/factory task amr-mini-sim 현재 중복되어 있는 코드를 정리해줘
```

각 명령 설명:

- `/factory help`: 지원 명령 목록 확인
- `/factory status`: 오케스트레이터 상태, 프로젝트 루트, 현재 생성된 프로젝트 목록 확인
- `/factory init amr-mini-sim ...`: 설명을 함께 전달해 도메인에 맞는 초기 프로젝트 골격 생성 시도
- `/factory remote amr-mini-sim <repo-url>`: `amr-mini-sim` 프로젝트 원격 저장소 연결
- `/factory push amr-mini-sim [branch]`: `amr-mini-sim` 프로젝트 브랜치를 원격으로 push
- `/factory task amr-mini-sim ...`: `workspace/projects/amr-mini-sim` 내부를 대상으로 Slack thread 안에서 승인/답장 기반 task 세션 시작

예상 동작:

- `/factory help`
  - `available commands: init <project-name> [description], remote <project-name> <repo-url>, push <project-name> [branch], task <project-name> <request>, status, help`
- `/factory status`
  - `status: ok`
  - `projects root: .../workspace/projects`
  - `projects:`
  - 현재는 `amr-mini-sim` 같은 프로젝트 디렉터리 목록
  - 각 프로젝트마다 `branch=...`, `remote=...`, `worktree=clean|dirty` 요약 표시
- `/factory init amr-mini-sim small indoor warehouse AMR simulator with a 2D grid and A* path planning`
  - 프로젝트 이름은 `amr-mini-sim`
  - 뒤의 설명 문자열 전체가 setup agent 프롬프트에 전달됨
  - 설명이 없으면 기본값 `initialize a minimal Python simulation project` 를 사용
- `/factory remote amr-mini-sim git@github.com:hyuntai-chin/amr-mini-sim.git`
  - 프로젝트 내부 Git 저장소의 `origin` 을 추가하거나 갱신
- `/factory push amr-mini-sim`
  - 프로젝트 내부 현재 브랜치를 `origin` 으로 push
  - `origin` 이 없으면 먼저 `/factory remote ...` 가 필요
- `/factory task amr-mini-sim 현재 중복되어 있는 코드를 정리해줘`
  - channel에 task 세션 메시지를 생성
  - 분석/적용 대상은 `workspace/projects/amr-mini-sim` 내부 파일로 제한
  - Approve / Cancel 버튼 제공
  - 승인 후 규칙 기반 dispatcher 가 worker pipeline 을 선택
  - 분석 요청이면 `repo_analyst` 가 실제 저장소 파일을 읽는 read-only 분석 결과를 thread에 게시
  - 문서/선택된 텍스트 파일 업데이트 성격의 요청이면 `repo_analyst -> proposal_writer` 로 제안을 만들고 `Apply Proposed Update` 버튼으로 실제 파일 변경까지 이어질 수 있음
  - 적용 후에는 `applier -> tester` 순서로 반영과 최소 검증을 수행
  - `tester` 는 파일 형식 검증 뒤, 프로젝트 `tests/` 가 있으면 테스트 실행까지 시도
  - 이후 thread 답장으로 추가 제약이나 질문을 이어갈 수 있음

### 7. Slack 없이 로컬에서 확인하는 방법

Slack까지 연결하기 전에, 아래처럼 최소 동작을 먼저 확인할 수 있습니다.

```bash
./.venv/bin/python - <<'PY'
from orchestrator.main import run
print(run("help"))
print("-----")
print(run("status"))
PY
```

주의:

- 현재 `orchestrator.main` 은 import 시점에 `orchestrator.agents` 를 함께 읽으므로, 위 확인 명령도 `OPENAI_API_KEY` 가 없으면 import 단계에서 실패할 수 있습니다.

### 8. 테스트 실행

현재 생성 프로젝트 테스트는 프로젝트 루트에서 직접 실행하는 방식이 가장 단순합니다.

```bash
cd workspace/projects/amr-mini-sim
../../../.venv/bin/python -m unittest discover -s tests
```

## Docker

[docker/Dockerfile](/home/chinhyuntai/projects/factory-agent-lab/docker/Dockerfile) 은 Python 3.10 slim 기반 환경을 만듭니다.

포함 패키지:

- OS 패키지: `git`, `bash`
- Python 패키지: `openai`, `openai-agents`, `pandas`

[docker/docker-compose.yml](/home/chinhyuntai/projects/factory-agent-lab/docker/docker-compose.yml) 은 `../workspace` 를 컨테이너의 `/workspace` 로 마운트합니다.

주의:

- 현재 Docker 이미지에는 `slack-bolt`, `python-dotenv` 가 포함되어 있지 않아 Slack 앱을 그대로 실행하기에는 부족합니다.
- `docker-compose.yml` 의 build context 가 `docker/` 기준으로 맞는지 실제 사용 전에 점검이 필요합니다.

## 현재 상태 요약

이 프로젝트는 완성형 서비스라기보다 "Slack -> Orchestrator -> OpenAI -> 파일 생성" 흐름을 검증하는 프로토타입에 가깝습니다.

저장소 경계는 아래처럼 보는 것이 적절합니다.

- 이 저장소: Slack 앱과 오케스트레이터 코드
- `workspace/projects/`: 생성 프로젝트 작업 공간
- 생성 프로젝트는 바깥 저장소 첫 커밋에서 제외하고 별도 Git 이력으로 유지 가능

현재 확인된 특징:

- 구조는 단순하고 읽기 쉽습니다.
- 경로 정규화와 명령 화이트리스트가 있어 비교적 안전하게 제한합니다.
- `init` 기능은 모델 응답 품질에 의존합니다.
- `task` 기능은 Slack 상호작용 루프와 세션 저장을 제공하지만, 아직 실제 코드 수정 실행까지는 연결되지 않았습니다.
- 현재 `task` 실행은 선택된 프로젝트 내부 파일에 대한 read-only 분석 요청을 우선 지원합니다.
- 현재 실제 파일 쓰기 경로는 선택된 프로젝트 내부 allowlist 기반 텍스트 파일에 대한 제한된 적용만 지원합니다.
- 테스트는 최소 수준입니다.
- Slack 앱과 Docker 환경의 의존성 정의가 완전히 일치하지 않습니다.

## 개선 포인트

- `workspace/projects/<name>` 기준의 프로젝트 생성 정책을 더 명확히 일반화
- `Simulation.run()` 의 출력 검증 추가
- OpenAI 응답 스키마 검증 강화
- 명령 허용 정책을 더 명시적으로 분리
- Docker 환경에도 Slack 실행 의존성 추가
- 실제 토큰이 커밋되지 않도록 `.env.example` 도입
