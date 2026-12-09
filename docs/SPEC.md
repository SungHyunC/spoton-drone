# SpotOn Drone: 설계 명세 (SPEC)

- 버전 0.17 (2026-12-09). 이 문서를 고치면 맨 아래 변경 이력에 기록한다.
- 우선순위 표기:
  - **MUST**: Tier 1. 없으면 출품할 수 없다.
  - **SHOULD**: Tier 2. 점수에 크게 기여한다.
  - **COULD**: Tier 3. 시간이 남을 때만 한다.
- **(VERIFY)** 표시는 아직 실물로 확인하지 않은 사실이다. 문서나 실행으로 확인한 뒤에 쓰고, 결과를 `docs/progress/`에 남긴다.

---

## 1. 목표와 데모 이야기

**한 문장 (README와 Devpost에 그대로 쓴다):**
> SpotOn is a QNX 8.0 spray-timing controller that makes a (simulated) agricultural drone hit weeds, not soil: it schedules every nozzle edge by distance travelled, compensates valve lag and droplet drift, and fails safe when anything upstream breaks.

**문제**
- 스팟 분사는 잡초에만 약을 뿌려 약 사용량을 줄이는 방식이다.
- 드론은 빠르고(3–7 m/s) 속도가 계속 바뀐다. 게다가 밸브가 열리는 데 수십 ms가 걸리고, 약은 떨어지는 동안 앞으로 밀린다. 그래서 "보이면 뿌린다"는 방식은 빗나간다.
- 7 m/s에서 10 ms 오차는 7 cm다. 잡초 반지름이 4–15 cm이므로 cm 단위의 타이밍이 적중을 가른다.
- 통계 수치(약 절감률 등)는 출처를 확인했을 때만 쓴다.

**해법 (SpotOn)**
1. 호스트 GPU가 카메라 영상에서 잡초를 찾아 **월드 좌표**로 보낸다. 그래서 검출 지연은 정확도에 영향을 주지 않고, 앞을 내다보는 여유 거리만 소모한다.
2. QNX의 `spraysched`가 잡초를 노즐별 **거리 구간(window)**으로 바꾼다. 그리고 1 ms마다 "지금 명령하면 약이 어디에 떨어지는가"를 예측해 노즐을 열고 닫는다.
3. `/dev/boom` 리소스 매니저가 밸브를 구동하고, 모든 엣지(열림/닫힘)를 타임스탬프와 함께 남긴다.
4. 어느 구성요소가 죽거나 늦어도 정해진 시간 안에 안전 상태로 간다. 안전 상태는 분사 중지, 또는 사용자가 고른 전면 분사다.

**데모 장면**
- **같은 비행, 같은 검출을 세 알고리즘이 동시에 처리한다.**
  - bank 0 = SpotOn `full`. 실제 붐이다.
  - bank 1 = `distance`, bank 2 = `time`. 그림자 붐이다.
  - 지도 위에 세 가지 색의 분사 띠로 비교한다.
- **속도가 7→3 m/s로 바뀌는 패스:** `time` 방식은 빗나가고 SpotOn은 맞힌다.
- **고장 시연:**
  - `slay boom` → SLM이 재시작한다.
  - 검출기 kill → 대체 동작(fallback).
  - QNX 안에서 CPU 부하 앱 실행 → 분사 정확도는 그대로다.

## 2. 범위

**한다 (MUST)**
- PX4 SIH 쿼드로터의 오프보드 잔디깎기(lawnmower) 비행
- 합성 밭(잡초·작물 정답 포함), 2.5D 카메라, HSV 검출기
- QNX 쪽:
  - `bridge`, `spraysched`(세 모드 동시 실행), `boom` 리소스 매니저
  - SLM으로 기동하고 재시작
- 평가기: 적중률, 엣지 오차(cm), 약 사용량, 작물 접촉 수, 자가진단 카운터
- 실험 스위트와 그림, 영문 README, 3분 미만 영상

**하지 않는다**
- 실제 드론이나 밸브 하드웨어. PX4의 비행 제어도 바꾸지 않는다.
- 유체역학 수준의 분무 모델. 단순 모델을 쓰고 가정을 명시한다.
- QNX 자체의 성능 측정이나 비교(라이선스 규칙, AGENTS.md 절대 규칙 3)
- 다중 드론, 3D 지형, 실제 GPS/RTK 오차 모델

## 3. 시스템 구성

```
 HOST (Ubuntu, Ryzen 7 7800X3D, RTX 4070 Ti Super)        QNX 8.0 GUEST (QEMU/KVM x86_64, virbr0)

 [PX4 SITL + SIH quad]
   | GCS link (local 18570 <-> remote 14550)
   v
 [mav_relay.py :14550] ---- MAVLink (raw UDP) ----------> [bridge.tel_rx  SCHED_FIFO]  :14550
   | tee -> 127.0.0.1:14600 (recorder)                          | MsgSend (name_open "spoton/sched")
   | tee -> 127.0.0.1:14601 (perception)                        v
   |                                                       [spraysched]
 [mission.py  MAVSDK]  --API link 14540--> PX4               rx thread : TEL -> seqlock snapshot
                                                             rx thread : DET -> SPSC ring -> executor
 [perception.py]                                             exec      : 1 ms pulse timer, SCHED_FIFO high
   pose -> 2.5D camera -> detector (GPU)                        | devctl SET / KEEPALIVE (per tick)
   -> SPOT DET + HB (10 Hz) ----- UDP --------------------> [bridge.det_rx SCHED_SPORADIC] :15100
                                                                v
                                                           [boom  resource manager]
                                                             /dev/boom/ctl   /dev/boom/0..3   /dev/boom/events
                                                             virtual HW registers in shm, 50 ms dead-man
 [recorder.py + Rerun live view]  <-- SPOT EDGE/STATUS --- [bridge.out_tx] <- read /dev/boom/events
   :15000                                                  [SLM] ordered start + restart on death
 [evaluator.py / report.py]  -> metrics.json, figures
```

**설계 원칙**
- QNX가 보는 외부 세계는 **MAVLink**와 **SPOT UDP** 두 가지뿐이다. 그래서 PX4를 다른 시뮬레이터로 바꿔도 QNX 코드는 바뀌지 않는다(§12 kinesim).
- 물리(밸브 지연, 낙하, 실제 위치)는 **호스트 평가기**에만 있다. QNX 쪽은 실제 장비에서와 똑같이 명령과 타임스탬프만 다룬다.

## 4. 구성요소

### 4.0 개발 환경 (M0)

**QNX SDP 8.0**
- 사용자가 myQNX 계정으로 QNX Software Center를 통해 설치한다. 위치는 `~/qnx800`, 라이선스는 QNX Everywhere 무료 비상업 라이선스다.
- 에이전트는 설치·로그인·라이선스 수락을 대신하지 않는다.

**QNX 게스트** (2026-12-03 문서로 확인한 내용)
- **방법 A (먼저): QSTI QEMU 패키지**
  - QNX Software Center에서 `com.qnx.qnx800.quickstart.qemu` 패키지를 설치한다(사용자). 호스트는 Ubuntu 22.04/24.04다.
  - 패키지의 `unpack_qemu_image.sh` → `source ~/qnx800/qnxsdp-env.sh` → `mkqnximage --run` 순서로 띄운다. 별도 실행 스크립트는 없다.
  - 콘솔 로그인은 root/root다.
  - SSH는 문서에 없다. QNX 공개 이미지 빌드 저장소(gitlab.com/qnx/custom-target-image-builds) 기준으로 sshd가 `PermitRootLogin no`이므로 `qnxuser`/`qnxuser`로 접속한다(VERIFY).
- **방법 B (M4–M5): `mkqnximage`로 맞춤 이미지**
  - `mkqnximage --type=qemu --arch=x86_64`에 `--ssh-ident=<공개키>`와 `--extra-dirs=<우리 파일>`을 더해, 우리 바이너리·설정·SLM 파일을 이미지에 넣는다.
  - 실행은 `--run`(화면 없이는 `--run=-h`), 게스트 IP는 `--getip`으로 얻는다. `--ip` 옵션은 없다.
  - 기본 계정은 root, qnxuser, user1–6이고 비밀번호는 계정 이름과 같다.
- **네트워크:**
  - QNX Everywhere QEMU 문서는 `-netdev bridge,br=virbr0`(libvirt 기본 브리지)를 쓴다.
  - `/etc/qemu/bridge.conf`에 `allow virbr0`이 있어야 하고, 문서 예시는 `sudo qemu-system-x86_64`로 실행한다.
  - virbr0이 없으면 libvirt 기본 네트워크를 켠다(사용자 승인 필요).
- **공통 요구사항:**
  - KVM 가속(`/dev/kvm`)
  - 호스트 `192.168.122.1`과 통신 가능
  - SSH 접속 가능
  - `uname -a`에 QNX 8.0이 표시될 것
  - vCPU 4개, RAM 2 GB 이상
- **root 작업:** 드라이버를 root로 띄우는 일은 콘솔, `su`, 또는 부팅 시 SLM으로 한다. 각 프로세스는 시작 직후 스스로 권한을 내린다(§4.3).
- 실제로 쓴 명령은 `scripts/run_qnx_vm.sh`에 남긴다.
- 게스트의 쓰기 가능한 작업 디렉터리를 정한다. 기본 후보는 `/data/spoton`이고, 안 되면 `/tmp/spoton`을 쓴다. 결과를 이 절에 기록한다.

**PX4 SIH**
- 2026-12-03 확인: PX4 문서에는 `.deb`가 소개돼 있지만 **GitHub Releases에는 없다**.
- **방법 A (기본): 소스 빌드**
  - 태그 하나(예: `v1.18.0`)를 고정한다.
  - `Tools/setup/ubuntu.sh`로 의존성을 설치한다. sudo가 필요하므로 사용자 승인을 받는다.
  - `make px4_sitl_sih sihsim_quadx`로 실행한다. 화면 없이(headless) 돈다.
- **방법 B: Docker 이미지 `px4io/px4-sitl`** (사용법 VERIFY)
- **방법 C: `.deb`**
  - PX4 CI의 Actions 아티팩트(`px4-sitl-debs-sih-<distro>-amd64`)를 `gh run download`로 받는다. GitHub 로그인이 필요하고, 기한이 지나면 사라진다.
  - 또는 소스 빌드 뒤 `cd build/px4_sitl_sih && cpack -G DEB`로 직접 만든다.
  - 설치는 `sudo apt install ./px4_*.deb`, 실행은 `PX4_SIM_MODEL=sihsim_quadx px4`다(`-d` 데몬, `-i N` 인스턴스).
- 홈 위치는 `PX4_HOME_LAT/LON/ALT`로 정한다(SIH 파라미터 `SIH_LOC_LAT0/LON0/H0`). 바람은 `SIH_WIND_N/E`(m/s)다.
- `PX4_SIM_SPEED_FACTOR`는 **1로 고정**한다. QNX는 실제 시간으로 돌기 때문이다.

**호스트 Python**
- `host/.venv`에 다음을 설치한다:
  - `pymavlink`, `numpy`, `opencv-python`, `pyyaml`
  - `rerun-sdk`, `matplotlib`, `pytest`, `ruff`
  - (SHOULD) CUDA 빌드 `torch`/`torchvision`
- **MAVSDK 주의:** 2026-09의 4.0부터 `pip install mavsdk`는 API가 다른 네이티브 바인딩을 설치한다(마이그레이션 문서).
  - 익숙한 asyncio API(`System().connect`, `offboard.set_position_velocity_ned`)를 쓰려면 `mavsdk<4`로 고정하거나 `mavsdk-grpc`(`from mavsdk_grpc import System`)를 쓴다.
  - 둘 중 하나를 골라 requirements에 고정한다.

**M0 게이트 증거 (6개)**
1. `qcc -Vgcc_ntox86_64`로 빌드한 hello가 게스트에서 실행된 출력
2. 게스트의 `uname -a`, `pidin info` 출력(버전, CPU 수)
3. 호스트↔게스트 `ping`과 `ssh` 성공
4. PX4 SIH 기동 로그, 그리고 MAVSDK 스크립트로 이륙→3 m 호버→착륙 성공 로그
5. `nvidia-smi` 출력, `python -c "import torch; print(torch.cuda.is_available())"` 결과(torch 설치 시)
6. 저장소 골격, `LICENSE`(MIT), `.gitignore`, `config/spoton.yaml`(§14)
   - `.gitignore`는 키트에 들어 있다(QNX SDP, VM 이미지, venv, 큰 데이터, `.dupcheck/`). 필요한 항목만 추가한다.

### 4.1 bridge (QNX, MUST)
네트워크 I/O 전담 프로세스다. 스레드 세 개로 이루어지고, 우선순위는 §14 `sched`에서 정한다.

**`tel_rx`** (SCHED_FIFO, `tel_prio`)
- UDP `:14550`에서 MAVLink v2를 파싱한다.
  - `mavlink/c_library_v2`의 `common` 방언을 쓴다. 헤더만 있는 라이브러리이므로 `third_party/`에 넣고, 라이선스를 확인해 README에 적는다.
- 받는 메시지:
  - `HEARTBEAT`(0)
  - `ATTITUDE`(30): yaw 등
  - `LOCAL_POSITION_NED`(32): `time_boot_ms`, x, y, z, vx, vy, vz
  - `TIMESYNC`(111): PX4가 보내는 순간에 찍는 시각 `ts1`(ns). 시계 맞춤에 쓴다(§6.4).
- 시작할 때와 이후 5초마다 `COMMAND_LONG(MAV_CMD_SET_MESSAGE_INTERVAL)`로 메시지 주기를 요청한다(§14 `px4.rates_hz`).
  - param1은 메시지 ID, param2는 주기(µs)다. param3, param4, param7은 0 또는 NaN이어야 한다.
  - PX4는 요청을 받은 그 링크의 주기만 바꾼다(소스 확인).
  - `LOCAL_POSITION_NED`는 EKF2가 발행할 때만 나가므로 최대 약 100 Hz다.
- 1 Hz로 `HEARTBEAT`를 보낸다. 타입은 `MAV_TYPE_ONBOARD_CONTROLLER`, 컴포넌트 ID는 config 값이다.
- **시계 오프셋 추정** (§6.4, `qnx/common/clocksync.c`): PX4가 보낸 `TIMESYNC`(`tc1 == 0`)마다 `o = t_rx_qnx_ns − ts1`을 관측값으로 넣는다.
  - 1 s 블록마다 가장 덜 늦은 관측값을 64개까지 기억하고, 그 바닥에 드리프트 기울기를 맞춰 현재 시각의 오프셋을 낸다.
  - `TIMESYNC`가 2 s 넘게 오지 않으면 `LOCAL_POSITION_NED`의 `time_boot_ms`를 관측값으로 쓰고, 그 사실을 로그에 남긴다.
  - 원자적 변수로 공유한다.
- 파싱한 텔레메트리는 `TEL` IPC 메시지로 spraysched에 `MsgSend`한다.

**`det_rx`** (SCHED_SPORADIC, SHOULD; MUST 단계에서는 FIFO 낮은 우선순위로 시작)
- UDP `:15100`에서 SPOT 메시지(DET, HB, CMD)를 받는다.
- magic, version, 길이를 검증하고 `MsgSend`로 넘긴다. 잘못된 패킷은 카운트한 뒤 버린다.
- sporadic 예산으로 검출 폭주(§8의 6)가 텔레메트리 경로를 굶기지 못하게 한다.

**`out_tx`** (낮은 우선순위)
- `/dev/boom/events`를 읽는다(SHOULD: 블로킹 read, MUST 대안: 5 ms 폴링).
- 엣지 레코드에 `px4_us_est`를 채워 `SPOT EDGE`로 호스트 `:15000`에 묶어 보낸다.
- 100 ms마다 spraysched에 `GET_STATUS`를 보내고, 받은 결과를 `SPOT STATUS`로 전송한다.

**연결과 설정**
- spraysched나 boom과의 연결이 끊기면 100 ms 간격으로 재연결한다(`name_open` 재시도).
- 설정은 게스트의 `spoton.conf`(key=value)에서 읽는다. 이 파일은 배포 스크립트가 `config/spoton.yaml`로부터 생성한다. C에서 YAML을 파싱하지 않기 위해서다.

### 4.2 spraysched (QNX, MUST)
분사 판단과 실행을 맡는다. 모든 계획 상태는 **executor 스레드 하나가 소유**하므로 락이 없다.

**채널**
- `name_attach(..., "spoton/sched", ...)`로 이름을 등록한다.
- 메시지 타입은 `_IO_MAX`보다 큰 값을 쓴다.
- `name_open`이 보내는 `_IO_CONNECT`와 시스템 펄스도 처리한다(표준 name_attach 서버 패턴).

**`rx` 스레드** (보낸 쪽의 우선순위를 상속한다. QNX 메시지 전달의 기본 동작)
- `TEL`:
  - seqlock 스냅샷을 갱신한다: `p`, `v`, `yaw`, `t_sample_qnx_ns`(= PX4 시각 + 오프셋), `t_rx_qnx_ns`, `seq`.
- `DET`:
  - 검출을 SPSC 링(크기 1024, C11 atomics, acquire/release)에 넣는다.
  - 링이 가득 차면 `det_dropped`를 올린다.
- `HB`: `hb_last_ns`와 `frames_done`을 갱신한다.
- `CMD`:
  - `START_RUN(run_id)`: 창과 카운터를 초기화한다.
  - `STOP_RUN`: 전부 끈다.
  - `SET_FALLBACK(stop|blanket)`
  - `ALL_OFF`
- `GET_STATUS`: 상태 구조체로 답한다.

**`exec` 스레드** (SCHED_FIFO, `exec_prio`)
- 준비: `timer_create(CLOCK_MONOTONIC, SIGEV_PULSE)`로 주기 `tick_ms`의 펄스 타이머를 만들고, `MsgReceivePulse` 루프를 돈다.
  - QNX 8.0의 기본 틱은 1 ms다(문서 확인).
  - 8.0에서 `ClockPeriod()`는 읽기만 되고, 틱 변경은 `procnto -C`로만 할 수 있다. 바꾸지 않는다.
- 매 틱 순서:
  1. `now`를 읽는다. 예정 시각보다 한 틱 이상 늦었으면 `overruns`를 올린다. 이 값은 자가진단 카운터로만 쓴다.
  2. SPSC 링에서 최대 64개를 꺼내 `plan_add_detection()`을 호출한다. 틱 시간을 제한하기 위해서다.
  3. 스냅샷을 읽는다(seqlock 재시도).
  4. 안전 판정을 한다(§8).
  5. bank 0..2마다 `plan_step()`을 호출해 원하는 노즐 마스크를 구한다.
  6. 바뀐 bank만 `BOOM_DEVCTL_SET`을 보낸다. 바뀐 게 없으면 `KEEPALIVE`를 보낸다.
  7. `devctl`이 실패하면 `boom_down`으로 표시하고, 10 ms마다 다시 열기를 시도한다. 다시 열리면 현재 마스크를 재적용한다.
