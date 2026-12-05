# SpotOn Drone 제작 키트: 사용법과 프롬프트

이 파일은 **사람이 읽고 복사해 쓰는** 파일이다. 에이전트용 규칙은 `AGENTS.md`, 설계는 `docs/SPEC.md`에 있다.

## 키트 구성
| 파일 | 용도 |
|---|---|
| `AGENTS.md` | 에이전트 규칙. Codex는 자동으로 읽는다 |
| `CLAUDE.md` | `@AGENTS.md` 한 줄. Claude Code가 같은 규칙을 자동으로 읽게 한다 |
| `docs/SPEC.md` | 상세 설계: 아키텍처, 프로토콜, 알고리즘, 안전, 실험, 마일스톤, 대안 |
| `docs/progress/TEMPLATE.md` | 마일스톤 보고 양식 |
| `scripts/dupcheck.sh` | 매일 하는 GitHub 중복 확인(`gh` 로그인 필요) |
| `.gitignore` | QNX SDP, VM 이미지, 큰 데이터가 커밋되지 않게 막는다 |
| `PROMPT.md` | 이 파일 |

---

## 0. 준비 (사람이 직접, 30–60분)

### 1) GitHub 저장소 만들기
- 새 저장소를 만든다(예: `spoton-drone`). README와 LICENSE 없이 빈 저장소로 만든다.
- 해커톤 규칙상 기간 중에 새로 만든 저장소여야 한다. 비공개로 시작해도 되지만 **제출 전에는 반드시 공개**한다.

### 2) Ubuntu PC로 키트 옮기기
둘 중 하나를 고른다.
- **zip으로 옮기기:** `spoton-kit.zip`을 USB, 클라우드 드라이브, scp 중 편한 방법으로 PC에 옮긴 뒤 다음을 실행한다.
  ```bash
  git clone https://github.com/<계정>/spoton-drone.git && cd spoton-drone
  mkdir -p /tmp/kit && unzip -o ~/Downloads/spoton-kit.zip -d /tmp/kit
  cp -r /tmp/kit/spoton-kit/. .
  chmod +x scripts/dupcheck.sh
  git add -A && git commit -m "Add agent kit: rules, spec, prompts"
  ```
- **Mac에서 먼저 push:** 키트를 새 저장소에 넣어 push한 다음, PC에서 clone한다.

### 3) QNX SDP 8.0 설치 (본인만 할 수 있다)
- myQNX 계정을 만들고 QNX Everywhere 무료 비상업 라이선스를 받는다.
- QNX Software Center(Linux)를 설치한 뒤, SDP 8.0을 `~/qnx800`에 설치한다.
- 같은 곳에서 QEMU용 Quick Start 패키지(`com.qnx.qnx800.quickstart.qemu`)도 설치한다. M0에서 QNX VM을 가장 빨리 띄우는 방법이다.
- 아직 안 했어도 괜찮다. M0에서 에이전트가 PC 상태를 보고 할 일을 단계별로 알려준다.

### 4) 에이전트 CLI 준비
- Claude Code(`@anthropic-ai/claude-code`)나 Codex CLI(`@openai/codex`) 중 하나 이상을 준비한다.
- 둘 다 있으면 하나는 구현을, 다른 하나는 리뷰를 맡기면 좋다(§3의 교차 리뷰).

### 5) 시작
저장소 루트에서 `claude` 또는 `codex`를 실행하고, 아래 **1번 킥오프 프롬프트**를 붙여넣는다.

