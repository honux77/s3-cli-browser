# Changelog

## [Unreleased]

- 이미지 미리보기: `F3` / `p`로 켜고 끔. 반대쪽 패널 자리에 커서 위치 이미지를 표시 (kitty 그래픽 프로토콜·Sixel 지원 터미널은 원래 해상도, 그 외 컬러 블록), S3는 20MB 이하만 내려받아 표시, 새 의존성 `textual-image`(Pillow)
- 로컬 파일에서 `Enter`: 시스템 기본 앱으로 열기 (macOS `open`, Linux `xdg-open`, Windows 연결 프로그램), S3 파일은 안내 메시지 표시
- `o`: 현재 로컬 위치를 Finder(파일 관리자)에서 열기
- 종료 시 양쪽 패널 위치와 활성 패널을 `~/.config/honux-commander/session.json`에 저장하고, 인자 없이 실행하면 복원 (사라진 폴더는 가장 가까운 상위 폴더로), `--no-restore`로 끌 수 있음
- 첫 번째 인자로 폴더를 주면 양쪽 패널 모두 그 폴더로 열림 (파일이면 그 파일이 있는 폴더)
- 시작한 디렉터리가 삭제된 경우 가장 가까운 상위 폴더로 열림
- 이름 바꾸기: `Shift+F6` / `e` — 로컬은 제자리 rename, S3는 새 키로 복사 후 원본 삭제 (폴더는 하위 객체 전체), 같은 이름이 있으면 거부
- 즐겨찾기: `b`로 폴더 추가/해제, `g` 이동 창에서 필터·선택해 이동, `Ctrl+R`로 삭제
- `Ctrl+U`: 왼쪽/오른쪽 패널 맞바꾸기
- 실행파일 시작 시간 2.4초 → 0.08초: 폴더 형태를 기본으로, AWS 서비스 정의는 S3·인증용만 포함 (54MB → 30MB)
- 폴더 목록·검색을 불러오는 동안 패널 아래에 로딩 바 표시
- 빌드 스크립트: `scripts/build-package.sh`, `scripts/build-binary.sh`
- 시작 시 양쪽 패널 모두 실행한 디렉터리로 열림 (이전: 오른쪽은 S3 버킷 목록)

## [0.1.1] - 2026-12-10

- 이름 변경: 패키지 `honux-commander`, 명령어 `hc`, 모듈 `honux_commander`
- 배포 도구 추가: `scripts/release.py`, GitHub Actions CI / 릴리스 워크플로

## [0.1.0] - 2026-12-01

- 로컬/S3 두 창 커맨더 TUI 최초 공개
