# duoref: 이중 LLM 논문 리뷰·수정 프레임워크 개발 제안서

- 작성일: 2026-07-11 (v0.4, API 키 참조 확정)
- 상태: 제안 (미개발)
- 대상 사용자: SCI 저널 투고 논문 저자

## 1. 개요

논문 초고를 두 개의 독립적인 LLM(Claude, Gemini)이 각각 리뷰하고,
두 리뷰의 공통 지적사항(consensus)을 추출하여, 사용자 승인 후 Claude Code가 원고를
직접 수정하는 CLI 파이프라인이다.

핵심 아이디어: 단일 모델 리뷰는 모델 고유의 편향과 환각이 섞인다. 서로 다른 계열의
두 모델이 독립적으로 동일 지적을 하면 그 지적의 신뢰도가 크게 올라간다. 이를
"2인 심사자 합의" 구조로 형식화하고, 합의된 항목만 자동 수정 후보로 올린다.

사용자 결정 사항 (사전 확인 완료):

| 항목 | 결정 |
|---|---|
| 대상 문서 | 논문 우선. 보고서는 후속 단계(Phase 3)에서 확장 |
| 투고 대상 | SCI 저널 (특정 저널 미확정 → generic SCI 프로파일로 시작) |
| 파일럿 논문 | 화염 이미지 논문 (PARA, 2절 참조) |
| 원고 형식 | 혼합: docx 입력 → MD 작업본으로 변환해 리뷰·수정 → 최종 docx 재반영 |
| 수정 승인 | 승인 게이트: 공통 지적을 diff 수정안으로 제시, 승인 항목만 적용 |
| 실행 형태 | CLI 파이프라인 (Python) |
| 검사 방식 | LLM 리뷰만 사용. rule 기반 검사기(수치·단위·형식 검사 등)는 도입하지 않음 |
| API 키 | Gemini: `D:\code\sidekick\.env`의 `GEMINI_API_KEY` 참조 (확보됨). Claude: Anthropic API 키 미보유 → Phase 1은 `claude -p`(구독) 백엔드로 시작 (6절) |

## 2. 파일럿 논문

- 대상: "SEF 기반 화염 이미지 인식 모델의 한계 극복 및 실시간 적응형 연소 제어를 위한
  알고리즘 연구" (AI/컴퓨터비전, 도메인 적응: Frozen Backbone + Adapter/CFA + DDAS)
- 작업본: `D:\PARA\1_Projects\Research\flame-image-paper\flame-image-paper_draft.docx`
- PARA는 읽기 전용이므로 draft docx를 duoref workspace로 복사해 사용하고, duoref의
  모든 산출물은 `D:\code\duoref\workspace\` 안에만 생성한다.

파일럿 특성과 파이프라인 반영 사항:

| 파일럿 특성 | 반영 |
|---|---|
| 수식 60개가 Word 네이티브(OMML)로 정리됨 (2026-07-05 완료) | pandoc이 OMML → LaTeX(`$...$`) 변환 지원. MD 작업본에서 수식 왕복이 가능해 파일럿으로 유리 |
| 5장 결과 수치가 `[TBD]` 플레이스홀더 (실험 미완) | 리뷰 프롬프트에 "원고 성숙도(pre-results)" 플래그 전달. TBD 자체를 결함으로 중복 지적하지 않고, 논리·구조·노벌티 중심으로 리뷰 (4.1절 참조) |
| 국문 초안, SCI 투고는 영문 필요 | Phase 1 리뷰는 원고 언어 그대로(국문) 수행. 영문화는 별도 단계로 분리하되, 영문화 지원 기능은 Phase 3 후보(5.6절) |
| 그림 1(아키텍처 흐름도)·References 정비가 후속 과제로 남음 | 리뷰 카테고리(structure, reference)에서 자연히 검출될 영역. 파일럿 검증 포인트로 활용 |

## 3. 목표와 비목표

### 목표

1. docx 논문 초고를 넣으면 리뷰 리포트(양 모델 비교 + 합의 판정)가 나온다.
2. 합의 지적별로 구체 수정안(diff)을 생성하고, 승인된 항목만 MD 작업본에 적용한다.
3. 수정 완료된 MD를 docx로 재반영한다.
4. 라운드를 반복하며 수렴(신규 major 지적 0건)까지 돌릴 수 있다.
5. 모든 라운드의 리뷰·승인·수정 이력이 남는다 (감사 추적).

### 비목표

- 논문 초고 자체의 생성 (저자가 쓴 원고의 리뷰·수정만 담당)
- rule 기반 자동 검사기 (수치 대조, 단위 통일, 인용 형식 파서 등): 리뷰 품질은
  LLM 판단으로만 확보한다
- 보고서 지원 (Phase 3에서 문서 프로파일로 확장)
- 웹 UI, 다중 사용자 (개인용 CLI 도구)
- 표절 검사 (별도 전문 도구 영역)

## 4. 전체 아키텍처

```
paper.docx
    |
