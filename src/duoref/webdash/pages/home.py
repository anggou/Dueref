"""홈: 워크스페이스 목록 + 새 논문 등록 (Stage 0)."""
import base64
import shutil
import tempfile
from pathlib import Path

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, dcc, html, no_update

from ... import ingest
from ...config import CONFIGS_DIR, WORKSPACE_DIR, load_config
from ...workspace import Workspace, normalize_paper_id

def _journals():
    return sorted(p.stem for p in (CONFIGS_DIR / "journals").glob("*.yaml"))


def _papers():
    out = []
    if WORKSPACE_DIR.exists():
        for d in sorted(WORKSPACE_DIR.iterdir()):
            ws = Workspace(d.name)
            if ws.exists():
                out.append(ws.load_meta())
    return out


def _paper_table():
    papers = _papers()
    if not papers:
        return html.P("아직 등록된 논문이 없다. 오른쪽에서 docx를 등록할 것.",
                      className="placeholder-text mb-0")
    head = html.Thead(html.Tr([html.Th("paper"), html.Th("저널"),
                               html.Th("원고 단계"), html.Th("라운드"), html.Th("")]))
    rows = []
    for p in papers:
        rows.append(html.Tr([
            html.Td(html.Strong(p["paper_id"])),
            html.Td(p["journal"]),
            html.Td(p.get("maturity", "-")),
            html.Td(p.get("round", 0)),
            html.Td(dbc.Button([html.I(className="bi bi-arrow-right me-1"), "열기"],
                               href=f"/paper/{p['paper_id']}", size="sm",
                               color="primary"), className="text-end"),
        ]))
    return dbc.Table([head, html.Tbody(rows)], hover=True, className="mb-0")


def layout(**kwargs):
    return dbc.Row([
        dcc.Location(id="init-loc", refresh=True),
        dbc.Col(
            dbc.Card([
                dbc.CardHeader([html.I(className="bi bi-files me-2"), "논문 목록"]),
                dbc.CardBody(_paper_table(), className="p-0"),
            ], className="card-clean"),
            lg=7,
        ),
        dbc.Col(
            dbc.Card([
                dbc.CardHeader([html.I(className="bi bi-file-earmark-plus me-2"),
                                "새 논문 등록"]),
                dbc.CardBody([
                    dbc.Label("paper id", className="form-label-sm"),
                    dbc.Input(id="init-pid", placeholder="예: flame-image",
                              className="mb-3", size="sm"),
                    dbc.Label("원고 docx", className="form-label-sm"),
                    dcc.Upload(
                        id="init-docx",
                        children=html.Div(id="init-docx-label", children=[
                            html.I(className="bi bi-cloud-arrow-up me-1"),
                            "docx 파일을 끌어오거나 클릭"]),
                        accept=".docx", multiple=False, className="upload-box mb-3",
                    ),
                    dbc.Row([
                        dbc.Col([
                            dbc.Label("저널 프로파일", className="form-label-sm"),
                            dbc.Select(id="init-journal",
                                       options=[{"label": j, "value": j}
                                                for j in _journals()],
                                       value="generic-sci", size="sm"),
                        ]),
                        dbc.Col([
                            dbc.Label("원고 단계", className="form-label-sm"),
                            dbc.Select(id="init-maturity", options=[
                                {"label": "pre-results (실험 전)", "value": "pre-results"},
                                {"label": "full-draft (본문 완성)", "value": "full-draft"},
                                {"label": "final (제출 직전)", "value": "final"},
                            ], value="full-draft", size="sm"),
                        ]),
                    ], className="mb-3"),
                    dbc.Button([html.I(className="bi bi-box-arrow-in-down me-1"),
                                "등록 + 변환"], id="init-go", color="primary",
                               size="sm"),
                    html.Div(id="init-msg", className="mt-2"),
                ]),
            ], className="card-clean"),
            lg=5,
        ),
    ], className="g-4")


@dash.callback(Output("init-docx-label", "children"),
               Input("init-docx", "filename"), prevent_initial_call=True)
def show_filename(name):
    return [html.I(className="bi bi-file-earmark-word me-1"), name or ""]


@dash.callback(Output("init-loc", "href"), Output("init-msg", "children"),
               Input("init-go", "n_clicks"),
               State("init-pid", "value"), State("init-docx", "contents"),
               State("init-docx", "filename"), State("init-journal", "value"),
               State("init-maturity", "value"), prevent_initial_call=True,
               running=[(Output("init-go", "disabled"), True, False)])
def do_init(_n, pid, contents, filename, journal, maturity):
    pid = (pid or "").strip()
    if not pid or not contents:
        return no_update, dbc.Alert("paper id와 docx 파일을 모두 입력할 것.",
                                    color="warning", className="py-2 mb-0")
    try:
        load_config()
        pid = normalize_paper_id(pid)
        data = base64.b64decode(contents.split(",", 1)[1])
        tmp = Path(tempfile.mkdtemp()) / (filename or "paper.docx")
        tmp.write_bytes(data)
        ws = ingest.run_init(pid, tmp, journal, maturity, [])
        shutil.rmtree(tmp.parent, ignore_errors=True)
        return f"/paper/{ws.paper_id}", no_update
    except Exception as e:
        return no_update, dbc.Alert(str(e)[:300], color="danger",
                                    className="py-2 mb-0")


dash.register_page(__name__, path="/", name="홈", layout=layout)
