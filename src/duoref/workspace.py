"""워크스페이스 경로와 메타데이터 관리."""
import re
from datetime import datetime
from pathlib import Path

import yaml

from .config import WORKSPACE_DIR

# paper_id는 URL 경로(/paper/<id>)와 폴더명으로 그대로 쓰인다.
# 한글 등 비ASCII가 들어가면 브라우저/서버 간 URL 인코딩이 어긋나(UTF-8 vs CP949)
# 워크스페이스를 못 찾는 문제가 생기므로, 영문 소문자/숫자/하이픈/밑줄만 허용한다.
_PAPER_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]*$")


def normalize_paper_id(raw: str) -> str:
    """paper_id를 ASCII 슬러그로 정규화한다.

    - 앞뒤 공백 제거, 소문자화
    - 내부 공백(연속 포함)을 하이픈으로 치환
    - 결과가 [영소문자/숫자로 시작] + [영소문자/숫자/하이픈/밑줄] 이 아니면 거부

    한글 등 비ASCII 입력은 안전한 자동 변환이 불가하므로 명시적으로 거부한다.
    """
    s = (raw or "").strip().lower()
    s = re.sub(r"\s+", "-", s)
    if not _PAPER_ID_RE.fullmatch(s):
        raise ValueError(
            "paper id는 영문 소문자/숫자/하이픈(-)/밑줄(_)만 쓸 수 있고 "
            "영문 또는 숫자로 시작해야 한다 (한글 불가). 예: flame-image"
        )
    return s


class Workspace:
    def __init__(self, paper_id: str):
        self.paper_id = paper_id
        self.root = WORKSPACE_DIR / paper_id
        self.source = self.root / "source"
        self.working = self.root / "working"
        self.assets = self.root / "assets"
        self.context = self.root / "context"
        self.rounds = self.root / "rounds"
        self.export = self.root / "export"

    @property
    def paper_md(self) -> Path:
        return self.working / "paper.md"

    @property
    def meta_path(self) -> Path:
        return self.root / "meta.yaml"

    def exists(self) -> bool:
        return self.meta_path.exists()

    def create_dirs(self):
        for d in (self.source, self.working, self.assets, self.context, self.rounds, self.export):
            d.mkdir(parents=True, exist_ok=True)

    def load_meta(self) -> dict:
        if not self.exists():
            raise FileNotFoundError(f"워크스페이스 없음: {self.root} (duoref init 먼저 실행)")
        return yaml.safe_load(self.meta_path.read_text(encoding="utf-8"))

    def save_meta(self, meta: dict):
        meta["updated"] = datetime.now().isoformat(timespec="seconds")
        self.meta_path.write_text(
            yaml.safe_dump(meta, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

    def round_dir(self, n: int) -> Path:
        d = self.rounds / f"round-{n:02d}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def current_round(self) -> int:
        return int(self.load_meta().get("round", 0))

    def context_texts(self) -> list[tuple[str, str]]:
        out = []
        if self.context.exists():
            for p in sorted(self.context.glob("*.md")):
                out.append((p.name, p.read_text(encoding="utf-8")))
        return out