[Stage 0. Ingest]  pandoc: docx -> paper.md (작업본) + 그림/표 자산 추출
    |              OMML 수식 -> LaTeX 보존, context/ 에 관련 MD 수집
    v
[Stage 1. Dual Review]  (병렬 실행)
    |-- Claude  (Opus 계열, api 또는 claude -p 백엔드) -> claude_review.json
    |-- Gemini  (Pro 계열, GEMINI_API_KEY)             -> gemini_review.json
    |   * 동일 프롬프트 템플릿 + 동일 JSON 스키마 + 원고 성숙도 플래그
    v
[Stage 2. Consensus Engine]
    |   두 리뷰의 지적 항목을 매칭 -> 공통 / 단독 / 상충 3분류
    |   consensus.md 리포트 생성 (비교표 + 항목별 수정안 diff)
    v
[Stage 3. Approval Gate]  (사람)
    |   CLI 인터랙티브 또는 approvals.yaml 편집으로 항목별 accept/reject/edit
    v
[Stage 4. Apply]  Claude Code (claude -p, headless)가 승인 항목만 paper.md에 반영
    |   changes.diff 저장, 수정 후 정합성 자가검증 (지적 해소 여부 확인)
    v
[Stage 5. Export]  pandoc: paper.md -> paper_revN.docx (reference-doc 서식 적용)
    |
    +--> 다음 라운드 (Stage 1로 회귀) 또는 종료