- 이 경로에서는 동적 할당, 블로킹 I/O, 로그 출력을 하지 않는다. 로그는 카운터나 링으로 남긴다.

**`plan.c` / `plan.h`** (순수 C11, OS 헤더 없음)
- 호스트 gcc로 단위 테스트한다. 오프라인 시뮬레이션용으로 `libspotplan.so`로도 빌드한다(SHOULD).

  ```c
  void plan_init(plan_t *pl, const plan_cfg_t *cfg);
  void plan_reset(plan_t *pl);
  int  plan_add_detection(plan_t *pl, const plan_det_t *d, const plan_state_t *s, int64_t now_ns);
  void plan_step(plan_t *pl, int bank, const plan_state_t *s, int64_t now_ns, plan_out_t *out);
  void plan_force_off(plan_t *pl, int bank, int cause, plan_out_t *out);
  ```
- 데이터는 bank × nozzle마다 window 배열(고정 크기 `max_windows_per_nozzle`)이다. `s_open` 기준으로 정렬한다.
- 각 window가 가지는 값:
  - `id`, `u`(진행 방향 단위벡터), `s_open`, `s_close`, `state{PENDING, OPEN, DONE}`
  - `time` 모드 전용: `t_on`, `t_off`

### 4.3 boom 리소스 매니저 (QNX, MUST)
가상 밸브 뱅크의 드라이버다. 실제 장비의 GPIO 드라이버와 같은 구조로 만든다.

**경로**
- `/dev/boom/ctl`: devctl API
- `/dev/boom/0` … `/dev/boom/3`: bank 0의 노즐별 텍스트 인터페이스
  - `echo 1 > /dev/boom/2`로 열고, `cat`으로 상태를 읽는다. cause는 `MANUAL`로 기록된다.
  - 데모와 디버깅용이다.
- `/dev/boom/events`: 엣지 레코드 스트림(바이너리)
  - SHOULD: 데이터가 없으면 응답을 미뤄 블로킹시킨다(`_RESMGR_NOREPLY` 후 나중에 reply). `_IO_UNBLOCK`과 close도 처리한다.
  - MUST 대안: `O_NONBLOCK`일 때 `EAGAIN`을 돌려준다.

**가상 하드웨어 레지스터**
- `shm_open("/spoton_boom_hw")`에 `uint32_t out[BANKS]`를 둔다.
- 드라이버가 죽어도 값이 남는다. 실제 레지스터처럼 동작하게 하려는 것이다.
- 드라이버가 시작할 때 켜져 있는 비트가 있으면 끄고, `cause=RESTART` 엣지를 기록한다.

**devctl** (`qnx/common/boom_api.h`)

```c
#define BOOM_MAX_BANKS   3
#define BOOM_MAX_NOZZLES 8
typedef struct { uint32_t window_id; float planned_s_m, u_n, u_e; } boom_tag_t;
typedef struct {
    uint8_t  bank, cause; uint16_t reserved;
    uint32_t set_mask, clr_mask;                 /* bits to turn on / off */
    boom_tag_t tag[BOOM_MAX_NOZZLES];            /* copied into edge records */
} boom_set_t;
typedef struct {
    uint32_t out[BOOM_MAX_BANKS];
    uint32_t edges_total, edge_overruns, watchdog_trips, restarts;
} boom_state_t;
#define BOOM_DEVCTL_SET       __DIOTF(_DCMD_MISC, 0x01, boom_set_t)
#define BOOM_DEVCTL_KEEPALIVE __DION (_DCMD_MISC, 0x02)
#define BOOM_DEVCTL_ALL_OFF   __DIOT (_DCMD_MISC, 0x03, uint32_t)   /* cause */
#define BOOM_DEVCTL_GET       __DIOF (_DCMD_MISC, 0x04, boom_state_t)
```

**엣지 레코드**

```c
typedef struct {
    uint64_t qnx_ns;            /* CLOCK_MONOTONIC right after the register write */
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
    uint8_t  bank, nozzle, state, cause;
} boom_edge_t;
```
- 링 크기는 4096이다. 넘치면 오래된 것부터 덮어쓰고 `edge_overruns`를 올린다.

**watchdog (dead-man)**
- 10 ms 주기 타이머 펄스로 검사한다.
- 켜진 노즐이 있는데 SET이나 KEEPALIVE가 `watchdog_ms`(50) 동안 없으면 전부 끈다(`cause=WATCHDOG`).
- 스케줄러가 살아 있지만 말이 없는 경우(멈춤, CPU를 못 받음)를 맡는다.

**제어 프로세스가 사라졌을 때 (0.4에서 추가)**
- SET이나 KEEPALIVE를 보낸 클라이언트가 `/dev/boom/ctl` 연결을 닫으면(종료, 강제 종료 포함) `io_close_ocb()`에서 바로 전부 끈다(`cause=CTRL_GONE`). 시간 제한을 기다리지 않는다.
- 이유: 죽은 스케줄러가 `watchdog_ms` 안에 재시작되면 새 스케줄러의 KEEPALIVE가 watchdog을 막는데, 새 스케줄러는 이전에 열린 밸브를 모른다.

**권한 (SHOULD)**
- root로 시작해 경로를 모두 붙이고 shm을 만든 뒤 non-root로 내린다. `resmgr_attach`에는 `PROCMGR_AID_PATHSPACE`가 필요하다.
- 2026-12-03 문서로 확인한 패턴:
  - root일 때 먼저 필요한 능력을 non-root용으로 허용한 다음 권한을 내린다.
  - `setuid()` 자체에 `PROCMGR_AID_SETUID`가 필요하다. 그러니 그 전에 root 능력을 막지 않는다.
  ```c
  procmgr_ability(0,
      PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PATHSPACE,  /* only if paths are attached after the drop */
      PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PRIORITY,   /* only if a priority above 63 is used */
      PROCMGR_AID_EOL);
  setgid(gid); setuid(uid);
  ```
- 우선순위 범위:
  - 1–63은 일반 프로세스도 쓸 수 있다.
  - 64–253은 `PROCMGR_AID_PRIORITY`가 필요하다.
  - §14의 기본값은 모두 63 이하다.
- spraysched와 bridge도 `-U uid:gid` 옵션으로 시작 직후 스스로 권한을 내린다. SLM이 사용자 전환을 하지 않아도 같은 결과를 얻기 위해서다.
- 경로 권한:
  - `ctl`과 노즐 파일: 0660, 그룹 `spray`
  - `events`: 0640, 그룹 `spraylog`
  - spraysched는 `spray`, bridge는 `spraylog`에만 속한다.
- 시연: bridge 계정으로 `echo 1 > /dev/boom/0`을 실행하면 `Permission denied`가 나야 한다.
- COULD: QNX 8.0 secpol로 타입 기반 정책을 적용한다.

### 4.4 SLM 설정 (QNX, SHOULD; M4)
- `qnx/slm/spoton-slm.xml`에서 기동 순서를 정한다: `boom` → `/dev/boom/ctl`이 생길 때까지 대기 → `spraysched` → `bridge`.
- **재시작** (2026-12-03 문서 확인):
  - SLM은 비정상 종료한 구성요소를 재시작한다.
  - 구성요소별 설정은 `<SLM:repair [backoff="초"]>restart</SLM:repair>`다. 값은 `default|none|stop|restart` 중 하나다. `SLM:restart`라는 요소는 없다.
  - 순서와 대기에는 `<SLM:depend>`, `<SLM:waitfor wait="pathname">/dev/boom/ctl</SLM:waitfor>`, `<SLM:stop>`을 쓴다.
- **재시작 한도:** `slm`의 기본값은 `-r restart`, `-R 2/min`이다.
  - E6·E8처럼 여러 번 죽이는 실험은 run 사이에 간격을 두거나 한도를 조정한다.
  - 옵션의 정확한 의미는 문서로 다시 확인한다.
- 빠른 복구가 필요하면 `backoff`를 최소로 둔다. 재시작에 걸린 시간은 엣지 로그로 측정해 그대로 보고한다.
- SLM으로 안 되는 부분이 있으면 `qnx/tools/spotsup.c`로 대체한다. `posix_spawn` + `waitpid` 루프에 백오프를 둔 감독자다. 이 경우 README에 사실대로 쓴다.
- 부팅 시 자동 시작은 M5에서 이미지에 넣는다. 그 전에는 ssh로 `slm` 또는 스크립트로 띄운다.

### 4.5 QNX 도구
- `cpuhog -n <threads> -p <prio> -d <sec>`: 지정한 우선순위에서 FIFO로 회전하는 스레드를 띄운다. **시간 제한은 필수**이며 기본 20 s, 최대 60 s다.
- `boomctl state|alloff|events`: 상태 조회, 전부 끄기, 엣지 실시간 출력.
- `spotsup`: SLM 대체용(§4.4). 필요할 때만 만든다.

### 4.6 호스트: PX4 SIH와 비행 (`mission.py`, MUST)
- `scripts/px4_sih.sh`로 PX4를 띄운다(설치 방법에 따라 분기, 로그는 `logs/px4.log`).
- MAVSDK-Python(§4.0의 버전 주의 참고)으로 API 링크에 `udpin://0.0.0.0:14540`으로 접속한다. `udp://`는 deprecated다.
- 비행 절차:
  1. health(전역 위치, 홈, arm 가능)를 기다린다.
  2. arm → `alt_m`까지 이륙 → offboard를 시작한다.
  3. 레인마다 다음을 반복한다:
     - 밭 시작 전 `run_in_m`의 직선 진입 구간에서 속도를 안정시킨다.
     - 레인 방향(북 또는 남)으로 직진하며, 속도는 profile을 따른다.
     - 밭을 지나면 감속하고, 다음 레인으로 이동하며 yaw를 돌린다.
     - 세트포인트는 50 Hz로 보낸다. 위치 캐럿과 속도 피드포워드를 함께 쓴다(`set_position_velocity_ned`, 존재 확인). yaw는 진행 방향에 맞춘다.
  4. 끝나면 hold → 착륙 → disarm.
- profile(§14 `mission.profiles`):
  - `const3`, `const5`, `const7`
  - `step7to3`, `step3to7`: 레인 중간에서 속도를 바꾼다.
  - `ramp3to7`
  - (COULD) `gust`: SIH 바람 파라미터 `SIH_WIND_N/E`를 쓴다.

### 4.7 호스트: `mav_relay.py` (MUST)
- 호스트 UDP `:14550`에 바인드한다. PX4 SITL의 GCS 링크(로컬 18570)는 시작하자마자 `127.0.0.1:14550`으로 보낸다(소스 확인).
- 출발지가 `127.0.0.1:18570`이면 PX4에서 온 것이다. 이것을 세 곳으로 보낸다: 게스트 `:14550`, `127.0.0.1:14600`(recorder), `127.0.0.1:14601`(perception).
- 그 밖의 출발지(게스트, tee)에서 온 데이터그램은 **같은 소켓에서** PX4의 `127.0.0.1:18570`으로 넘긴다.
  - PX4는 처음 보낸 쪽을 상대로 삼는다. v1.18부터는 상대가 3초 동안 조용해야 다른 송신자로 바꾼다.
  - 같은 소켓을 쓰면 송신 주소가 기본 상대(`127.0.0.1:14550`)와 같으므로 문제가 없다.
  - QGC를 같이 띄우면 14550이 충돌하므로 쓰지 않는다.
- recorder의 정답 스트림 요청(§6.5)도 이 경로로 PX4에 간다.
- 고장 주입 옵션: `--drop-to-guest-at <s> --drop-ms <ms>`(게스트로 가는 텔레메트리만 끊기), `--delay-ms <ms>`.
- 이 relay는 MAVLink를 파싱하지 않는다. 파싱은 QNX가 한다. 실제 기체에서 QNX 보드가 FC에 직접 붙는 구조를 흉내 내기 위해서다.

### 4.8 호스트: 밭 생성기 (`field.py`, MUST)
- seed가 같으면 결과도 같다. 출력은 `data/fields/<name>/`에 둔다:
  - `ortho.png`: RGB, `px_m` = 0.005 m/px
  - `truth.json`: 잡초와 작물의 id, n, e, r, 종류, 밭 경계, px_m, 원점
  - `meta.yaml`
- 배치:
  - 밭은 N∈[20,100] m, E∈[−3,3] m다. 2 m 폭 레인이 3개다.
  - 카메라가 앞을 볼 수 있도록 테두리를 8 m 더 렌더링한다.
  - 작물: N 방향 줄, 줄 간격 0.5 m.
  - 잡초: 군집 Poisson 분포, 밀도와 크기는 config.
- 렌더링:
  - 흙 텍스처는 절차적 노이즈로 만든다.
  - 작물은 좁은 잎에 진한 녹색이다.
  - 잡초는 넓은 잎에 연두색이다.
  - `weed_style: easy`면 HSV로 구분된다. `hard`면 색이 겹쳐서 NN 검출기가 필요하다.
- 정사영 지도 바깥은 흙 단색으로 채운다.
- 메모리: 96 m × 22 m를 5 mm/px로 만들면 약 2.5억 바이트(RGB)다. 부담되면 `px_m`을 0.01로 하고 카메라 해상도를 낮춘다.

### 4.9 호스트: 카메라 (`camera.py`, MUST)
- 2.5D "가상 경사 카메라"다.
  - 지면 footprint는 `footprint_m`(3.2 m × 3.2 m) 크기다. 중심은 기체 앞 `ahead_m`(3.5 m)에 있고 yaw만큼 회전한다.
  - 정사영 지도에서 `cv2.warpAffine`으로 잘라낸다. 원근 왜곡은 없다(README에 단순화로 명시).
- **렌더링은 참 위치로, 좌표 변환은 추정 위치로 한다.**
  - 프레임은 정답 자세(§6.5)로 렌더링한다.
  - 같은 시각의 추정 자세(LOCAL_POSITION_NED + ATTITUDE, 보간값)를 프레임에 붙여 이후 좌표 변환에 쓴다.
  - 정답 스트림이 없으면 둘 다 추정값을 쓰고 README에 명시한다.
- `fps` 30, 640×640. 모션 블러와 노이즈는 선택이다.
- **여유 거리 확인 (로그로 남긴다):**
  - 잡초가 처음 보이는 거리는 `ahead_m + footprint_along/2` = 5.1 m다.
  - 필요한 선행 거리는 `v·(lag_open_s + drift_tau_s) + v·det_latency + margin`이다.
  - 7 m/s, 0.18 s, 60 ms면 약 1.8 m로 충분하다.

### 4.10 호스트: 인식 (`perception.py`, MUST)
- tee `:14601`에서 자세를 받고, 카메라 → 검출기 → 월드 좌표 변환 → `SPOT DET`를 게스트로 보낸다.
  - 한 메시지에 최대 32개, 프레임 단위로 묶는다.
- `SPOT HB`는 10 Hz로 보낸다. **별도 프로세스**이므로 `kill -9`로 검출기 고장을 그대로 시연할 수 있다.
- `detector_hsv.py` (MUST): HSV 임계값 → 모폴로지 → 연결 요소 → 중심과 등가 반지름 → 미터 단위로 변환.
- `detector_nn.py` (SHOULD/COULD):
  - torchvision `ssdlite320_mobilenet_v3_large` 또는 `fasterrcnn_mobilenet_v3_large_fpn`을 쓴다.
  - 밭 생성기로 만든 합성 프레임으로 미세조정한다(클래스: weed, crop). 학습 스크립트는 `host/train_nn.py`다.
  - 다른 seed의 밭에서 precision과 recall을 보고한다.
  - 큰 가중치 파일은 커밋하지 않고 GitHub Release에 올린다.
  - ultralytics는 AGPL이므로 쓰지 않는다.
- (SHOULD) 같은 잡초의 중복 검출을 0.5 s 안에서 5 cm 이내끼리 합쳐 메시지 양을 줄인다. QNX 쪽도 구간 병합으로 중복을 견딘다.
- Rerun에 카메라 이미지와 검출 상자를 기록한다.

### 4.11 호스트: 기록·평가·시각화 (MUST)
**`recorder.py`**
- tee `:14600`의 정답·추정 궤적과 `:15000`의 EDGE·STATUS를 `experiments/runs/<run_id>/`에 기록한다:
  - `truth.csv`, `est.csv`, `edges.csv`, `status.csv`
  - `det.csv`(perception이 따로 기록)
  - `run.yaml`: config 스냅샷, git 커밋, profile, seed
- Rerun 실시간 화면을 띄운다:
  - 밭 정사영 이미지, 잡초·작물 점, 궤적, 카메라 footprint
  - bank별 분사 띠(색 고정: full=초록, distance=주황, time=빨강)
  - 모드와 failsafe 텍스트
- `.rrd`로 저장해 영상 편집에 쓴다.

**`evaluator.py`**: plant 모델(§14 `plant`, 플래너 가정값과 다를 수 있다)
1. bank, nozzle별로 명령 ON 구간 `[t_on_cmd, t_off_cmd]`를 만든다. 시각은 `px4_us_est`다.
2. 실효 구간은 `[t_on_cmd + lag_open + ε1, t_off_cmd + lag_close + ε2]`이고, ε ~ N(0, jitter)이며 seed로 고정한다.
3. 실효 구간 동안 1 ms 간격으로 착지점을 구한다: `l(t) = p_k(t) + v(t)·drift_tau`. `p_k`는 정답 궤적에서 계산한 노즐 위치다.
   - 폭 `band_m`의 띠를 1 cm 격자에 래스터화한다.
4. 지표(§10.2)를 계산해 `metrics.json`에 쓴다.
5. 인식 오차를 따로 계산한다: 검출과 정답을 매칭해 중심 오차, recall, precision을 구한다.
   - 이렇게 해야 적중 실패를 **인식 오차**와 **타이밍 오차**로 나눠 설명할 수 있다.

**`report.py`**: 여러 run을 모아 표(Markdown)와 그림(PNG)을 만든다.

## 5. 메시지와 포트

| 흐름 | 형식 | 송신 → 수신 | 포트 |
|---|---|---|---|
| PX4 GCS 링크 | MAVLink v2 | PX4(local 18570) ↔ mav_relay | host 14550 |
| PX4 API 링크 | MAVLink v2 | PX4(local 14580) ↔ mission.py | host 14540 |
| relay → QNX | MAVLink 원본 | mav_relay → bridge.tel_rx | guest 14550 |
| relay tee | MAVLink 원본 | mav_relay → recorder / perception | 127.0.0.1:14600 / 14601 |
| DET·HB·CMD | SPOT | perception, 스크립트 → bridge.det_rx | guest 15100 |
| EDGE·STATUS | SPOT | bridge.out_tx → recorder | host 15000 |

