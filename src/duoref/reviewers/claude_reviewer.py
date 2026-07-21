"""Claude 심층 리뷰 (백엔드: cli 기본 / api 전환형). 재시도 1회."""
from ..config import Config
from ..llm import call_claude
from ..schema import Review
from ..usage import UsageTracker
from .base import build_review_prompt, parse_review


def review(paper_text: str, journal_criteria: str, context_texts: list[tuple[str, str]],
           maturity: str, cfg: Config, tracker: UsageTracker,
           prior_summary: str = "") -> Review:
    prompt = build_review_prompt(paper_text, journal_criteria, context_texts,
                                 maturity, prior_summary)
    last_err = None
    for attempt in range(2):
        raw = call_claude(prompt, cfg, tracker, purpose=f"review(attempt{attempt + 1})")
        try:
            model_name = cfg.claude_api_model if cfg.claude_backend == "api" else "claude-cli"
            return parse_review(raw, paper_text, "claude", model_name, id_prefix="C")
        except ValueError as e:
            last_err = e
    raise RuntimeError(f"Claude 리뷰 파싱 실패(재시도 포함): {last_err}")