### 운영 팁
- **세션 관리:** 마일스톤 하나에 세션 하나를 쓴다. 게이트를 통과하면 세션을 닫고, 다음 마일스톤은 새 세션에서 "이어하기" 프롬프트와 해당 마일스톤 프롬프트를 이어 붙여 시작한다. 컨텍스트가 깨끗할수록 실수가 줄어든다.
- **승인:** 에이전트가 `sudo`나 `apt`를 요청하면 명령을 읽어보고 승인한다. QNX 로그인과 라이선스 화면은 직접 처리한다.
- **터미널:** QNX VM, PX4, relay, perception, recorder는 오래 도는 프로세스다. tmux 창을 나눠 띄우게 하면 상태를 보기 쉽다.
- **중복 확인:** 매일 아침 `scripts/dupcheck.sh`를 돌린다. 2026-12-03 기준으로 QNX를 쓰는 스팟 분사 저장소는 0개였다.
- **일정:**
  - 기능 동결: 12/13(일) 12:00
  - 제출 목표: **12/15(화) 22:00 KST**
  - 마감: 12/16 04:00 KST

---

## 1. 킥오프 프롬프트 (M0: 환경)

```text
너는 QNX Global Hackathon 2026 출품작 "SpotOn Drone"의 개발 에이전트다. 마감은 2026-12-16 04:00 KST이고, 우리는 12/15 22:00 KST까지 제출한다.

1. AGENTS.md와 docs/SPEC.md를 처음부터 끝까지 읽어라. 다 읽으면 프로젝트를 5줄 이내로 요약하고, 이해가 안 되거나 서로 모순되는 부분이 있으면 질문 목록으로 정리해라.
2. 이번 세션에서는 Milestone 0(SPEC §4.0, §11 M0)만 한다. M1 이후 작업은 시작하지 마라.
3. 먼저 읽기 전용 명령으로 이 PC를 조사해 표로 보여줘라.
   - Ubuntu 버전
   - CPU 가상화와 /dev/kvm
   - NVIDIA 드라이버와 GPU
   - Python, git, gh, docker, qemu, libvirt/virbr0
   - ~/qnx800 존재 여부와 qcc 버전
   - PX4 설치 여부
   - 디스크 여유 공간
4. 설치나 설정 변경이 필요하면 목적과 정확한 명령을 묶어서 제안해라. 내가 승인한 뒤에만 실행하고, sudo를 임의로 쓰지 마라.
5. QNX SDP 설치, myQNX 로그인, 라이선스 수락은 내가 한다. 필요하면 내가 할 일을 단계별로 알려주고 기다려라.
6. QNX 게스트는 SPEC §4.0의 방법 A(QSTI QEMU 패키지 + mkqnximage --run)로 먼저 띄워라. 30분 안에 안 되면 보고해라. 실제로 쓴 명령은 scripts/run_qnx_vm.sh로 남겨라.
7. PX4 SIH는 SPEC §4.0의 순서(소스 빌드 → Docker → CI 아티팩트 .deb)대로 시도해라. 문서에서 확인한 명령만 쓰고, 확인한 URL을 docs/progress/M0.md에 적어라. MAVSDK는 SPEC §4.0의 버전 주의를 따라라.
8. 저장소 골격을 만들어라.
   - AGENTS.md의 디렉터리 구조
   - MIT LICENSE(저작권자는 git config user.name)
   - .gitignore(키트에 있는 파일에 필요한 항목만 추가)
   - config/spoton.yaml(SPEC §14)
   - host/.venv와 requirements 파일
9. M0 게이트 증거 6개(SPEC §4.0)가 모이면 TEMPLATE.md 양식으로 docs/progress/M0.md를 쓰고 커밋한 뒤 멈춰라. 그리고 한국어로 보고해라: 한 일, 증거(명령과 출력 요약), VERIFY 결과, 남은 위험, M1 계획.
```

---

## 2. 마일스톤 프롬프트 (새 세션에서는 "이어하기" 뒤에 붙인다)

