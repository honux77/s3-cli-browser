# Honux Commander (`hc`)

Norton/Midnight Commander 스타일의 두 창 TUI로 로컬 파일시스템과 S3를 탐색합니다.
각 패널은 독립적으로 **로컬** 또는 **S3**를 보여줄 수 있어 업로드/다운로드/S3 간 복사가 모두 같은 키로 동작합니다.

## 설치 & 실행

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/hc                          # 지난번 종료 시 위치·활성 패널 복원 (처음이면 실행한 디렉터리)
.venv/bin/hc --no-restore             # 복원하지 않고 실행한 디렉터리에서 시작
.venv/bin/hc ~/Downloads               # 양쪽 모두 ~/Downloads (파일을 주면 그 파일이 있는 폴더)
.venv/bin/hc . s3://my-bucket/logs/   # 왼쪽 현재 디렉터리, 오른쪽 S3 (S3 버킷 목록은 s3://)
.venv/bin/hc --profile prod --region ap-northeast-2
.venv/bin/hc --endpoint-url http://localhost:9000   # MinIO / LocalStack 등
```

인증은 boto3 기본 체인(`~/.aws/credentials`, 환경변수, SSO 등)을 그대로 사용합니다.

## 키

| 키 | 동작 |
|---|---|
| `Tab` | 패널 전환 |
| `Enter` / `Backspace` | 폴더 열기 (로컬 파일은 시스템 기본 앱으로 열기) / 상위로 |
| `o` | 현재 위치(로컬)를 Finder(파일 관리자)에서 열기 |
| `F3` `p` | 미리보기 켜기/끄기 — 반대쪽 패널 자리에 커서 위치 이미지 표시 (png·jpg·gif·webp 등, S3는 20MB 이하), 이미지가 아니면 파일 정보 |
| `Space` (`Insert`), `Ctrl+A` | 항목 마킹 / 전체 마킹 토글 |
| `F5` `c` | 복사 → 반대 패널 (로컬→S3 업로드, S3→로컬 다운로드, S3→S3 복사) |
| `F6` `m` | 이동 (복사 후 원본 삭제) |
| `F7` `n` | 폴더 생성 (S3 루트에서는 버킷 생성) |
| `Shift+F6` `e` | 이름 바꾸기 (파일·폴더 한 개, 확장자를 뺀 이름이 선택된 채로 열림) |
| `F8` `d` `Delete` | 삭제 (폴더는 재귀 삭제, 확인창 표시) |
| `/` `Ctrl+F` | 현재 위치 아래 재귀 검색 (부분 문자열 또는 `*.log` 같은 glob) |
| `Esc` | 검색 결과 / 마킹 해제 |
| `F2` `s` | 현재 패널을 로컬 ⇄ S3 전환 |
| `g` | 이동 창: 경로 입력(`/path`, `s3://bucket/prefix`) 또는 즐겨찾기 선택 — 입력하면 필터링, `↑↓` 선택, `Enter` 이동, `Ctrl+R` 즐겨찾기 삭제 |
| `b` | 즐겨찾기 추가/해제 (마킹된 폴더 → 커서 위치 폴더 → 현재 폴더 순) |
| `Ctrl+U` | 왼쪽/오른쪽 패널 내용 맞바꾸기 (경로·마킹·커서 유지) |
| `Ctrl+R` `r` | 새로고침 |
| `F10` `q` | 종료 |

마킹된 항목이 있으면 작업은 마킹 항목에, 없으면 커서 위치 항목에 적용됩니다.
이미지는 kitty 그래픽 프로토콜(kitty, Ghostty)이나 Sixel을 지원하는 터미널에서는 원래 해상도로, 그 밖의 터미널에서는 컬러 블록으로 그려집니다.
검색 결과에서 `Enter`를 누르면 해당 폴더(파일이면 파일이 있는 폴더)로 이동하며, 검색 결과에서도 복사/이동/삭제가 가능합니다.

## 구조

- `honux_commander/backends.py` — `LocalBackend` / `S3Backend` 공통 인터페이스 (list, mkdir, rename, delete, search, walk)
- `honux_commander/transfer.py` — 백엔드 조합별 복사/이동 (boto3 managed transfer로 멀티파트·진행률 지원)
- `honux_commander/app.py` — Textual 기반 두 창 UI, 모든 I/O는 스레드 워커에서 실행
- `honux_commander/dialogs.py` — 입력/확인 모달