**SPOT 형식**
- little-endian, packed(`#pragma pack(push,1)`). Python은 `struct`의 `'<'`를 쓴다.
- `qnx/common/spoton_proto.h`와 `host/spoton/proto.py`를 같이 고친다.
- `tests/test_proto.py`는 `tests/proto_sizes.c`(호스트 gcc)가 출력한 `sizeof`와 `struct.calcsize`를 비교한다.

```c
#define SPOT_MAGIC   0x544F5053u   /* "SPOT" */
#define SPOT_VERSION 1
enum { SPOT_DET = 1, SPOT_HB = 2, SPOT_CMD = 3, SPOT_EDGE = 4, SPOT_STATUS = 5 };

typedef struct { uint32_t magic; uint16_t version, type; uint32_t seq, run_id; } spot_hdr_t;   /* 16 B */

/* DET = hdr + batch + count * det */
typedef struct { uint64_t capture_px4_us; uint32_t frame_id; uint16_t count, flags; } spot_det_batch_t;
typedef struct { float n_m, e_m, radius_m, conf; uint32_t det_id; uint16_t cls, reserved; } spot_det_t; /* cls 1 weed, 2 crop */
#define SPOT_DET_MAX 32

typedef struct { uint64_t host_ns; uint32_t frames_done, flags; } spot_hb_t;           /* flags bit0 detector ok */

typedef struct { uint16_t op, arg16; uint32_t arg32; float argf; } spot_cmd_t;
enum { CMD_START_RUN = 1, CMD_STOP_RUN = 2, CMD_SET_FALLBACK = 3, CMD_ALL_OFF = 4 };

/* EDGE = hdr + uint16 count + uint16 pad + count * edge */
typedef struct {
    uint64_t qnx_ns, px4_us_est;
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
    uint8_t  bank, nozzle, state, cause;
} spot_edge_t;
enum { CAUSE_PLAN = 0, CAUSE_TEL_STALE = 1, CAUSE_DET_STALE = 2, CAUSE_WATCHDOG = 3,
       CAUSE_MANUAL = 4, CAUSE_RESTART = 5, CAUSE_BLANKET = 6, CAUSE_STOP = 7, CAUSE_SLOW = 8,
       CAUSE_CTRL_GONE = 9 };

typedef struct {
    uint64_t qnx_ns; int64_t offset_ns;
    uint32_t ticks, overruns, tel_rx, det_rx, det_bad, det_dropped;
    uint32_t windows_active, windows_late, windows_missed, boom_restarts, boom_down_ms;
    float    tel_age_ms, hb_age_ms, v_mps, lookahead_need_m;
    uint8_t  failsafe;   /* 0 none, 1 TEL_STALE, 2 DET_STALE, 3 BOOM_DOWN */
    uint8_t  fallback;   /* 0 stop, 1 blanket */
    uint8_t  advisory;   /* bit0 overspeed, bit1 lookahead short */
    uint8_t  reserved;
} spot_status_t;
```

**기대 크기(packed, 바이트)**
- 2026-12-03에 위 정의를 컴파일해 확인한 값이다. 테스트의 기준값으로 쓴다.
- hdr 16, det_batch 16, det 24, hb 16, cmd 12, edge 36, status 80
- Python 형식 예: edge `'<QQI3f4B'`, status `'<Qq11I4f4B'`

QNX 내부 IPC(`qnx/common/spoton_ipc.h`)도 정의한다.
- 타입: `IPC_TEL`, `IPC_DET`, `IPC_HB`, `IPC_CMD`, `IPC_GET_STATUS`. 모두 `_IO_MAX + 1`부터 번호를 매긴다.
- 페이로드는 SPOT 구조체를 재사용하되, `IPC_TEL`은 `{t_sample_px4_us, t_rx_qnx_ns, offset_ns, n, e, d, vn, ve, vd, yaw}`를 쓴다.

## 6. 좌표계·단위·시간

### 6.1 월드 좌표
- PX4 로컬 NED를 쓴다: x=North, y=East, z=Down, 단위는 m. 원점은 PX4 로컬 원점이다.
- 밭, 검출, 창(window)은 모두 이 좌표계로 표현한다.

### 6.2 기체와 붐
- 기체는 FRD 좌표계다. yaw ψ는 `ATTITUDE.yaw` 값(rad)으로, 0이면 북쪽이고 동쪽으로 돌면 양수다.
- 붐은 기체 y축 위에 있고 x 위치는 `x_boom_m`(0.0)이다.
  - 노즐 k의 오프셋은 `y_k = (k − (N−1)/2) · spacing_m`이다(오른쪽이 양수).
  - N=4, 0.5 m 간격이면 −0.75, −0.25, +0.25, +0.75다.
- 노즐 월드 위치: `p_k = p + R(ψ)·[x_boom, y_k]`
  - `R(ψ) = [[cosψ, −sinψ], [sinψ, cosψ]]`
  - 검산: ψ=90°(동쪽 비행)일 때 오른쪽 `(0,1)`이 `(−1,0)`, 즉 남쪽이 된다. 맞다.

### 6.3 진행 방향 좌표
- `u`는 진행 방향 단위벡터다. `|v| ≥ v_min`이면 v의 방향을, 아니면 `(cosψ, sinψ)`를 쓴다.
- `w = (−u_e, u_n)`는 진행 방향의 오른쪽이다.
- `s(x) = x·u`는 절대 투영 거리(m)다. 창은 이 s 구간으로 저장한다.

### 6.4 시간
- **PX4 시각**: 부팅 후 µs다. `time_boot_ms`×1000, 또는 `HIL_STATE_QUATERNION.time_usec`(PX4 부팅 시계, 소스 확인).
- **QNX 시각**: `CLOCK_MONOTONIC`, ns(int64)다. QNX 코드의 시간은 전부 이것으로 잰다.
- **호스트 시각**: `CLOCK_MONOTONIC_RAW`(`host/spoton/hostclock.py`)다. 결과에 들어가는 호스트 타임스탬프(recorder의 수신 시각)는 전부 이것으로 찍는다. 시간 서비스가 조정하는 `CLOCK_MONOTONIC`과 벽시계는 측정에 쓰지 않는다(변경 이력 0.5).
- **변환**: `offset_ns`는 관측값 `o = t_rx_qnx_ns − t_src`의 바닥이다. `o = 오프셋 + 전송 지연 + 메시지가 떠날 때 스탬프의 나이`이고, 뒤의 둘은 음수가 될 수 없기 때문이다. 구현은 `qnx/common/clocksync.c`, 단위 테스트는 `tests/test_clocksync.c`다(변경 이력 0.6).
  - 관측값은 PX4의 `TIMESYNC`(메시지 111)에서 얻는다. PX4가 보내는 순간에 `ts1`(ns)을 찍으므로 나이가 0이다. 기본 스트림에 없어서 bridge와 recorder가 20 Hz로 요청한다(`px4.rates_hz.TIMESYNC`).
  - `LOCAL_POSITION_NED`의 `time_boot_ms`는 샘플의 시각이다. 메시지가 한 스텝(4 ms) 묵은 샘플을 싣고 나가는 일이 흔해서(변경 이력 0.6), `TIMESYNC`가 오는 동안에는 관측값으로 쓰지 않는다. `TIMESYNC`가 2 s 넘게 끊겼을 때만 쓰고, 그동안에는 드리프트 기울기를 새로 배우지 않는다.
  - 바닥은 상수가 아니라 직선이다(두 시계는 일정한 비율로 벌어진다). 1 s 블록마다 가장 덜 늦은 관측값을 64개까지 기억한다. 기울기는 그 점들의 아래쪽 볼록 껍질에서 구하고, 바닥에서 1 ms 안에 있는 블록으로 최소제곱해 다듬는다. 기억한 값 가운데 가장 낮은 것을 그 기울기로 현재 시각까지 옮긴 값이 오프셋이다.
    - 기울기는 블록 5개 이상이 8 s 이상에 걸쳐 있을 때만 맞추고, ±0.1 %로 제한한다.
    - 기억이 긴 것은 일부러다. 링크가 한동안 느려져도 그 전 블록들이 바닥을 붙잡는다.
    - 그 대가가 있다. 소스 시계가 한 번에 뒤처지면 관측값이 한꺼번에 커지는데, 이것은 링크가 느려진 것과 구별할 수 없다. 그 전 블록들이 기억에서 빠질 때까지(64 s) 예전 오프셋을 쓴다. 수정 발진기로 가는 시계에서는 생기지 않는 일이고, 시뮬레이션 시계에서는 생겼다(변경 이력 0.9). 비행 후 검사가 이 구간을 본다.
  - 관측값이 바닥에서 0.5 s 넘게 벗어나면(PX4 재시작) 처음부터 다시 시작한다.
  - 샘플 시각: `t_sample_qnx = time_boot_ms·1e6 + offset_ns`
  - 엣지의 PX4 시각: `px4_us_est = (qnx_ns − offset_ns)/1000`
  - 남는 오차는 최소 단방향 지연(서브 ms)과 `time_boot_ms`의 1 ms 절삭이다.
- 오프셋 추정값은 STATUS로 계속 보내고, recorder가 기록한다.

### 6.5 정답 궤적 (평가 기준)
- 1순위: `HIL_STATE_QUATERNION`이다(2026-12-03 소스 확인).
  - SIH는 groundtruth 토픽 4개(attitude, angular velocity, local·global position)를 매 스텝 발행하고, 이 스트림이 그 값을 읽어 보낸다.
  - 필드: `time_usec`(PX4 부팅 µs), `lat`/`lon`(1e7 deg, 약 1 cm), `alt`(mm), 속도(cm/s).
  - 가속도 필드는 PX4가 MAVLink 명세와 다른 단위(m/s²)로 채우므로 쓰지 않는다.
  - 기본으로는 SIH 시각화 링크(`127.0.0.1:19410`)로만 25 Hz로 나간다.
    - recorder가 relay를 거쳐 GCS 링크에 `SET_MESSAGE_INTERVAL`로 50 Hz를 요청한다.
    - 대안은 19410에서 직접 받는 것이다.
  - lat/lon/alt를 추정기의 로컬 원점(`GPS_GLOBAL_ORIGIN`) 기준 평면 근사로 NED로 바꾼다(변경 이력 0.7).
    - PX4는 이 메시지를 원점이 바뀔 때와 요청받았을 때만 보낸다. `mavio.TeeLink`가 원점을 받을 때까지 1초마다 `MAV_CMD_REQUEST_MESSAGE`로 요청한다.
    - `HOME_POSITION`은 쓰지 않는다. PX4의 첫 home은 추정기가 원점을 잡기 전의 GPS 원시값이라, 거기서 거꾸로 계산한 원점은 그 순간의 GPS 오차(수 cm)만큼 어긋난다. 조금 늦게 뜬 프로세스는 다른 home을 본다.
    - 정답을 쓰는 호스트 프로세스는 둘이다. 인식은 정답 자세로 카메라 프레임을 그리고, recorder는 `truth.csv`를 적는다. 둘의 원점이 다르면 카메라가 보여 준 잡초와 평가기가 찾는 잡초의 위치가 어긋난다.
    - **비행 후 검사**(`evaluator.truth_frame`, `framecheck`): 검출 좌표는 추정 자세로 계산하므로 `보고된 잡초 − 실제 잡초 = 추정 − 정답`이어야 한다. 비행 전체에서 평균한 나머지가 두 프로세스의 좌표계 차이다. 북·동 어느 쪽이든 1.5 cm를 넘으면 그 비행은 버리고 다시 비행한다(검출이 20개 미만이면 판정하지 않는다).
  - recorder는 호버 구간에서 정답과 `LOCAL_POSITION_NED`의 차이를 `recorder.json`에 남긴다.
- 2순위: 정답 스트림이 없으면 `LOCAL_POSITION_NED`를 정답 대용으로 쓰고 README에 명시한다.

### 6.6 단위
- 호스트는 SI 단위(m, s, m/s)를 쓴다.
- QNX는 시간을 int64 ns로, 위치를 float m로 다룬다. 100 m 범위에서 float 분해능은 수 µm라 충분하다.
- config 키에는 단위 접미사(`_m`, `_s`, `_ms`, `_mps`)를 붙인다.

## 7. 분사 타이밍 알고리즘

### 7.1 검출 → 창(window) (`plan_add_detection`, 세 모드 공통)
`cls == weed`이고 `conf ≥ conf_min`인 검출 d(중심 c, 반지름 r)마다 다음을 한다.
1. 현재 스냅샷에서 `u`, `w`, 기체 위치 `p`를 구한다. `|v| < v_min`이면 무시한다.
2. 잡초의 횡방향 위치는 `lat = (c − p)·w`이고, 노즐 k의 횡방향 위치는 `lat_k = (R(ψ)[x_boom, y_k])·w`다.
3. 노즐 k의 띠 `[lat_k − band_m/2, lat_k + band_m/2]`가 `[lat − r − margin_m, lat + r + margin_m]`과 겹치면 그 노즐에 창을 만든다. 여유는 진행 방향과 마찬가지로 옆으로도 둔다. 경계에 걸리거나 경계에서 `margin_m` 안에서 끝나면 두 노즐 모두에 만든다.
4. 창은 `[c·u − r − margin_m, c·u + r + margin_m]`이고, `u`를 창에 저장한다.
5. 같은 노즐에서 겹치거나 간격이 `gap_merge_m`보다 작은 창은 합친다. 이미 OPEN인 창이면 `s_close`만 늘린다.
   - 끝난(DONE) 창이 잡초 자체 `[c·u − r, c·u + r]`를 덮으면 이미 뿌린 것으로 보고 무시한다. 같은 잡초를 다시 보고할 때 생기는 차이는 여유보다 작다. 일부만 겹치면 창을 따로 만든다.
   - 끝난 창은 그 패스의 한 구간을 뜻한다. 진행 방향이 `heading_tol_deg` 넘게 달라지면 지운다(§7.2). 남겨 두면 같은 방향으로 도는 다음다음 레인에서 진행 방향 좌표가 같은 다른 잡초를 "이미 뿌림"으로 삼킨다.
6. 늦은 경우를 처리한다(현재 착지 예측 `s_land` 기준):
   - `s_land ≥ s_close`이면 버리고 `windows_missed`를 올린다.
   - `s_land ≥ s_open`이면 즉시 열고 `windows_late`를 올린다.
7. `time` 모드는 이 시점에 `t_on`과 `t_off`를 계산한다(§7.3).

### 7.2 착지 예측 (`full` 모드, SpotOn)
틱 시각 t에서 다음을 계산한다.
- `Δ = clamp(t − t_sample_qnx, 0, extrap_max_s)`
- `p̂ = p + v·Δ`. (COULD) 저역통과한 가속도 항 `½·a·Δ²`를 더한다.
- `p̂_k = p̂ + R(ψ)[x_boom, y_k]`
- 지금 명령했을 때의 착지점:
  - 열 때: `l_on = p̂_k + v·(lag_open_s + drift_tau_s)`
  - 닫을 때: `l_off = p̂_k + v·(lag_close_s + drift_tau_s)`
- **가장 가까운 틱에 발사한다:**
  - `s_on = l_on·u_w`일 때 `s_on + (v·u_w)·tick/2 ≥ s_open`이면 ON.
  - 닫을 때도 `s_close`로 같은 방식을 쓴다.
- `min_on_s`와 `min_off_s`를 지킨다. 최소 꺼짐 시간 전에 다시 열어야 하면 창을 합친다.
- `|v| < v_min`이면 열지 않는다. 열려 있는 노즐은 `min_on_s` 후에 닫는다(cause `SLOW`).
- 진행 방향이 창의 `u`와 `heading_tol_deg` 넘게 다르면 그 창은 실행하지 않고, 2 s 뒤에 버린다(선회 구간). 끝난 창은 방향이 달라지는 틱에 바로 지운다.

### 7.3 비교 모드 (그림자 bank)
| bank | 모드 | 트리거 | 기대되는 약점 |
|---|---|---|---|
| 0 | `full` | §7.2(거리 기준, 실시간 속도로 선행 거리 계산, 외삽) | 없음(목표) |
| 1 | `distance` | 거리 기준. 마지막 샘플 위치를 외삽 없이 쓰고, 선행 거리는 `v_nom·(lag+drift)` 고정 | `v ≠ v_nom`이면 `\|v−v_nom\|·(lag+drift)`만큼 틀림. 샘플 나이만큼 늦음 |
| 2 | `time` | 창 생성 시각 t_c의 속도 `v_c`로 `t_on = t_c + (s_open − s_k(t_c) − v_c·(lag_open+drift))/v_c`를 계산하고, 시간이 되면 발사 | 검출 이후 속도가 바뀌면 틀림 |

- 세 모드는 같은 창(geometry)을 쓰고 트리거만 다르다. 그래서 같은 비행에서 짝지은 비교가 된다.
- `time` 모드는 흔한 "카메라에서 노즐까지 거리 ÷ 속도" 방식을 대표한다. 특정 오픈소스 프로젝트와 같다고 주장하지 않는다. 비교 대상을 인용하려면 원문을 먼저 확인한다.
- 기대 결과(가설이며, 측정 결과를 그대로 보고한다):
  - 5 m/s 일정: 세 모드가 비슷하다. `distance`는 샘플 나이만큼 늦는다.
  - 3·7 m/s 일정: `distance`가 크게 틀린다.
  - 속도가 변할 때: `time`이 크게 틀린다. `full`은 계속 맞는다.

### 7.4 안전 오버라이드
- §8의 판정이 `plan_force_off()` 또는 blanket 마스크로 결과를 덮어쓴다.
- 모든 bank에 똑같이 적용한다.

### 7.5 파라미터 (기본값은 §14)
| 키 | 기본 | 의미와 근거 |
|---|---|---|
| `tick_ms` | 1 | executor 주기. 7 m/s에서 반 틱 양자화는 3.5 mm |
| `lag_open_s` / `lag_close_s` | 0.060 / 0.040 | 밸브 응답. **가정값**이며 출처를 찾으면 교체 |
| `drift_tau_s` | 0.12 | 착지 전 수평 이동 = v·τ(= k·t_fall). **가정값** |
| `margin_m` | 0.05 | 잡초 둘레 여유. 창의 앞뒤, 그리고 노즐을 고를 때 좌우 |
| `v_nom_mps` | 5.0 | `distance` 모드의 설계 속도 |
| `v_min_mps` / `v_max_mps` | 0.5 / 8.0 | 이보다 느리면 분사 안 함 / 넘으면 과속 경고 |
| `min_on_s` / `min_off_s` | 0.04 / 0.04 | 밸브 보호 |
| `gap_merge_m` | 0.10 | 창 병합 간격 |
| `tel_timeout_ms` / `hb_timeout_ms` | 100 / 200 | failsafe 기준 |