### M1: 데이터 경로
```text
Milestone 1(데이터 경로)을 진행해라. 관련 절: SPEC §4.1, §4.2(골격), §4.7, §5, §6, §11 M1.

순서:
1. host/spoton/mav_relay.py를 만들어라. PX4 GCS 링크와 QNX 게스트 사이를 중계하고, tee 2개를 둔다. PX4가 실제로 어느 포트로 보내는지 먼저 확인해라(ss -ulpn, 패킷 캡처).
2. third_party/에 mavlink c_library_v2를 넣고 라이선스를 확인해라. 그다음 qnx/bridge의 tel_rx를 만들어라.
   - MAVLink 파싱
   - SET_MESSAGE_INTERVAL 요청
   - 1 Hz HEARTBEAT 송신
   - 시계 오프셋 추정(§6.4)
3. qnx/spraysched 골격을 만들어라. executor는 아직 만들지 않는다.
   - name_attach
   - TEL/DET/HB/CMD/GET_STATUS 처리
   - seqlock 스냅샷, SPSC 링
4. bridge의 det_rx와 out_tx(STATUS만)를 만들어라.
   - 호스트 쪽에는 proto.py와 테스트 송신기(scripts/send_test_det.py)를 만든다.
   - tests/test_proto.py로 C 구조체 크기와 Python 형식이 일치하는지 검사해라.
5. 정답 스트림(HIL_STATE_QUATERNION)이 오는지 확인해라. 호버 중 정답 위치와 추정 위치의 차이를 숫자로 남겨라(§6.5).

게이트(§11 M1)를 통과하면 docs/progress/M1.md를 쓰고 커밋한 뒤 멈추고 보고해라.
```

### M2: 타이밍 핵심
```text
Milestone 2(타이밍 핵심)를 진행해라. 관련 절: SPEC §4.2, §4.3, §7, §8(1–4), §11 M2.

순서:
1. qnx/spraysched/plan.c와 plan.h를 OS 의존성 없는 C11로 만들어라.
   - tests/test_plan.c(§7.6의 8개 테스트)를 호스트 gcc로 통과시켜라.
   - 테스트가 먼저 실패하는 것을 확인한 다음 구현해라.
2. qnx/boom 리소스 매니저를 만들어라.
   - /dev/boom/ctl(devctl), /dev/boom/0..3, /dev/boom/events
   - shm 가상 레지스터, 50 ms watchdog
   - qnx/tools/boomctl도 만들어라.
3. spraysched executor를 만들어라.
   - 1 ms 펄스 타이머, SPSC 링 소비, plan_step
   - devctl SET/KEEPALIVE, boom 재연결
   - 이 경로에서는 malloc, printf, 블로킹 I/O를 쓰지 마라.
4. bridge out_tx에 EDGE 전송을 추가하고, 호스트에 edges.csv로 받는 최소 수신기를 만들어라.
5. tests/scenario_const.py를 만들어라. PX4가 const5로 비행하는 동안 가짜 잡초 DET를 주입하고, QNX가 낸 엣지 위치가 오프라인 계산과 2 cm 안에서 맞는지 보여라.

게이트를 통과하면 M2.md를 쓰고 커밋한 뒤 보고해라.
```

### M3: 처음부터 끝까지
```text
Milestone 3(처음부터 끝까지)을 진행해라. 관련 절: SPEC §4.6, §4.8–§4.11, §10.2, §11 M3.

순서:
1. host/spoton/field.py로 밭을 만들어라(seed 고정). 결과는 data/fields/demo01에 둔다.
2. 인식 경로를 만들어라.
   - camera.py: 정답 자세로 렌더링하고 추정 자세를 붙인다.
   - detector_hsv.py
   - perception.py: 별도 프로세스, DET/HB 전송, Rerun 로그
3. mission.py: profile 비행(const3/5/7, step, ramp)
4. recorder.py(Rerun 실시간 화면 포함), evaluator.py(plant 모델과 §10.2 지표 전부), report.py
5. scripts/run_demo.sh --profile const5 하나로 PX4 → relay → perception → recorder → 비행 → 평가가 끝까지 돌게 해라.

게이트:
- const5 run 하나의 metrics.json(세 bank)
- full의 hit_rate ≥ 0.9
- Rerun 스크린샷

목표에 못 미치면 원인을 인식 오차와 타이밍 오차로 나눠 보고해라.
```

