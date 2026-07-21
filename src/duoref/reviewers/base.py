"""공통 리뷰 프롬프트 템플릿과 응답 파싱(앵커 검증 포함).

두 모델에 동일 프롬프트·동일 스키마를 강제하고, 서로의 결과는 노출하지 않는다.
"""
from pydantic import ValidationError

from ..llm import extract_json
from ..schema import Review, ReviewItem, is_global_claim, quote_in_text

MATURITY_NOTES = {
    "pre-results": (
        "이 원고는 실험 수행 전 초안이다. 결과 수치가 [TBD] 플레이스홀더로 표시되어 있다. "
        "[TBD] 수치의 부재 자체를 결함으로 지적하지 말 것. "
        "논리 전개, 방법론 설계, 구조, 노벌티, 참고문헌 중심으로 리뷰하라."
    ),
    "full-draft": "이 원고는 결과를 포함한 완성 초안이다. 전 항목을 리뷰하라.",
    "final": "이 원고는 제출 직전 최종본이다. 남은 결함을 엄격하게 리뷰하라.",
}

SCHEMA_BLOCK = """[
  {
    "id": "R-01",
    "category": "logic | technical | novelty | structure | reference | language 중 하나",
    "severity": "critical | major | minor 중 하나",
    "location": {"section": "섹션 번호 또는 제목", "quote": "문제가 되는 원문 발췌 (20~60자, 원문 그대로)"},
    "claim": "무엇이 왜 문제인가 (구체적으로)",
    "suggestion": "구체적 수정안. 가능하면 대체 문장을 직접 제시",
    "confidence": 0.9
  }
]"""


def build_review_prompt(paper_text: str, journal_criteria: str,
                        context_texts: list[tuple[str, str]], maturity: str,
                        prior_summary: str = "") -> str:
    ctx_block = ""
    for name, text in context_texts:
        ctx_block += f"\n--- 참고자료: {name} ---\n{text}\n"
    prior_block = ""
    if prior_summary:
        prior_block = (
            "\n## 이전 라운드에서 이미 지적·처리된 사항 (중복 지적 금지)\n" + prior_summary + "\n"
        )
    return f"""너는 SCI 국제 학술지의 엄격하고 건설적인 심사위원(peer reviewer)이다.
아래 논문 원고를 리뷰하고, 지적사항을 JSON 배열로만 출력하라.

## 심사 기준
{journal_criteria}

## 원고 상태
{MATURITY_NOTES.get(maturity, MATURITY_NOTES["full-draft"])}
{prior_block}
## 출력 규칙 (엄수)
1. 출력은 아래 스키마의 JSON 배열 하나만. 다른 텍스트 금지.
{SCHEMA_BLOCK}
2. location.quote 는 원고 원문에 실제로 존재하는 구절을 글자 그대로 발췌할 것.
   원문에 없는 인용(발췌형)이 달린 항목은 무효 처리된다.
   단, 참고문헌 전반·구조 문제처럼 특정 문장으로 인용할 수 없는 전역·구조 지적은
   location.section 에 대상 범위를 적고 quote 에는 짧은 라벨을 넣어도 된다(발췌 검증 면제).
3. 항목 수는 품질 우선. 사소한 것을 부풀리지 말고, critical/major 는 근거가 명확할 때만.
4. 같은 문제는 하나의 항목으로 통합할 것.
5. claim 과 suggestion 은 원고와 같은 언어(한국어 원고면 한국어)로 작성.

## 참고자료 (도메인 배경·기준)
{ctx_block if ctx_block else "(없음)"}

## 논문 원고 (Markdown, 수식은 LaTeX)
<<<PAPER_START>>>
{paper_text}
<<<PAPER_END>>>
"""


def parse_review(raw: str, paper_text: str, reviewer: str, model: str,
                 id_prefix: str) -> Review:
    data = extract_json(raw)
    if isinstance(data, dict):
        data = data.get("items", [data])
    items: list[ReviewItem] = []
    dropped: list[dict] = []
    for i, entry in enumerate(data, 1):
        try:
            entry["id"] = f"{id_prefix}-{i:02d}"
            item = ReviewItem.model_validate(entry)
        except (ValidationError, TypeError) as e:
            dropped.append({"entry": entry, "reason": f"schema: {e}"})
            continue
        if quote_in_text(item.location.quote, paper_text):
            item.anchored = True
            items.append(item)
        elif is_global_claim(item.location.quote):
            # 전역/구조 지적(인용 불가): 폐기하지 않고 미검증(anchored=False)으로 보존
            item.anchored = False
            items.append(item)
        else:
            dropped.append({"entry": item.model_dump(),
                            "reason": "anchor: 원문에 없는 인용(발췌형)"})
            continue
    return Review(reviewer=reviewer, model=model, items=items, dropped=dropped)
