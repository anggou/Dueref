"""Stage 3. 승인 게이트: 항목별 accept/reject/edit/skip -> approvals.yaml."""
from pathlib import Path

import click
import typer
import yaml

from .schema import ConsensusResult


def run_gate(round_dir: Path, singles: bool = False,
             auto_accept_minor: bool = False) -> Path:
    cj = round_dir / "consensus.json"
    if not cj.exists():
        raise FileNotFoundError(f"consensus.json 없음: {round_dir} (duoref review 먼저 실행)")
    result = ConsensusResult.model_validate_json(cj.read_text(encoding="utf-8"))

    decisions: dict[str, dict] = {}
    approvals_path = round_dir / "approvals.yaml"
    if approvals_path.exists():
        decisions = (yaml.safe_load(approvals_path.read_text(encoding="utf-8")) or {}).get(
            "decisions", {})

    typer.echo(f"공통 지적 {len(result.consensus)}건 승인 심사 시작 "
               f"(a=승인 r=거부 e=수정안 편집 s=보류 q=중단)\n")

    for item in result.consensus:
        if item.id in decisions:
            continue
        if auto_accept_minor and item.severity == "minor" and not item.needs_manual:
            decisions[item.id] = {"decision": "accept", "type": "consensus"}
            continue

        typer.echo("=" * 70)
        flag = " [수동 확인 필요: 원문 발췌 불일치]" if item.needs_manual else ""
        typer.echo(f"{item.id} [{item.severity}/{item.category}] {item.claim}{flag}")
        typer.echo(f"근거: {item.rationale}")
        typer.echo(f"위치: {item.section}\n")
        typer.echo("--- 원문 ---")
        typer.echo(item.original_text or "(원문 발췌 없음: 지시 기반 수정)")
        typer.echo("--- 수정안 ---")
        typer.echo(item.revised_text or "(수정안 없음)")
        typer.echo("")

        choice = typer.prompt("결정 [a/r/e/s/q]", default="s").strip().lower()
        if choice == "q":
            break
        if choice == "a":
            decisions[item.id] = {"decision": "accept", "type": "consensus"}
        elif choice == "r":
            decisions[item.id] = {"decision": "reject", "type": "consensus"}
        elif choice == "e":
            edited = click.edit(item.revised_text or item.claim)
            decisions[item.id] = {
                "decision": "accept", "type": "consensus",
                "revised_text": (edited or item.revised_text).strip(),
            }
        else:
            decisions[item.id] = {"decision": "skip", "type": "consensus"}

    if singles:
        all_singles = ([("claude", i) for i in result.singles_claude]
                       + [("gemini", i) for i in result.singles_gemini])
        typer.echo(f"\n단독 의견 {len(all_singles)}건 (승격 여부: y=승격 그 외=건너뜀)\n")
        for who, item in all_singles:
            if item.id in decisions:
                continue
            typer.echo("=" * 70)
            typer.echo(f"[{who}] {item.id} [{item.severity}/{item.category}] {item.claim}")
            typer.echo(f"인용: {item.location.quote}")
            typer.echo(f"제안: {item.suggestion}\n")
            if typer.prompt("승격? [y/N]", default="n").strip().lower() == "y":
                decisions[item.id] = {
                    "decision": "accept", "type": "single",
                    "claim": item.claim, "quote": item.location.quote,
                    "suggestion": item.suggestion,
                }

    approvals_path.write_text(
        yaml.safe_dump({"decisions": decisions}, allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    accepted = sum(1 for d in decisions.values() if d["decision"] == "accept")
    typer.echo(f"\n저장: {approvals_path} (승인 {accepted}건 / 총 {len(decisions)}건)")
    return approvals_path
