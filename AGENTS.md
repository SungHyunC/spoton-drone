# AGENTS.md: SpotOn Drone 작업 규칙

이 파일은 이 저장소에서 일하는 AI 코딩 에이전트(Codex, Claude Code 등)가 매 세션 따르는 규칙이다.
- 세부 설계는 `docs/SPEC.md`에 있다. 작업 전에 해당 절을 읽는다.
- Claude Code는 `CLAUDE.md`를 통해 이 파일을 불러온다.

## 프로젝트 한 줄
농업용 드론이 **잡초 위에서만** 약을 뿌리도록, 노즐 여닫는 순간을 **QNX 8.0이 거리 기준으로 예약하고 정확히 실행**한다.
- 드론은 PX4 SIH 시뮬레이션이다.
- 밭과 카메라, 잡초 검출은 호스트 PC(GPU)에서 돈다.
- 분사 제어는 QEMU/KVM 위의 QNX 8.0이 맡는다.
- 출품 대상은 QNX Global Hackathon 2026의 **Robotics & Medical** 카테고리다.

## 절대 규칙 (어기면 실격 또는 감점)
1. **QNX 8.0에서 동작해야 한다.**
   - 타깃은 QEMU/KVM 위의 QNX 8.0 x86_64 게스트다. SDP의 `mkqnximage` 이미지나 QSTI 중 하나를 쓴다(SPEC §4.0).
   - 분사 스케줄러, 밸브 드라이버, 브리지는 반드시 QNX에서 돈다.
2. **마감:** 2026-12-16 04:00 KST. 실제 목표는 12/15 밤 제출이다.
3. **라이선스 규칙:** 심사위원이 "QNX 제공 소프트웨어(RTOS, 미들웨어)의 성능·기능 평가나 비교를 넣지 말라"고 요청했다.
   - 리눅스와 QNX를 비교하지 않는다.
   - QNX 자체의 지연을 벤치마크하지 않는다.
   - 비교는 **우리 알고리즘끼리**만 한다(`time`, `distance`, `full`, SPEC §7.3).
   - 수치는 **SpotOn 자체 지표**로만 보고한다.
4. **저장소:**
   - 새 공개 저장소에 오픈소스 라이선스(MIT)를 쓴다.
   - QNX SDP, 라이선스 파일, VM 이미지(QSTI 포함), `~/qnx800` 아래 어떤 파일도 커밋하지 않는다.
   - 데이터셋을 쓰면 라이선스를 확인하고 README에 출처를 적는다.
5. **README(영문)에 반드시 넣을 것:**
   - QNX 버전(8.0), 타깃(QEMU/KVM x86_64 게스트와 그 이미지를 만든 방법), 툴체인(SDP 8.0 `qcc -Vgcc_ntox86_64`)
   - 빌드와 실행 방법
   - "QNX evidence" 절: QNX 기능을 쓰는 파일과 함수 목록
6. **데모 영상:** 3분 미만, YouTube 공개.
7. **정직성:**
   - 밸브 지연과 약 낙하 모델은 가정이다. 출처를 찾아 직접 확인했으면 인용하고, 아니면 README에 "assumption"이라고 쓴다.
   - 시뮬레이션 결과를 실제 장비 결과처럼 쓰지 않는다.
   - 목표에 못 미친 수치도 그대로 보고한다.

## 작업 방식
- **마일스톤 단위로 일한다.** `docs/SPEC.md` §11을 따른다.
  - 각 마일스톤이 끝나면 멈추고 한국어로 보고한다: 한 일, 증거(명령과 출력), 남은 위험, 다음 단계.
  - 보고 내용은 `docs/progress/Mx.md`에도 남긴다.
- **사용자에게 먼저 물을 것:**
  - `sudo`/`apt` 설치, 드라이버 설치, 네트워크·방화벽 변경, 시스템 설정 변경
  - 큰 의존성 추가
