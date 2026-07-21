"""무료 티어 키로 호출 가능한 Gemini 모델 프로브 (소형 요청)."""
import sys

from duoref.config import load_config
from google import genai
from google.genai import types

sys.stdout.reconfigure(encoding="utf-8")
cfg = load_config()
client = genai.Client(api_key=cfg.gemini_api_key)

candidates = [
    "gemini-3.1-pro-preview",
    "gemini-3-pro-preview",
    "gemini-2.5-pro",
    "gemini-3.1-flash-preview",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-flash-latest",
]
for m in candidates:
    try:
        r = client.models.generate_content(
            model=m, contents="1+1=?",
            config=types.GenerateContentConfig(max_output_tokens=200),
        )
        print(f"OK    {m}: {(r.text or '').strip()[:20]!r}")
    except Exception as e:
        msg = str(e)
        if "RESOURCE_EXHAUSTED" in msg:
            reason = "quota 0 (무료 티어 불가)" if "limit: 0" in msg else "quota 초과"
        elif "NOT_FOUND" in msg or "404" in msg:
            reason = "모델 없음"
        else:
            reason = msg[:60]
        print(f"FAIL  {m}: {reason}")
