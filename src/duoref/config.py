"""설정 로딩. 키 값은 저장소에 두지 않고 env_file(dotenv)에서 읽는다."""
import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS_DIR = REPO_ROOT / "configs"
WORKSPACE_DIR = REPO_ROOT / "workspace"


@dataclass
class Config:
    env_file: str
    claude_backend: str
    claude_cli_timeout: int
    claude_api_model: str
    gemini_model: str
    gemini_temperature: float
    gemini_max_output_tokens: int
    max_rounds: int

    @property
    def gemini_api_key(self) -> str:
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise RuntimeError(
                f"GEMINI_API_KEY 를 찾을 수 없다. env_file({self.env_file}) 또는 환경변수를 확인할 것."
            )
        return key


def _config_path(path: Path | None = None) -> Path:
    return path or Path(os.environ.get("DUOREF_CONFIG", CONFIGS_DIR / "default.yaml"))


def load_config(path: Path | None = None) -> Config:
    cfg_path = _config_path(path)
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    env_raw = str(data.get("env_file", ""))
    if env_raw:
        env_p = Path(env_raw)
        if not env_p.is_absolute():
            env_p = REPO_ROOT / env_p   # 상대경로는 저장소 루트 기준 (배포 이식성)
        env_raw = str(env_p)
    cfg = Config(
        env_file=env_raw,
        claude_backend=data.get("claude_backend", "cli"),
        claude_cli_timeout=int(data.get("claude_cli_timeout", 1800)),
        claude_api_model=data.get("claude_api_model", ""),
        gemini_model=data.get("gemini_model", "gemini-2.5-pro"),
        gemini_temperature=float(data.get("gemini_temperature", 0.2)),
        gemini_max_output_tokens=int(data.get("gemini_max_output_tokens", 32768)),
        max_rounds=int(data.get("max_rounds", 3)),
    )
    # 환경변수가 이미 있으면 덮어쓰지 않는다 (환경변수 우선 원칙)
    if cfg.env_file and Path(cfg.env_file).exists():
        load_dotenv(cfg.env_file, override=False)
    return cfg


def load_journal_profile(name: str) -> dict:
    path = CONFIGS_DIR / "journals" / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"저널 프로파일 없음: {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def update_env_key(key: str, value: str, env_path: Path | None = None):
    """env_file 의 KEY=VALUE 를 갱신(없으면 추가)하고 현재 프로세스 환경에도 반영."""
    if env_path is None:
        env_path = Path(load_config().env_file)
    lines, found = [], False
    if env_path.exists():
        for ln in env_path.read_text(encoding="utf-8").splitlines():
            if ln.strip().startswith(f"{key}="):
                lines.append(f"{key}={value}")
                found = True
            else:
                lines.append(ln)
    if not found:
        lines.append(f"{key}={value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[key] = value


def update_config_value(key: str, value: str, path: Path | None = None):
    """default.yaml 의 단일 스칼라 항목을 라인 교체로 갱신 (다른 주석 보존)."""
    cfg_path = _config_path(path)
    text = cfg_path.read_text(encoding="utf-8")
    pattern = rf"^{re.escape(key)}:.*$"
    if not re.search(pattern, text, flags=re.M):
        raise KeyError(f"설정 항목 없음: {key}")
    text = re.sub(pattern, f"{key}: {value}", text, flags=re.M)
    cfg_path.write_text(text, encoding="utf-8")


def masked_key(key_name: str) -> str:
    """키 존재 여부를 마스킹 표기로 반환 (값 노출 금지)."""
    v = os.environ.get(key_name, "")
    if not v:
        return ""
    return f"****{v[-4:]}" if len(v) > 8 else "****"