### 7.6 단위 테스트 (`tests/test_plan.c`, 호스트 gcc, MUST)
1. 북쪽으로 비행하고 기체가 (0,0)에 있을 때, 잡초 (3.0, +0.30, r=0.05)는 노즐 2에 창 [2.90, 3.10]을 만든다.
2. 띠 경계에 걸친 잡초는 두 노즐에 창을 만든다. 옆 띠에서 3 cm 떨어져 끝나는 잡초도 그렇고, 6 cm 떨어져 끝나면 한 노즐뿐이다.
3. 겹치는 창 병합, OPEN 중 연장, `min_off` 병합이 동작한다.
4. `full`, 7 m/s 일정, 100 Hz 샘플: plant가 가정값과 같으면 착지 오차가 0.5 cm 이하다.
5. `distance`, 3 m/s 일정, 샘플 나이 0으로 고정: 오차가 `−(5−3) m/s × 0.18 s = −36 cm`다. 즉 일찍 뿌린다(허용 ±1 cm).
6. `time`, 속도가 7→3으로 계단 변화: `|오차|`가 10 cm보다 크다. 비교군이 실수로 `full`과 같아지지 않았는지 확인하는 테스트다.
7. 스냅샷이 오래됐을 때와 `plan_force_off`가 전부 끄는지 확인한다.
8. 방향이 바뀐 창은 실행하지 않고, 2 s 뒤에 버려져 사라진다.
9. 끝난 창은 그 패스의 것이다. 같은 패스에서 뿌린 잡초를 2 cm 어긋나게 다시 보고하면 아무 일도 없고, 뿌린 구간과 일부만 겹치는 잡초는 창을 따로 받는다. 반대 방향으로 돌아선 뒤에는 끝난 창이 남지 않고, 그다음 같은 방향 패스에서 같은 북쪽 좌표, 같은 노즐 아래의 다른 잡초가 처음 잡초와 똑같이 뿌려진다.
- 테스트 이름과 기대값은 바꿔도 되지만, 바꾼 이유를 커밋 메시지에 쓴다.

## 8. 안전과 고장 처리

| # | 상황 | 감지 | 동작 | 복구 | 보고 지표 |
|---|---|---|---|---|---|
| 1 | 텔레메트리 끊김 | `tel_age > tel_timeout_ms` | 전 bank 즉시 OFF(`TEL_STALE`), 발사 금지 | 신선한 샘플 3개 연속 | failsafe 시간, 놓친 창 |
| 2 | 검출기 정지 | `hb_age > hb_timeout_ms` 또는 `frames_done` 정체 | `stop`: 새 창 금지(열린 창은 마무리) / `blanket`: 속도가 충분하면 전부 ON(`BLANKET`) | HB 복귀 | 리터, 놓친 잡초 |
| 3 | boom 죽음 | devctl 실패 | `boom_down`, 10 ms마다 다시 열기, 성공하면 마스크 재적용 | SLM이 boom 재시작. 시작할 때 전부 OFF(`RESTART`) | `boom_down_ms`, 열린 채 멈춘 시간(엣지로 계산) |
| 4a | spraysched 죽음 | boom이 제어 연결이 닫힌 것을 안다(`io_close_ocb`) | 바로 전부 OFF(`CTRL_GONE`) | SLM이 spraysched만 재시작. 새 spraysched는 전부 OFF(`RESTART`)부터 보내고, bridge가 run을 다시 보낸다 | 열린 채 멈춘 시간, 놓친 잡초 |
| 4b | spraysched 멈춤(살아 있지만 말이 없음) | boom watchdog(KEEPALIVE 50 ms 없음) | 전부 OFF(`WATCHDOG`) | 다시 돌면 텔레메트리가 신선해진 뒤 계획을 이어 간다 | 끄기까지 걸린 침묵 시간 |
| 5 | bridge 죽음 | spraysched가 텔레메트리 끊김으로 감지 | 1번과 같음 | SLM 재시작 | 1번과 같음 |
| 6 | 검출 폭주 | `det_rx` 예산 소진, 소켓 드롭 | 텔레메트리 경로는 영향 없음(설계) | 자동 | `det_dropped`, 적중률 |
| 7 | QNX CPU 부하 | (설계로 대응) | executor와 텔레메트리 우선순위가 부하보다 높음 | - | 적중률(E1과 비교) |
| 8 | 과속 / 여유 부족 | `v > v_max` 또는 `lookahead_need > 보이는 거리` | advisory 비트. (COULD) MAVLink `STATUSTEXT` | - | advisory 시간 |
| 9 | 잘못된 패킷 | magic·version·길이 | 버리고 카운트 | - | `det_bad` |

- **원칙:** 무엇이 고장 나도 밸브는 정해진 시간 안에 닫힌다. 예외는 사용자가 명시적으로 고른 `blanket`뿐이다.
- **불변식 (테스트로 확인):** `blanket`이 아닌데 텔레메트리 나이가 `tel_timeout_ms + 1 tick`을 넘은 상태에서 열린 밸브가 있으면 안 된다.

## 9. QNX 고유 기술 사용 목록 (README "QNX evidence"의 원천)
구현하면서 이 표의 "파일: 함수"를 실제 이름으로 채운다.

| 기능 | 위치 | 쓰는 이유 |
|---|---|---|
| 리소스 매니저(`resmgr_attach`, `iofunc_*`, `dispatch_*`) | `qnx/boom/` | 밸브를 파일처럼 다룸: `echo 1 > /dev/boom/2` |
| 사용자 정의 devctl | `qnx/boom/` `io_devctl` | 여러 노즐을 한 번에 바꾸고 태그도 전달 |
| 응답을 미루는 블로킹 read | `qnx/boom/` events | 엣지 로그 스트리밍 |
| 메시지 전달(`name_attach`/`name_open`, `MsgSend`/`MsgReceive`/`MsgReply`) | `qnx/spraysched/`, `qnx/bridge/` | 동기 IPC와 우선순위 상속 |
| 펄스와 POSIX 타이머(`SIGEV_PULSE`, `timer_create`, `MsgReceivePulse`) | `qnx/spraysched/` executor, `qnx/boom/` watchdog | 1 ms 실행 주기, dead-man 감시 |
| `SCHED_FIFO` 우선순위, `SCHED_SPORADIC` | `qnx/bridge/`, `qnx/spraysched/` | 중요도에 따른 분리, 폭주 격리 |
| `procmgr_ability` + setuid(최소 권한) | `qnx/boom/` | non-root 드라이버 |
| 경로 권한(uid/gid) | `qnx/boom/` attr | spraysched만 밸브 구동 가능 |
| SLM | `qnx/slm/spoton-slm.xml` | 순서 있는 기동과 재시작 |
| 공유 메모리(`shm_open`)로 만든 가상 레지스터 | `qnx/boom/` | 재시작해도 남는 출력 상태 |
| io-sock UDP | `qnx/bridge/` | MAVLink와 SPOT 송수신 |
| (COULD) secpol | `qnx/boom/`, 이미지 | 타입 기반 접근 제어 |

- tracelogger 같은 도구는 디버깅에만 쓴다. 그 결과(OS 지연 분포 등)는 공개하지 않는다.

## 10. 실험과 지표

### 10.1 실험 목록
- run 하나는 밭 하나(seed 고정)를 레인 3개로 비행하며, 준비와 평가를 합쳐 2–3분 걸린다.
- `scripts/run_experiments.py --suite core|faults|all`로 끝까지 자동 실행한다.
- 레인은 1.9 m 간격이고 붐은 2.0 m를 뿌린다. 이웃한 패스가 10 cm 겹치고, 바깥 노즐은 밭 가장자리를 5 cm 넘는다(`field.e_range_m`, 변경 이력 0.7). 위치 추정값이 두 패스 사이에 옆으로 움직이는 만큼을 덮기 위한 겹침이다.
- 시험대 검사(비행 후의 PX4 시계 검사 §6.4, 정답 좌표계 검사 §6.5)를 통과하지 못한 기록은 결과와 상관없이 `experiments/runs_discarded/`로 옮기고 그 run을 다시 비행한다(최대 두 번). 요약에 이름이 남는다.

| ID | 조건 | 비교 | 반복 |
|---|---|---|---|
| E1 | `const3`, `const5`, `const7` | bank full / distance / time | seed 3개 |
| E2 | `step7to3`, `step3to7` | 세 bank | 3 |
| E3 | `ramp3to7` (COULD: `gust`) | 세 bank | 3 |
| E4 | QNX `cpuhog`(executor보다 낮은 우선순위) vs 설계 비교(executor를 hog보다 낮게) | full | 3 |
| E5 | 검출 폭주(`detflood.py`, 초당 2만 메시지): `det_rx` sporadic vs 설계 비교(FIFO 높음) | full | 3 |
| E6 | 패스 중간, 노즐 두 개가 열린 순간에 `slay boom` | full | 5 |
| E7 | 패스 중간에 perception kill: fallback `stop` vs `blanket` | full | 각 3 |
| E8 | 패스 중간, 노즐 두 개가 열린 순간에 `spraysched`를 죽임(`kill`) / 300 ms 동안 멈춤(`hang`) | full | 각 5 |
| E9 | 보정 오차: plant `drift_tau` ±30%, `lag` ±20 ms | full | 각 1 |
| E10 | relay에서 텔레메트리 300 ms 끊기 | full | 3 |

- E4와 E5의 "설계 비교"는 **SpotOn 설계 선택의 효과(ablation)**다. OS 성능 비교가 아니다. 문서에도 그렇게 쓴다.

### 10.2 지표 정의 (bank마다)
- `hit_rate`: 잡초 원판의 `hit_threshold`(90%) 이상이 덮인 잡초의 비율
- `edge_err_on_cm` / `edge_err_off_cm`: 계획한 엣지 위치 대비 실제 착지 시작/끝 위치의 부호 있는 오차(+면 늦음)
  - 중앙값, p95(절댓값), 평균(편향)을 보고한다.
- `liters`, `savings_vs_blanket`
  - blanket 기준은 모든 노즐을 밭 위에 있는 동안 계속 연 경우다.
- `crop_hits`: 덮인 면적이 10% 이상인 작물 수. 참고 지표다.
- `unplanned_spray_m`: 계획 외 원인(blanket, 열린 채 멈춤 등)으로 뿌린 거리
- 인식 지표: `det_recall`, `det_precision`, `det_center_err_cm`
- 자가진단(SpotOn 자체): `overruns`, `det_dropped`, `failsafe_ms`, `boom_down_ms`, `stuck_open_ms`, `windows_late`, `windows_missed`

### 10.3 목표 (첫 측정 후 조정할 수 있지만, 이유를 `docs/progress`에 남긴다)
- E1: `full`의 `hit_rate`가 모든 속도에서 0.95 이상, `|edge_err|` p95가 5 cm 이하
- E2·E3: `full`의 `hit_rate` 0.90 이상. 비교 모드의 결과는 측정값 그대로 보고한다(기대와 달라도 그대로).
- E4: `full`의 지표가 E1과 오차 범위 안
- E8 `hang`: 마지막 KEEPALIVE부터 전부 끄기까지 `watchdog_ms` + 10 ms 이하(설계값)
- E8 `kill`: 계획 밖 분사 없음(연결이 닫히는 즉시 끈다). 놓친 잡초 수는 사실대로 보고한다.
- E6: 열린 채 멈춘 시간과 놓친 잡초 수를 측정해 보고한다(목표값 없이 사실 보고).
- 모든 run에서 §8의 불변식 위반 0건

### 10.4 보고 규칙 (라이선스 규칙)
- **허용:** "SpotOn's executor reported 0 overruns in 21 runs", "full mode hit 97% of weeds at 7 m/s"
- **금지:**
  - OS 타이머나 지연의 분포와 히스토그램
  - "QNX가 X µs 지터" 같은 수치
  - 리눅스와의 비교
  - QNX 미들웨어 성능 평가

## 11. 마일스톤 (2026-12-03 목 → 12-16 수 04:00 KST 마감)

모든 마일스톤에 공통으로 적용한다.
- 게이트 증거를 `docs/progress/Mx.md`에 남긴다(템플릿은 `docs/progress/TEMPLATE.md`).
- 게이트를 통과하면 커밋한다.
- 멈추고 한국어로 보고한다.

| M | 기간 | 목표 | 게이트 증거 |
|---|---|---|---|
| M0 | 12/3–12/4 | 환경 (§4.0) | §4.0의 증거 6개 |
| M1 | 12/4–12/5 | 데이터 경로 (아래 참고) | (아래 참고) |
| M2 | 12/5–12/7 | 타이밍 핵심 (아래 참고) | (아래 참고) |
| M3 | 12/7–12/9 | 처음부터 끝까지 (아래 참고) | (아래 참고) |
| M4 | 12/9–12/11 | 안전과 QNX 기술 (아래 참고) | (아래 참고) |
| M5 | 12/11–12/13 | 마감 품질 (아래 참고) | (아래 참고) |
| M6 | 12/13–12/15 | 영상과 제출 (아래 참고) | (아래 참고) |

**M1: 데이터 경로**
- 할 일:
  - `mav_relay.py`
  - bridge `tel_rx`(MAVLink 파싱, 주기 요청, 오프셋)
  - spraysched 골격(name_attach, TEL/DET 수신)
  - `det_rx`와 Python 테스트 송신기
  - `out_tx`의 STATUS 전송
  - 정답 스트림 사용 여부 결정
- 게이트 증거:
  - 게스트 로그에 LOCAL_POSITION_NED가 약 100 Hz로 들어온다.
  - 테스트 DET 100개를 보내 100개가 모두 집계된다.
  - 호스트가 STATUS를 수신한다.
  - 정답과 추정의 호버 편차를 수치로 남긴다.

**M2: 타이밍 핵심**
- 할 일:
  - `plan.c`와 §7.6 단위 테스트
  - boom 리소스 매니저(ctl, 노즐 파일, events, watchdog, shm)
  - executor(펄스 타이머)
  - 합성 시나리오(`tests/scenario_const.py`: 실제 비행 중 가짜 잡초 DET 주입)
- 게이트 증거:
  - 단위 테스트가 모두 통과한다.
  - 게스트에서 `boomctl events` 출력이 나온다.
  - 시나리오의 엣지 위치가 오프라인 계산(`libspotplan.so` 또는 Python 재구현)과 2 cm 안에서 일치한다.

**M3: 처음부터 끝까지**
- 할 일:
  - field, camera, HSV 검출기, perception
  - mission의 profile 비행
  - recorder, evaluator, 최소한의 Rerun 화면
- 게이트 증거:
  - `const5` run 하나의 `metrics.json`(세 bank)
  - `full`의 `hit_rate`가 0.9 이상
  - Rerun 스크린샷

**M4: 안전과 QNX 기술**
- 할 일:
  - SLM(또는 spotsup)
  - failsafe 전부(§8)
  - 권한 분리(non-root, uid/gid)
  - `SCHED_SPORADIC`
  - `cpuhog`, `detflood`, 고장 스크립트
  - 실험 스위트 실행
- 게이트 증거:
  - E1–E8의 결과 JSON과 그림
  - 불변식 위반 0건
  - `pidin`으로 본 스레드 정책과 우선순위 화면
  - 권한 거부 시연 로그

**M5: 마감 품질**
- 할 일:
  - README(§13, QNX evidence 표 완성)
  - 아키텍처 그림, 결과 그림
  - Rerun 화면 다듬기
  - 깨끗한 클론에서 빌드 검증
  - (COULD) NN 검출기, secpol, codelab 초안
- 게이트 증거:
  - `/tmp`에 새로 clone한 저장소에서 README 절차대로 빌드와 데모가 된 로그
  - README 링크 점검

**M6: 영상과 제출**
- 할 일:
  - 스토리보드와 대본(§13)
  - 촬영(OBS), 편집, YouTube 공개 업로드(사용자)
  - Devpost 작성(사용자)
  - 마지막 dupcheck
- 게이트 증거:
  - 영상 길이 3:00 미만
  - 제출 체크리스트(§13) 전부 체크
  - **12/15 22:00 KST까지 제출**

**일정 규칙**
- 기능 동결: 12/13(일) 12:00. 이후에는 버그 수정과 문서만 한다.
- M2가 12/9를 넘기면 이 순서로 자른다: E9/E10 → NN 검출기 → gust → codelab → E5 → secpol.

## 12. 위험과 대안

| 위험 | 신호 | 대안 (전환 전에 사용자에게 보고) |
|---|---|---|
| QNX 게스트 준비가 하루 넘게 걸림 | 12/4 밤까지 M0 미완 | QSTI를 그대로 쓰고 scp로 배포한다. 맞춤 이미지는 M5로 미룬다 |
| 브리지 네트워크 실패 | ping 안 됨 | QEMU user 네트워크 + `hostfwd=udp::<hostport>-:<guestport>`. 게스트에서 본 호스트는 10.0.2.2. 포트 표를 갱신한다 |
| PX4 소스 빌드나 실행 실패 | 빌드·실행 오류 | Docker `px4io/px4-sitl` → CI 아티팩트 `.deb` → **`kinesim.py`**: pymavlink로 LOCAL_POSITION_NED, ATTITUDE, (가능하면) HIL_STATE_QUATERNION을 100 Hz로 내보내는 운동학 쿼드 모델. QNX 코드는 그대로 두고 README에 사실대로 쓴다 |
| 정답 스트림 없음 | HIL_STATE_QUATERNION 미수신 | LOCAL_POSITION_NED를 정답 대용으로 쓰고 명시한다 |
| QNX에서 MAVLink 파싱 문제 | 빌드나 파싱 실패 | relay가 압축 `SPOT_TEL`로 변환한다. QNX 쪽이 단순해진다 |
| SLM 재시작 불가 | 문서나 실험으로 확인 | `spotsup` 감독자 |
| `procmgr_ability`나 uid 문제 | 권한 오류 | root로 실행하되 경로 권한은 유지하고 문서화한다 |
| 검출기 품질 | recall < 0.95 | `weed_style: easy` + HSV만 쓴다. NN은 선택으로 남긴다 |
| 일정 지연 | 게이트가 하루 이상 밀림 | §11의 잘라낼 순서 |
| 비슷한 프로젝트 등장 | dupcheck | 차별점(거리 기준 + 세 모드 비교 + QNX 안전 구조)을 강조한다. 심하면 예비 주제(Unmute) 전환을 상의한다 |

## 13. README·영상·제출

