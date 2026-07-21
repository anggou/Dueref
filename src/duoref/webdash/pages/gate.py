"""내 검토: 둘 다 지적한 항목 승인·편집, 한쪽만 지적한 항목 채택."""
import dash
import dash_bootstrap_components as dbc
import yaml
from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...schema import ConsensusResult
from ...workspace import Workspace

SEV_COLOR = {"critical": "danger", "major": "warning", "minor": "secondary"}


def _load(pid: str):
    ws = Workspace(pid)
    rd = ws.round_dir(ws.current_round())
    cj = rd / "consensus.json"
    if not cj.exists():
        return None, {}
    result = ConsensusResult.model_validate_json(cj.read_text(encoding="utf-8"))
    approvals = {}
    ap = rd / "approvals.yaml"
    if ap.exists():
        approvals = (yaml.safe_load(ap.read_text(encoding="utf-8")) or {}).get(
            "decisions", {})
    return result, approvals


def _badges(item):
    return [
        dbc.Badge(item.severity, color=SEV_COLOR[item.severity],
                  className="status-pill me-1"),
        dbc.Badge(item.category, color="light", text_color="dark",
                  className="status-pill border me-1"),
        html.Strong(item.id, className="me-2"),
    ]


def _consensus_card(item, prev):
    return dbc.Card([
        dbc.CardHeader(_badges(item) + (
            [dbc.Badge("직접 확인 필요", color="info", className="status-pill me-1")]
            if item.needs_manual else []
        ) + [html.Span(f"C:{item.claude_id} + G:{item.gemini_id}",
                       className="text-muted small ms-auto")],
            className="d-flex align-items-center"),
        dbc.CardBody([
            html.P(item.claim, className="mb-1"),
            html.P(f"근거: {item.rationale} | 위치: {item.section}",
                   className="small text-muted mb-2"),
            html.Div(item.original_text, className="diff-del small mb-2")
            if item.original_text else None,
            dbc.Label("수정안 (편집 가능)", className="form-label-sm"),
            dbc.Textarea(id={"t": "gtxt", "id": item.id},
                         value=prev.get("revised_text", item.revised_text),
                         rows=4, className="diff-add mb-2", size="sm"),
            dbc.RadioItems(
                id={"t": "gdec", "id": item.id},
                options=[{"label": "고치기", "value": "accept"},
                         {"label": "안 고침", "value": "reject"},
                         {"label": "나중에", "value": "skip"}],
                value=prev.get("decision"), inline=True,
                className="gate-radio",
            ),
        ]),
    ], className="card-clean mb-3")


def _single_card(who, item, prev):
    return dbc.Card([
        dbc.CardHeader([dbc.Badge(who, color="dark",
                                  className="status-pill me-1")] + _badges(item),
                       className="d-flex align-items-center py-2"),
        dbc.CardBody([
            html.P(item.claim, className="mb-1"),
            html.P(f"인용: {item.location.quote}", className="small text-muted mb-2"),
            dbc.Label("수정 지시 (편집 가능)", className="form-label-sm"),
            dbc.Textarea(id={"t": "gtxt", "id": item.id},
                         value=prev.get("suggestion", item.suggestion),
                         rows=3, className="mb-2", size="sm"),
            dbc.RadioItems(
                id={"t": "gdec", "id": item.id},
                options=[{"label": "이것도 고치기", "value": "accept"},
                         {"label": "안 고침", "value": "skip"}],
                value=prev.get("decision"), inline=True,
                className="gate-radio",
            ),
        ], className="py-2"),
    ], className="card-clean mb-2")


