"""Stage 4. 승인 항목만 Claude Code(claude -p)가 paper.md에 반영 + 자가검증."""
import difflib
import json
from pathlib import Path

import yaml

from .config import Config
from .llm import call_claude, extract_json
from .schema import ConsensusResult
from .usage import UsageTracker
from .workspace import Workspace

APPLY_RULES = """수정 원칙 (엄수):
1. 아래 승인 항목만 수정한다. 인접 문장을 임의로 "개선"하지 않는다 (Surgical Changes).
2. 저자의 논조·용어·표기 스타일을 유지한다.
3. original_text 가 있는 항목은 해당 구절을 revised_text 로 정확히 대체한다.
4. 지시 기반 항목(원문 발췌 없음)은 quote 위치를 찾아 suggestion 취지대로 최소 수정한다.
5. 수정이 불가능하다고 판단되면 그 항목은 건드리지 말고 SKIPPED 로 보고한다.
6. 수식(LaTeX), 표, 이미지 링크는 지시가 없는 한 변경하지 않는다."""


def run_apply(ws: Workspace, round_dir: Path, cfg: Config, tracker: UsageTracker) -> dict:
    approvals_path = round_dir / "approvals.yaml"
    if not approvals_path.exists():
        raise FileNotFoundError("approvals.yaml 없음 (duoref gate 먼저 실행)")
    decisions = (yaml.safe_load(approvals_path.read_text(encoding="utf-8")) or {}).get(
        "decisions", {})
    result = ConsensusResult.model_validate_json(
        (round_dir / "consensus.json").read_text(encoding="utf-8"))
    by_id = {i.id: i for i in result.consensus}

    tasks = []
    for item_id, dec in decisions.items():
        if dec.get("decision") != "accept":
            continue
        if dec.get("type") == "single":
            tasks.append({"id": item_id, "mode": "instruction",
                          "claim": dec.get("claim", ""), "quote": dec.get("quote", ""),
                          "suggestion": dec.get("suggestion", "")})
        else:
            item = by_id.get(item_id)
            if not item:
                continue
            revised = dec.get("revised_text") or item.revised_text
            if item.original_text and not item.needs_manual:
                tasks.append({"id": item_id, "mode": "replace", "claim": item.claim,
                              "original_text": item.original_text, "revised_text": revised})
            else:
                tasks.append({"id": item_id, "mode": "instruction", "claim": item.claim,
                              "quote": item.original_text or "", "suggestion": revised})
    if not tasks:
        return {"applied": 0, "note": "승인 항목 없음"}

    before = ws.paper_md.read_text(encoding="utf-8")
    (round_dir / "paper_before.md").write_text(before, encoding="utf-8")

    plan = _build_plan(tasks)
    (round_dir / "apply_plan.md").write_text(plan, encoding="utf-8")

    report = _apply_with_claude(ws, plan, cfg, tracker)

    after = ws.paper_md.read_text(encoding="utf-8")
    diff = "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile="paper_before.md", tofile="paper.md"))
    (round_dir / "changes.diff").write_text(diff, encoding="utf-8")

    verify = _self_verify(after, tasks, cfg, tracker)
    unresolved = [v for v in verify if not v.get("resolved")]
    if unresolved:
        retry_tasks = [t for t in tasks if t["id"] in {v["id"] for v in unresolved}]
        _apply_with_claude(ws, _build_plan(retry_tasks) + "\n(재시도: 위 항목이 1차 적용에서 누락됨)",
                           cfg, tracker)
        after = ws.paper_md.read_text(encoding="utf-8")
        verify = _self_verify(after, tasks, cfg, tracker)
        diff = "".join(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile="paper_before.md", tofile="paper.md"))
        (round_dir / "changes.diff").write_text(diff, encoding="utf-8")

    summary = {
        "applied": len(tasks),
        "resolved": sum(1 for v in verify if v.get("resolved")),
        "unresolved": [v for v in verify if not v.get("resolved")],
        "claude_report": report[:2000],
    }
    (round_dir / "apply_report.json").write_text(
        json.dumps({"tasks": tasks, "verify": verify, "summary": summary},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def _build_plan(tasks: list[dict]) -> str:
    lines = ["# 승인된 수정 작업 지시서", "", APPLY_RULES, "", "## 승인 항목", ""]
    for t in tasks:
        lines.append(f"### {t['id']} ({t['mode']})")
        lines.append(f"- 지적: {t['claim']}")
        if t["mode"] == "replace":
            lines += ["- 원문 (이 구절을 찾아 정확히 대체):", "```",
                      t["original_text"], "```",
                      "- 대체문:", "```", t["revised_text"], "```", ""]
        else:
            lines += [f"- 위치 단서(quote): {t.get('quote', '')}",
                      f"- 수정 지시: {t.get('suggestion', '')}", ""]
    return "\n".join(lines)


def _apply_with_claude(ws: Workspace, plan: str, cfg: Config, tracker: UsageTracker) -> str:
    prompt = f"""working/paper.md 파일을 아래 작업 지시서에 따라 수정하라.

{plan}

완료 후 항목별 결과를 다음 JSON 배열로 보고하라 (다른 말 없이):
[{{"id": "K-01", "status": "DONE|SKIPPED", "note": "한 줄"}}]
"""
    return call_claude(
        prompt, cfg, tracker, purpose="apply",
        cwd=str(ws.root),
        allowed_tools="Read,Edit,Write,Grep,Glob",
        permission_mode="acceptEdits",
    )


def _self_verify(paper_text: str, tasks: list[dict], cfg: Config,
                 tracker: UsageTracker) -> list[dict]:
    items = json.dumps(
        [{"id": t["id"], "claim": t["claim"],
          "expected": t.get("revised_text") or t.get("suggestion", "")}
         for t in tasks], ensure_ascii=False)
    prompt = f"""아래는 수정 작업 후의 논문 원고와, 적용되었어야 할 수정 항목 목록이다.
각 항목이 원고에 실제로 반영되었는지 판정하라. 출력은 JSON 배열만:
[{{"id": "K-01", "resolved": true, "note": "한 줄"}}]

수정 항목:
{items}

수정 후 원고:
<<<PAPER_START>>>
{paper_text}
<<<PAPER_END>>>
"""
    raw = call_claude(prompt, cfg, tracker, purpose="apply-verify")
    try:
        data = extract_json(raw)
        return data if isinstance(data, list) else []
    except ValueError:
        return [{"id": t["id"], "resolved": False, "note": "검증 응답 파싱 실패"} for t in tasks]
