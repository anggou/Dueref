"""duoref CLI: init -> review -> gate -> apply -> export (라운드 반복 가능)."""
import json
from pathlib import Path
from typing import Optional

import typer

from . import ingest, service
from .config import load_config
from .gate import run_gate
from .workspace import Workspace

app = typer.Typer(help="duoref: 이중 LLM(Claude+Gemini) 논문 리뷰·수정 파이프라인",
                  no_args_is_help=True, add_completion=False)


@app.command()
def init(paper_id: str,
         docx: Path = typer.Option(..., exists=True, help="논문 초고 docx"),
         journal: str = typer.Option("generic-sci", help="저널 프로파일명"),
         maturity: str = typer.Option("full-draft",
                                      help="pre-results | full-draft | final"),
         context: list[Path] = typer.Option([], help="추가 컨텍스트 MD 파일")):
    """워크스페이스 생성 + docx -> MD 변환 (Stage 0)."""
    load_config()
    ws = ingest.run_init(paper_id, docx, journal, maturity, list(context))
    typer.echo(f"워크스페이스 생성: {ws.root}")
    typer.echo(f"작업본: {ws.paper_md}")
    typer.echo((ws.working / "ingest_report.md").read_text(encoding="utf-8"))


@app.command()
def review(paper_id: str):
    """듀얼 독립 리뷰 + 합의 판정 (Stage 1+2). 실패 쪽만 재시도(resume)."""
    try:
        summary = service.run_review(paper_id, log=typer.echo)
    except RuntimeError:
        raise typer.Exit(code=1)
    rd = Workspace(paper_id).round_dir(summary["round"])
    typer.echo(f"리포트: {rd / 'consensus.md'}")
    typer.echo(f"사용량: {summary['usage']}")


@app.command()
def gate(paper_id: str,
         singles: bool = typer.Option(False, help="단독 의견도 심사(승격)"),
         auto_accept_minor: bool = typer.Option(False, help="minor 일괄 승인")):
    """승인 게이트 (Stage 3)."""
    ws = Workspace(paper_id)
    round_dir = ws.round_dir(ws.current_round())
    run_gate(round_dir, singles=singles, auto_accept_minor=auto_accept_minor)


@app.command()
def apply(paper_id: str):
    """승인 항목을 Claude Code가 paper.md에 반영 (Stage 4)."""
    summary = service.run_apply(paper_id, log=typer.echo)
    rd = Workspace(paper_id).round_dir(Workspace(paper_id).current_round())
    typer.echo(f"diff: {rd / 'changes.diff'}")


@app.command()
def export(paper_id: str,
           reference_doc: Optional[Path] = typer.Option(
               None, exists=True, help="서식 복원용 저널 템플릿 docx"),
           annotate: bool = typer.Option(
               True, help="저자 기입/확인 마커에 Word 메모 부착")):
    """MD -> docx 재반영 (Stage 5). 기본으로 저자 기입 마커에 Word 메모를 단다."""
    out, n_comments = service.run_export(paper_id, reference_doc, annotate=annotate)
    typer.echo(f"내보내기 완료: {out} (Word 메모 {n_comments}개)")


@app.command()
def status(paper_id: str):
    """라운드/지적/사용량 현황."""
    ws = Workspace(paper_id)
    meta = ws.load_meta()
    typer.echo(f"paper: {meta['paper_id']}  journal: {meta['journal']}  "
               f"maturity: {meta.get('maturity')}  round: {meta.get('round', 0)}")
    for rd in sorted(ws.rounds.glob("round-*")):
        cj = rd / "consensus.json"
        line = f"  {rd.name}:"
        if cj.exists():
            data = json.loads(cj.read_text(encoding="utf-8"))
            line += (f" 공통 {len(data.get('consensus', []))} / 단독 "
                     f"{len(data.get('singles_claude', [])) + len(data.get('singles_gemini', []))}"
                     f" / 상충 {len(data.get('conflicts', []))}")
        ap = rd / "approvals.yaml"
        if ap.exists():
            line += " | gate 완료"
        if (rd / "changes.diff").exists():
            line += " | apply 완료"
        uj = rd / "usage.json"
        if uj.exists():
            s = json.loads(uj.read_text(encoding="utf-8")).get("summary", {})
            line += f" | 호출 {s.get('calls')}회 in {s.get('input_tokens')} out {s.get('output_tokens')}"
        typer.echo(line)


@app.command()
def ui(port: int = typer.Option(8765, help="웹 UI 포트"),
       host: str = typer.Option("127.0.0.1", help="바인드 주소 (로컬 전용 권장)")):
    """웹 UI 실행 (Dash, 브라우저에서 http://127.0.0.1:8765)."""
    from .webdash.dash_app import app as dash_app

    typer.echo(f"duoref 웹 UI: http://{host}:{port}")
    dash_app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    app()