- **사용자가 직접 할 일:** QNX 계정 로그인, 라이선스, QNX Software Center 설치. 에이전트는 대신하지 않는다.
- **커밋:** 작업 단위마다 작은 커밋을 남기고, 메시지는 영어로 쓴다. 게이트를 통과하면 반드시 커밋한다. push는 사용자가 요청할 때만 한다. 비밀값이나 라이선스 파일은 커밋하지 않는다.
- **언어:** 코드, 주석, README, 커밋은 **영어**로 쓴다(심사위원이 읽는다). 사용자와의 대화는 **한국어**로 한다.
- **막히면 30분 안에 보고한다.** 같은 방법을 계속 반복하지 말고 `docs/SPEC.md` §12의 대안으로 전환을 제안한다.
- **중복 확인:** 매일 한 번 `scripts/dupcheck.sh`를 실행하고, 새로 나온 비슷한 프로젝트가 있으면 보고한다.

## 환경
- **PC:** Windows 11 위의 **WSL2 Ubuntu 24.04**(배포판 이름 `Ubuntu-24.04`, systemd 켜짐, `/dev/kvm` 있음). AMD Ryzen 7 7800X3D, NVIDIA RTX 4070 Ti Super(16 GB)
  - 저장소는 Windows 쪽(`/mnt/c/Users/.../spoton-kit/spoton-kit`)에 있고, 빌드와 실행은 모두 WSL 안에서 한다.
  - `qemu-system-x86`, `libvirt`(`virbr0` 192.168.122.1), `sshpass`, `bridge-utils`가 설치돼 있다. 사용자는 `kvm`, `libvirt` 그룹에 속한다.
- **QNX SDP 8.0:** WSL 안의 `~/qnx800`에 설치돼 있다. 셸에서 `source ~/qnx800/qnxsdp-env.sh` 후 `qcc -Vgcc_ntox86_64`로 빌드한다.
  - 2026-12-06에 사용자가 요청해서 에이전트가 설치했다(위 "사용자가 직접 할 일" 규칙의 일회성 예외). 절차는 `scripts/qnx_sdp_install.sh`와 `docs/progress/M0.md`에 있다.
  - QNX Software Center는 `~/qnx/qnxsoftwarecenter`, 라이선스는 `~/.qnx/license`(비상업용)에 있다. 둘 다 저장소 밖이다.
  - QNX 전용 함수의 선언이 보이지 않으면 `-std=gnu11` 또는 `-D_QNX_SOURCE`를 쓴다.
  - `qnxsdp-env.sh`는 `PYTHONPATH`를 지운다. 같은 셸에서 `python -m spoton...`을 쓸 때는 서브셸에서 source한다(README의 `(source ~/qnx800/qnxsdp-env.sh && make -C qnx)`). 스크립트들은 SDP 환경을 스스로 불러온다.
- **QNX 타깃:**
  - QEMU/KVM 위 x86_64 게스트(SPEC §4.0)다. QSTI QEMU 이미지가 `~/qnx800/images/qemu/qemu`에 풀려 있다. 이미지는 고치지 않는다.
  - `scripts/run_qnx_vm.sh start`가 QEMU를 직접 띄운다. SDP 실행기(`mkqnximage --run`)와 같은 인자에서 화면 장치를 빼고, vCPU를 4개로 하고, CPU 모델을 `host,+invtsc`로 한 것이다.
  - 네트워크는 libvirt 기본 브리지(`virbr0`)를 쓴다. `/etc/qemu/bridge.conf`의 `allow virbr0`과 `qemu-bridge-helper`의 setuid는 설정돼 있다.
  - 호스트 IP는 `192.168.122.1`이고, 게스트 IP는 libvirt DHCP 임대에서 찾아 `.guest_ip`에 저장한다.
  - sshd가 root 로그인을 막는다. 스크립트는 `qnxuser`/`qnxuser`로 접속하고 root 작업은 `sudo -n`으로 한다(`scripts/qnx_env.sh`의 `gssh`, `groot`, `gput`).
  - 작업 디렉터리는 `/data/spoton`이다. 게스트에는 `date`, `ps`, `nice`가 없다. `pidin`, `slay`, `slm`, `slmctl`을 쓴다.
  - 게스트의 네트워크 스택(`io-sock`)은 우선순위 21에서 돈다. SpotOn이 견뎌야 하는 부하는 그 아래에 둔다(`sched.cpuhog_prio`).
