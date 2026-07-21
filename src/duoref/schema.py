"""리뷰·합의 데이터 스키마 (pydantic). 환각 인용은 앵커 검증으로 폐기한다."""
import difflib
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

Category = Literal["logic", "technical", "novelty", "structure", "reference", "language"]
Severity = Literal["critical", "major", "minor"]

SEVERITY_ORDER = {"critical": 0, "major": 1, "minor": 2}


class Location(BaseModel):
    section: str = ""
    quote: str


class ReviewItem(BaseModel):
    id: str
    category: Category
    severity: Severity
    location: Location
    claim: str
    suggestion: str
    confidence: float = 0.5
    anchored: bool = True   # 원문 인용 검증 통과 여부 (전역/구조 지적은 False)


class Review(BaseModel):
    reviewer: str          # "claude" | "gemini"
    model: str
    items: list[ReviewItem] = Field(default_factory=list)
    dropped: list[dict] = Field(default_factory=list)  # 앵커 검증 실패 등 폐기 항목


class ConsensusItem(BaseModel):
    id: str
    category: Category
    severity: Severity
    section: str = ""
    claude_id: str
    gemini_id: str
    claim: str                       # 통합 지적
    original_text: str = ""          # 원문 발췌 (수정 대상)
    revised_text: str = ""           # 통합 수정안
    rationale: str = ""
    needs_manual: bool = False       # original_text 원문 불일치 등으로 자동 diff 불가


class ConflictItem(BaseModel):
    claude_item: ReviewItem
    gemini_item: ReviewItem
    reason: str = ""


class ConsensusResult(BaseModel):
    consensus: list[ConsensusItem] = Field(default_factory=list)
    singles_claude: list[ReviewItem] = Field(default_factory=list)
    singles_gemini: list[ReviewItem] = Field(default_factory=list)
    conflicts: list[ConflictItem] = Field(default_factory=list)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# 앵커 매칭 강건화용 정규식
_BRACKET_RE = re.compile(r"\[[^\]]*\]")                 # [출처 확인 필요: ...] 편집 주석
_MATH_RE = re.compile(r"\$[^$]*\$|\[a-zA-Z]+|[{}\^_~]")  # $..$, \cmd, 수식 토큰
_NONWORD_RE = re.compile(r"[^0-9A-Za-z가-힣]+")           # 문자/숫자/한글 외 제거


def _canon(s: str) -> str:
    """대괄호 편집 주석·수식·문장부호·공백을 제거한 문자열(문자단위 비교용)."""
    s = _BRACKET_RE.sub(" ", s)
    s = _MATH_RE.sub(" ", s)
    return _NONWORD_RE.sub("", s)


def quote_in_text(quote: str, text: str) -> bool:
    """앵커(원문 인용) 검증. 포맷 차이로 인한 오탈락을 막기 위해 다단계로 완화한다.

    1) 공백 정규화 후 그대로 substring (엄격, 기존 동작)
    2) 대괄호 편집 주석/LaTeX 수식/문장부호 제거 후 문자단위 substring
    3) 위 정규화 문자열에 대한 fuzzy(최장 공통 블록 >= 70%) 매칭
    진짜 환각(원문에 없는 인용)은 여전히 걸러지되, 리뷰어가 인용에 주석·수식을
    덧붙이거나 살짝 바꿔 쓴 정당한 지적은 살린다.
    """
    q = normalize_ws(quote)
    if len(q) < 8:
        return False
    T = normalize_ws(text)
    if q in T:
        return True

    cq = _canon(quote)
    ct = _canon(text)
    if len(cq) < 8:
        return False
    if cq in ct:
        return True

    # fuzzy: 정규화 인용이 원문 어딘가와 충분히 길게 연속 일치하면 인정
    if len(cq) >= 12:
        m = difflib.SequenceMatcher(None, cq, ct, autojunk=False).find_longest_match(
            0, len(cq), 0, len(ct))
        if m.size >= max(12, int(len(cq) * 0.7)):
            return True
    return False


def is_global_claim(quote: str) -> bool:
    """인용이 실제 원문 발췌가 아니라 편집주석/전역 서술인지 판별한다.

    참고문헌 전반·구조 문제처럼 특정 문장으로 인용할 수 없는 전역·구조 지적은
    reviewer 가 '[서지정보 확인 필요...]' 같은 대괄호 메모나 아주 짧은 라벨을
    quote 로 넣는다. 이런 항목은 발췌형 환각과 구분해 폐기하지 않고 살린다.
    """
    q = normalize_ws(quote)
    if len(q) < 8:
        return True
    # 대괄호 편집주석을 벗겨 실질 발췌가 거의 없으면 전역 지적으로 본다
    stripped = normalize_ws(_BRACKET_RE.sub("", quote))
    return len(stripped) < 8


def higher_severity(a: Severity, b: Severity) -> Severity:
    return a if SEVERITY_ORDER[a] <= SEVERITY_ORDER[b] else b