### M4: 안전, QNX 기술, 실험
```text
Milestone 4(안전, QNX 기술, 실험)를 진행해라. 관련 절: SPEC §4.3(권한), §4.4, §4.5, §8, §9, §10, §11 M4.

순서:
1. SLM 설정(qnx/slm/spoton-slm.xml)으로 boom → spraysched → bridge 순서로 띄우고, 죽으면 재시작하게 해라.
   - SDP 8.0 SLM 문서에서 재시작 문법을 확인하고 URL을 남겨라.
   - 재시작이 안 되면 spotsup으로 대체하자고 제안해라.
2. §8의 failsafe를 전부 구현하고, 평가기가 불변식을 자동으로 검사하게 해라.
3. 최소 권한을 적용해라.
   - boom을 non-root로 실행(procmgr_ability)
   - 경로 권한 0660/0640
   - 권한 거부 시연 로그
4. 고장 주입 도구를 만들어라.
   - bridge의 det_rx를 SCHED_SPORADIC으로 바꾼다.
   - qnx/tools/cpuhog(시간 제한 필수)
   - host의 detflood.py
   - scripts/fault.sh: kill-boom, kill-sched, kill-bridge, kill-perception, cpuhog
5. scripts/run_experiments.py --suite core와 --suite faults로 E1–E8을 실행하고, experiments/summary/에 JSON과 그림을 남겨라.

보고 규칙(SPEC §10.4)을 지켜라. OS 지연 분포나 QNX 성능 수치는 어디에도 쓰지 마라. 게이트를 통과하면 M4.md를 쓰고 커밋한 뒤 보고해라.
```

### M5: 마감 품질
```text
Milestone 5(마감 품질)를 진행해라. 관련 절: SPEC §9, §13.1, §11 M5.

1. README.md(영문)를 §13.1 골격대로 써라. QNX evidence 표는 실제 파일:함수로 채우고, 각 항목이 정말 그 함수에 있는지 grep으로 확인해라.
2. 아키텍처 그림(SVG/PNG)과 결과 그림을 docs/media/에 넣어라.
3. 깨끗한 클론에서 검증해라. /tmp에 새로 clone한 뒤 README 절차만으로 QNX 빌드, 배포, 데모 1회가 되는지 확인하고 로그를 남겨라.
4. 시간이 남으면 COULD 항목을 NN 검출기 → secpol → codelab 초안 순서로 제안만 해라. 진행은 내가 승인한 뒤에 한다.

기능 동결은 12/13 12:00 KST다. 그 뒤로는 버그 수정과 문서만 한다. 게이트를 통과하면 M5.md를 쓰고 커밋한 뒤 보고해라.
```

### M6: 영상과 제출 준비
```text
Milestone 6(영상과 제출 준비)을 진행해라. 관련 절: SPEC §13.2–§13.4.

1. docs/video/에 영상 대본(영어, 2:50 이내)과 장면별 촬영 체크리스트를 써라. 장면마다 화면 배치, 실행할 명령, 보여줄 지표, 내레이션 문장, 예상 초를 적는다.
2. 각 장면을 명령 하나로 재현하는 촬영용 스크립트 scripts/demo_scene_*.sh를 만들어라.
3. docs/devpost.md에 Devpost 설명 초안(영어)을 써라.
   - Inspiration / What it does / How we built it / Challenges / Accomplishments / What we learned / What's next
   - Built with 목록
4. §13.4 제출 체크리스트를 하나씩 실제로 검사하고, 결과를 표로 보고해라.

YouTube 업로드와 Devpost 제출 버튼은 내가 누른다.
```

---

## 3. 상황별 프롬프트