- **WSL2 주의:**
  - 배포판이 유휴 종료되면 게스트도 꺼진다. 게스트를 쓰는 동안 WSL 세션을 하나 열어 둔다.
  - 배포판이 다시 뜨면 `virbr0`이 남아 libvirt 기본 네트워크가 시작되지 않는다. root로 `ip link delete virbr0 type bridge` 뒤 `virsh -c qemu:///system net-start default`를 한다.
  - 호스트의 `CLOCK_MONOTONIC`은 시간 서비스 두 개가 서로 반대로 조정해 몇 % 흔들린다. 시험대는 이 시계를 쓰지 않는다(README의 "Test bed clocks").
    - PX4 페이싱과 recorder의 시각은 `CLOCK_MONOTONIC_RAW`다. 호스트 코드에서 결과에 들어가는 시각은 `hostclock.steady_ns()`로 찍는다.
    - 게스트는 `-cpu host,+invtsc`로 띄워야 시계 속도가 맞는다(`scripts/run_qnx_vm.sh`의 기본값). 게스트의 `pidin info`가 호스트의 TSC 주파수(이 PC는 4199 MHz)를 보여야 한다.
    - 비행 전에 `python -m spoton.clockcheck`가 게스트 시계를 검사하고(200 ppm), 비행 후에 평가기가 PX4 시계를 검사한다(`timing.clocks`).
    - 비행 후 검사는 첫 엣지 66 s 전(브리지의 시계 맞춤이 기억하는 구간)부터 마지막 엣지까지를 본다. 기록의 첫 `TIMESYNC`가 그보다 늦으면 거기서부터다. 온전한 0.5 s 블록만 판정한다(SPEC 변경 이력 0.9).
  - 브리지는 한 방향 스탬프의 바닥으로 시계를 맞춘다. PX4 시계가 한 번에 뒤처지면 링크가 느려진 것과 구별하지 못하고, 64 s 동안 예전 오프셋을 쓴다.
    - PX4의 시뮬레이션 루프는 기동 뒤 10 s 안에 수십 ms씩 붙잡히는 일이 있다(관찰한 값 28–78 ms). 새 빌드 디렉터리(파라미터 파일 없음)의 첫 기동에서는 50 ms를 넘는 일이 잦았다. 페이싱 패치(`sih_realtime_pacing.patch`)는 늦은 스텝을 따라잡고, 1 s 넘게 밀렸을 때만 새로 시작한다.
    - 이 패치나 시계 맞춤을 고치면 첫 기동 비행으로 확인한다: `build/px4_sitl_sih/rootfs/parameters*.bson`을 치우고 비행한 뒤 `timing.clocks`와 `timing.sched_clock_est_err_ms`를 본다.
  - PX4 메시지의 스탬프는 샘플의 시각이라 메시지가 떠날 때 이미 한 스텝(4 ms) 묵었을 수 있다. 시계 맞춤(브리지의 `clocksync`, 평가기의 `ClockMap`)은 보내는 순간에 찍히는 `TIMESYNC`를 쓴다(SPEC §6.4, 변경 이력 0.6). 비행 후 검사는 `TIMESYNC`가 왔는지도 본다.
- **정답 좌표계:** 정답(위도·경도)을 로컬 좌표로 바꾸는 프로세스(인식, recorder)는 모두 `mavio.TeeLink`를 거쳐 추정기의 원점 `GPS_GLOBAL_ORIGIN`을 쓴다. `HOME_POSITION`에서 원점을 계산하지 않는다(SPEC §6.5, 변경 이력 0.7). 비행 후에 평가기가 두 프로세스의 좌표계가 같았는지 검사한다(`truth_frame`, 한도 1.5 cm).
- **공개할 수치를 내는 비행:**
  - 한 커밋 위에서, 작업 트리가 깨끗한 상태로 비행한다. recorder는 트리가 깨끗하지 않으면 `run.yaml`의 커밋 해시에 `-dirty`를 붙인다(`experiments/summary/`와 `experiments/summary_sorter/`는 예외).
  - 시험대 검사 둘(시계, 정답 좌표계) 중 하나라도 실패한 비행은 결과와 상관없이 버리고 다시 비행한다(`scripts/run_experiments.py`).
  - 실험이 도는 동안에는 추적 파일을 고치지 않는다. 문서 작업은 저장소 밖(또는 `git worktree`로 만든 다른 작업 트리)에서 준비했다가 끝난 뒤에 옮긴다.
  - `run_experiments.py`는 run마다 시작 전에 호스트 CPU 사용률이 50 % 미만이 될 때까지 기다린다(`--max-busy`). 이 PC의 부하 평균은 QEMU 게스트의 vCPU가 1 kHz로 깨어나서 유휴에서도 7 근처라 판단에 쓰지 않는다. run 도중에 다른 작업이 CPU를 차지하면 텔레메트리 failsafe와 실행기 overrun으로 드러난다.
