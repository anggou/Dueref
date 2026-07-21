"""Stage 5. MD -> docx 재반영 (pandoc, 선택적 reference-doc 서식).

저자 기입/확인이 필요한 마커([TBD...], [...확인 필요], [...보강 필요])에는
pandoc comment-span 문법을 주입해 Word 메모(코멘트)로 변환한다.
"""
import re
from datetime import date
from pathlib import Path

from .workspace import Workspace

# 여는 대괄호가 마크다운 이스케이프(\[)된 형태도 매칭한다.
MARKER_RE = re.compile(r"\\?\[(?:TBD|[^\[\]]*확인 필요|[^\[\]]*보강 필요)[^\[\]]*\]")


def annotate_markers(md: str) -> tuple[str, int]:
    """마커를 Word 메모 anchor로 감싼다. (변환된 md, 메모 수) 반환.

    anchor 는 항상 \\[...\\] 리터럴로 정규화한다. 여는 대괄호가 이스케이프되지
    않은 채 comment-span 과 인접하면 참조 링크([x][])로 오파싱되거나, 반대로
    이스케이프가 span 여는 괄호를 죽여 메모가 소실되기 때문이다.
    """
    today = date.today().isoformat()
    count = 0

    def repl(m):
        nonlocal count
        count += 1
        marker = m.group(0)
        if marker.startswith("\\"):
            marker = marker[1:]          # \[... -> [...
        return (
            f'[저자 기입/확인 필요]{{.comment-start id="{count}" '
            f'author="duoref" date="{today}"}}'
            f"\\{marker}"                # 리터럴 대괄호로 고정
            f'[]{{.comment-end id="{count}"}}'
        )

    return MARKER_RE.sub(repl, md), count


def run_export(ws: Workspace, round_n: int, reference_doc: Path | None = None,
               annotate: bool = True) -> tuple[Path, int]:
    import pypandoc

    from .ingest import MD_FORMAT

    md = ws.paper_md.read_text(encoding="utf-8")
    n_comments = 0
    src_md = ws.paper_md
    if annotate:
        md, n_comments = annotate_markers(md)
        if n_comments:
            src_md = ws.working / "_export_annotated.md"
            src_md.write_text(md, encoding="utf-8")

    out = ws.export / f"paper_rev{round_n}.docx"
    extra = ["--wrap=none", f"--resource-path={ws.root}"]
    if reference_doc:
        extra.append(f"--reference-doc={reference_doc}")
    pypandoc.convert_file(
        str(src_md), to="docx", format=MD_FORMAT,
        outputfile=str(out), extra_args=extra,
    )
    if src_md != ws.paper_md:
        src_md.unlink(missing_ok=True)  # 주석본은 export 전용 임시 파일
    return out, n_comments