def layout(pid=None, **kwargs):
    if not pid or not Workspace(pid).exists():
        return dbc.Alert("등록된 논문이 없다.", color="warning")
    result, approvals = _load(pid)
    if result is None:
        return dbc.Alert("비교 결과가 없다. 리뷰를 먼저 실행할 것.", color="warning")

    consensus = [_consensus_card(i, approvals.get(i.id, {})) for i in result.consensus]
    singles = ([_single_card("Claude", i, approvals.get(i.id, {}))
                for i in result.singles_claude]
               + [_single_card("Gemini", i, approvals.get(i.id, {}))
                  for i in result.singles_gemini])
    conflicts = [
        dbc.Card(dbc.CardBody([
            html.P([dbc.Badge("C", color="dark", className="me-1"),
                    cf.claude_item.claim], className="small mb-1"),
            html.P([dbc.Badge("G", color="dark", className="me-1"),
                    cf.gemini_item.claim], className="small mb-1"),
            html.P(f"사유: {cf.reason}", className="small text-muted mb-0"),
        ], className="py-2"), className="card-clean border-warning mb-2")
        for cf in result.conflicts
    ]

    ws = Workspace(pid)
    return html.Div([
        dcc.Location(id="gate-loc", refresh=True),
        dcc.Store(id="gate-pid", data=pid),
        html.Div([
            html.H5([html.I(className="bi bi-ui-checks me-2"), "내 검토"],
                    className="mb-0 me-2"),
            dbc.Badge(f"{pid} / round {ws.current_round()}", color="dark",
                      className="status-pill"),
            dbc.Button([html.I(className="bi bi-arrow-left me-1"), "대시보드"],
                       href=f"/paper/{pid}", size="sm", outline=True,
                       color="secondary", className="ms-auto"),
        ], className="d-flex align-items-center mb-3"),

        html.H6([html.I(className="bi bi-people-fill me-2"),
                 f"둘 다 지적 (자동 수정 후보) - {len(result.consensus)}건"],
                className="sec-title"),
        *(consensus or [html.P("둘 다 지적한 항목 없음.", className="placeholder-text")]),

        html.H6([html.I(className="bi bi-person me-2"),
                 f"한쪽만 지적 (고칠지 선택) - {len(singles)}건"], className="sec-title mt-4"),
        *singles,

        *([html.H6([html.I(className="bi bi-exclamation-diamond me-2"),
                    "의견 엇갈림 (자동 수정 금지, 참고)"], className="sec-title mt-4")]
          + conflicts if conflicts else []),

        html.Div([
            dbc.Button([html.I(className="bi bi-save me-1"),
                        "검토 결과 저장"], id="gate-save",
                       color="primary", size="sm", className="me-2"),
            dbc.Button("취소", href=f"/paper/{pid}", size="sm", outline=True,
                       color="secondary"),
            html.Span(id="gate-msg", className="small text-muted ms-2"),
        ], className="gate-footer mt-4"),
    ])


@dash.callback(Output("gate-loc", "href"), Output("gate-msg", "children"),
               Input("gate-save", "n_clicks"),
               State({"t": "gdec", "id": ALL}, "value"),
               State({"t": "gtxt", "id": ALL}, "value"),
               State("gate-pid", "data"), prevent_initial_call=True)
def save(_n, dec_values, txt_values, pid):
    dec_ids = [s["id"]["id"] for s in ctx.states_list[0]]
    txt_ids = [s["id"]["id"] for s in ctx.states_list[1]]
    decs = dict(zip(dec_ids, dec_values))
    txts = dict(zip(txt_ids, txt_values))

    ws = Workspace(pid)
    rd = ws.round_dir(ws.current_round())
    result = ConsensusResult.model_validate_json(
        (rd / "consensus.json").read_text(encoding="utf-8"))
    singles = {i.id: i for i in result.singles_claude + result.singles_gemini}

    decisions = {}
    for item in result.consensus:
        dec = decs.get(item.id, "skip")
        entry = {"decision": dec, "type": "consensus"}
        txt = (txts.get(item.id) or "").strip()
        if dec == "accept" and txt and txt != item.revised_text.strip():
            entry["revised_text"] = txt
        decisions[item.id] = entry
    for sid, item in singles.items():
        if decs.get(sid) != "accept":
            continue
        txt = (txts.get(sid) or "").strip()
        decisions[sid] = {
            "decision": "accept", "type": "single",
            "claim": item.claim, "quote": item.location.quote,
            "suggestion": txt or item.suggestion,
        }
    (rd / "approvals.yaml").write_text(
        yaml.safe_dump({"decisions": decisions}, allow_unicode=True,
                       sort_keys=False, width=1000), encoding="utf-8")
    return f"/paper/{pid}", no_update


dash.register_page(__name__, path_template="/gate/<pid>", name="검토", layout=layout)
