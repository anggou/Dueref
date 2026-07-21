"""설정: API 키 입력(마스킹)·모델 변경·연결 테스트.

별도 페이지가 아니라 헤더 로고 클릭 시 뜨는 모달의 본문으로 쓰인다
(dash_app 에서 settings.layout() 을 모달 본문에 삽입). 콜백은 모듈 import 시 등록된다.
"""
from pathlib import Path

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, html, no_update

from ...config import load_config, masked_key, update_config_value, update_env_key


def _key_badge(masked, required=True):
    if masked:
        return dbc.Badge(f"설정됨 {masked}", color="success",
                         className="status-pill ms-1")
    return dbc.Badge("없음", color="danger" if required else "secondary",
                     className="status-pill ms-1")


def layout(**kwargs):
    cfg = load_config()
    return dbc.Row([
        dbc.Col(dbc.Card([
            dbc.CardHeader([html.I(className="bi bi-key me-2"), "API 키"]),
            dbc.CardBody([
                dbc.Label(["Gemini API 키",
                           _key_badge(masked_key("GEMINI_API_KEY"))],
                          className="form-label-sm"),
                dbc.Input(id="set-gemini", type="password", size="sm",
                          placeholder="새 키 입력 시에만 채울 것 (비우면 기존 유지)",
                          className="mb-1", autocomplete="off"),
                html.Div("발급: aistudio.google.com/apikey · pro 모델은 결제 연결된 "
                         "프로젝트 키 필요", className="form-text mb-3"),

                dbc.Label(["Anthropic API 키 (선택)",
                           _key_badge(masked_key("ANTHROPIC_API_KEY"), False)],
                          className="form-label-sm"),
                dbc.Input(id="set-anthropic", type="password", size="sm",
                          placeholder="비우면 기존 유지", className="mb-1",
                          autocomplete="off"),
                html.Div(f"현재 Claude 백엔드 = {cfg.claude_backend}"
                         + (" (claude -p 구독 사용, 키 불필요)"
                            if cfg.claude_backend == "cli" else ""),
                         className="form-text mb-3"),

                dbc.Label("Gemini 모델", className="form-label-sm"),
                dbc.Input(id="set-model", value=cfg.gemini_model, size="sm",
                          className="mb-1"),
                html.Div("유료: gemini-3.1-pro-preview / 무료 티어: gemini-3-flash-preview",
                         className="form-text mb-3"),

                dbc.Button([html.I(className="bi bi-save me-1"), "저장"],
                           id="set-save", color="primary", size="sm",
                           className="me-2"),
                dbc.Button([html.I(className="bi bi-plug me-1"),
                            "연결 테스트 (소형 호출)"], id="set-test",
                           outline=True, color="primary", size="sm"),
                html.Div(id="set-msg", className="mt-3"),
            ]),
        ], className="card-clean"), lg=7),
        dbc.Col(dbc.Card([
            dbc.CardHeader([html.I(className="bi bi-info-circle me-2"), "저장 위치"]),
            dbc.CardBody([
                html.P(["키 파일: ", html.Code(cfg.env_file)], className="small mb-1"),
                html.P(["모델 설정: ", html.Code("configs/default.yaml")],
                       className="small mb-1"),
                html.P("키 값은 저장소에 커밋되지 않으며(.gitignore), 화면에는 "
                       "끝 4자리만 표시된다.", className="small text-muted mb-0"),
            ]),
        ], className="card-clean"), lg=5),
    ], className="g-4")


@dash.callback(Output("set-msg", "children"),
               Input("set-save", "n_clicks"), Input("set-test", "n_clicks"),
               State("set-gemini", "value"), State("set-anthropic", "value"),
               State("set-model", "value"), prevent_initial_call=True,
               running=[(Output("set-test", "disabled"), True, False),
                        (Output("set-save", "disabled"), True, False)])
def handle(_s, _t, gemini_key, anthropic_key, model):
    trig = dash.ctx.triggered_id
    if trig == "set-save":
        cfg = load_config()
        env_path = Path(cfg.env_file)
        changed = []
        if (gemini_key or "").strip():
            update_env_key("GEMINI_API_KEY", gemini_key.strip(), env_path)
            changed.append("Gemini 키")
        if (anthropic_key or "").strip():
            update_env_key("ANTHROPIC_API_KEY", anthropic_key.strip(), env_path)
            changed.append("Anthropic 키")
        if (model or "").strip() and model.strip() != cfg.gemini_model:
            update_config_value("gemini_model", model.strip())
            changed.append(f"모델 -> {model.strip()}")
        detail = (", ".join(changed) + " 저장 완료. 설정 창을 다시 열면 반영된 "
                  "상태가 보인다.") if changed else "변경 사항이 없다."
        return dbc.Alert([html.I(className="bi bi-check-circle me-1"), detail],
                         color="success" if changed else "secondary",
                         className="py-2 mb-0")

    # 연결 테스트
    try:
        cfg = load_config()
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=cfg.gemini_api_key)
        n_models = len(list(client.models.list()))
        r = client.models.generate_content(
            model=cfg.gemini_model, contents="1+1=?",
            config=types.GenerateContentConfig(max_output_tokens=200),
        )
        return dbc.Alert(
            [html.I(className="bi bi-check-circle me-1"),
             f"키 정상 (모델 {n_models}개 조회). {cfg.gemini_model} 호출 성공: "
             f"{(r.text or '').strip()[:20]}"],
            color="success", className="py-2 mb-0")
    except Exception as e:
        msg = str(e)
        if "limit: 0" in msg:
            detail = ("이 키는 무료 티어라 해당 모델을 쓸 수 없다 (quota 0). "
                      "결제 연결 또는 flash 모델로 변경 필요.")
        elif "RESOURCE_EXHAUSTED" in msg:
            detail = "한도 초과 (spend cap 또는 rate limit). " + msg[:200]
        elif "API key" in msg or "PERMISSION" in msg or "401" in msg:
            detail = "키가 유효하지 않다. " + msg[:200]
        else:
            detail = msg[:300]
        return dbc.Alert(
            [html.I(className="bi bi-x-circle me-1"), detail],
            color="danger", className="py-2 mb-0")


# 페이지 라우트로 등록하지 않는다. 헤더 로고 클릭 -> 모달로만 노출된다.
# (dash_app.py 의 _open_settings 콜백이 이 layout() 을 모달 본문에 채운다.)
