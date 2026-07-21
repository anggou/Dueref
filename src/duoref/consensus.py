"""Stage 2. 두 리뷰 매칭 -> 공통/단독/상충 3분류 + 통합 수정안 합성 + 리포트."""
import json
from pathlib import Path

import yaml

from .config import Config
from .llm import call_claude, extract_json
from .schema import (ConflictItem, ConsensusItem, ConsensusResult, Review,
                     higher_severity, quote_in_text)
from .usage import UsageTracker


def run_consensus(claude_rev: Review, gemini_rev: Review, paper_text: str,
                  cfg: Config, tracker: UsageTracker) -> ConsensusResult:
    pairs = _judge_pairs(claude_rev, gemini_rev, cfg, tracker)
    c_by_id = {i.id: i for i in claude_rev.items}
    g_by_id = {i.id: i for i in gemini_rev.items}

    used_c, used_g = set(), set()
    matched, conflicts = [], []
    for p in pairs:
        cid, gid = p.get("claude_id"), p.get("gemini_id")
        if cid not in c_by_id or gid not in g_by_id:
            continue
        if cid in used_c or gid in used_g:
            continue
        verdict = p.get("verdict", "different")
        if verdict == "same":
            matched.append((c_by_id[cid], g_by_id[gid], p.get("reason", "")))
            used_c.add(cid); used_g.add(gid)
        elif verdict == "conflict":
            conflicts.append(ConflictItem(claude_item=c_by_id[cid],
                                          gemini_item=g_by_id[gid],
                                          reason=p.get("reason", "")))
            used_c.add(cid); used_g.add(gid)

    consensus = _synthesize(matched, paper_text, cfg, tracker) if matched else []
    singles_c = [i for i in claude_rev.items if i.id not in used_c]
    singles_g = [i for i in gemini_rev.items if i.id not in used_g]
    return ConsensusResult(consensus=consensus, singles_claude=singles_c,
                           singles_gemini=singles_g, conflicts=conflicts)


def _judge_pairs(claude_rev: Review, gemini_rev: Review, cfg: Config,
                 tracker: UsageTracker) -> list[dict]:
    # 저비용 필터: 같은 카테고리끼리만 후보쌍
    candidates = []
    for c in claude_rev.items:
        for g in gemini_rev.items:
            if c.category == g.category:
                candidates.append((c, g))
    if not candidates:
        return []

    lines = []
    for c, g in candidates:
        lines.append(json.dumps({
            "claude_id": c.id, "claude_claim": c.claim, "claude_quote": c.location.quote,
            "gemini_id": g.id, "gemini_claim": g.claim, "gemini_quote": g.location.quote,
        }, ensure_ascii=False))
    prompt = f"""두 심사자(claude, gemini)가 같은 논문에 남긴 지적사항 후보쌍 목록이다.
각 쌍에 대해 "동일한 문제를 지적하는가"를 판정하라.

판정 기준:
- same: 표현이 달라도 같은 대목의 같은 결함을 지적 (합의)
- conflict: 같은 대목에 대해 서로 반대 방향의 수정을 요구 (상충)
- different: 서로 다른 문제

후보쌍 (JSON Lines):
{chr(10).join(lines)}

출력은 JSON 배열만:
[{{"claude_id": "...", "gemini_id": "...", "verdict": "same|conflict|different", "reason": "한 줄 근거"}}]
"""
    raw = call_claude(prompt, cfg, tracker, purpose="consensus-judge")
    result = extract_json(raw)
    return result if isinstance(result, list) else []


def _synthesize(matched: list[tuple], paper_text: str, cfg: Config,
                tracker: UsageTracker) -> list[ConsensusItem]:
    blocks = []
    for k, (c, g, _reason) in enumerate(matched, 1):
        blocks.append(json.dumps({
            "id": f"K-{k:02d}",
            "quote_claude": c.location.quote, "claim_claude": c.claim,
            "suggestion_claude": c.suggestion,
            "quote_gemini": g.location.quote, "claim_gemini": g.claim,
            "suggestion_gemini": g.suggestion,
        }, ensure_ascii=False))
    prompt = f"""두 심사자가 합의한 지적사항 목록이다. 각 항목에 대해 두 수정안을 하나로 합성하라.

규칙:
1. original_text 는 논문 원문에서 글자 그대로 발췌한, 수정 대상이 되는 연속 구절이어야 한다
   (한 문장~한 문단, 두 심사자의 quote 를 포함하는 범위).
2. revised_text 는 original_text 를 대체할 완성된 문장(들). 두 suggestion 의 취지를 통합.
3. claim 은 통합 지적 한 줄. rationale 은 왜 이렇게 고치는지 한 줄.
4. 원고 언어(한국어)로 작성.

합의 항목:
{chr(10).join(blocks)}

논문 원문:
<<<PAPER_START>>>
{paper_text}
<<<PAPER_END>>>

출력은 JSON 배열만:
[{{"id": "K-01", "claim": "...", "original_text": "...", "revised_text": "...", "rationale": "..."}}]
"""
    raw = call_claude(prompt, cfg, tracker, purpose="consensus-synthesize")
    data = extract_json(raw)
    by_id = {d.get("id"): d for d in data if isinstance(d, dict)}

    items = []
    for k, (c, g, reason) in enumerate(matched, 1):
        kid = f"K-{k:02d}"
        d = by_id.get(kid, {})
        original = d.get("original_text", "")
        ok = quote_in_text(original, paper_text) if original else False
        items.append(ConsensusItem(
            id=kid, category=c.category,
            severity=higher_severity(c.severity, g.severity),
            section=c.location.section or g.location.section,
            claude_id=c.id, gemini_id=g.id,
            claim=d.get("claim") or c.claim,
            original_text=original,
            revised_text=d.get("revised_text", ""),
            rationale=d.get("rationale") or reason,
            needs_manual=not ok,
        ))
    return items


