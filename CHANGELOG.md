# Changelog

## [Unreleased]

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