- **드론 시뮬레이터:** PX4 v1.18.0 SIH 쿼드로터(`~/PX4-Autopilot`). Gazebo는 쓰지 않는다.
  - `scripts/px4_build.sh`가 태그를 받아 `third_party/px4/*.patch` 세 개를 적용하고 빌드한다.
  - 이 스크립트는 `VIRTUAL_ENV`를 PX4 전용 venv(`~/.venvs/px4`)로 바꾸고 빌드한다. CMake는 켜져 있는 가상 환경의 Python을 먼저 고르는데, 저장소 venv에는 PX4 빌드 패키지가 없어 설정이 실패한다. PX4의 Makefile은 설정이 실패하면 빌드 디렉터리를 지운다.
- **호스트 Python:** 3.12, venv는 `~/.venvs/spoton`이다(`SPOTON_VENV`로 지정. 기본값은 `host/.venv`).
  - MAVSDK는 `mavsdk<4`로 고정한다. 4.0부터 API가 다르다.
  - 연결 URL은 `udpin://0.0.0.0:14540`이다.
- **MAVLink C 헤더:** 저장소에 넣지 않는다. `scripts/fetch_mavlink.sh`가 고정 커밋을 `third_party/mavlink/c_library_v2/`에 받는다.

## 코드 규칙
- **QNX 쪽 (`qnx/`)**
  - C11, `-Wall -Wextra -Werror`를 쓴다.
  - 실행기(executor) 경로에서는 동적 할당과 블로킹 I/O를 하지 않는다.
  - 시간은 모두 `CLOCK_MONOTONIC`으로 잰다.
  - 계획 계산 코어(`qnx/spraysched/plan.c`)는 QNX 의존성 없는 순수 C로 쓴다. 그래야 호스트 gcc로 단위 테스트할 수 있다.
- **호스트 쪽 (`host/`)**
  - Python 3.10 이상, 타입 힌트, ruff를 쓴다.
  - 설정값은 `config/spoton.yaml` 한 곳에 둔다.
- **프로토콜:**
  - `qnx/common/spoton_proto.h`와 `host/spoton/proto.py`는 항상 같은 형식을 유지한다.
  - 둘이 일치하는지 검사하는 테스트를 둔다(`tests/test_proto.py`).
- 좌표계와 단위는 `docs/SPEC.md` §6을 따른다. 미터, 초, PX4 로컬 NED 좌표계다.

## 디렉터리 구조 (목표)
```
AGENTS.md  CLAUDE.md  README.md  LICENSE
config/spoton.yaml          # 모든 파라미터
docs/SPEC.md  docs/progress/  docs/media/
qnx/common/                 # spoton_proto.h
qnx/bridge/                 # UDP → QNX 메시지
qnx/spraysched/             # plan.c(순수 C) + executor(펄스 타이머)
qnx/boom/                   # /dev/boom 리소스 매니저
qnx/tools/                  # cpuhog, boomctl, (필요하면) spotsup
qnx/slm/                    # SLM 설정
host/spoton/                # mav_relay, mission, field, camera, perception, detector_*, recorder, evaluator, report, proto
third_party/                # mavlink c_library_v2(헤더), 라이선스 파일 포함
scripts/                    # QNX VM 실행, PX4 실행, 배포, 데모, 실험, 고장 주입, dupcheck
data/fields/                # 생성한 밭(큰 이미지는 git 제외)
experiments/                # 실험 설정, 요약 결과(JSON/CSV/PNG). runs/는 git 제외
tests/                      # test_plan.c(호스트 gcc), test_proto.py, 시나리오
video/                      # 데모 영상의 HyperFrames 프로젝트(video/README.md)
```