```

### 4.1 Stage 0. Ingest (입력 준비)

- `pandoc --extract-media` 로 docx → MD 변환. 그림은 `assets/`로 추출, 표는 MD 표 또는
  원문 보존 블록으로 유지. OMML 수식은 LaTeX(`$...$`)로 변환해 텍스트로 보존.
- 변환 손실 항목(복잡한 표, 캡션 번호, 변환 실패 수식)은 변환 직후 자동 점검
  리포트로 표시.
- 관련 MD 컨텍스트 수집: `workspace/<paper-id>/context/`에 다음을 배치.
  - SCI 공통 리뷰 기준 (generic-sci 프로파일, 5.9절)
  - 논문 도메인 배경 MD: 파일럿의 경우 PARA 프로젝트 페이지
    (`flame-image-paper.md`: 선행연구, 아키텍처, 실험 설계 요약)를 읽기 전용 복사
  - 선행 라운드 리뷰 이력 (반복 라운드에서 중복 지적 방지용)
- 원고 성숙도 플래그: `init` 시 `--maturity pre-results | full-draft | final` 지정.
  pre-results면 결과 수치 부재([TBD])를 결함으로 지적하지 않도록 리뷰 프롬프트에 반영.
- 컨텍스트 총량이 크면 요약 패스를 먼저 돌려 리뷰 프롬프트에 들어갈 분량을 제어.

### 4.2 Stage 1. Dual Review (이중 독립 리뷰)

- 두 모델에 동일한 리뷰 프롬프트 템플릿과 동일한 출력 JSON 스키마를 강제한다.
  독립성 확보를 위해 서로의 리뷰 결과는 절대 교차 노출하지 않는다.
- 리뷰 관점 (프롬프트에 명시적 섹션으로 분리):
  1. 논리성 (logic): 주장-근거 연결, 논증 비약, 결론의 과잉 일반화
  2. 기술적 정확성 (technical): 방법론 타당성, 수식·수치의 서술 정합, 실험 설계,
     통계 처리의 적절성
  3. 노벌티 (novelty): 기여의 명확성, 선행연구 대비 차별성, 기여 서술의 강도 적절성
  4. 구조·명료성 (structure/clarity): IMRaD 구성, 문단 흐름, 그림·표 참조 정합
  5. 참고문헌 (reference): 인용 적절성, 누락된 핵심 문헌, 본문-목록 대응
  6. 언어 (language): 문법, 학술 문체 (별도 저위험 카테고리)
- 각 지적은 원문 인용(quote anchor)을 반드시 포함하게 하여 환각 지적을 차단한다.
  원문에 없는 인용이 달린 지적은 파서 단계에서 자동 폐기.
- api 백엔드는 temperature 낮게(0.2 내외) 고정. 모델 버전·프롬프트 해시를 결과에
  기록 (재현성). cli 백엔드(claude -p)는 temperature 제어가 없으므로 JSON 스키마
  검증 + 실패 시 재시도 1회로 안정성을 확보.

리뷰 항목 JSON 스키마 (pydantic):

```json
{
  "id": "C-07",
  "category": "logic | technical | novelty | structure | reference | language",
  "severity": "critical | major | minor",
  "location": {"section": "4.2", "quote": "원문 발췌 20~60자"},
  "claim": "지적 내용 (무엇이 왜 문제인가)",
  "suggestion": "구체적 수정안 (가능하면 대체 문장 제시)",
  "confidence": 0.0
}
```

### 4.3 Stage 2. Consensus Engine (합의 판정)

- 매칭 방법: 2단계.
  1. 저비용 필터: 카테고리 일치 + location 근접(같은 섹션/인접 문단) 후보쌍 추출
  2. LLM 판정: 후보쌍을 Claude(경량 호출)에 넣어 "동일 문제를 지적하는가"를
     판정. 문장이 달라도 같은 결함을 짚으면 매칭.
- 3분류 결과:
  - 공통(consensus): 양 모델이 지적 → 자동 수정 후보. severity는 둘 중 높은 쪽 채택.
  - 단독(single): 한 모델만 지적 → 리포트에 참고 섹션으로 제시. 승인 게이트에서
    사용자가 선택적으로 승격(promote) 가능.
  - 상충(conflict): 같은 대목에 대해 반대 방향 지적 → 자동 수정 금지. 중재 라운드
    (5.2 참조) 또는 사용자 직접 판단.
- 공통 항목마다 통합 수정안 생성: 두 모델의 suggestion을 합성해 하나의 diff
  (원문 → 수정문)로 만든다. 이 합성도 Claude 호출 1회로 처리.
- 산출물 `consensus.md`: 요약 통계(카테고리 x severity 매트릭스), 공통 지적 표,
  단독 의견 표, 상충 표, 항목별 diff 블록.

### 4.4 Stage 3. Approval Gate (승인 게이트)

- 기본: CLI 인터랙티브. 항목별로 원문/수정안 diff를 보여주고 `[a]ccept / [r]eject /
  [e]dit / [s]kip` 선택. edit 선택 시 수정안 텍스트를 직접 고침 ($EDITOR 연동).
- 대안: `approvals.yaml` 파일 편집 방식 (항목 id별 decision 기입). 대량 항목이나
  나중에 검토할 때 유리. 두 방식 모두 지원.
- language/minor 카테고리는 `--auto-accept-minor` 옵션으로 일괄 승인 가능
  (승인 게이트를 선택했으므로 기본값은 off).

### 4.5 Stage 4. Apply (Claude Code 자동 수정)

- 승인된 항목 목록을 작업 지시서(`apply_plan.md`)로 만들고, `claude -p` (headless
  Claude Code)를 호출해 `paper.md`에 반영한다. 기존 sidekick에서 검증된
  `claude -p` 구독 기반 호출 패턴을 재사용 (API 비용 없음).
- 수정 원칙 (지시서에 명시): 승인 항목만 수정, 인접 문장 임의 개선 금지 (Surgical
  Changes), 저자 논조 유지, 수정 불가 판단 시 해당 항목 SKIPPED 사유 보고.
- 적용 후 자가검증 패스: 수정본에 대해 각 승인 항목이 실제 해소되었는지 항목별
  체크 (경량 호출 1회). 미해소 항목은 재시도 1회 후 리포트에 표시.
- `changes.diff` (git diff 형식)와 라운드별 스냅샷 저장.

### 4.6 Stage 5. Export (docx 재반영)

- `pandoc --reference-doc=template.docx` 로 MD → docx. 대상 저널 템플릿 docx를
  reference-doc으로 지정하면 스타일(제목, 본문, 캡션) 상당 부분 복원. LaTeX 수식은
  OMML로 역변환된다.
- 서식 손실이 허용되지 않는 최종 단계에서는 보조 모드 제공: 변경분 diff 목록을
  사람이 원본 docx에 직접 반영할 수 있게 "변경 지시 문서" (원문/수정문 대조표)를
  생성. Word의 찾기-바꾸기로 처리 가능한 형태.

## 5. 부가 제안 기능 (요청 외 추가)

요청 파이프라인 사이사이에 다음 기능을 추가 제안한다. 모두 LLM 기반이며
rule 기반 검사기는 포함하지 않는다. Phase 표기는 9절 로드맵 기준.

### 5.1 반복 리뷰 루프와 수렴 판정 (Phase 2)

`duoref loop` 로 리뷰 → 승인 → 수정 → 재리뷰를 반복. 종료 조건: 신규 critical/major
공통 지적 0건, 또는 최대 라운드 수(기본 3회) 도달. 라운드별 지적 수 추이를 리포트에
표시해 원고 품질 수렴을 정량적으로 보여준다.

### 5.2 상충 의견 중재 라운드 (Phase 2)

상충(conflict) 항목에 한해 제3 판정을 실행: 양측 논거를 모두 제시하고 원문 근거와 함께
Claude Opus에 중재 의견을 요청. 결과는 자동 적용하지 않고 사용자 판단 자료로만 제공.

### 5.3 긴 논문 분할 리뷰 (Phase 2)

컨텍스트가 큰 논문은 2패스로 리뷰: (1) 섹션별 정밀 리뷰, (2) 전체 요약본 기반
구조·논리 흐름 리뷰. 두 패스 결과를 같은 스키마로 병합해 합의 판정에 투입.

### 5.4 노벌티 근거 강화: 문헌 탐색 보조 (Phase 3)

Semantic Scholar API로 키워드 기반 관련 문헌 상위 N건의 제목·초록을 수집해
노벌티 리뷰 프롬프트에 주입. "이 기여가 이미 있는가"를 모델 기억이 아니라
실제 최신 문헌 대비로 평가하게 한다. 도메인 적응(adapter, test-time adaptation)처럼
발전이 빠른 분야에서 특히 중요.

### 5.5 Response to Reviewers 초안 생성 (Phase 3)

실제 저널 심사평(리뷰어 코멘트)을 입력하면, 동일 파이프라인(합의 판정 없이 단일
처리)으로 코멘트별 대응 수정 + 답변서(point-by-point response) 초안을 생성.
SCI 투고 후 revision 단계에서 재사용 가치가 큼.

### 5.6 SCI 영문화 지원 (Phase 3)

국문 초안 → 영문 원고 변환 패스. 단순 번역이 아니라 대상 저널의 학술 문체로
재작성하고, 번역 후 동일 듀얼 리뷰(language 카테고리 중심)를 1회 돌려 품질 확인.
파일럿(국문 초안, SCI 투고)에 직접 필요한 기능이나, 리뷰 파이프라인 검증이 먼저이므로
Phase 3에 배치.

### 5.7 보고서 프로파일 확장 (Phase 3)

논문에서 검증된 파이프라인을 보고서로 확장. 문서 프로파일(configs)에 보고서형
리뷰 기준(목적 적합성, 근거 자료 인용, 실행 가능성 등)을 추가하는 방식이라
코어 변경 없이 확장 가능하다.

### 5.8 비용·토큰 추적과 실행 로그 (Phase 1)

모든 API 호출의 모델/토큰/추정 비용을 `rounds/round-NN/usage.json`에 기록하고
실행 종료 시 합계 출력. 라운드당 비용을 알고 반복 횟수를 결정할 수 있게 한다.

### 5.9 저널 프로파일 (Phase 1 최소형, Phase 3 확장)

`configs/journals/*.yaml`에 리뷰 기준(중점 평가 항목, 분량 관례, 인용 스타일)을 정의해
리뷰 프롬프트에 자동 주입. Phase 1은 `generic-sci` 1종으로 시작: SCI 공통 심사 기준
(novelty·significance·soundness·clarity, IMRaD, 재현성 서술, 윤리·데이터 가용성 문구).
투고 저널이 확정되면 해당 저널 yaml을 추가(Aims & Scope, 포맷 규정)해 교체.

## 6. 기술 스택과 API 키 구성

| 구분 | 선택 | 비고 |
|---|---|---|
| 언어 | Python 3.11+ | 사용자 주 언어 |
| CLI | typer | 서브커맨드 구조 |
| 스키마 | pydantic v2 | 리뷰 JSON 검증, 환각 인용 폐기 |
| Claude 리뷰 | 백엔드 선택형: `cli`(claude -p, 기본) 또는 `api`(anthropic SDK) | Phase 1은 cli 백엔드 (API 키 불요, 구독 사용). API 키 확보 시 config만 바꿔 전환 |
| Gemini 리뷰 | google-genai SDK, Gemini Pro 계열 | `GEMINI_API_KEY` 사용 (아래 키 구성 참조) |
| 수정 적용 | claude -p (headless) | 구독 기반, API 비용 없음. sidekick 검증 패턴 재사용 |
| 변환 | pandoc | docx ↔ MD, OMML ↔ LaTeX, --reference-doc, --extract-media |
| docx 보조 | python-docx | 변환 손실 점검, 변경 지시 문서 생성 |
| 문헌 탐색 | Semantic Scholar (Phase 3) | 무료 API, 노벌티 리뷰 보조 |
| 설정 | YAML + dotenv | 모델명·백엔드·env 파일 경로 외부화 |

### API 키 구성 (확정)

- Gemini: `D:\code\sidekick\.env`의 `GEMINI_API_KEY`를 참조한다 (확인 완료).
  `configs/default.yaml`의 `env_file: D:/code/sidekick/.env` 경로 지정으로 dotenv
  로딩하며, 키 값을 duoref 저장소에 복사하지 않는다 (원본 한 곳 관리).
  환경변수 `GEMINI_API_KEY`가 직접 설정되어 있으면 그것을 우선한다.
- Claude: Anthropic API 키 미보유 (sidekick .env에 없음, 확인 완료). Phase 1은
  Claude 리뷰·합의 판정·자가검증을 모두 `claude -p`(구독) 백엔드로 수행한다.
  리뷰 품질은 프롬프트가 좌우하므로 기능상 동등하며, temperature 고정이 필요한
  재현성 요구가 생기면 그때 API 키를 발급해 `api` 백엔드로 전환한다.

```yaml
# configs/default.yaml (발췌)
env_file: D:/code/sidekick/.env     # GEMINI_API_KEY 로딩
claude_backend: cli                  # cli(claude -p) | api
gemini_model: <개발 시점 확정>
```

모델명은 하드코딩하지 않고 config에서 관리한다 (모델 개편 대응). 개발 착수 시점에
최신 모델 라인업을 공식 문서에서 확인 후 확정한다.

보안 유의: 미공개 원고를 외부 API로 전송하므로, Anthropic/Google API의 데이터
보존 정책(학습 미사용, retention)을 확인하고 필요 시 조직 정책에 맞는 옵션을 적용.

## 7. 디렉터리 구조

```
duoref/
  src/duoref/
    cli.py               # typer 엔트리
    ingest.py            # Stage 0
    reviewers/
      base.py            # 공통 프롬프트 템플릿, 스키마 검증
      claude_reviewer.py  # cli(claude -p) / api 백엔드 선택형
      gemini_reviewer.py
    consensus.py         # Stage 2
    gate.py              # Stage 3 (인터랙티브 + approvals.yaml)
    apply.py             # Stage 4 (claude -p 호출, 자가검증)
    export.py            # Stage 5
    usage.py             # 5.8
  configs/
    default.yaml         # 모델, 백엔드, env_file 경로, 라운드 상한
    journals/
      generic-sci.yaml   # SCI 공통 심사 기준 (Phase 1)
  workspace/flame-image/
    source/paper.docx    # PARA draft 복사본 (PARA는 읽기 전용)
    working/paper.md
    assets/
    context/*.md         # generic-sci 기준, PARA 프로젝트 페이지 사본 등
    rounds/round-01/
      claude_review.json
      gemini_review.json
      consensus.md
      approvals.yaml
      apply_plan.md
      changes.diff
      usage.json
    export/paper_rev1.docx
  docs/proposal.md       # 본 문서
```

## 8. CLI 사용 예

```
duoref init flame-image --docx <PARA draft 복사본> --journal generic-sci --maturity pre-results
duoref review flame-image                    # Stage 1+2 (듀얼 리뷰 + 합의)
duoref gate flame-image                      # Stage 3 (인터랙티브 승인)
duoref apply flame-image                     # Stage 4 (승인분 수정 적용)
duoref export flame-image                    # Stage 5 (docx 재반영)
duoref loop flame-image --max-rounds 3       # 전체 반복 (게이트에서 대기)
duoref status flame-image                    # 라운드/지적/비용 현황
```

## 9. 개발 로드맵

| Phase | 범위 | 산출 기준 |
|---|---|---|
| 1 (MVP, 논문) | Stage 0~5 전체 1회전: ingest(수식 LaTeX 보존 포함), 듀얼 리뷰(성숙도 플래그, Claude=cli 백엔드), 합의 판정, 인터랙티브 게이트, claude -p 적용, export. 비용 추적(5.8), generic-sci 프로파일(5.9) | 화염 이미지 논문으로 1라운드 완주: 합의 지적 도출, 승인·적용, docx 재반영 및 수식 보존 확인 |
| 2 (논문 고도화) | 반복 루프·수렴 판정(5.1), 상충 중재(5.2), 긴 논문 분할 리뷰(5.3), approvals.yaml 방식 | 3라운드 반복에서 지적 수 감소 추이 확인 |
| 3 (확장) | 노벌티 문헌 탐색(5.4), Response to Reviewers(5.5), SCI 영문화 지원(5.6), 보고서 프로파일(5.7), 타깃 저널 프로파일 추가 | revision 실전 사용 1회, 영문화 1회, 보고서 1편 파일럿 |

Phase 1을 최우선으로 하며, Phase 1만으로도 요청한 핵심 워크플로(이중 리뷰 → 공통
의견 → 승인 → 자동 수정)가 파일럿 논문에 대해 완결된다.

## 10. 비용 추정 (개략)

- 기준: 논문 1만 단어(약 1.5만 토큰) + 컨텍스트 MD 2~3만 토큰.
- Phase 1 구성(Claude=cli 백엔드)에서는 유료 API 호출이 Gemini 심층 리뷰 1회뿐이다.
  라운드당 API 비용은 Gemini 입력 5만~8만, 출력 5천~1만 토큰 수준.
- Claude 측(리뷰, 합의 판정, 수정 적용, 자가검증)은 모두 claude -p 구독으로 비용 0.
- 정확한 비용은 Phase 1 완료 후 usage.json 실측으로 보정.

## 11. 리스크와 대응

| 리스크 | 대응 |
|---|---|
| docx ↔ MD 왕복 시 서식·수식 손실 | 파일럿은 수식이 OMML 네이티브라 pandoc LaTeX 왕복 가능. reference-doc 서식 복원 + 변환 손실 자동 점검 + 최종 단계 "변경 지시 문서" 보조 모드 |
| 모델 환각 지적 (없는 문제를 지적) | 원문 인용 anchor 강제, 인용 불일치 항목 자동 폐기, 이중 합의 구조 자체가 필터 |
| cli 백엔드(claude -p)의 출력 불안정 (JSON 깨짐, temperature 제어 불가) | pydantic 스키마 검증 + 실패 시 재시도 1회, 모델·프롬프트 해시 기록. 재현성 요구 시 api 백엔드 전환 |
| pre-results 초안에 대한 부적절 지적 (결과 없음을 반복 지적) | 원고 성숙도 플래그로 리뷰 범위 제어 |
| 과잉 수정 (논조 훼손) | 승인 게이트 + Surgical Changes 지시 + 적용 후 자가검증 + git diff 이력 |
| 합의 매칭 오류 (다른 지적을 같다고 판정) | 2단계 매칭(필터+LLM 판정), 리포트에 매칭 근거 표시, 게이트에서 사람이 최종 확인 |
| 미공개 원고 외부 전송 | API 데이터 정책 확인, 민감 원고는 사용자 판단으로 제외 |
| 긴 논문의 컨텍스트 초과 | Phase 2 분할 리뷰(5.3)로 대응, Phase 1에서는 원고 분량 가이드 제시 |

## 12. 착수 전 확인 필요 사항

1. Gemini API 키: 해결됨 (`D:\code\sidekick\.env`의 `GEMINI_API_KEY` 참조, 존재 확인 완료)
2. Claude: Anthropic API 키 없이 `claude -p` 백엔드로 진행 (구독). API 키 발급은 선택
   사항이며 재현성 요구 시 전환
3. 파일럿 논문: 확보됨 (화염 이미지 논문 draft docx, PARA에서 복사 사용)
4. 투고 대상 SCI 저널 확정 여부: 미확정이면 generic-sci 프로파일로 Phase 1 진행,
   확정 시 해당 저널 프로파일 추가
5. 국문 초안 상태로 리뷰 진행 확인 (영문화는 Phase 3 또는 별도 작업)

착수를 막는 미해결 항목은 없다. 승인 시 Phase 1 구현을 바로 시작할 수 있다.
