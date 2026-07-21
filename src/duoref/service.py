"""파이프라인 오케스트레이션 서비스 계층. CLI와 웹 UI가 공유한다."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import consensus as consensus_mod
from .apply import run_apply as _apply
from .config import load_config, load_journal_profile
from .export import run_export as _export
from .schema import Review
from .usage import UsageTracker
from .workspace import Workspace

Log = Callable[[str], None]


def run_review(paper_id: str, log: Log = print) -> dict:
    """듀얼 리뷰 + 합의 판정. 부분 저장/재개 지원. 요약 dict 반환."""
    from .reviewers import claude_reviewer, gemini_reviewer

    cfg = load_config()
    ws = Workspace(paper_id)
    meta = ws.load_meta()
    round_n = int(meta.get("round", 0)) + 1
    round_dir = ws.round_dir(round_n)

    paper_text = ws.paper_md.read_text(encoding="utf-8")
    criteria = load_journal_profile(meta["journal"])["criteria"]
    ctx = [(n, t) for n, t in ws.context_texts() if n != "00-journal-criteria.md"]
    prior = consensus_mod.build_prior_summary(ws.rounds, round_n)
    maturity = meta.get("maturity", "full-draft")

    reviews: dict[str, Review] = {}
    paths = {"claude": round_dir / "claude_review.json",
             "gemini": round_dir / "gemini_review.json"}
    for name, p in paths.items():
        if p.exists():
            reviews[name] = Review.model_validate_json(p.read_text(encoding="utf-8"))
            log(f"{name}: 저장된 리뷰 재사용 ({len(reviews[name].items)}건)")

    trackers = {"claude": UsageTracker(), "gemini": UsageTracker()}
    fns = {
        "claude": lambda: claude_reviewer.review(paper_text, criteria, ctx, maturity,
                                                 cfg, trackers["claude"], prior),
        "gemini": lambda: gemini_reviewer.review(paper_text, criteria, ctx, maturity,
                                                 cfg, trackers["gemini"], prior),
    }
    todo = [n for n in fns if n not in reviews]
    tracker = UsageTracker()
    errors: dict[str, str] = {}

    if todo:
        log(f"round {round_n}: 리뷰 실행 {todo} "
            f"(Claude={cfg.claude_backend}, Gemini={cfg.gemini_model}) ...")
        with ThreadPoolExecutor(max_workers=2) as ex:
            futures = {n: ex.submit(fns[n]) for n in todo}
            for n, f in futures.items():
                try:
                    reviews[n] = f.result()
                    paths[n].write_text(reviews[n].model_dump_json(indent=2),
                                        encoding="utf-8")
                    log(f"{n}: {len(reviews[n].items)}건 "
                        f"(폐기 {len(reviews[n].dropped)}건) 저장")
                except Exception as e:
                    errors[n] = str(e)
        for n in todo:
            tracker.records += trackers[n].records

    if errors:
        tracker.save(round_dir / "usage.json")
        msgs = []
        for n, msg in errors.items():
            line = f"[실패] {n} 리뷰: {msg[:500]}"
            if "spending cap" in msg or "RESOURCE_EXHAUSTED" in msg:
                line += (" -> Gemini 한도/결제 문제. 해결 후 다시 실행하면 "
                         "성공한 리뷰는 재사용된다.")
            log(line)
            msgs.append(line)
        raise RuntimeError("; ".join(msgs))

    claude_rev, gemini_rev = reviews["claude"], reviews["gemini"]
    log("합의 판정 중 ...")
    result = consensus_mod.run_consensus(claude_rev, gemini_rev, paper_text, cfg, tracker)
    consensus_mod.write_report(result, claude_rev, gemini_rev, round_dir)

    meta["round"] = round_n
    ws.save_meta(meta)
    tracker.save(round_dir / "usage.json")

    summary = {
        "round": round_n,
        "claude_items": len(claude_rev.items),
        "gemini_items": len(gemini_rev.items),
        "consensus": len(result.consensus),
        "singles": len(result.singles_claude) + len(result.singles_gemini),
        "conflicts": len(result.conflicts),
        "usage": tracker.summary(),
    }
    log(f"공통 {summary['consensus']}건 / 단독 {summary['singles']}건 / "
        f"상충 {summary['conflicts']}건")
    return summary


def run_apply(paper_id: str, log: Log = print) -> dict:
    cfg = load_config()
    ws = Workspace(paper_id)
    round_dir = ws.round_dir(ws.current_round())
    tracker = UsageTracker()
    log("수정 적용 중 (claude -p) ...")
    summary = _apply(ws, round_dir, cfg, tracker)
    tracker.save(round_dir / "usage.json")
    log(f"적용 {summary.get('applied', 0)}건, 해소 확인 {summary.get('resolved', 0)}건")
    for u in summary.get("unresolved", []):
        log(f"  미해소: {u.get('id')} - {u.get('note', '')}")
    return summary


def run_export(paper_id: str, reference_doc: Path | None = None,
               annotate: bool = True) -> tuple[Path, int]:
    load_config()
    ws = Workspace(paper_id)
    return _export(ws, ws.current_round(), reference_doc, annotate=annotate)
