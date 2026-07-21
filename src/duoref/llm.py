"""LLM 호출 백엔드.

- Claude: cli(claude -p, 구독) 기본. --output-format json 으로 usage까지 회수.
  api 백엔드(anthropic SDK)는 ANTHROPIC_API_KEY 확보 시 config로 전환.
- Gemini: google-genai SDK, GEMINI_API_KEY (duoref/.env 참조).
- 취소: set_cancel_event()로 등록된 이벤트가 켜지면 진행 중인 claude -p 를
  트리킬하고 JobCancelled 를 던진다 (웹 UI 종료 감지용).
"""
import atexit
import json
import os
import shutil
import subprocess
import threading
import time

from .config import Config
from .usage import UsageTracker


class JobCancelled(RuntimeError):
    """웹 UI 종료 등으로 작업이 중단됨."""


_cancel_event: threading.Event | None = None
_ACTIVE_PROCS: set = set()
_procs_lock = threading.Lock()


def set_cancel_event(ev: threading.Event | None):
    """현재 잡의 취소 이벤트 등록 (단일 사용자, 잡 1개 가정)."""
    global _cancel_event
    _cancel_event = ev


def _cancelled() -> bool:
    return _cancel_event is not None and _cancel_event.is_set()


def _check_cancel():
    if _cancelled():
        raise JobCancelled("작업 중단됨 (웹 UI 종료 감지)")


def _kill_tree(proc: subprocess.Popen):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True)
        else:
            proc.kill()
    except Exception:
        pass


def kill_active_procs():
    """진행 중인 claude -p 프로세스 전부 종료 (취소/서버 종료 시)."""
    with _procs_lock:
        procs = list(_ACTIVE_PROCS)
    for p in procs:
        _kill_tree(p)


atexit.register(kill_active_procs)   # 서버 프로세스 종료 시 자식 고아 방지


def _claude_exe() -> str:
    exe = shutil.which("claude") or shutil.which("claude.cmd")
    if not exe:
        raise RuntimeError("claude CLI 를 찾을 수 없다 (PATH 확인).")
    return exe


def call_claude(prompt: str, cfg: Config, tracker: UsageTracker, purpose: str,
                cwd: str | None = None, allowed_tools: str | None = None,
                permission_mode: str | None = None) -> str:
    """Claude 호출. 기본은 텍스트 생성(도구 없음), apply 단계에서는 파일 편집 도구 허용."""
    _check_cancel()
    if cfg.claude_backend == "api":
        return _call_claude_api(prompt, cfg, tracker, purpose)
    return _call_claude_cli(prompt, cfg, tracker, purpose, cwd, allowed_tools, permission_mode)


def _call_claude_cli(prompt: str, cfg: Config, tracker: UsageTracker, purpose: str,
                     cwd: str | None, allowed_tools: str | None,
                     permission_mode: str | None) -> str:
    args = [_claude_exe(), "-p", "--output-format", "json"]
    if allowed_tools:
        args += ["--allowedTools", allowed_tools]
    if permission_mode:
        args += ["--permission-mode", permission_mode]
    t0 = time.time()
    proc = subprocess.Popen(
        args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8",
        errors="replace", cwd=cwd,
    )
    with _procs_lock:
        _ACTIVE_PROCS.add(proc)
    out_err: dict = {}

    def _comm():
        out_err["out"], out_err["err"] = proc.communicate(input=prompt)

    th = threading.Thread(target=_comm, daemon=True)
    th.start()
    try:
        # 1초 폴링: 취소 이벤트/타임아웃 감시
        while th.is_alive():
            th.join(timeout=1.0)
            if _cancelled():
                _kill_tree(proc)
                th.join(timeout=5)
                raise JobCancelled("claude -p 중단됨 (웹 UI 종료 감지)")
            if time.time() - t0 > cfg.claude_cli_timeout:
                _kill_tree(proc)
                th.join(timeout=5)
                raise RuntimeError(f"claude -p 타임아웃 ({cfg.claude_cli_timeout}s)")
    finally:
        with _procs_lock:
            _ACTIVE_PROCS.discard(proc)
    dur = time.time() - t0
    if proc.returncode != 0:
        err = (out_err.get("err") or "")[:2000]
        raise RuntimeError(f"claude -p 실패 (rc={proc.returncode}): {err}")
    raw = (out_err.get("out") or "").strip()
    try:
        data = json.loads(raw)
        usage = data.get("usage") or {}
        tracker.record(
            "claude-cli", data.get("model", "claude"), purpose,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            cost_usd=0.0,  # 구독 기반
            duration_s=dur,
            note="subscription",
        )
        result = data.get("result", "")
        if data.get("is_error"):
            raise RuntimeError(f"claude -p 오류 응답: {result[:2000]}")
        return result
    except json.JSONDecodeError:
        tracker.record("claude-cli", "claude", purpose, duration_s=dur, cost_usd=0.0,
                       note="json parse fallback")
        return raw


