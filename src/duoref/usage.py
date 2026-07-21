"""API 호출 사용량·비용 추적 (5.8). 라운드별 usage.json 저장."""
import json
from datetime import datetime
from pathlib import Path


class UsageTracker:
    def __init__(self):
        self.records: list[dict] = []

    def record(self, provider: str, model: str, purpose: str,
               input_tokens: int | None = None, output_tokens: int | None = None,
               cost_usd: float | None = None, duration_s: float | None = None,
               note: str = ""):
        self.records.append({
            "ts": datetime.now().isoformat(timespec="seconds"),
            "provider": provider,
            "model": model,
            "purpose": purpose,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "duration_s": round(duration_s, 1) if duration_s is not None else None,
            "note": note,
        })

    def summary(self) -> dict:
        tot_in = sum(r["input_tokens"] or 0 for r in self.records)
        tot_out = sum(r["output_tokens"] or 0 for r in self.records)
        tot_cost = sum(r["cost_usd"] or 0.0 for r in self.records)
        return {"calls": len(self.records), "input_tokens": tot_in,
                "output_tokens": tot_out, "cost_usd": round(tot_cost, 4)}

    def save(self, path: Path):
        data = {"summary": self.summary(), "records": self.records}
        existing = []
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8")).get("records", [])
            except Exception:
                existing = []
        data["records"] = existing + self.records
        tot_in = sum(r["input_tokens"] or 0 for r in data["records"])
        tot_out = sum(r["output_tokens"] or 0 for r in data["records"])
        tot_cost = sum(r["cost_usd"] or 0.0 for r in data["records"])
        data["summary"] = {"calls": len(data["records"]), "input_tokens": tot_in,
                           "output_tokens": tot_out, "cost_usd": round(tot_cost, 4)}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