### 13.1 README 골격 (영문)
1. **SpotOn**: 한 문장 + GIF(Rerun 화면)
2. **Why**: 문제 설명, 수치는 출처가 있을 때만
3. **What it does**: 세 모드, failsafe, 실험
4. **Architecture**: 그림과 프로세스·스레드 표
5. **QNX evidence**: §9 표를 실제 `file: function`으로
6. **Results**: 표와 그림. 가정과 시뮬레이션이라는 점을 명시
7. **Build & run**
   - QNX 8.0(SDP 8.0)
   - Target: QEMU/KVM x86_64 guest(어떻게 만들었는지)
   - Toolchain: `qcc -Vgcc_ntox86_64`(gcc 버전)
   - Host: Ubuntu 버전, PX4 버전 + SIH, Python 버전
8. **Reproduce the experiments**
9. **Assumptions & limitations**: 밸브와 낙하 모델, 2.5D 카메라, 정답 스트림
10. **License**: MIT. 제3자 라이선스(PX4, MAVLink c_library_v2, MAVSDK, Rerun, torchvision)는 각자 확인해 적는다.

### 13.2 영상 (3:00 미만, 목표 2:50, 영어)
| 시간 | 장면 |
|---|---|
| 0:00–0:12 | 문제 제기: 7 m/s에서 10 ms 오차 = 7 cm. 잡초를 빗나가는 분사 |
| 0:12–0:35 | 아키텍처: 호스트(PX4, 카메라, GPU) ↔ QNX(bridge, spraysched, /dev/boom) |
| 0:35–1:20 | 실제 run: Rerun 화면에 세 색 띠, 속도 변화 구간, 지표 |
| 1:20–2:05 | 고장: `slay boom` → SLM 재시작 / perception kill → fallback / `cpuhog` → 변화 없음 / `echo 1 > /dev/boom/0` 권한 거부 |
| 2:05–2:30 | 결과 그림(E1–E3, 세 모드) |
| 2:30–2:50 | QNX evidence 요약, 저장소 링크 |

- 촬영: OBS, 1080p, 터미널 글꼴을 크게 한다.
- QNX 화면은 ssh 터미널로 보여준다: `pidin`, `ls -l /dev/boom`, `slay`.

### 13.3 Devpost
- 제목: "SpotOn: QNX-timed spot spraying for drones"(안)
- 카테고리: Robotics & Medical
- 보너스: Best use of QNX-specific Technologies(§9 근거)
- Built with: qnx, qemu, px4, mavlink, c, python, pytorch, opencv, rerun
- 설명 구성: Inspiration / What it does / How we built it / Challenges / Accomplishments / What we learned / What's next

### 13.4 제출 체크리스트
- [ ] 공개 저장소, MIT `LICENSE`, 이번 해커톤 기간에 새로 만든 저장소
- [ ] README에 QNX 버전, 타깃(QEMU), 툴체인, 빌드·실행 방법
- [ ] README에 QNX evidence(`file: function`)
- [ ] `git ls-files | grep -Ei 'qnx800|\.qcow2|\.img$|\.ifs$|licen[cs]e.*\.(key|txt)$'`가 의심 파일을 하나도 찾지 않음(우리 MIT LICENSE는 예외)
- [ ] QNX 성능 비교나 수치가 문서·영상 어디에도 없음
- [ ] YouTube 공개 영상 3:00 미만, QNX에서 실행되는 화면 포함
- [ ] 영어 설명, 카테고리 선택
- [ ] 깨끗한 클론에서 빌드 검증
- [ ] 12/15 22:00 KST까지 제출(마감 12/16 04:00 KST)

## 14. 설정 파일 초안 (`config/spoton.yaml`)
- M0에서 이 내용으로 만들고, 값이 바뀌면 이 절도 함께 고친다.
- YAML 함정: `off`/`on`/`yes`/`no`는 불리언으로 읽힌다. 그래서 fallback 값은 `stop`/`blanket`을 쓴다.

```yaml
# SpotOn configuration: single source of truth. SI units unless the key says otherwise.
run:
  field: demo01                # data/fields/<name>
  profile: const5
  seed: 1

network:
  host_ip: 192.168.122.1
  guest_ip: 192.168.122.XX     # fill in after M0 (ifconfig on QNX)
  relay_port: 14550            # host; PX4 SITL GCS link sends here from start-up (source-checked)
  px4_gcs_local_port: 18570    # PX4 side of the GCS link (18570 + instance)
  px4_api_port: 14540          # MAVSDK API link (local 14580 on the PX4 side)
  mavsdk_url: "udpin://0.0.0.0:14540"   # udp:// is deprecated
  guest_mav_port: 14550
  tee_recorder_port: 14600
  tee_perception_port: 14601
  guest_spot_port: 15100
  host_spot_port: 15000
  mav_sysid: 1
  mav_compid: 191              # onboard computer (check MAV_COMPONENT enum)

px4:
  version: v1.18.0             # pin the tag you actually build; record it in the README
  model: sihsim_quadx
  speed_factor: 1              # must stay 1
  rates_hz: {LOCAL_POSITION_NED: 100, ATTITUDE: 50, HIL_STATE_QUATERNION: 50}

mission:
  alt_m: 3.0
  run_in_m: 10.0
  lanes: 3
  setpoint_hz: 50
  profiles:
    const3:   {type: const, v: 3.0}
    const5:   {type: const, v: 5.0}
    const7:   {type: const, v: 7.0}
    step7to3: {type: step, v1: 7.0, v2: 3.0, at_frac: 0.5}
    step3to7: {type: step, v1: 3.0, v2: 7.0, at_frac: 0.5}
    ramp3to7: {type: ramp, v1: 3.0, v2: 7.0}

field:
  n_range_m: [20.0, 100.0]
  e_range_m: [-2.85, 2.85]     # 3 lanes 1.9 m apart under a 2.0 m boom: passes overlap by 0.10 m
  border_m: 8.0
  px_m: 0.005
  crop_row_spacing_m: 0.5
  crop_spacing_in_row_m: 0.25
  crop_radius_m: [0.05, 0.10]
  weed_density_per_100m2: 15
  weed_cluster: {centers_per_100m2: 3, sigma_m: 0.6}
  weed_radius_m: [0.04, 0.15]
  weed_style: easy             # easy (HSV-separable) | hard (needs NN)

camera:
  fps: 30
  size_px: [640, 640]
  footprint_m: [3.2, 3.2]      # along, across
  ahead_m: 3.5
  motion_blur: true
  pose_noise_m: 0.0

detector:
  kind: hsv                    # hsv | nn
  conf_min: 0.5
  hb_hz: 10
  hsv: {lower: [30, 80, 80], upper: [45, 255, 255], min_area_px: 30}   # tune to the field palette
  nn: {weights: models/ssdlite_weeds.pt, input: 320}

boom:
  n_nozzles: 4
  spacing_m: 0.5
  band_m: 0.5
  x_boom_m: 0.0
  banks: [full, distance, time]  # bank 0 drives /dev/boom/0..3
  watchdog_ms: 50

planner:
  tick_ms: 1
  lag_open_s: 0.060            # assumption until sourced
  lag_close_s: 0.040           # assumption until sourced
  drift_tau_s: 0.12            # assumption: k * t_fall
  margin_m: 0.05
  v_nom_mps: 5.0
  v_min_mps: 0.5
  v_max_mps: 8.0
  min_on_s: 0.04
  min_off_s: 0.04
  gap_merge_m: 0.10
  heading_tol_deg: 15
  extrap_max_s: 0.10
  tel_timeout_ms: 100
  hb_timeout_ms: 200
  fallback: stop               # stop | blanket
  max_windows_per_nozzle: 64

sched:                         # QNX priorities: 1-63 need no ability; 64-253 need PROCMGR_AID_PRIORITY
  exec_prio: 60
  tel_prio: 50
  boom_wd_prio: 55
  det_sporadic: {prio: 30, low_prio: 10, budget_ms: 2, period_ms: 20, max_repl: 8}
  out_prio: 20                 # edge and status reports; the target image's network stack runs at 21
  cpuhog_prio: 15              # E4 background load: below everything SpotOn needs, that stack included
  ablation_exec_prio: 12       # E4 ablation: the executor moved below that load

plant:                         # "true" physics, used only by the host evaluator
  lag_open_s: 0.060
  lag_close_s: 0.040
  jitter_s: 0.005
  drift_tau_s: 0.12
  flow_lpm: 0.8                # per nozzle, assumption
  hit_threshold: 0.9
  crop_hit_threshold: 0.1
  grid_m: 0.01
```

## 15. 참고 자료
- 확인 상태: ✅ 확인됨 / ⚠️ 확인 필요
- 인용하기 전에 에이전트가 직접 열어 확인한다.

- ✅ 표시는 2026-12-03에 검증 에이전트가 문서나 소스에서 확인한 항목이다. 그래도 M0에서 실물로 다시 확인한다.

| 자료 | URL | 상태 |
|---|---|---|
| PX4 SIH(환경 변수, 바람, headless) | https://docs.px4.io/main/en/sim_sih/ | ✅ |
| PX4 SITL 사전 빌드 패키지 | https://docs.px4.io/main/en/simulation/px4_sitl_prebuilt_packages.html | ✅ (단, Releases에는 없음) |
| PX4 MAVLink 프로필, 주기 요청 | https://docs.px4.io/main/en/mavlink/mavlink_profiles.html | ✅ |
| PX4 MAVLink 수신부(상대 주소 처리) | https://github.com/PX4/PX4-Autopilot/blob/main/src/modules/mavlink/mavlink_receiver.cpp | ✅ |
| PX4 HIL_STATE_QUATERNION 스트림 | https://github.com/PX4/PX4-Autopilot/blob/main/src/modules/mavlink/streams/HIL_STATE_QUATERNION.hpp | ✅ |
| MAVSDK-Python 마이그레이션(4.0) | https://mavsdk.mavlink.io/main/en/python/migration.html | ✅ |
| QNX `mkqnximage` | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html | ✅ |
| QNX `slm` | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html | ✅ |
| QNX abilities(`procmgr_ability`) | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/abilities_reference.html | ✅ |
| QNX 스케줄링 우선순위 | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/kernel_Scheduling_priority.html | ✅ |
| QNX `procnto`(틱 1 ms, `-C`) | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/procnto.html | ✅ |
| QSTI QEMU 시작 가이드 | https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.target_images/topic/qsti_qemu/getting_started.html | ✅ |
| QNX 공개 이미지 빌드(sshd 설정) | https://gitlab.com/qnx/custom-target-image-builds | ⚠️ 문서가 아닌 소스 |
| MAVLink common 메시지 | https://mavlink.io/en/messages/common.html | ⚠️ |
| MAVLink C 라이브러리 | https://github.com/mavlink/c_library_v2 | ⚠️ 라이선스 확인 |
| Rerun | https://rerun.io | ⚠️ |
| torchvision 검출 모델 | https://pytorch.org/vision/stable/models.html | ⚠️ |
| 해커톤 규칙 | https://qnx.devpost.com/rules | ✅ (2026-12-01 확인) |

## 부록 A. 진행 보고 템플릿
`docs/progress/TEMPLATE.md`를 복사해 `Mx.md`로 쓴다.

## 변경 이력
- 0.1 (2026-12-03): 첫 작성
- 0.2 (2026-12-03): 문서·소스 검증 결과를 반영했다.
  - PX4 `.deb`는 Releases에 없으므로 소스 빌드를 기본으로 바꿨다.
  - MAVSDK 4.0의 API 변경과 `udpin://`을 반영했다.
  - SLM 재시작 요소를 `SLM:repair`로 바로잡고, 재시작 한도를 추가했다.
  - `procmgr_ability` 패턴과 우선순위 범위를 넣었다.
  - QSTI 실행 방법과 계정 정보를 넣었다.
  - HIL_STATE_QUATERNION의 기본 경로(19410, 25 Hz)와 필드 단위를 넣었다.
  - 틱 변경 불가(`ClockPeriod` 읽기 전용) 사실을 넣었다.
- 0.3 (2026-12-05): 구현하면서 바뀐 점이다. 본문과 다르면 이 항목이 우선한다.
  - **환경:** 개발 PC는 Windows 11의 WSL2 Ubuntu 24.04다(KVM, libvirt `virbr0` 확인).
  - **시계 맞춤(§6.4):** "최근 2 s의 최솟값" 방식은 40 ms쯤 치우쳤다. `qnx/common/clocksync.c`(0.5 s 블록 4개의 최솟값 + 기울기 추정, 0.5 s 넘게 튀면 초기화)로 바꿨다. 평가기는 스케줄러가 보고한 오프셋을 쓰지 않고 `clock.csv`로 따로 맞춘다.
  - **PX4 패치 세 개(`third_party/px4/`):** `HIL_STATE_QUATERNION.time_usec`를 시뮬레이션 시각으로 채움, SIH GPS 잡음을 RTK 수준으로 낮춤(가정), SIH 루프를 절대 시각 기준으로 돌려 벽시계와 맞춤(원래는 약 2.4% 느렸다).
  - **원점:** 밭 좌표의 원점은 `HOME_POSITION`에서 얻는다.
  - **스케줄러 구조(§4.2):** QNX와 무관한 실행 로직을 `core.c`로 분리했다. 호스트 기준 스케줄러(`host/spoton/refsched.py`)가 같은 C 코드를 `libspotplan.so`로 불러 쓴다. 개발용이며 결과를 제품 수치로 쓰지 않는다.
  - **추정 지연 보정은 넣지 않는다.** PX4 추정값은 정답보다 약 5 ms 늦지만, 검출 위치도 같은 추정값으로 계산하므로 서로 상쇄된다.
  - **지표(§10.2):** `center_err_cm`(분사 띠 중심과 잡초 중심의 거리, 정답만으로 계산)를 추가했다. `edge_err`는 스케줄러의 좌표 추정에 의존하므로 참고 지표로 둔다.
  - **STATUS(§5):** `out0`(bank 0 출력 비트) 필드를 추가했다.
  - **boom(§4.3):** watchdog이 닫은 엣지는 `planned_s_m` 자리에 침묵 시간(ms)을 싣는다. watchdog 검사 주기는 10 ms다. 노즐 수는 설정에서 읽는다.
  - **MAVLink 헤더:** 저장소에 넣지 않고 `scripts/fetch_mavlink.sh`로 고정 커밋을 받는다.
  - **감독자(§4.4):** SLM이 기본이고, 실험에서 옵션을 바꿔 띄울 때는 `qnx/tools/spotsup.c`의 감독자를 쓴다.
  - **계정:** boom 801:801(`spray`), events 그룹 802(`spraylog`), spraysched 802:801, bridge 803:802.
  - **설계 비교 옵션:** `spraysched -p <prio>`(E4), `bridge -D fifo:<prio>`(E5).
  - **미확인:** QNX SDP가 아직 없어 §4.1–§4.5의 QNX 코드는 `qcc`로 빌드하지 못했다. M0 게이트 1–3과 M1–M4의 게스트 증거는 비어 있다.
- 0.4 (2026-12-06): QNX 실물에서 확인하고 바꾼 점이다. 본문이나 0.3과 다르면 이 항목이 우선한다.
  - **QNX 설치와 타깃(§4.0):** SDP 8.0과 QSTI QEMU 이미지를 `scripts/qnx_sdp_install.sh`(QNX Software Center 명령행 도구)로 설치했다. 이미지는 고치지 않는다. 게스트는 `scripts/run_qnx_vm.sh`가 QEMU를 직접 띄운다. SDP 실행기(`mkqnximage --run`)와 같은 인자에서 화면 장치를 빼고 vCPU를 4개로 했다.
  - **계정(§4.0):** sshd가 root 로그인을 막는다. `qnxuser`로 접속해 `sudo -n`으로 배포하고 제어한다. 작업 디렉터리는 `/data/spoton`이다.
  - **SLM(§4.4):** 이미지가 쓰는 `slm`을 건드리지 않도록 같은 실행 파일을 `slm-spoton`이라는 이름으로 복사해 별도 인스턴스(`-n /dev/slm-spoton`)로 띄운다.
  - **우선순위(§4.5, §14):** 이미지의 네트워크 스택(`io-sock`)이 우선순위 21에서 돈다. 텔레메트리와 검출이 모두 이 스택을 지나므로, SpotOn이 영향을 받지 않는다고 말할 수 있는 부하는 21 미만에서 도는 것뿐이다. E4의 부하는 15(`sched.cpuhog_prio`), 보고 스레드(`out_tx`, `status`)는 20, E4 비교군의 실행기는 12(`sched.ablation_exec_prio`)로 바꿨다.
  - **SLM 의존 관계(§4.4):** `<SLM:depend>`의 기본 종류(`session`)는 구성요소 하나가 재시작되면 그 뒤의 구성요소도 모두 재시작한다. boom을 죽이면 spraysched와 bridge까지 재시작돼 계획을 잃었다. `state="stateless"`로 바꿔 기동 순서만 정하고, 죽은 것만 재시작하게 했다. `slm`은 `-R 30/min`으로 띄운다.
  - **스케줄러 재시작(E8):** 브리지가 호스트가 시작한 run(`START_RUN`, `SET_FALLBACK`)을 기억했다가 재시작한 `spraysched`에 다시 보낸다. 재시작 전에 검출됐지만 아직 뿌리지 않은 창은 잃는다.
  - **E8이 찾은 결함과 수정(§4.3, §8의 4):** spraysched만 재시작되자 50 ms 안에 돌아온 새 스케줄러가 watchdog을 막으면서도 이전 스케줄러가 연 밸브를 몰라, 다음 명령이 올 때까지 열어 둔 채 날았다(점검 비행에서 계획 밖 분사 52 m). 두 군데를 고쳤다. boom은 제어 연결이 닫히면 바로 전부 끈다(`CTRL_GONE`, 값 9). spraysched는 드라이버에 연결할 때마다 전부 OFF(`RESTART`)부터 보낸다. watchdog은 "살아 있지만 말이 없는" 경우를 맡는다.
  - **고장 주입(§10.1):** E6과 E8은 정해진 지점이 아니라 노즐 두 개가 열린 순간에 죽인다(`boomctl waitopen`, `fault.sh slay-open`). 밸브가 닫힌 순간에 죽이면 열린 채 멈추는 경우를 볼 수 없기 때문이다. E8에 `hang` 변형(`fault.sh hang-open`: SIGSTOP 300 ms)을 추가해 watchdog을 따로 확인한다.
  - **E5 사전 점검:** 세 프로세스를 CPU 하나에 묶거나 게스트를 vCPU 1개로 띄우고 초당 16만 데이터그램(검출 32개씩)을 보내도, `det_rx`가 sporadic이든 FIFO 55든 텔레메트리는 100 Hz 그대로였다. 수신 경로가 짧고 실행기가 틱마다 받는 검출 수를 64개로 묶어 두기 때문으로 본다. E5는 원래 조건(초당 2만)대로 두 변형을 비행하고, 차이가 없으면 없다고 보고한다.
  - **자가진단 지표(§10.2):** STATUS의 카운터는 스케줄러가 시작한 뒤의 누적값이다. 평가기는 최댓값이 아니라 기록 구간 안의 증가분을 쓴다. 드라이버가 스스로 밸브를 닫은 횟수(`watchdog_trips`, `ctrl_gone_closes`)를 사건 단위로 센다.
  - **시험대 시계(§6.4, 0.5에서 대책을 바꿈):** PX4는 호스트의 `CLOCK_MONOTONIC`을 쓰고, 게스트는 부팅할 때 가상 타이머를 기준으로 자기 시계의 주파수를 정한다. WSL2에서는 `systemd-timesyncd`와 WSL 자체의 Windows 시계 동기화가 서로 반대 방향으로 커널 시계를 조정해 속도가 약 2 %까지 흔들렸다. 실제 시계 두 개 사이에서는 생기지 않는 일이라 시험대의 결함으로 보고, 비행 전에 `spoton.clockcheck`로 호스트 시계(500 ppm)와 게스트 시계(1000 ppm)를 검사한다. 통과하지 못하면 비행하지 않는다.
  - **그림:** `spoton.spraymap`이 한 run의 분사 띠를 세 모드별로 밭 사진 위에 그린다.