def _call_claude_api(prompt: str, cfg: Config, tracker: UsageTracker, purpose: str) -> str:
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("api 백엔드에는 anthropic 패키지가 필요하다: pip install anthropic")
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY 없음. claude_backend: cli 사용을 권장.")
    client = anthropic.Anthropic(api_key=key)
    t0 = time.time()
    msg = client.messages.create(
        model=cfg.claude_api_model, max_tokens=16000, temperature=0.2,
        messages=[{"role": "user", "content": prompt}],
    )
    tracker.record("claude-api", cfg.claude_api_model, purpose,
                   input_tokens=msg.usage.input_tokens,
                   output_tokens=msg.usage.output_tokens,
                   duration_s=time.time() - t0)
    return "".join(b.text for b in msg.content if b.type == "text")


def call_gemini(prompt: str, cfg: Config, tracker: UsageTracker, purpose: str,
                json_mode: bool = True) -> str:
    from google import genai
    from google.genai import types

    _check_cancel()
    client = genai.Client(api_key=cfg.gemini_api_key)
    gen_cfg = types.GenerateContentConfig(
        temperature=cfg.gemini_temperature,
        max_output_tokens=cfg.gemini_max_output_tokens,
        response_mime_type="application/json" if json_mode else "text/plain",
    )
    t0 = time.time()
    resp = client.models.generate_content(
        model=cfg.gemini_model, contents=prompt, config=gen_cfg,
    )
    dur = time.time() - t0
    _check_cancel()   # 호출 중 취소됐으면 결과를 쓰지 않고 즉시 중단
    um = getattr(resp, "usage_metadata", None)
    tracker.record(
        "gemini", cfg.gemini_model, purpose,
        input_tokens=getattr(um, "prompt_token_count", None) if um else None,
        output_tokens=getattr(um, "candidates_token_count", None) if um else None,
        duration_s=dur,
    )
    if not resp.text:
        raise RuntimeError("Gemini 빈 응답")
    return resp.text


def extract_json(text: str):
    """LLM 응답에서 JSON(배열/객체) 추출. 코드펜스, 앞뒤 잡담 허용."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    # 잘린(truncated) JSON 배열 복구: 완전한 최상위 객체만 모아 배열을 재구성한다.
    salvaged = _salvage_json_array(text)
    if salvaged is not None:
        return salvaged
    raise ValueError(f"JSON 추출 실패: {text[:300]}")


def _salvage_json_array(text: str):
    """토큰 한도로 배열이 중간에 잘린 응답에서 완결된 객체들만 회수한다.

    문자열 내부의 중괄호/따옴표를 무시하며 깊이 0의 {...} 블록만 수집한 뒤
    [obj, obj, ...] 로 재조립. 마지막 미완성 객체는 버린다.
    """
    start = text.find("[")
    if start == -1:
        return None
    objs: list[str] = []
    depth = 0
    obj_start = None
    in_str = False
    esc = False
    for i in range(start + 1, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                obj_start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and obj_start is not None:
                    objs.append(text[obj_start:i + 1])
                    obj_start = None
    if not objs:
        return None
    try:
        return json.loads("[" + ",".join(objs) + "]")
    except json.JSONDecodeError:
        return None
