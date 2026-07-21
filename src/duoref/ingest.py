"""Stage 0. docx -> MD 작업본 변환 + 컨텍스트 수집 + 변환 손실 점검."""
import re
import shutil
from datetime import datetime
from pathlib import Path

from .config import load_journal_profile
from .workspace import Workspace, normalize_paper_id

# pandoc native markdown: 이미지 속성({width=...})과 수식($...$)을 보존해
# docx 왕복이 가능하다. 표는 LLM 가독성을 위해 pipe table 강제.
MD_FORMAT = "markdown-grid_tables-simple_tables-multiline_tables"


def run_init(paper_id: str, docx: Path, journal: str, maturity: str,
             context_files: list[Path]) -> Workspace:
    import pypandoc

    paper_id = normalize_paper_id(paper_id)
    ws = Workspace(paper_id)
    ws.create_dirs()

    # 원본 복사 (PARA 등 원본 위치는 읽기 전용으로 취급)
    src_docx = ws.source / "paper.docx"
    shutil.copy2(docx, src_docx)

    # docx -> MD (수식 LaTeX 보존, 미디어 추출, 줄바꿈 없음)
    pypandoc.convert_file(
        str(src_docx), to=MD_FORMAT, format="docx",
        outputfile=str(ws.paper_md),
        extra_args=["--wrap=none", f"--extract-media={ws.assets}"],
    )
    _relativize_asset_paths(ws)

    # 저널 프로파일 -> context
    profile = load_journal_profile(journal)
    (ws.context / "00-journal-criteria.md").write_text(
        f"# 심사 기준: {profile['name']}\n\n{profile['criteria']}", encoding="utf-8"
    )
    for cf in context_files:
        shutil.copy2(cf, ws.context / cf.name)

    _write_ingest_report(ws)

    ws.save_meta({
        "paper_id": paper_id,
        "source_docx": str(docx),
        "journal": journal,
        "maturity": maturity,
        "round": 0,
        "created": datetime.now().isoformat(timespec="seconds"),
    })
    return ws


def _relativize_asset_paths(ws: Workspace):
    """extract-media 절대경로를 workspace 상대경로(assets/...)로 정규화.

    절대경로(역슬래시 포함)는 docx 재변환 시 이미지 탐색에 실패하고
    워크스페이스 이동성도 해친다.
    """
    md = ws.paper_md.read_text(encoding="utf-8")
    for prefix in (str(ws.assets), str(ws.assets).replace("\\", "/")):
        md = md.replace(prefix, "assets")
    ws.paper_md.write_text(md, encoding="utf-8")


def _write_ingest_report(ws: Workspace):
    text = ws.paper_md.read_text(encoding="utf-8")
    n_math_inline = len(re.findall(r"(?<!\$)\$(?!\$)[^$\n]+\$(?!\$)", text))
    n_math_block = len(re.findall(r"\$\$[^$]+\$\$", text, flags=re.S))
    n_images = len(re.findall(r"!\[[^\]]*\]\(", text)) + len(re.findall(r"<img\s", text))
    n_tables = len(re.findall(r"^\s*\|.*\|\s*$", text, flags=re.M))
    n_tbd = len(re.findall(r"\[TBD", text, flags=re.I))  # [TBD] / [TBD: ...] 모두 집계
    unconverted = len(re.findall(r"\[math\]|OMML|EMBED Equation", text))
    report = f"""# Ingest 점검 리포트

- 변환 시각: {datetime.now().isoformat(timespec='seconds')}
- 본문 길이: {len(text):,} 자
- 수식: 인라인 {n_math_inline}개, 블록 {n_math_block}개 (LaTeX 보존)
- 이미지: {n_images}개 (assets/ 추출)
- 표 행: {n_tables}줄
- [TBD] 플레이스홀더: {n_tbd}개
- 변환 실패 의심 수식 마커: {unconverted}개

수식·표가 원본과 크게 다르면 pandoc 변환 옵션 조정 필요.
"""
    (ws.working / "ingest_report.md").write_text(report, encoding="utf-8")