- 0.5 (2026-12-06): 시험대 시계와 M2 게이트. 0.4와 다르면 이 항목이 우선한다.
  - **시험대 시계(§6.4):** 호스트의 시간 서비스 설정은 건드리지 않고, 측정 경로에서 조정되는 시계를 없앴다.
    - PX4 SIH의 lockstep 루프는 `gettimeofday()` 대신 `CLOCK_MONOTONIC_RAW`로 페이싱한다(`third_party/px4/sih_realtime_pacing.patch`).
    - 게스트는 `-cpu host,+invtsc`로 띄운다. QEMU가 TSC 주파수를 게스트에 알려 주므로, 게스트가 부팅 때 가상 타이머로 재지 않는다. 재서 쓰면 그 순간 호스트 시계가 어긋난 만큼 게스트 시계가 고정으로 어긋난다.
    - recorder와 호스트 기준 스케줄러의 시각은 `CLOCK_MONOTONIC_RAW`다.
    - **비행 전 검사**(`spoton.clockcheck`): 게스트 시계의 속도를 호스트 raw 시계와 비교한다. 한도는 200 ppm이다(수정 발진기 두 개의 허용 오차를 100 ppm씩으로 본 값). 조정되는 호스트 시계는 얼마나 조정되는지 보고만 한다.
    - **비행 후 검사**(`evaluator.clock_quality`, `timing.clocks`): 기록에서 PX4 시뮬레이션 시계의 속도(한도 200 ppm)와 직선에서 벗어난 정도(한도 2 ms)를 잰다. 시뮬레이터가 멈췄다 가면 여기에 나온다. 스케줄러 시계는 같은 값을 보고만 한다(고장 실험에서는 데이터그램을 일부러 늦추므로 판정에 쓸 수 없다).
    - 둘 중 하나라도 실패한 run은 요약(`summary.md`)에 이름이 나온다.
    - 첫 비행(`const5` 한 번): 비행 전 검사를 통과했고, PX4 시계는 +0.2 ppm, 벗어남 0.38 ms였다. 스케줄러의 시계 맞춤(`clocksync.c`) 오차는 p95 0.39 ms였다(고치기 전 37–62 ms).
  - **M2 게이트의 엣지 일치(§11):** 합성 시나리오 대신 실제 비행 기록으로 잰다. 평가기의 `command_agreement()`가 `full` 모드의 계획된 엣지마다, 드라이버가 엣지를 찍은 시각의 추정 위치에 계획기와 같은 모델(밸브 지연, 낙하)을 적용해 착지 좌표를 계산하고 계획 좌표와 비교한다(`timing.full_cmd_vs_plan_cm`). 밸브 보호(`min_on`, `min_off`)로 일부러 옮긴 엣지는 따로 센다.
- 0.6 (2026-12-06): 시계 맞춤을 `TIMESYNC`로 바꾸고 지표를 보탰다. 0.5와 다르면 이 항목이 우선한다.
  - **찾은 것:** 실험을 처음 돌렸을 때 비행 후 검사가 두 비행을 걸러 냈다(PX4 시계가 직선에서 4.2–4.4 ms 벗어남). 그중 한 비행에서는 스케줄러의 시계 맞춤이 비행 대부분 동안 4 ms 치우쳐 있었다(`sched_clock_est_err_ms` 중앙값 −4.1 ms, `full_cmd_vs_plan_cm` 중앙값 2 cm). 그 실험은 버렸다.
    - 원인은 PX4 lockstep SITL에 있다. MAVLink 송신 스레드와 발행 스레드가 4 ms 시뮬레이션 스텝마다 순서를 다투므로, 메시지가 한 스텝 묵은 샘플을 싣고 나가는 일이 생긴다. 그런 메시지는 스탬프가 4 ms 이른 채로 제때 도착한다.
    - 정답 스트림에서 그런 메시지의 비율은 PX4를 띄울 때마다 달랐다: 5 %, 8 %, 11 %, 25 %, 29 %, 29 %, 31 %, 49 %, 91 %.
    - 샘플의 스탬프로 시계를 맞추면 그런 메시지만 오는 동안 바닥이 4 ms 올라간다. 0.3의 추정기(0.5 s 블록 4개)는 2 s 뒤에 그 바닥을 따라갔다. 평가기의 시계 지도와 비행 후 검사도 같은 스탬프를 썼다.
  - **고친 것(§4.1, §6.4):** 보내는 순간에 스탬프가 찍히는 `TIMESYNC`로 시계를 맞춘다.
    - bridge와 recorder가 `MAV_CMD_SET_MESSAGE_INTERVAL`로 20 Hz를 요청한다(`px4.rates_hz.TIMESYNC`). PX4가 스스로 보낸 것(`tc1 == 0`, 송신 컴포넌트 1)만 쓴다.
    - 추정기(`qnx/common/clocksync.c`)는 관측값을 두 종류로 받는다. `SENT`(`TIMESYNC`)만 시계 모형(바닥과 기울기)을 만든다. `SAMPLE`(위치 샘플의 스탬프)은 `SENT`가 2 s 넘게 끊겼을 때만 관측값이 되고, 기울기는 배우지 않는다. 묵은 샘플이 섞인 관측값에 기울기를 맞추면 묵은 구간 뒤의 새 샘플 하나가 드리프트처럼 보이기 때문이다(단위 테스트로 확인).
    - 기억을 0.5 s × 4에서 1 s × 64로 늘렸다. 링크가 한동안 느려도 바닥이 움직이지 않는다.
    - recorder는 `clock.csv`에 `sent` 열을 더해 `TIMESYNC` 쌍과 정답 스트림 쌍을 함께 적는다. 평가기의 시계 지도는 둘의 바닥을 쓴다.
    - 비행 후 검사에 조건을 더했다. 판정 구간에서 `TIMESYNC`가 초당 2개 이상 와야 한다(`clockcheck.px4_min_time_sync_hz`).
    - 확인 비행 네 번(`const3`, `const5`, `const7`, `step7to3`, 묵은 메시지 비율 8–49 %): 네 번 모두 검사를 통과했다. 스케줄러의 시계 맞춤 오차는 p95 0.14–0.19 ms였고, `full`의 명령은 계획 좌표에서 p95 0.17–0.43 cm, 최대 0.79 cm 안에 있었다.
  - **지표(§10.2):** `edge_err_on_est_cm`과 `edge_err_off_est_cm`을 더했다. 착지 모형을 정답 궤적이 아니라 기록된 추정 궤적, 곧 계획을 세운 좌표계에 적용한 값이다.
    - `edge_err`(정답 궤적)에는 PX4 추정값의 오차가 들어 있다. 일곱 비행에서 추정값은 진행 방향으로 정답보다 중앙값 1.5–3.5 cm 뒤에 있었고(시간으로 3.5–8.6 ms), 한 비행 안에서도 움직였다(5–95 % 범위의 폭 6–12 cm). 검출과 분사에 공통인 부분은 상쇄된다(0.3). 1 s 사이에 달라지는 양은 p95 3 cm였다.
    - 추정 궤적 기준 값에는 스케줄러와 밸브의 몫만 남는다. 확인 비행에서 p95는 3 m/s에서 3.1 cm, 5 m/s에서 5.5 cm, 7 m/s에서 7.5 cm였다. 가정한 밸브 지터(σ 5 ms)만으로 1.96·σ·v = 2.9, 4.9, 6.9 cm가 나온다.
    - 따라서 §10.3의 "E1 `|edge_err|` p95 5 cm 이하"는 가정한 plant에서 지터만으로 5 m/s에서 한도에 닿고 7 m/s에서 넘는다. 정답 궤적 기준으로는 3 m/s에서도 넘는다. 목표는 고치지 않고, 못 미친 것으로 보고한다.
    - `spoton.report`는 `summary.md`에 표 두 개를 더 쓴다. 하나는 E1 `full`의 오차를 네 단계(명령 대 계획, 추정 궤적 위의 착지, 정답 궤적 위의 착지, 띠 중심 대 잡초)로 나눈 표이고, 다른 하나는 §10.3의 목표마다 측정값과 달성 여부를 적은 표다.
    - E9에 "밸브 지터 없음" 경우를 더했다.
  - **기록 규칙:** 공개하는 수치는 한 커밋 위에서, 작업 트리가 깨끗한 상태로 비행한 run에서만 얻는다.
    - recorder는 트리가 깨끗하지 않으면 `run.yaml`의 커밋 해시에 `-dirty`를 붙인다. 실험이 스스로 쓰는 `experiments/summary/`는 이 판정에서 뺀다.
    - 실험이 만드는 밭(`data/fields/field_s02`, `field_s03`)의 `meta.yaml`과 `truth.json`을 저장소에 넣었다. 처음 돌린 실험이 이 파일들을 새로 만들면서 뒤따른 비행이 모두 `-dirty`로 기록됐기 때문이다.
  - **카메라(§4.9):** 모션 블러는 구현돼 있다(진행 방향 상자 필터, 속도 × 노출 2 ms). README의 "블러 없음"을 고쳤다.
- 0.7 (2026-12-06): 첫 실험이 찾은 결함 넷을 고쳤다. 0.3–0.6과 다르면 이 항목이 우선한다.
  - **첫 실험(커밋 `7a580bb`, E1–E3 18회):** 모두 시계 검사를 통과했다. `full`의 적중률은 3 m/s에서 0.97–1.00, 5 m/s에서 0.98–0.99, 7 m/s에서 0.92–0.96, 계단에서 0.86–1.00, 램프에서 0.94–0.98이었다. 놓친 잡초를 하나씩 따져 아래 넷을 찾았다. 첫째가 시험대의 결함이라 이 18회는 결과로 쓰지 않는다. 고친 커밋에서 전부 다시 비행한다.
  - **시험대: 정답의 좌표계가 둘이었다(§6.5).**
    - 정답(위도·경도)을 로컬 좌표로 바꾸는 프로세스는 둘이다. 인식은 그 자리에서 본 카메라 프레임을 그리고, recorder는 `truth.csv`를 적는다. 둘 다 처음 받은 `HOME_POSITION`에서 원점을 거꾸로 계산했다(0.3).
    - PX4의 첫 home(스탬프 0.04 s)은 추정기가 원점을 잡기(0.63 s) 전의 GPS 원시값이고, 그 뒤에 보내는 home은 값이 다르다. 두 프로세스가 서로 다른 home을 받아, 카메라의 좌표계와 평가기의 좌표계가 비행마다 다른 상수만큼 어긋났다. 확인한 15회에서 북쪽으로 −4.4…+2.5 cm, 동쪽으로 0…+4.3 cm였다.
    - 평가기는 그만큼 카메라가 보여 준 자리에서 벗어난 곳에서 잡초를 찾았다. 가장 나빴던 비행(`step3to7`, 72개 중 62개)이 북쪽으로 −4.4 cm였다.
    - recorder는 `GPS_GLOBAL_ORIGIN`을 `SET_MESSAGE_INTERVAL`로 요청하고 있었다. PX4는 이 메시지를 주기적으로 보내지 않는다(기록에 0개). 원점이 바뀔 때와 `MAV_CMD_REQUEST_MESSAGE`를 받았을 때만 보낸다.
    - 고친 것: `mavio.TeeLink`가 원점을 받을 때까지 1초마다 `MAV_CMD_REQUEST_MESSAGE`로 요청하고, `GPS_GLOBAL_ORIGIN`만 원점으로 쓴다. PX4는 물을 때마다 같은 값을 준다. 추정기가 원점을 잡기 전에 온 요청은 거절하고, 원점을 잡으면 한 번 보낸다. 비행 중에 다른 원점이 오면 세기만 한다(`recorder.json`의 `origin_changes`).
    - 비행 후 검사 `truth_frame`을 더했다(§6.5, 설정 `framecheck`). 실패한 비행은 시계 검사에 실패한 비행과 똑같이 버리고 다시 비행한다(§10.1). `summary.md`는 두 좌표계가 가장 크게 어긋난 값을 한 문장으로 적는다.
  - **계획기: 끝난 창이 다음다음 레인의 잡초를 삼켰다(§7.1의 5, §7.2).**
    - 끝난(DONE) 창은 같은 잡초를 다시 보고받았을 때 밸브를 또 열지 않으려고 남겨 둔다. 표가 찰 때까지 지우지 않았고, 진행 방향이 같은 보고가 `gap_merge_m` 안에 들어오면 "이미 뿌림"으로 보았다.
    - 첫째 레인과 셋째 레인은 방향이 같고 진행 방향 좌표(북쪽 좌표)도 같은 구간을 지난다. 셋째 레인의 잡초가 첫째 레인에서 같은 노즐이 뿌린 구간과 겹치면 창을 받지 못했다. 첫 실험의 `E1-const3-s3`에서 셋째 레인의 잡초 58이 두 번 검출되고도 뿌려지지 않았다(첫째 레인 잡초 23의 창 26.90–27.20 m와 겹침).
    - 고친 것: 끝난 창은 진행 방향이 `heading_tol_deg` 넘게 달라지는 틱에 지운다. "이미 뿌림"은 끝난 창이 잡초 자체 `[c·u − r, c·u + r]`를 덮을 때만이다.
  - **계획기: 여유가 옆으로는 없었다(§7.1의 3).** 띠가 잡초 원에 닿는 노즐에만 창을 만들었다. 옆 띠에서 `margin_m` 안에서 끝나는 잡초는 그 띠의 노즐을 받지 못해, 추정값이 옆으로 몇 cm 틀리면 가장자리가 말랐다. 노즐을 고를 때도 `r + margin_m`을 쓴다. 평가기의 목표 마스크(`target_mask`)도 같은 규칙으로 바꿨다.
  - **밭: 패스 사이에 겹침이 없었다(§10.1, §14).**
    - 레인 간격이 붐 폭과 같은 2.0 m라 이웃한 패스의 띠가 맞닿기만 했다. 추정값은 두 패스 사이에 옆으로 움직인다. 첫 실험의 `E1-const3-s1`에서 잡초 26 위의 두 띠가 4 cm 벌어졌다(가장자리 −1.01 m와 −0.97 m).
    - 밭의 폭을 5.7 m로 줄였다(`field.e_range_m: [-2.85, 2.85]`). 레인은 1.9 m 간격이고 이웃한 패스가 10 cm 겹친다. 바깥 노즐은 밭 가장자리를 5 cm 넘는다. 겹친 곳의 잡초는 두 번 뿌려진다.
    - 작물 줄은 밭 가운데에 맞춰 놓는다(전과 같은 12줄). 실험에 쓰는 밭 셋을 새 폭으로 다시 만들었다: 잡초 69, 62, 55개.
  - **확인 비행(커밋 `8d8254a`, seed 1로 E1 세 번과 E2 두 번):**
    - 다섯 번 모두 두 검사를 통과했다. 두 좌표계의 차이는 북쪽으로 0.15 cm, 동쪽으로 0.68 cm 안이었다(한도 1.5 cm).
    - `full`의 적중: `const3` 69/69, `const5` 69/69, `const7` 67/69, `step7to3` 68/69, `step3to7` 69/69. 같은 seed의 첫 실험은 71/72, 71/72, 69/72, 71/72, 62/72였다(밭이 달라 잡초 수가 다르다).
    - 같은 비행에서 `time`은 0.93, 0.96, 0.86, 0.61, 0.83이었고 `distance`는 0.13, 0.41, 0.09, 0.07, 0.10이었다.
    - 놓친 셋(잡초 둘)은 모두 7 m/s 구간에 있고, 가정한 밸브 지터가 주된 몫이었다. 닫는 엣지가 11.9 ms(2.4σ) 일렀던 경우와 여는 엣지가 8.6 ms(1.7σ) 늦었던 경우다. 7 m/s에서 지터 1σ는 3.5 cm이고 창의 여유는 5 cm다. 평가기는 지터를 seed와 노즐, 그 노즐의 몇 번째 분사인지로 뽑으므로, 같은 밭을 나는 비행에서는 같은 잡초가 대체로 같은 지터를 받는다.
    - 여유를 속도에 따라 늘리는 것(밸브의 시간 오차만큼 일찍 열고 늦게 닫기)은 넣지 않았다. 분사량이 늘고, 평가기에 넣은 지터 값에 계획기를 맞추는 일이 되기 때문이다. 결과는 그대로 보고한다.
  - **추정값의 오차를 한 좌표계에서 다시 쟀다(0.6의 수치를 대신한다).** 확인 비행 다섯 번에서 PX4 추정값은 진행 방향으로 정답보다 중앙값 0.9–5.1 cm 뒤에 있었고(시간으로 3.1–8.3 ms), 한 비행 안의 5–95 % 범위의 폭은 6.9–8.7 cm였다. 1 s 사이에 달라지는 양은 p95 2.9–3.2 cm였다. 옆으로는 레인 평균이 −1.1…+1.5 cm, 5–95 % 폭이 5.3–6.6 cm, 1 s 사이의 변화가 p95 2.3–2.8 cm였다.
  - **그림:** `spoton.sprayanim`이 한 구간을 지나는 기체와 세 모드의 분사 띠를 GIF로 그린다. 띠는 평가기가 지표를 계산하는 바로 그 구간(밸브 지연과 지터, 낙하 모형 적용)이다.
