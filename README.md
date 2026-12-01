# s3-cli-browser (S3 Commander)

Norton/Midnight Commander 스타일의 두 창 TUI로 로컬 파일시스템과 S3를 탐색합니다.
각 패널은 독립적으로 **로컬** 또는 **S3**를 보여줄 수 있어 업로드/다운로드/S3 간 복사가 모두 같은 키로 동작합니다.

## 설치 & 실행

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/s3b                          # 왼쪽: 현재 디렉터리, 오른쪽: S3 버킷 목록
.venv/bin/s3b ~/Downloads s3://my-bucket/logs/
.venv/bin/s3b --profile prod --region ap-northeast-2
.venv/bin/s3b --endpoint-url http://localhost:9000   # MinIO / LocalStack 등
```

인증은 boto3 기본 체인(`~/.aws/credentials`, 환경변수, SSO 등)을 그대로 사용합니다.

## 키

| 키 | 동작 |
|---|---|
| `Tab` | 패널 전환 |
| `Enter` / `Backspace` | 폴더 열기 / 상위로 |
| `Space` (`Insert`), `Ctrl+A` | 항목 마킹 / 전체 마킹 토글 |
| `F5` `c` | 복사 → 반대 패널 (로컬→S3 업로드, S3→로컬 다운로드, S3→S3 복사) |
| `F6` `m` | 이동 (복사 후 원본 삭제) |
| `F7` `n` | 폴더 생성 (S3 루트에서는 버킷 생성) |
| `F8` `d` `Delete` | 삭제 (폴더는 재귀 삭제, 확인창 표시) |
| `/` `Ctrl+F` | 현재 위치 아래 재귀 검색 (부분 문자열 또는 `*.log` 같은 glob) |
| `Esc` | 검색 결과 / 마킹 해제 |
| `F2` `s` | 현재 패널을 로컬 ⇄ S3 전환 |
| `g` | 경로 이동 (`/path` 또는 `s3://bucket/prefix`) |
| `Ctrl+R` `r` | 새로고침 |
| `F10` `q` | 종료 |

마킹된 항목이 있으면 작업은 마킹 항목에, 없으면 커서 위치 항목에 적용됩니다.
검색 결과에서 `Enter`를 누르면 해당 폴더(파일이면 파일이 있는 폴더)로 이동하며, 검색 결과에서도 복사/이동/삭제가 가능합니다.

## 구조

- `s3browser/backends.py` — `LocalBackend` / `S3Backend` 공통 인터페이스 (list, mkdir, delete, search, walk)
- `s3browser/transfer.py` — 백엔드 조합별 복사/이동 (boto3 managed transfer로 멀티파트·진행률 지원)
- `s3browser/app.py` — Textual 기반 두 창 UI, 모든 I/O는 스레드 워커에서 실행
- `s3browser/dialogs.py` — 입력/확인 모달

## 안전장치 & 제약

- 버킷 삭제·버킷 통째 복사는 지원하지 않습니다(버킷 안으로 들어가서 작업).
- 폴더를 자기 자신 안으로, 혹은 같은 위치로 복사/이동하는 것은 거부합니다(이동 시 원본 유실 방지).
- 같은 이름이 있으면 덮어씁니다. S3 간 복사는 같은 프로필/계정 내에서만 동작합니다.
- 검색 결과는 최대 5,000개까지 표시합니다. S3 검색은 해당 prefix 아래를 전부 나열하므로 큰 버킷에선 느릴 수 있습니다.

## 테스트

```bash
.venv/bin/pytest      # moto로 S3를 모킹, UI는 Textual Pilot으로 헤드리스 테스트
```