## 안전장치 & 제약

- 버킷 삭제·버킷 통째 복사는 지원하지 않습니다(버킷 안으로 들어가서 작업).
- 폴더를 자기 자신 안으로, 혹은 같은 위치로 복사/이동하는 것은 거부합니다(이동 시 원본 유실 방지).
- 같은 이름이 있으면 덮어씁니다. S3 간 복사는 같은 프로필/계정 내에서만 동작합니다.
- 즐겨찾기는 `~/.config/honux-commander/bookmarks.json`에 저장됩니다(`XDG_CONFIG_HOME` 또는 `HC_CONFIG_DIR`로 위치 변경). 즐겨찾기된 폴더는 경로 표시줄에 ★가 붙습니다.
- 검색 결과는 최대 5,000개까지 표시합니다. S3 검색은 해당 prefix 아래를 전부 나열하므로 큰 버킷에선 느릴 수 있습니다.

## 테스트

```bash
.venv/bin/pytest      # moto로 S3를 모킹, UI는 Textual Pilot으로 헤드리스 테스트
```

## 배포

버전은 `honux_commander/__init__.py`의 `__version__` 한 곳에서만 관리합니다.

```bash
.venv/bin/python scripts/release.py patch --dry-run   # 계획만 출력
.venv/bin/python scripts/release.py patch             # 테스트 → 버전 올림 → dist/ 빌드 → 커밋 + v태그
git push origin HEAD v0.1.1                           # 또는 위 명령에 --push
```

`major` / `minor` / `patch` 또는 `1.2.3` 처럼 직접 지정할 수 있습니다. `CHANGELOG.md`의 `## [Unreleased]` 아래 항목은 새 버전 제목 아래로 옮겨집니다.
main 브랜치, 깨끗한 작업 트리에서만 동작합니다.

`v*` 태그가 푸시되면 GitHub Actions(`.github/workflows/release.yml`)가 태그와 패키지 버전 일치 확인 → 테스트 → 빌드 후
wheel/sdist를 첨부한 GitHub Release를 만듭니다. 사용자는 이렇게 설치합니다.

```bash
pipx install git+https://github.com/honux77/s3-cli-browser.git@v0.1.1
# 또는 Release에 첨부된 wheel: pipx install honux_commander-0.1.1-py3-none-any.whl
```

### 빌드 스크립트

`.venv`가 없으면 만들고 필요한 의존성을 설치한 뒤 테스트를 돌리고 빌드합니다.

```bash
scripts/build-package.sh             # 파이썬 패키지 → dist/ (wheel + sdist, twine 검사)
scripts/build-binary.sh              # 실행파일 → dist-bin/hc/hc (폴더 형태, 약 30MB, 0.1초 내 시작)
scripts/build-binary.sh --onefile    # 실행파일 → dist-bin/hc (단일 파일, 약 17MB, 시작에 약 2초)
scripts/build-binary.sh --install    # 빌드 후 설치: ~/.local/lib/honux-commander + ~/.local/bin/hc 링크
```

단일 파일은 실행할 때마다 임시 폴더에 압축을 풀기 때문에 macOS에서 시작이 약 2초 느립니다. 평소에는 폴더 형태를 쓰고,
파일 하나로 옮겨야 할 때만 `--onefile`을 쓰세요. AWS 서비스 정의는 S3와 인증에 필요한 것만 넣어 크기를 줄였습니다.

`build-package.sh`는 버전과 태그를 건드리지 않습니다. 버전을 올려 배포할 때는 위의 `scripts/release.py`를 씁니다.

PyInstaller는 크로스 컴파일을 하지 않으므로 현재 OS/아키텍처용으로만 만들어집니다(예: macOS arm64).
빌드 후 `hc --version`으로 자동 확인합니다.

PyPI 업로드는 선택 사항입니다. PyPI에서 trusted publisher(워크플로 `release.yml`, environment `pypi`)를 등록하고
저장소 변수 `PUBLISH_PYPI=true`를 설정하면 같은 워크플로에서 업로드합니다.