- 0.8 (2026-12-06): 전체 재비행의 결과와, 결과를 읽으면서 정한 것이다. 0.3–0.7과 다르면 이 항목이 우선한다.
  - **전체 재비행(커밋 `49fb382`, 깨끗한 작업 트리):** core 18회(E1–E3)와 고장 실험 36회(E4–E8, E10)를 비행하고 E9를 다시 평가했다.
    - 54회 모두 시험대 검사 둘(시계, 정답 좌표계)을 통과했다. 검사에 실패해 버리고 다시 비행한 기록은 0개다.
    - `full`은 core의 잡초 1,116개 가운데 1,104개(98.9 %)를 맞혔다. `time`은 878개(78.7 %), `distance`는 276개(24.7 %)였다.
    - §10.3의 목표 일곱 가운데 여섯을 달성했다. 못 미친 것은 E1의 엣지 오차다(p95 7.06, 8.21, 9.79 cm, 목표 5 cm). 0.6에서 따져 본 대로이고, 목표는 고치지 않았다.
    - §7.3의 가설과 다른 점: 5 m/s에서 세 모드가 비슷하지 않았다. `distance`는 53.0 %였다(`full` 100.0 %, `time` 93.6 %). 엣지가 중앙값 10 cm쯤 늦었고 창의 여유는 5 cm다. 그 10 cm 가운데 7 cm쯤은 마지막 샘플 위치를 현재까지 옮기지 않아서이고(샘플의 나이), 3–4 cm는 기체가 명령한 5.0 m/s가 아니라 5.2 m/s로 날았기 때문이다. 3·7 m/s와 속도가 변하는 구간의 가설은 측정과 맞았다.
    - 표와 그림은 `experiments/summary/`에, 해석은 `docs/progress/M5.md`에 있다.
  - **결과 없이 끝난 비행(§10.1):** core의 `E1-const5-s2` 첫 비행에서 PX4 SIH가 이륙 뒤 호버 중에 시뮬레이션 시간을 더 진행하지 않았다. 텔레메트리가 끊겨 스케줄러는 `TEL_STALE`로 밸브를 닫고 있었고, 분사 구간에 들어가기 전이라 결과 파일이 없다. 스위트는 이 비행을 실패로 보고했고, 같은 조건을 다시 비행했다(62/62). 기록은 저장소 밖(`experiments/runs_dev/failed/`)에 두었다. PX4 안의 원인은 확인하지 못했다.
  - **띠 중심 오차를 읽는 법(§10.2):**
    - 노즐은 자기 띠 옆에서 `margin_m` 안에 끝나는 잡초에도 열린다(0.7). 이렇게 생긴 띠가 밸브 보호(§7.2: 최소 꺼짐 시간 전에 다시 열어야 하면 창을 합친다)로 같은 노즐의 이웃 창과 붙으면, 띠는 그 아래 잡초보다 훨씬 길어지고 띠의 중심은 잡초의 중심에서 벗어난다.
    - 이 띠들 때문에 `center_err`의 p95가 타이밍 오차 없이도 커진다. `E3-ramp3to7-s3`은 55개를 모두 맞혔는데 `full`의 p95가 13.79 cm였다(그런 띠가 60개 가운데 4개). 세 모드의 창이 같으므로 모드 사이의 비교에는 영향이 없다.
    - 평가기는 고치지 않았다. `summary.md`의 범례에 이 점을 적었고, README의 모드 표에는 이 열을 싣지 않는다.
  - **`unplanned_spray_m`을 읽는 법(§10.2):** 고장이 없는 비행에서도 5 m/s에서 0.5–2.1 m가 나온다. 밸브 보호로 합쳐진 두 창 사이의 땅, 옆 띠에서 여유 안에 끝나는 잡초 때문에 열린 이웃 노즐의 띠, 가장자리 오차다. 고장 실험의 값은 이 바탕 위에서 읽는다.
  - **가속 구간(§7.2):** `full`은 밸브가 열리고 약이 떨어지는 동안(가정한 값으로 0.18 s) 속도가 그대로라고 본다. 첫 실험을 분석할 때는 이 오차를 2 cm 안팎으로 계산하고 넘어갔다(`docs/progress/M5.md`). 재비행에서 3→7 m/s로 가속하는 중에 뿌린 잡초 둘(`E2-step3to7-s2`의 26과 45)을 따져 보니 3.1 cm와 4.1 cm였다. 가속도 항은 넣지 않았고, README의 한계에 적었다.
  - **놓친 잡초(§10.3):** core에서 `full`이 놓친 12개 가운데 11개는 가정한 밸브 지터가 가장 큰 몫이었고(그 엣지의 지터 7.4–12.4 ms, 땅 위에서 5.6–9.6 cm, 창의 여유 5 cm), 10개는 7 m/s가 넘는 속도에서 뿌린 잡초였다. 여유를 속도에 따라 늘리지 않는다는 0.7의 결정은 그대로다.
  - **속도(§10.1):** 프로파일의 속도는 명령값이다. 밭 안에서 실제 속도의 중앙값은 `const3` 3.08, `const5` 5.16–5.22, `const7` 7.33–7.35 m/s였다. 지표는 실제 궤적으로 계산하므로 달라지는 것은 없고, README에 이 사실을 적었다.
  - **고장 실험에서 확인한 것(§8, §10.1):**
    - E4: 설계(실행기 우선순위 60)는 부하 아래에서 186개를 모두 맞혔고, 비교군(12)은 5개를 맞혔다. 비교군의 세 번 가운데 두 번은 watchdog이 55.0 ms와 58.0 ms의 침묵 뒤에 밸브를 닫았다.
    - E5: 설계와 비교군 모두 186개를 맞혔고 버린 검출이 없었다. **sporadic 예산의 효과는 측정되지 않았다.** §8의 6번(검출 폭주)에 적은 "텔레메트리 경로는 영향 없음"은 이 조건에서 두 설정 모두에 해당한다. README의 스레드 표에 그렇게 적었다.
    - E6: 다섯 번 모두 재시작한 드라이버가 남은 밸브를 닫았고 스케줄러가 계획대로 다시 열었다. 창을 넘겨 열린 밸브는 없다. 그 순간 붐 아래에 있던 잡초 하나를 매번 놓쳤다(닫았다 다시 여는 동안 가정한 밸브에서 분사가 20 ms쯤 늦어졌다).
    - E7 `stop`: 69개 가운데 45개를 맞혔다. 나머지는 검출기가 죽은 뒤에야 붐이 닿는 자리에 있었다.
    - E7 `blanket`: 69개를 모두 맞혔고 1.92 L를 썼다(고장이 없으면 0.083 L). **스케줄러는 밭의 끝을 모르므로 run-in과 run-out에서도 뿌렸다.** §8의 2번에 이 한계를 더한다: `blanket`은 속도만 보고 연다.
    - E8 `kill`: 드라이버가 연결 종료를 보고 바로 닫았다(창 밖 분사 0 ms). 죽은 스케줄러의 계획에 있던 잡초 넷을 놓쳤다(0.4에 적은 한계).
    - E8 `hang`: watchdog이 50.1–59.0 ms의 침묵 뒤에 닫았다(한도 60 ms). 잡초 셋을 놓쳤다.
    - E10: `TEL_STALE`가 200–300 ms 걸렸다 풀렸다. 그 구간에 열린 밸브도 창도 없어서, 닫는 동작과 놓침은 관찰되지 않았다. 이 실험은 failsafe가 걸리는 것만 보여 준다.
    - 불변식 위반은 54회에서 0건이다.
  - **인식 지표(§10.2):** `det_recall`은 한 번이라도 보고된 잡초의 비율이다. 48회에서 1.00이었고, 검출기를 죽인 E7의 여섯 번은 0.68–0.72다.
    - 카메라가 보는 폭(3.2 m)이 붐(2.0 m)보다 넓어 옆 레인의 잡초도 보고된다. 그래서 E7에서는 "보고된 적이 있는 잡초"가 "뿌릴 수 있었던 잡초"보다 많다.
    - 인식 프로세스는 `det.csv`를 15프레임마다 내려쓴다. 강제 종료된 비행에서는 마지막 0.5 s의 검출이 파일에 없을 수 있다(스케줄러는 받았다).
  - **자가진단 값 `overruns`(§10.2, §10.4):** 시험대의 게스트는 호스트가 가상 CPU를 멈출 수 있는 가상 머신이라, 이 값에는 그 멈춤이 섞인다. `summary.md`의 범례에 "운영체제의 측정값이 아니다"라고 적었다. README의 본문에서는 이 값을 쓰지 않는다.
  - **run 하나에 걸리는 시간(§10.1):** 준비와 평가를 합쳐 2–3분이다(core 18회 약 44분, 고장 36회 약 83분).
  - **문서:** README의 Results를 이 재비행의 `summary.md`에서 옮겼다. 영상 대본(`docs/video/script.md`)과 `docs/devpost.md`의 수치도 같은 출처다.
- 0.9 (2026-12-06): README대로 새로 복제해서 따라 해 본 점검이 찾은 것이다. 0.3–0.8과 다르면 이 항목이 우선한다.
  - **README 경로의 결함 둘(커밋 `3038135`):**
    - `scripts/px4_build.sh`를 저장소의 venv가 켜진 셸에서 돌리면 CMake가 그 venv의 Python을 골랐다. 거기에는 PX4 빌드 패키지가 없어 설정이 실패했고, PX4의 Makefile이 빌드 디렉터리를 지웠다. 스크립트가 `VIRTUAL_ENV`를 PX4 전용 venv로 바꾸고 `CONDA_PREFIX`, `PYTHONPATH`, `PYTHONHOME`을 지운다.
    - `qnxsdp-env.sh`는 `PYTHONPATH`를 지운다. README의 QNX 빌드 줄을 서브셸로 바꿨다.
  - **시험대: 시뮬레이션 시계가 한 번에 뒤처졌다(§6.4).**
    - PX4의 시뮬레이션 루프는 기동 뒤 10 s 안에 수십 ms씩 붙잡히는 일이 있다. 0.5의 페이싱 패치는 50 ms 넘게 밀리면 따라잡지 않고 그 자리에서 시간선을 새로 시작했다. 그러면 시뮬레이션 시계는 밀린 만큼 실제 시간보다 뒤처진 채로 간다.
    - 새 빌드 디렉터리(파라미터 파일 없음)의 첫 기동에서 50 ms를 넘는 일이 잦았다. 호스트 기준 스케줄러로 한 레인(잡초 30개)을 비행해 보니, 파라미터 파일을 치운 세 번은 계단이 47–53 ms였고 `full`이 4, 2, 2개를 맞혔다. 파일을 둔 비행은 계단 없이 30개를 맞혔다.
    - 브리지는 한 방향 스탬프의 바닥으로 시계를 맞추므로(§6.4) 이 계단을 느려진 링크로 본다.
    - 점검의 데모 비행(PX4 첫 기동, QNX 게스트)에서 시계가 기록 5 s 지점에 57 ms 뒤처졌고, 스케줄러의 오프셋은 66 s 동안 57 ms 틀렸다. 그동안 뿌린 첫째 레인과 둘째 레인의 3분의 2는 28 cm쯤 일찍 떨어졌다. `full`은 69개 가운데 29개를 맞혔다.
    - 비행 후 검사(0.5)는 첫 엣지 10 s 전부터만 보았기 때문에 이 비행을 통과시켰다.
  - **고친 것(커밋 `41428c9`):**
    - 페이싱 패치: 늦게 끝난 스텝 뒤에는 기한을 따라잡을 때까지 쉬지 않고 스텝을 돈다. 시간선을 새로 시작하는 것은 기동 때와 1 s 넘게 밀렸을 때뿐이다.
    - 비행 후 검사의 구간: 첫 엣지 66 s 전(브리지가 기억하는 65 s와 한 블록)부터 마지막 엣지까지다. 기록의 첫 `TIMESYNC`가 그보다 늦으면 거기서부터다. 브리지의 추정기도 `TIMESYNC`가 없다가 처음 오면 새로 시작하기 때문이다.
    - 온전한 블록만 판정하고, 마지막 엣지가 든 블록의 다음 블록까지 본다(블록 안에서 생긴 계단은 다음 블록에서 드러난다). 구간 끝의 블록 조각에는 한 스텝 묵은 스탬프(0.6)만 들어 있을 수 있다. 구간을 넓히고 54회 기록을 다시 재 보니 세 기록에서 그 조각이 4 ms 높게 나왔다.
    - 확인: 파라미터 파일을 치운 비행 세 번에서 루프가 58, 28, 52 ms 붙잡혔다가 따라잡았다. 계단은 없었고 `full`은 세 번 모두 30개를 맞혔다. 스케줄러의 오프셋 오차는 중앙값 0.02–0.10 ms였다.
  - **54회 기록(0.8):** 비행은 다시 하지 않았다. 고친 평가기로 다시 평가했다.
    - 54회 모두 넓힌 검사를 통과했다. PX4 시계의 속도는 −0.6…+0.5 ppm, 직선에서 벗어난 값은 최대 0.38 ms였다(0.8에서 10 s 구간으로 잰 값은 −2…+1 ppm, 0.51 ms).
    - `timing.clocks` 밖의 값은 54회에서 하나도 달라지지 않았다. `summary.md`에서 바뀐 것은 시계 문장 한 줄이다.
    - 바뀐 페이싱 분기(50 ms 넘게 밀린 경우)는 54회의 판정 구간에서 실행되지 않았다. 실행됐다면 46 ms 이상의 계단이 남는다.
  - **남는 한계:** recorder는 relay보다 조금 늦게 뜬다. 브리지가 첫 `TIMESYNC`를 받은 뒤 recorder가 뜨기 전에 생긴 계단은 기록에 없어서 검사가 보지 못한다. 그런 경우는 `timing.sched_clock_est_err_ms`(스케줄러의 추정과 recorder의 시계 지도의 차이)에 나타난다.
- 0.10 (2026-12-06): M6(영상과 제출 준비)에서 정한 것이다.
  - **영상 문서(§13.2):** `docs/video/script.md`(장면 표와 내레이션, 수치의 출처)와 `docs/video/shots.md`(장면별 화면 배치, 명령, 화면에서 읽혀야 하는 것, 초)로 나눴다.
  - **촬영용 스크립트:**
    - `scripts/demo_scene_run.sh`: 속도 계단 비행(`step7to3`)을 Rerun 뷰어에 띄운다.
    - `scripts/demo_scene_faults.sh`: 5 m/s 비행 한 번에 고장 셋을 레인마다 하나씩 넣고, 끝에 그 비행 동안 게스트에 찍힌 로그를 보여 준다.
    - `scripts/demo_scene_guest.sh`: 게스트의 스레드 목록과 `/dev/boom/events`의 엣지 스트림을 옆 터미널에 띄운다.
    - 이 비행들의 기록은 `experiments/runs_video/`에 쌓인다(git 제외). 결과가 아니다.
  - **고장 장면의 내용이 §13.2의 표와 다르다.**
    - 스케줄러 강제 종료, 밸브 드라이버 강제 종료, 검출기 정지, 권한 표(`scripts/qnx_perms_demo.sh`)의 네 클립이다.
    - 두 강제 종료는 `slay` 대신 노즐 둘이 열린 순간에 죽이는 `fault.sh slay-open`을 쓴다. 약이 나가는 중에 죽어야 드라이버가 밸브를 닫는 것이 화면에 보인다.
    - `cpuhog` 클립은 넣지 않았다. 아무것도 달라지지 않는 화면은 보여 줄 것이 없다. E4의 결과는 결과 장면의 내레이션이 말한다.
  - **엣지 스트림의 ssh 연결에는 pty를 붙인다(`ssh -tt`).** pty가 없으면 Ctrl-C로 연결을 끊어도 게스트의 `boomctl events`가 다음 엣지가 올 때까지 남는다.
  - **장면 스크립트의 시험:** 뷰어 없이(`--rerun save`) 고장 장면을 두 번, 속도 계단 장면을 한 번 돌렸다. `shots.md`의 시각과 터미널 출력은 그 비행에서 옮겼다. 뷰어 연결(`--rerun connect`)은 뷰어 자리에 수신기(`rerun --save`)를 두고 한 레인 비행으로 확인했다. 뷰어 창을 띄운 촬영은 사용자가 한다.
- 0.11 (2026-12-06): 저장된 Rerun 기록을 검증하다가 찾은 것이다. 0.8과 다르면 이 항목이 우선한다.
  - **인식 프로세스의 종료(§4.10):** `perception.py`에는 SIGTERM 처리기가 없어서, 비행이 끝나고 runner가 보내는 SIGTERM에 그 자리에서 죽었다. 그래서 `camera.rrd`가 끝맺음(footer) 없이 끝났다. `rerun rrd verify`가 `Missing RRD footer`로 실패했다(뷰어는 그런 파일도 연다). 이제 SIGTERM이나 SIGINT를 받으면 루프를 끝내고 `det.csv`를 닫은 뒤 정상 종료한다. `recorder.py`와 같은 방식이다. 고친 뒤의 시험 비행 두 번에서 `recorder.rrd`와 `camera.rrd`가 모두 검증을 통과했다. `tests/test_perception_stop.py`가 이 종료를 지킨다.
  - **검출기 고장 주입(§10.1):** `fault.sh perception-kill`은 SIGKILL을 보낸다. 전에는 SIGTERM이었는데, 처리기가 없어 그 자리에서 죽었으므로 고장의 내용은 E7을 비행했을 때와 같다. 죽은 검출기의 `camera.rrd`에는 끝맺음이 없다.
  - **E7의 `det.csv`는 끝이 잘렸다. 0.8에 적은 E7의 `det_recall`은 하한이다.**
    - 원인: 인식 프로세스는 `det.csv`의 행을 15프레임(0.5 s)마다 파일로 내렸다. 죽는 순간 버퍼에 남아 있던 행은 사라졌다.
    - 확인한 방법: 스케줄러가 받은 검출 수(STATUS `det_rx`의 증가분)와 `det.csv`의 행 수를 결과 비행 54회에서 비교했다.
      - E5(검출을 일부러 쏟아부은 6회)와 E7을 뺀 42회 가운데 41회는 같았다.
      - 나머지 한 번(E8 `kill`)은 1만큼 달랐다. 스케줄러가 다시 시작하면 카운터도 0부터 다시 세므로, 죽고 살아나는 사이의 검출은 이 비교로 셀 수 없다.
      - E7은 여섯 번 가운데 다섯 번에서 `det.csv`가 1–4행 적었다(모두 17행).
    - 영향: 0.8의 "E7의 여섯 번은 0.68–0.72"는 `det.csv`에 남은 행으로 센 값이다.
      - `stop` 세 번 가운데 두 번에서, 계획으로 뿌려 맞힌 잡초 1개(21번)와 3개(8, 21, 47번)의 행이 `det.csv`에 없다. 이 잡초를 더하면 세 번 모두 69개 가운데 50개(0.72)다.
      - `blanket` 세 번은 4행씩 적다. 어느 잡초의 행인지는 알 수 없다(전부 뿌리므로 명중으로 가려낼 수 없다).
      - 명중률, 분사량, 엣지 오차는 엣지 기록과 정답으로 계산하므로 달라지지 않는다.
    - 수정: 한 프레임의 검출을 보내기 전에 그 행을 파일로 내린다. 게스트가 받은 검출은 `det.csv`에 있다. 고친 뒤에 검출기를 죽인 시험 비행 세 번에서 행 수와 `det_rx` 증가분이 같았다(46, 30, 53).
    - 결과 비행 54회는 다시 날지 않았다. E7 다섯 번의 `det.csv`는 잘린 채로 둔다.
  - **뷰어 없이 `--rerun connect`로 비행하면** 끝날 때 recorder와 perception이 차례로 5초씩 연결을 기다린다. 재 보니 `--rerun save` 비행보다 10초 길었다(82초, 72초). 전에는 perception이 기다리지 않고 죽었다.
