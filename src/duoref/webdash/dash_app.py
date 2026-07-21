"""duoref Dash 앱. sidekick과 동일 스택(Dash + dash-bootstrap-components)·디자인."""
import html as htmlesc
from pathlib import Path

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, dcc, html
from flask import abort, send_file

from ..workspace import Workspace

BASE = Path(__file__).parent

app = dash.Dash(
    __name__,
    use_pages=True,
    pages_folder="",                       # 페이지는 아래에서 명시적으로 등록
    assets_folder=str(BASE / "assets"),
    external_stylesheets=[
        dbc.themes.BOOTSTRAP, dbc.icons.BOOTSTRAP,
        "https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css",
    ],
    title="duoref",
    update_title=None,
    suppress_callback_exceptions=True,
)
server = app.server

# 페이지 등록 (import 시 dash.register_page 실행)
from .pages import gate, home, paper, settings  # noqa: E402,F401

header = html.Div(
    dbc.Container(
        html.Div(
            [
                html.Div(
                    [
                        html.Img(src="/assets/logo.png", height="30px",
                                 className="me-2"),
                        html.Span("duoref", className="app-title"),
                        html.Span("이중 LLM 논문 리뷰·수정",
                                  className="app-sub ms-2"),
                        html.I(className="bi bi-gear ms-2 brand-gear"),
                    ],
                    id="brand-logo", n_clicks=0, title="설정 열기",
                    className="d-flex align-items-center brand-logo",
                ),
                html.Div(
                    dbc.Button([html.I(className="bi bi-house me-1"), "홈"],
                               href="/", size="sm", outline=True,
                               color="secondary", className="btn-home"),
                    className="ms-auto d-flex",
                ),
            ],
            className="d-flex align-items-center",
        )
    ),
    className="page-header mb-4",
)

app.layout = html.Div([
    header,
    dbc.Container(dash.page_container, className="pb-5"),
    dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle([html.I(className="bi bi-gear me-2"),
                                        "설정"])),
        dbc.ModalBody(id="settings-body"),
    ], id="settings-modal", size="lg", scrollable=True, is_open=False),
    # 웹 생존 신호: 어떤 페이지든 열려 있으면 5초마다 하트비트를 보낸다.
    # 모든 탭이 닫히면 jobs 워치독이 실행 중인 라운드를 중단한다.
    dcc.Interval(id="hb-int", interval=5000),
    html.Div(id="hb-sink", style={"display": "none"}),
])


@app.callback(Output("settings-modal", "is_open"),
              Output("settings-body", "children"),
              Input("brand-logo", "n_clicks"), prevent_initial_call=True)
def _open_settings(n):
    if not n:
        return dash.no_update, dash.no_update
    return True, settings.layout()


@app.callback(Output("hb-sink", "children"), Input("hb-int", "n_intervals"))
def _heartbeat(_n):
    from . import jobs
    jobs.touch()
    return ""


# ── Flask 라우트 (파일 다운로드·산출물 뷰어) ──────────────────────────────

def _bad_name(s: str) -> bool:
    return any(c in s for c in ("/", "\\", "..")) or s.startswith(".")


@server.route("/download/<pid>/<name>")
def download(pid, name):
    if _bad_name(pid) or _bad_name(name):
        abort(404)
    ws = Workspace(pid)
    f = (ws.export / name).resolve()
    if not f.is_file() or ws.export.resolve() not in f.parents:
        abort(404)
    return send_file(str(f), as_attachment=True, download_name=name)


@server.route("/artifact/<pid>/<int:n>/<name>")
def artifact(pid, n, name):
    if _bad_name(pid) or _bad_name(name):
        abort(404)
    ws = Workspace(pid)
    f = (ws.rounds / f"round-{n:02d}" / name).resolve()
    if not f.is_file() or ws.rounds.resolve() not in f.parents:
        abort(404)
    body = htmlesc.escape(f.read_text(encoding="utf-8"))
    return (
        "<!DOCTYPE html><html lang='ko'><head><meta charset='utf-8'>"
        f"<title>{htmlesc.escape(name)}</title>"
        "<link rel='stylesheet' href='https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css'>"
        "<style>body{background:#f0f2f5;font-family:'Pretendard Variable',"
        "Pretendard,'Segoe UI','Malgun Gothic',sans-serif;padding:24px;}"
        "pre{font-family:inherit;background:#fff;border-radius:12px;"
        "padding:18px;white-space:pre-wrap;word-break:break-word;"
        "font-size:0.85rem;box-shadow:0 1px 4px rgba(0,0,0,0.08);}</style>"
        f"</head><body><pre>{body}</pre></body></html>"
    )
