# duoref

이중 LLM(Claude + Gemini) 논문 리뷰·수정 파이프라인.
두 모델이 서로의 결과를 모른 채 동일 프롬프트로 독립 리뷰하고,
공통 지적(consensus)만 승인 게이트를 거쳐 Claude Code(claude -p)가 원고를 직접 수정한다.

설계 문서: `docs/proposal.md`

## 요구 사항

- Windows + Python 3.11 이상
- Claude Code CLI 설치·로그인 (`claude -p` 구독 백엔드, API 키 불필요)
- Gemini API 키 (아래 모델 티어 주의)

## 설치 (새 PC)

```
git clone <이 저장소> duoref
cd duoref
python -m venv .venv
.venv\Scripts\python -m pip install -e .
```

pandoc은 `pypandoc-binary`에 내장되어 별도 설치 불필요.

### Gemini API 키 설정

저장소 루트에 `.env` 파일을 만들고 자신의 키를 넣는다:

```
GEMINI_API_KEY=본인_키
```

주의: 기본 모델 `gemini-3.1-pro-preview`(configs/default.yaml)는 **유료 티어**(결제 연결) 필요.
무료 키만 있으면 `configs/default.yaml`의 `gemini_model`을 `gemini-3-flash-preview`로 변경.
가용성 확인: `scripts/probe_models.py`

## 실행

웹 UI (권장): `run-ui.cmd` 더블클릭 -> http://127.0.0.1:8765

- 새 논문 등록(docx 업로드) -> 라운드 리뷰 실행 -> 공통/단독/상충 점검 -> 수정 적용 -> docx 내보내기
- 서버 자동 부활(옵션): PowerShell에서 `powershell -ExecutionPolicy Bypass -File setup-task.ps1`
  실행 시 5분마다 죽은 서버를 창 없이 재기동하는 예약 작업(duoref_ui)이 등록된다.

CLI:

```
duoref init <paper-id> --docx <초고.docx> --journal generic-sci --maturity pre-results
duoref review <paper-id>     # 듀얼 리뷰 + 합의 판정 -> rounds/round-NN/consensus.md
duoref gate <paper-id>       # 항목별 승인 (a/r/e/s)
duoref apply <paper-id>      # 승인분만 claude -p 로 paper.md 수정 + 자가검증
duoref export <paper-id>     # MD -> docx (paper_revN.docx)
duoref status <paper-id>     # 현황
```

## 산출물 구조

```
workspace/<paper-id>/        (git 미추적: 논문 내용은 저장소에 올라가지 않는다)
  source/paper.docx      원본 복사본
  working/paper.md       작업본 (수식 LaTeX 보존)
  context/*.md           심사 기준, 도메인 배경
  rounds/round-NN/       리뷰 JSON, consensus.md, approvals.yaml, changes.diff, usage.json
  export/paper_revN.docx
```

## 개인정보 주의

`.env`(API 키), `workspace/`(논문 원고·리뷰), `ui.log`(사용 기록)는 .gitignore로
저장소에서 제외된다. 커밋 전 `git status`로 이 파일들이 안 올라가는지 확인할 것.