## 자주 쓰는 명령
- 호스트 테스트: `make -C tests test lib` 와 `PYTHONPATH=host pytest -q tests`, `ruff check host tests scripts` (확인됨)
- 데모(호스트 기준 스케줄러, 개발용): `scripts/run_demo.sh --profile const5 --target refsched` (확인됨)
- QNX 빌드: `make -C qnx` (확인됨)
- 게스트: `scripts/run_qnx_vm.sh start|stop|ip|status|console|ssh|root` (확인됨)
- 게이트: `scripts/m0_gate.sh`, `scripts/m1_gate.py` (확인됨)
- 배포: `scripts/deploy_qnx.sh [guest_ip] [--conf-only]` (확인됨)
- 기동과 상태: `scripts/qnx_ctl.sh start [slm|sup] | stop | status | threads | log` (확인됨)
- 시계 점검: `PYTHONPATH=host python -m spoton.clockcheck [--seconds 20] [--no-guest]` (확인됨)
- 데모: `scripts/run_demo.sh --profile const5` (확인됨)
- 실험: `scripts/run_experiments.py --suite core|faults|all` (`--target refsched`는 개발용, `--max-busy 0`은 CPU 대기를 끈다)
- 요약: `PYTHONPATH=host python -m spoton.report` (`experiments/summary/summary.md`: 표, `full`의 오차 분해, SPEC §10.3 목표 판정)
- 그림: `PYTHONPATH=host python -m spoton.spraymap <run>`(분사 지도), `PYTHONPATH=host python -m spoton.sprayanim <run>`(한 구간의 GIF) (확인됨)
- 고장 주입: `scripts/fault.sh slay boom|spraysched`, `cpuhog`, `perception-kill`, `tel-drop <ms>`, `detflood <s>`
- 영상 장면(`docs/video/shots.md`): `scripts/demo_scene_run.sh`, `scripts/demo_scene_faults.sh`, 옆 터미널에 `scripts/demo_scene_guest.sh`. 뷰어는 `taskset -c 0-3 rerun &`로 띄운다(이 PC의 WSL에서는 CPU로 그리므로 코어 넷에 묶는다). 뷰어 없이 돌리려면 `--rerun save`를 붙인다. 기록은 `experiments/runs_video/`에 쌓이고 결과가 아니다. (확인됨)
- 영상 렌더(`video/README.md`): `video/`에서 `npm ci` 뒤 `npm run check`, `npm run render`(`video/out/spoton_demo.mp4`, 공개한 영상과 같은 설정). 자막과 장면 시각은 `video/tools/build_captions.py`에서 고치고 그 스크립트를 다시 돌린다(`captions.html`과 `index.html`의 장면 목록은 손으로 고치지 않는다). 렌더할 때 `HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1`을 켠다. 영상 규칙은 `video/README.md`의 *Rules for the content*에 있다. (확인됨)
- 호스트 기준 스케줄러(`--target refsched`)의 결과는 개발용이다. README나 영상에 제품 결과로 쓰지 않는다.
- 코드랩(`codelab/README.md`): `(source ~/qnx800/qnxsdp-env.sh && make -C codelab)`. 게스트에서 단계별로 확인했다. 드라이버는 root로 띄운다.
  - 대화형 `ssh -tt` 세션에 명령을 한꺼번에 보내면, 전경에서 도는 `sudo`가 터미널에 남은 입력을 자기 명령에 넘겨 뒤의 명령이 실행되지 않는다. 명령마다 끝나기를 기다렸다가 보낸다.
- 문서: README 상단(8 KB 이내)은 요약이다. 표와 해석은 `docs/RESULTS.md`, 시계는 `docs/CLOCKS.md`, QNX 증거 전체 표는 `docs/QNX_EVIDENCE.md`에 있다. 수치를 바꾸면 README 요약과 `docs/RESULTS.md`를 함께 고친다.
- 분류기 장면(`docs/SORTER.md`, 같은 QNX 바이너리에 `config/sorter.yaml`):
  - 게스트 설정 전환: `scripts/qnx_scene.sh sorter|drone`. 지금 게스트의 설정은 `scripts/qnx_ctl.sh conf`로 본다. runner는 장면과 다른 설정의 게스트로는 비행하지 않는다.
  - 데모: `scripts/run_demo.sh --config config/sorter.yaml --profile const2`
  - 실험: `scripts/run_experiments.py --scene sorter --suite all` (S1–S4). 기록은 `experiments/runs_sorter/`, 요약은 `experiments/summary_sorter/`에 쌓인다. 게스트에서는 시작할 때 분류기 설정으로 바꾸고 끝나면 드론 설정으로 되돌린다.
  - 벨트 생성: `PYTHONPATH=host python -m spoton.belt_field --config config/sorter.yaml --name belt_s01 --seed 1`