### 이어하기 (새 세션의 첫 메시지)
```text
AGENTS.md와 docs/SPEC.md를 읽어라. 그다음 docs/progress/의 가장 최근 보고서와 git log -n 15를 확인해라. 현재 마일스톤, 통과한 게이트 항목, 남은 항목을 5줄로 요약한 뒤 남은 항목부터 이어서 해라.
```

### 막혔을 때
```text
지금 막힌 문제를 정리해라: 증상, 재현 명령, 지금까지 시도한 것, 가능한 원인 가설 3개와 각각을 확인하는 방법.
그다음 SPEC §12에서 해당하는 대안을 찾아, 전환하는 데 드는 시간과 잃는 것을 비교하고 하나를 추천해라. 내가 고르기 전에는 대안으로 전환하지 마라.
```

### 목표에 못 미칠 때
```text
목표에 못 미친 지표를 숨기지 말고 표로 보고해라(목표, 측정값, run 수).
로그를 근거로 원인을 인식 오차와 타이밍 오차로 나눠 분석하고, 개선안 2개를 예상 효과와 소요 시간과 함께 제시해라. 목표값을 바꿔야 한다면 이유를 docs/progress에 남겨라.
```

### 교차 리뷰 (Claude Code로 만들었으면 Codex에게, 반대도 마찬가지)
```text
이 저장소는 QNX 8.0 해커톤 출품작 SpotOn Drone이다. AGENTS.md와 docs/SPEC.md를 읽고 최근 변경(git log -p -n 10)을 리뷰해라.
수정하지 말고, 찾은 문제마다 파일:줄, 근거, 심각도(높음/중간/낮음), 고칠 방법을 표로 보고해라.

중점적으로 볼 것:
1. 실시간 경로(executor, plan.c, boom devctl)의 블로킹 호출, 동적 할당, 경쟁 조건, 우선순위 설정 실수
2. spoton_proto.h와 proto.py의 불일치, 엔디언, 패킹
3. 좌표계와 부호(SPEC §6), 단위 실수
4. failsafe 불변식(SPEC §8)이 깨질 수 있는 경로
5. 라이선스 규칙 위반 표현(QNX 성능 수치, 리눅스 비교), 커밋하면 안 되는 파일
```

### 비슷한 프로젝트가 나왔을 때
```text
scripts/dupcheck.sh에서 새로 나온 저장소 <URL>을 조사해라: README, 첫 커밋 날짜, QNX 사용 여부, 기능.
우리 프로젝트와 겹치는 점과 다른 점을 표로 정리하고, README와 영상에서 강조할 차별점 3개를 제안해라. 판단이 어려우면 사실만 보고해라.
```

### 제출 직전 점검
```text
제출 직전 점검을 해라. 고칠 것이 있으면 내가 승인한 뒤에 고친다.
1. SPEC §13.4 체크리스트를 하나씩 실제 명령으로 검사한다.
2. git ls-files에서 QNX SDP, VM 이미지, 라이선스 키처럼 커밋하면 안 되는 파일을 찾는다.
3. README와 docs 전체에서 'latency', 'jitter', 'Linux', 'faster than' 같은 표현을 찾아 라이선스 규칙 위반인지 판단한다.
4. README의 모든 링크와 명령이 실제로 동작하는지 확인한다.
5. 결과 표의 숫자가 experiments/summary의 JSON과 일치하는지 대조한다.
결과를 통과/실패 표로 보고해라.
```

---

## 4. 사람이 직접 할 일
- [ ] GitHub 저장소 만들기(제출 전 공개)
- [ ] QNX SDP 8.0 설치와 라이선스
- [ ] 에이전트의 sudo/apt 요청을 읽고 승인
- [ ] 매일 `scripts/dupcheck.sh` 결과 확인
- [ ] 영상 녹화(OBS), 내레이션, YouTube 공개 업로드
- [ ] Devpost 작성과 제출(목표 12/15 22:00 KST)