def build_prior_summary(rounds_dir: Path, upto_round: int) -> str:
    """이전 라운드에서 처리된 지적 요약 (중복 지적 방지용)."""
    lines = []
    for n in range(1, upto_round):
        rd = rounds_dir / f"round-{n:02d}"
        cj = rd / "consensus.json"
        if not cj.exists():
            continue
        result = ConsensusResult.model_validate_json(cj.read_text(encoding="utf-8"))
        decisions = {}
        ap = rd / "approvals.yaml"
        if ap.exists():
            decisions = (yaml.safe_load(ap.read_text(encoding="utf-8")) or {}).get("decisions", {})
        for item in result.consensus:
            dec = decisions.get(item.id, {}).get("decision", "미처리")
            lines.append(f"- [round {n}][{dec}] {item.claim}")
    return "\n".join(lines)


def write_report(result: ConsensusResult, claude_rev: Review, gemini_rev: Review,
                 round_dir: Path):
    (round_dir / "consensus.json").write_text(
        result.model_dump_json(indent=2), encoding="utf-8")

    cats = ["logic", "technical", "novelty", "structure", "reference", "language"]
    sevs = ["critical", "major", "minor"]
    matrix = {c: {s: 0 for s in sevs} for c in cats}
    for item in result.consensus:
        matrix[item.category][item.severity] += 1

    md = ["# 합의 리뷰 리포트 (consensus)", ""]
    md.append(f"- Claude 지적: {len(claude_rev.items)}건 (폐기 {len(claude_rev.dropped)}건)")
    md.append(f"- Gemini 지적: {len(gemini_rev.items)}건 (폐기 {len(gemini_rev.dropped)}건)")
    md.append(f"- 공통(consensus): {len(result.consensus)}건 / "
              f"단독: C {len(result.singles_claude)} + G {len(result.singles_gemini)}건 / "
              f"상충: {len(result.conflicts)}건")
    md += ["", "## 공통 지적 매트릭스 (카테고리 x 심각도)", "",
           "| category | critical | major | minor |", "|---|---|---|---|"]
    for c in cats:
        md.append(f"| {c} | {matrix[c]['critical']} | {matrix[c]['major']} | {matrix[c]['minor']} |")

    md += ["", "## 공통 지적 (자동 수정 후보)", ""]
    for item in result.consensus:
        flag = " [수동 확인 필요]" if item.needs_manual else ""
        md += [f"### {item.id} [{item.severity}/{item.category}] {item.claim}{flag}",
               f"- 근거: {item.rationale}",
               f"- 위치: {item.section} (C:{item.claude_id} / G:{item.gemini_id})", ""]
        if item.original_text:
            md += ["```diff"]
            md += [f"- {ln}" for ln in item.original_text.splitlines()]
            md += [f"+ {ln}" for ln in item.revised_text.splitlines()]
            md += ["```", ""]

    def _single_table(title, items):
        out = ["", f"## {title}", "",
               "| id | sev | cat | 지적 |", "|---|---|---|---|"]
        for i in items:
            out.append(f"| {i.id} | {i.severity} | {i.category} | {i.claim[:80]} |")
        return out

    if result.singles_claude:
        md += _single_table("단독 의견 (Claude만)", result.singles_claude)
    if result.singles_gemini:
        md += _single_table("단독 의견 (Gemini만)", result.singles_gemini)

    if result.conflicts:
        md += ["", "## 상충 의견 (자동 수정 금지, 사용자 판단)", ""]
        for cf in result.conflicts:
            md += [f"- C {cf.claude_item.id}: {cf.claude_item.claim}",
                   f"  G {cf.gemini_item.id}: {cf.gemini_item.claim}",
                   f"  사유: {cf.reason}", ""]

    (round_dir / "consensus.md").write_text("\n".join(md), encoding="utf-8")