- 0.12 (2026-12-06): 뷰어 창을 띄운 촬영 구성을 시험하고 정한 것이다. 0.10과 다르면 이 항목이 우선한다.
  - **뷰어 창(0.10에서 사용자에게 남겼던 것):** 이 PC의 WSL(WSLg)에서 `rerun` 창이 뜨고, `scripts/demo_scene_run.sh`의 비행이 그 창에 실시간으로 보인다. 뷰어를 띄운 비행 두 번이 시험대 검사 둘을 통과했다(`full` 68/69, 68/69. 결과가 아니다). 화면은 뷰어가 스스로 저장한 자기 창의 그림으로 확인했다.
  - **뷰어는 CPU로 그린다.** WSL 안에는 뷰어가 쓸 수 있는 GPU 어댑터가 없어 소프트웨어 래스터라이저(llvmpipe)가 잡힌다. 환경 변수만 바꿔 본 다른 백엔드(`WGPU_BACKEND=gl`)로는 뷰어가 뜨지 않았다. 패키지 설치는 하지 않았다.
  - **뷰어를 그냥 띄우면 게스트의 가상 CPU가 밀린다.** 스케줄러의 자가진단 카운터로 본 것이다(§10.2. 운영체제의 측정값이 아니다). 같은 프로파일(`step7to3`)의 비행에서 늦게 시작한 틱(`overruns`)은 뷰어가 없을 때 14, 뷰어를 그냥 띄웠을 때 7103, 뷰어를 코어 넷에 묶었을 때(`taskset -c 0-3 rerun`) 385였다. 그냥 띄운 비행에서는 실행한 틱 수도 10 % 적었다(11.8만. 다른 두 번은 13.1만과 13.2만).
  - **정한 것:** `docs/video/shots.md`는 뷰어를 `taskset -c 0-3 rerun &`로 띄우게 한다. 상태 패널의 카운터는 게스트 프로세스를 시작한 때부터 센다는 것도 적었다.
  - **E3의 반복 비행(README):** 새 clone 점검이 E3 세 비행을 세 번 다시 날았다(커밋 `3038135`, `53eee1c`, `8d25f8c`). 세 번 모두 `full`이 186개 가운데 185개를 맞혔다(결과의 비행은 186개). 놓친 잡초는 뒤의 두 번에서 44번과 36번이다. 첫 번째의 기록은 남아 있지 않다. README의 문단을 이 사실에 맞췄다.
    - 잡초 44는 결과의 비행에서도 같은 지터(여는 엣지 +11.8 ms)를 받았고 95.4 %가 덮였다. 점검의 비행에서는 88.1 %였다.
    - 잡초 36은 결과의 비행에서 다른 지터를 받았다(닫는 엣지 −2.9 ms, 점검의 비행에서는 −12.4 ms). 평가기는 지터를 노즐마다 분사 순서대로 뽑는데(0.7), 그 노즐이 이 잡초 전에 뿌린 횟수가 결과의 비행에서 19번, 점검의 비행에서 18번이었다. 0.7에 적은 "같은 잡초가 대체로 같은 지터를 받는다"의 예외다.
- 0.13 (2026-12-06): 영상을 만들면서 찾은 것과 정한 것이다. 0.10, 0.12와 다르면 이 항목이 우선한다.
  - **실시간 화면의 밭 그림에서는 분사 띠가 2픽셀쯤이다(§4.11).** 밭 그림은 밭 전체가 한 화면에 들어오도록 맞춰진다. 폭 1,600픽셀의 뷰어 창에서 1 m가 14픽셀쯤이었고, 한 모드의 띠는 폭이 0.14 m다. 초록 띠가 잡초 위에 있는지를 그 화면에서는 읽을 수 없다. 밭 그림은 기체를 따라가지 않는다.
  - **정한 것:** `docs/video/shots.md`에 비행이 시작된 뒤 밭 그림을 손으로 확대하라고 적었다. 밭 그림이 기체를 따라가게 하는 것은 `host/spoton/viz.py`와 `recorder.py`의 수정이다. 제출 전의 코드 수정이라 하지 않았다.
  - **재생 영상(§13.2의 "촬영: OBS"와 다르다):** 에이전트는 사용자의 바탕화면을 녹화하지 않는다. 대신 장면 스크립트로 비행 둘을 기록하고(`--rerun save`), 화면 없는 뷰어로 재생한 화면에 같은 비행의 게스트 터미널 출력을 시각에 맞춰 붙여 2:50짜리 영상을 만들었다.
    - 영상과 만든 도구는 저장소 밖에 있다. 실시간 화면 녹화가 아니고, 영상 안에 그렇게 적었다.
    - 밭 그림이 기체를 따라가는 화면은 그 도구가 기록에 좌표계 하나를 덧붙여 만들었다. 저장소의 코드는 그대로다.
    - 이 영상을 쓸지, `shots.md`대로 새로 찍을지는 사용자가 정한다. 자세한 것은 `docs/progress/M6.md`의 "재생 영상"에 있다.
- 0.14 (2026-12-08): 컨베이어 분류기 장면을 더했다(사용자가 준 제안서의 안 A, `docs/SORTER.md`). "코어 하나, 장면 둘"이다.
  - **QNX 코드는 그대로다.** 장면은 게스트의 `spoton.conf`로 고른다(`scripts/qnx_scene.sh drone|sorter`). runner는 게스트의 설정이 고른 장면의 설정과 다르면 비행하지 않는다(`runner.check_guest_conf`, `qnx_ctl.sh conf`).
  - **설정:** `config/sorter.yaml`은 `extends: spoton.yaml`로 시작한다. 이름을 적은 최상위 절은 드론의 것을 통째로 바꾸고, 적지 않은 절(`network`, `px4`, `sched` 등)은 드론의 것을 쓴다. 새 키는 `scene.name`, `scene.truth`, `scene.labels`, `run.field_prefix`다.
  - **벨트 시뮬레이터(`host/spoton/beltsim.py`)가 PX4 자리에 선다.** 같은 포트에서 같은 MAVLink 메시지를 보낸다: 엔코더 값(`LOCAL_POSITION_NED`), yaw 0, 떠날 때 찍는 `TIMESYNC`. 정답은 `ODOMETRY`(MOCAP)로 보낸다. `HIL_STATE_QUATERNION`의 1e-7도(약 1 cm)는 지름 5–9 cm 물체에 거칠다.
  - **찾아서 고친 것:** 시뮬레이터 루프가 엔코더 창(10 ms)보다 늦게 돌면 엔코더가 속도 0을 냈다. 플래너는 이를 벨트 정지로 보고 열린 창을 닫았다(개발용 비행에서 full 27/40). 창 시작 이전의 마지막 읽기를 남기도록 고쳤다(`tests/test_sorter.py`).
  - **제안서와 다르게 정한 값(모두 가정):** `belt.run_in_m` 3.0. 3 m/s에 닿기 전에 카메라가 첫 물체를 보면 S1이 정속 시험이 아니다. `drift_tau_s` 0.001. 제안서의 0.015는 공기 펄스가 몇 cm 나는 시간으로는 길다. 비교할 공개 수치는 `docs/SORTER.md`에 있다.
  - **평가:** `target_mask`의 허용 거리를 `plant.off_target_tol_m`에서 읽는다(없으면 드론의 0.10 m). bank 지표에 `open_s`(밸브가 열린 시간의 합)와 `crops`(작물·양품 수)를 더했다. 보고서는 분류기의 비행을 분류기의 말(배출한 불량, 맞은 양품)로 요약한다. 호스트 검출기가 보고하지 않은 불량은 모든 모드에서 놓친 것으로 세고, 그런 run을 요약에 적는다(개발용 비행 한 번에서 호스트가 1.1 s 멈춰 35개 중 6개를 놓쳤다). recorder의 작업 트리 검사에서 `experiments/summary_sorter/`를 뺀다(`experiments/summary/`와 같은 이유).
  - **실험 S1–S4와 목표는 QNX에서 돌리기 전에 `docs/SORTER.md`에 적었다.**
  - **드론의 밸브 지연(60/40 ms):** 공개 자료의 노즐 밸브(TeeJet DynaJet HF 6–12 ms, 솔레노이드 작동 21.5 ms)보다 길다. 공개한 결과가 모두 이 값 위에 있어서 값은 그대로 두고, README에 보수적인 가정이라고 출처와 함께 적는다(사용자에게 보고한 A안). 값을 바꾸고 다시 돌리는 B안은 시간이 남으면 따로 한다.
- 0.15 (2026-12-09): 제안서의 나머지(README 재구성, codelab, 분류기의 QNX 실험)다. 0.14와 다르면 이 항목이 우선한다.
  - **README를 나눴다(§13.1을 바꾼다).** 위쪽 8 KB 안에 소개, 그림 하나, 두 장면의 표, *Why QNX*, QNX 증거 표, 결과 요약 표 하나, 실행 명령을 둔다. 증거 표에는 "열어 볼 파일: 함수"와 "영상 시각" 열이 있다. 자세한 결과와 해석은 `docs/RESULTS.md`, 시계 이야기는 `docs/CLOCKS.md`, 원래의 증거 표는 `docs/QNX_EVIDENCE.md`로 옮겼다. 지운 내용은 없다.
    - 제목: "SpotOn: distance-domain actuation on QNX — spot spraying drone and conveyor sorter". Devpost는 제목이 60자까지라 앞부분(40자)만 쓴다.
    - "해커톤 기간에 만들었다"는 문장: 모든 커밋이 2026-12-05 이후다.
    - *Why QNX*에는 QNX 구조에서 나오는 보장만 쓴다(드라이버의 close 처리기, 우선순위, SLM의 부분 재시작, 최소 권한). 성능 수치와 다른 운영체제와의 비교는 쓰지 않는다(§13.4).
    - 영상 시각은 저장소 밖의 2:50 재생 영상(0.13) 기준이다. 영상을 다시 만들면 고친다.
  - **Devpost(§13.3을 바꾼다):** 제목은 "SpotOn: distance-domain actuation on QNX", Built with에 `conveyor`, `real-time`을 더했다. 설명(`docs/devpost.md`)에 분류기 장면, *Why QNX*, codelab 링크를 넣었다. 드론의 목표는 "7개 중 6개 달성, 남은 하나는 가정한 밸브 지터 때문에 구조적으로 닿을 수 없다"로 요약한다.
  - **밸브 지연의 출처(0.14의 A안):** README의 *Assumptions*에 TeeJet DynaJet HF 데이터시트(DS116280-12, 6–12 ms)와 Rahimi Azghadi et al. 2025(*Computers and Electronics in Agriculture* 235, 110365, 솔레노이드 작동 21.53 ms, 표준편차 1.70 ms)를 적었다. 60/40 ms는 이보다 느린, 보수적인 가정이다.
  - **codelab(`codelab/`):** `/dev/valve` 하나를 만드는 리소스 매니저(`valve.c`, 169줄)와 클라이언트(`valvectl.c`), `README.md`. 단계는 `resmgr_attach`, `io_write`/`io_read`, 커스텀 `devctl`, `io_close_ocb`의 fail-safe, 권한이다.
    - `<sys/iofunc.h>`를 `<sys/dispatch.h>`보다 먼저 include해야 처리기의 OCB 인자가 `iofunc_ocb_t`가 된다. 거꾸로 하면 `void *`라서 `ocb->offset`에서 컴파일이 멈춘다.
    - QNX 8.0 게스트에서 독자처럼 `scp`와 `ssh`로 따라 했고, README의 출력은 그 세션에서 옮겼다. aarch64용 빌드(`qcc -Vgcc_ntoaarch64le`)는 되는 것만 확인했다.
    - 명령을 한꺼번에 보내면 전경에서 도는 `sudo`가 터미널에 남은 입력을 자기 명령에 넘겨, 그 뒤의 명령이 실행되지 않는다. 5단계는 명령마다 끝나기를 기다리며 다시 했다.
    - 같은 경로에 드라이버를 하나 더 띄우면 오류 없이 붙고 새 드라이버가 답한다. 옛 드라이버는 계속 돈다. `slay`는 이름이 같은 프로세스가 여럿이면 묻는다(`-f`로 끈다). 둘 다 README의 문제 해결 표에 적었다.
  - **실험 runner는 호스트가 한가할 때 run을 시작한다(`--max-busy`, 기본 0.5).** `/proc/stat`에서 3 s 동안 잰 CPU 사용률이 한도를 넘으면 10 s마다 다시 재며 기다린다. load average는 쓸 수 없다. QEMU의 가상 CPU가 1 kHz로 깨어나서, CPU가 94 % 놀 때도 load average가 7 근처다. 이 PC는 다른 작업과 같이 쓰므로, 게이트는 간섭을 줄일 뿐 막지는 못한다.
  - **분류기 실험 S1–S4(QNX 게스트, 커밋 `09554bc`):** 31회(S1–S3 21회, S4 10회)이고 모두 시험대 검사를 통과해 버린 run이 없다. 목표 7개를 모두 달성했다(`docs/RESULTS.md`). `full`은 불량 728개 중 726개(99.7 %)를 배출했고 같은 run에서 `time`은 95.2 %, `distance`는 73.1 %였다. `full`이 놓친 2개는 다른 작업이 호스트를 붙잡아 게스트가 1.8 s 멈춘 run(S1-const1-s3)에서 나왔다. 규칙대로(검사를 통과한 run은 결과와 상관없이 남긴다) 평균에 넣고 RESULTS에 따로 적었다. S4 kill은 드라이버가 스케줄러의 연결이 닫히는 즉시 분사구를 닫았고(창을 넘긴 시간 0 ms), hang은 워치독이 마지막 메시지 20.0–27.8 ms 뒤에 닫았다(한도 30 ms, 한 run에서 창을 19 ms 넘김). 안전 불변식 위반은 0이다. 묶음은 32분 걸렸고 그중 13분은 호스트가 한가해지기를 기다렸다.
  - **처음 시작한 묶음은 멈췄다.** 커밋 `f915931`에서 시작한 묶음을 load average 게이트가 쓸모없다는 것을 알고 두 run 뒤에 멈췄다(SIGINT). 모든 run이 한 커밋에서 나오도록 그 두 run은 결과에서 뺐다(저장소 밖에 보관).
  - **드론 확인 비행(§10 위험표의 재확인):** 분류기를 더한 커밋 `09554bc`에서 `E1-const5-s1`을 다시 비행했다. `full` 69/69(공개한 비행도 69/69, edge p95 8.15 cm 대 8.67 cm), `time` 64/69(65/69), `distance` 11/69(34/69). 이 비행은 레인을 5.34 m/s로 날았다. 공개한 const5 비행 39회(5.12–5.24 m/s)보다 빠르고 `distance`의 리드는 5.0 m/s용이라, 그 엣지가 중앙값 17.5 cm 늦었다(공개한 비행은 12.1 cm). 확인용이고 결과 표에는 넣지 않았다(`docs/RESULTS.md`의 *A check flight on the sorter's commit*). QNX 코드와 드론의 설정값은 그대로다.
- 0.16 (2026-12-09): 두 장면을 모두 보여 주는 새 데모 영상이다.
  - **영상(§13.2를 바꾼다):** 2:54(174 s, 1920x1080, 24 fps, 소리 없음, 영어 자막)를 HyperFrames로 만들었다. 장면, 자막, 수치의 출처는 `docs/video/script.md`에 있다. 문제와 세 트리거 모드는 애니메이션이다. 드론 장면과 고장 장면은 기록한 비행의 Rerun 재생 화면(0.13의 재생 영상에서 잘라 왔다)과 같은 비행 동안 게스트 터미널에 찍힌 출력이고, 분류기 장면은 run S3-stop2-s2(커밋 `09554bc`)의 기록을 반 속도로 그린 것이다. 재생 화면에는 "replay ..., not a result"라고 적었다. 결과 수치는 README *Results at a glance*의 것만 쓰고, 운영체제의 시간 수치와 다른 운영체제와의 비교는 넣지 않았다. 영상 프로젝트는 저장소 밖에 있다.
  - **README 증거 표의 "in the video" 열**을 새 영상의 시각으로 고쳤다. 비어 있던 행 넷(`devctl`, 1 ms 펄스, 드라이버의 워치독 펄스, io-sock의 UDP)에도 시각을 넣었다.
  - `docs/video/shots.md`는 녹화 계획으로 남기고, 새 영상이 그 계획의 3, 4 장면 비행을 재생한다고 적었다.
- 0.17 (2026-12-09): 데모 영상의 HyperFrames 프로젝트를 저장소에 넣었다(`video/`, 사용법은 `video/README.md`).
  - 0.16의 "영상 프로젝트는 저장소 밖에 있다"를 바꾼다. 다른 사람이 클론에서 영상을 고치고 다시 렌더할 수 있게 하려는 것이다.
  - 들어 있는 것: 장면(`video/film/compositions/`), 자막과 장면 시각(`video/tools/build_captions.py`가 `captions.html`과 `index.html`을 쓴다), 분류기 장면의 데이터(`video/tools/export_sorter.py`가 run S3-stop2-s2의 기록에서 뽑은 `sorter_run.js`), 드론·고장 장면의 클립 넷(0.13의 재생 영상에서 잘라 온 것, 약 51 MB), 렌더한 영상을 검사하는 `video/tools/verify.sh`. HyperFrames는 0.10.25로 고정했고, `npm run render`는 공개한 영상과 같은 설정(24 fps, `--quality delivery`)으로 렌더한다.
  - 영상 규칙(3분 미만, 영어, 로고·음악 없음, 결과 수치는 README *Results at a glance*에서만, 운영체제의 시간 수치와 다른 운영체제와의 비교 없음, *simulation*·*assumption* 표기, 재생 화면은 결과가 아니라고 표기)을 `video/README.md`에 적었다.
  - 확인: 커밋 `89e6218`을 새로 클론해 `npm ci`, `npm run check`(오류 0, 경고는 `video/REVIEW.md`에 적은 것과 같다), `npm run render`(3분 19초)를 돌렸다. 4,176 프레임 중 3,287개가 공개한 영상과 비트 단위로 같고, 나머지 889개는 canvas로 그리는 세 장면(세 트리거 모드, 두 장면, 분류기)에서 픽셀당 몇 단계씩 다르다(PSNR 48.7 dB 이상).
