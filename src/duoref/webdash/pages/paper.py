"""논문 대시보드: 라운드 탭형 리뷰 파이프라인 보드 (모달 게이트·모달 리뷰결과)."""
import json
import re
import urllib.parse

import dash
import dash_bootstrap_components as dbc
import yaml
from dash import (ALL, Input, Output, State, clientside_callback, ctx, dcc,
                  html, no_update)

from ... import service
from ...config import load_config
from ...schema import ConsensusResult
from ...workspace import Workspace
from ..jobs import JOBS, cancel_job, start_job
from .gate import _consensus_card, _single_card

ACCENT = "#1565C0"
PALE = "#d4d8dd"
CLAUDE_COLOR = "#e2703a"
GEMINI_COLOR = "#1a73e8"

SEV_COLOR = {"critical": "danger", "major": "warning", "minor": "secondary"}


def _running(pid):
    job = JOBS.get(pid)
    if job and job["status"] == "running":
        return job["action"]
    return None


def _review_status(ws, sel):
    rd = ws.rounds / f"round-{sel:02d}"
    cj = rd / "consensus.json"
    if not cj.exists():
        return False, []
    result = ConsensusResult.model_validate_json(cj.read_text(encoding="utf-8"))
    data = {}
    ap = rd / "approvals.yaml"
    if ap.exists():
        data = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
    decs = data.get("decisions", {})
    pending = []
    if result.consensus and any(i.id not in decs for i in result.consensus):
        pending.append("둘 다 지적")
    singles = result.singles_claude + result.singles_gemini
    if singles and any(i.id not in decs for i in singles):
        pending.append("한쪽만 지적")
    if result.conflicts and not data.get("conflict_reviewed"):
        pending.append("의견 엇갈림")
    return len(pending) == 0, pending


def _round_state(pid, ws, sel):
    action = _running(pid)
    curr = ws.current_round()
    reviewing = action == "review" and sel == curr + 1
    applying = action == "apply" and sel == curr
    rd = ws.rounds / f"round-{sel:02d}"

    def _review_stat(name):
        f = rd / f"{name}_review.json"
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))
            return "done", {"n": len(data.get("items", [])),
                            "dropped": len(data.get("dropped", []))}
        return ("running" if reviewing else "idle"), {}

    c_state, c_stat = _review_stat("claude")
    g_state, g_stat = _review_stat("gemini")

    counts = {}
    if (rd / "consensus.json").exists():
        data = json.loads((rd / "consensus.json").read_text(encoding="utf-8"))
        counts = {
            "consensus": len(data.get("consensus", [])),
            "singles": len(data.get("singles_claude", []))
            + len(data.get("singles_gemini", [])),
            "conflicts": len(data.get("conflicts", [])),
        }
        k_state = "done"
    elif reviewing and c_state == "done" and g_state == "done":
        k_state = "running"
    else:
        k_state = "hidden"

    return {
        "sel": sel,
        "reviewing": reviewing,
        "applying": applying,
        "claude": (c_state, c_stat),
        "gemini": (g_state, g_stat),
        "consensus": k_state,
        "counts": counts,
        "gate_done": (rd / "approvals.yaml").exists(),
        "all_reviewed": _review_status(ws, sel)[0],
        "pending": _review_status(ws, sel)[1],
        "apply_done": (rd / "changes.diff").exists(),
        "export_done": (ws.export / f"paper_rev{sel}.docx").exists(),
        "is_current": sel == (curr + 1 if reviewing else curr),
    }


def _rounds_list(ws):
    return sorted(int(p.name.split("-")[1]) for p in ws.rounds.glob("round-*"))


def _can_advance(ws):
    """새 라운드로 넘어갈 수 있는지 (bool, 사유) 판정.

    현재 라운드의 '둘 다 지적'(consensus)을 검토·반영해야 다음 라운드로 갈 수 있다.
    - 아직 라운드가 없으면 진행 가능.
    - changes.diff 가 있으면(이미 반영) 진행 가능.
    - consensus 항목이 없으면 진행 가능.
    - approvals.yaml 에 accept 결정이 하나라도 있으면 진행 가능.
    그 외에는 (False, 안내문).
    """
    curr = ws.current_round()
    if curr == 0:
        return True, ''
    rd = ws.rounds / f"round-{curr:02d}"
    if (rd / "changes.diff").exists():
        return True, ''
    cj = rd / "consensus.json"
    if cj.exists():
        data = json.loads(cj.read_text(encoding="utf-8"))
        if len(data.get("consensus", [])) == 0:
            return True, ''
    ap = rd / "approvals.yaml"
    if ap.exists():
        import yaml as _yaml
        decs = (_yaml.safe_load(ap.read_text(encoding="utf-8")) or {}).get(
            "decisions", {})
        if any(d.get("decision") == "accept" for d in decs.values()):
            return True, ''
    return False, (f"round {curr}의 '둘 다 지적'을 먼저 검토할 것: "
                   "의견 비교에서 검토 저장 → 원고에 반영 후 새 라운드 가능")


def _default_round(pid, ws):
    if _running(pid) == "review":
        return ws.current_round() + 1
    return max(ws.current_round(), 1)


def _state_sig(pid, ws, sel):
    """현재 상태의 지문. 값이 바뀔 때만 화면을 다시 그리기 위한 비교용."""
    parts = [str(sel)]
    job = JOBS.get(pid)
    if job:
        parts += [job["action"], job["status"], str(len(job["log"]))]
    for n in _rounds_list(ws):
        rd = ws.rounds / f"round-{n:02d}"
        for f in ("claude_review.json", "gemini_review.json",
                  "consensus.json", "changes.diff"):
            parts.append("1" if (rd / f).exists() else "0")
        ap = rd / "approvals.yaml"
        parts.append(str(int(ap.stat().st_mtime)) if ap.exists() else "0")
    parts.append(str(len(list(ws.export.glob("*.docx")))))
    return "|".join(parts)


def _arrow_img(side, state, animate=False):
    """리뷰어 노드에서 합의 육각형으로 내려오는 곡선 화살표(SVG)를 생성한다.

    state=="done" 일 때만 화살표가 그려지고, animate 이면 그려지는
    애니메이션(dash-offset)과 화살촉 fade-in 을 적용한다. side 에 따라
    좌/우 곡선과 색을 다르게 한다. data-uri 로 인코딩해 html.Img 로 반환.
    """
    on = state == "done"
    color = CLAUDE_COLOR if side == "claude" else GEMINI_COLOR
    if side == "claude":
        main = "M175,6 C175,88 202,126 236,132"
        head = "M258,132 L240,124 L245,132 L240,140 Z"
    else:
        main = "M525,6 C525,88 498,126 464,132"
        head = "M442,132 L460,124 L455,132 L460,140 Z"
    hdr = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 240" '
           'preserveAspectRatio="none">')
    flt = ('<filter id="f" x="-50%" y="-50%" width="200%" height="200%">'
           '<feDropShadow dx="0" dy="2" stdDeviation="4" flood-color="'
           f'{color}" flood-opacity="0.5"/></filter>')
    if not on:
        svg = hdr + "</svg>"
    elif animate:
        svg = (hdr
               + '<style>.m{stroke-dasharray:1;stroke-dashoffset:1;animation:d .8s '
               '.1s ease-out forwards}.h{opacity:0;animation:o .3s .8s forwards}'
               '@keyframes d{to{stroke-dashoffset:0}}@keyframes o{to{opacity:1}}</style>'
               + flt
               + f'<path class="m" pathLength="1" d="{main}" stroke="{color}" '
               'stroke-width="4" fill="none" stroke-linecap="round" filter="url(#f)"/>'
               + f'<path class="h" d="{head}" fill="{color}" filter="url(#f)"/></svg>')
    else:
        svg = (hdr + flt
               + f'<path d="{main}" stroke="{color}" stroke-width="4" fill="none" '
               'stroke-linecap="round" filter="url(#f)"/>'
               + f'<path d="{head}" fill="{color}" filter="url(#f)"/></svg>')
    return html.Img(
        src="data:image/svg+xml;charset=utf-8," + urllib.parse.quote(svg),
        className="merge-arrow")


def _reviewer_node(side, title, model, state, stat):
    icon = "bi-robot" if side == "claude" else "bi-stars"
    clickable = state == "done"
    if state == "running":
        status = html.Span([
            dbc.Spinner(size="sm", color="primary"),
            html.Span(" 리뷰 중", className="ms-1"),
        ], className="rev-status text-primary")
    elif state == "done":
        extra = f" (제외 {stat['dropped']})" if stat.get("dropped") else ""
        status = html.Span([
            html.I(className="bi bi-check-circle-fill rev-check me-1"),
            f"{stat.get('n', 0)}건 지적{extra}",
            html.Span("클릭: 상세", className="rev-more ms-2"),
        ], className="rev-status")
    else:
        status = html.Span([
            html.I(className="bi bi-circle rev-check me-1"), "대기",
        ], className="rev-status text-muted")
    card = html.Div([
        html.Div([
            html.Div([
                html.Div(title, className="rev-name"),
                html.Div(model, className="rev-model"),
            ]),
            html.I(className=f"bi {icon} rev-icon"),
        ], className="rev-head"),
        html.Div(className="rev-div"),
        status,
    ], className=f"flow-node flow-reviewer {side}-side flow-{state}"
        + (" rev-click" if clickable else ""))
    if state == "running":
        return html.Div(card, className=f"rev-glowwrap {side}-glow")
    if clickable:
        return html.Div(card, id={"t": "revbox", "side": side}, n_clicks=0)
    return html.Div(card)


def _merge_zone(c_state, g_state, hex_state, counts, applying, animate, done, apply_node):
    """양쪽 화살표와 가운데 합의 육각형을 배치하는 병합 영역."""
    if hex_state == "hidden":
        hexnode = None
    else:
        cls = ("hex-pop " if animate else "") + ("hex-applying" if applying else "")
        hexnode = html.Div(
            _consensus_hex(hex_state, counts or {}, done, apply_node),
            className=cls.strip())
    return html.Div([
        _arrow_img("claude", c_state, animate=animate),
        _arrow_img("gemini", g_state, animate=animate),
        html.Div(hexnode, className="hexpos"),
    ], className="merge-zone")


def _category_done(ws, sel):
    rd = ws.rounds / f"round-{sel:02d}"
    cj = rd / "consensus.json"
    if not cj.exists():
        return {"single": False, "consensus": False, "conflict": False}
    result = ConsensusResult.model_validate_json(cj.read_text(encoding="utf-8"))
    data = {}
    ap = rd / "approvals.yaml"
    if ap.exists():
        data = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
    decs = data.get("decisions", {})
    singles = result.singles_claude + result.singles_gemini
    return {
        "consensus": not any(i.id not in decs for i in result.consensus),
        "single": not any(i.id not in decs for i in singles),
        "conflict": not result.conflicts or bool(data.get("conflict_reviewed")),
    }


def _kchip(kind, label, n, hero=False, done=False):
    check = (html.Div(html.I(className="bi bi-check-lg"), className="kc-check")
             if done else None)
    return html.Div([
        check,
        html.Div(n, className="kc-num"),
        html.Div(label, className="kc-label"),
    ], id={"t": "kchip", "kind": kind}, n_clicks=0,
        className="kchip" + (" kc-hero" if hero else "")
        + (" kc-done" if done else ""))


def _bulk_toolbar(kind):
    skip_label = "전부 나중에" if kind == "consensus" else "전부 안 고침"
    return html.Div([
        html.Span("일괄:", className="text-muted small me-2"),
        dbc.Button([html.I(className="bi bi-check-all me-1"), "전부 고치기"],
                   id="gm-all-accept", size="sm", color="success", outline=True,
                   className="me-2"),
        dbc.Button([html.I(className="bi bi-slash-circle me-1"), skip_label],
                   id="gm-all-skip", size="sm", color="secondary", outline=True),
    ], className="gate-bulk mb-3 d-flex align-items-center")


def _consensus_hex(state, counts, done, apply_node):
    done = done or {}
    if state == "running":
        inner = html.Div([
            dbc.Spinner(size="sm", color="primary"),
            html.Div("두 의견 비교 중", className="hex-label mt-1"),
        ], className="hex-content")
    else:
        chips = html.Div([
            _kchip("single", "한쪽만", counts.get("singles", 0),
                   done=done.get("single", False)),
            _kchip("consensus", "둘 다", counts.get("consensus", 0), True,
                   done=done.get("consensus", False)),
            _kchip("conflict", "엇갈림", counts.get("conflicts", 0),
                   done=done.get("conflict", False)),
        ], className="hex-chips")
        inner = html.Div([
            chips,
            html.Div([html.I(className="bi bi-check2-circle me-1"), "의견 비교"],
                     className="hex-title"),
            apply_node,
        ], className="hex-content")
    return html.Div(
        html.Div(inner, className="hex-inner"),
        className=f"hex-outer flow-{state}")


def _apply_control(s):
    if s["applying"]:
        return html.Div([
            dbc.Spinner(size="sm", color="danger"),
            html.Span("반영 중", className="ms-1"),
        ], className="hex-apply apply-status")
    if s["apply_done"]:
        return html.Div([
            html.I(className="bi bi-check-circle-fill text-success me-1"),
            "반영 완료",
        ], className="hex-apply apply-status")
    return dbc.Button([html.I(className="bi bi-pencil-square me-1"), "원고에 반영"],
                      id="hex-apply", size="sm", color="danger",
                      disabled=not s["all_reviewed"], className="hex-apply")


def _action_area(s):
    if s["consensus"] != "done":
        return None
    if s["apply_done"]:
        return html.Div([
            dbc.Button([html.I(className="bi bi-arrow-repeat me-1"),
                        "고친 원고로 다시 리뷰"],
                       id="btn-next-round", size="sm", color="primary",
                       className="me-2"),
            dbc.Button([html.I(className="bi bi-file-earmark-word me-1"),
                        "docx 내보내기" + (" (완료됨)" if s["export_done"] else "")],
                       id="btn-export2", size="sm", color="success"),
        ], className="action-area")
    if s["all_reviewed"] or s["applying"]:
        return None
    pend = " / ".join(s["pending"]) if s["pending"] else "리뷰"
    return html.Div(html.Span(
        f"[{pend}] 모두 검토하면 '원고에 반영'이 활성화된다",
        className="apply-status text-muted"), className="action-area")


def _findings_body(pid, ws, sel, side):
    f = ws.rounds / f"round-{sel:02d}" / f"{side}_review.json"
    if not f.exists():
        return html.P("리뷰 결과 없음.", className="placeholder-text")
    data = json.loads(f.read_text(encoding="utf-8"))
    rows = []
    for i in data.get("items", []):
        rows.append(html.Tr([
            html.Td(html.Strong(i["id"])),
            html.Td(dbc.Badge(i["severity"], color=SEV_COLOR[i["severity"]],
                              className="status-pill")),
            html.Td(i["category"]),
            html.Td([
                html.Div(i["claim"], className="mb-1"),
                html.Div(f"인용: {i['location']['quote'][:100]}",
                         className="text-muted small mb-1"),
                html.Div(f"제안: {i['suggestion'][:160]}", className="small"),
            ]),
        ]))
    dropped = data.get("dropped", [])
    return html.Div([
        dbc.Table([
            html.Thead(html.Tr([html.Th(h) for h in ("id", "심각도", "분류", "내용")])),
            html.Tbody(rows),
        ], className="mb-0 findings-table"),
        html.P(f"원문에 없는 인용이라 제외: {len(dropped)}건",
               className="text-muted small mt-2 mb-0") if dropped else None,
    ])


def _flow_board(pid, ws, sel):
    s = _round_state(pid, ws, sel)
    cfg = load_config()
    claude_model = ("claude -p (구독)" if cfg.claude_backend == "cli"
                    else cfg.claude_api_model)
    c_state, c_stat = s["claude"]
    g_state, g_stat = s["gemini"]

    done_n = (c_state == "done") + (g_state == "done")
    show_zone = (s["reviewing"] and done_n >= 1) or s["consensus"] in ("running", "done")

    children = [
        dbc.Row([
            dbc.Col(_reviewer_node("claude", "Claude", claude_model, c_state, c_stat),
                    width=6),
            dbc.Col(_reviewer_node("gemini", "Gemini", cfg.gemini_model,
                                   g_state, g_stat), width=6),
        ], className="g-3"),
    ]

    animate = s["reviewing"] or s["applying"]
    apply_node = (_apply_control(s)
                  if s["consensus"] == "done" and s["is_current"] else None)
    if show_zone:
        children.append(_merge_zone(
            c_state, g_state, s["consensus"], s["counts"],
            applying=s["applying"], animate=animate,
            done=_category_done(ws, sel), apply_node=apply_node))

    if s["consensus"] in ("running", "done"):
        if s["is_current"]:
            children.append(_action_area(s))
        elif s["apply_done"]:
            children.append(html.Div(html.Span(
                [html.I(className="bi bi-archive me-1"), "완료된 라운드 (조회 전용)"],
                className="apply-status text-muted"), className="action-area"))
    elif s["reviewing"]:
        if done_n == 0:
            msg = "두 모델이 독립 리뷰 중이다. 먼저 끝난 모델부터 화살표가 내려온다."
        else:
            msg = "한 모델 완료. 남은 모델이 끝나면 두 화살표가 만나 의견 비교 결과가 나타난다."
        children.append(html.Div(html.Span(
            [html.I(className="bi bi-hourglass-split me-1"), msg],
            className="apply-status text-muted"), className="action-area"))
    return html.Div(children, className="flow-wrap")


def _tab_bar(pid, ws, sel):
    action = _running(pid)
    tabs = []
    for n in _rounds_list(ws):
        label = f"Round {n}"
        if action == "review" and n == ws.current_round() + 1:
            label += " ..."
        tabs.append(dbc.Tab(label=label, tab_id=f"r{n}"))
    can_adv, _ = _can_advance(ws)
    blocked = not can_adv and action != "review"
    new_label = "+ 새 라운드" + (" (반영 필요)" if blocked else "")
    tabs.append(dbc.Tab(label=new_label, tab_id="new",
                        tab_class_name="tab-new", disabled=blocked))
    return dbc.Tabs(tabs, id="pp-tabs", active_tab=f"r{sel}",
                    className="round-tabs")


ACTION_LABEL = {"review": "리뷰", "apply": "원고 반영"}


def _job_panel(pid):
    job = JOBS.get(pid)
    if not job or not job["log"]:
        return None
    act = ACTION_LABEL.get(job["action"], job["action"])
    running = job["status"] == "running"
    if running:
        color, icon = "primary", None
        head = f"{act} 실행 로그"
    elif job["status"] == "done":
        color, icon = "success", "bi-check-circle-fill text-success"
        head = f"{act} 완료: {job['result']}"
    elif job["status"] == "cancelled":
        color, icon = "warning", "bi-slash-circle-fill text-warning"
        head = f"{act} 중단됨: {job['result']}"
    else:
        color, icon = "danger", "bi-x-circle-fill text-danger"
        head = f"{act} 실패"
    head_span = html.Span([html.I(className=f"bi {icon} me-2") if icon else None, head])
    if running:
        header = html.Div([
            head_span,
            dbc.Button([html.I(className="bi bi-stop-circle me-1"), "중단"],
                       id="pp-cancel", n_clicks=0, color="warning",
                       size="sm", outline=True),
        ], className="d-flex justify-content-between align-items-center")
    else:
        header = head_span
    return dbc.Card([
        dbc.CardHeader(header),
        dbc.CardBody(html.Pre("\n".join(job["log"]), className="joblog mb-0"),
                     className="py-2"),
    ], className=f"card-clean border-start border-4 border-{color} mb-3")


def _exports(pid, ws):
    items = []
    for p in sorted(ws.export.glob("*.docx"), reverse=True):
        m = re.search(r"rev(\d+)", p.name)
        round_tag = (html.Span(f"round {m.group(1)}", className="text-muted small ms-2")
                     if m else None)
        items.append(dbc.ListGroupItem(
            html.Div([
                html.Span([html.I(className="bi bi-file-earmark-word me-2"),
                           p.name, round_tag]),
                dbc.Button(html.I(className="bi bi-download"),
                           href=f"/download/{pid}/{p.name}", external_link=True,
                           size="sm", outline=True, color="success"),
            ], className="d-flex justify-content-between align-items-center"),
        ))
    if not items:
        items = [dbc.ListGroupItem("없음", className="text-muted")]
    return dbc.ListGroup(items, flush=True)


def _live(pid, sel):
    ws = Workspace(pid)
    if not sel:
        sel = _default_round(pid, ws)
    return html.Div([
        html.Div([
            _tab_bar(pid, ws, sel),
            html.Div(_flow_board(pid, ws, sel), className="round-tab-body"),
        ], className="card-clean round-card mb-3"),
        _job_panel(pid),
        dbc.Card([
            dbc.CardHeader([html.I(className="bi bi-download me-2"), "내보낸 docx"]),
            _exports(pid, ws),
        ], className="card-clean"),
    ])


def layout(pid=None, **kwargs):
    if not pid or not Workspace(pid).exists():
        return dbc.Alert("등록된 논문이 없다. 홈에서 먼저 등록할 것.",
                         color="warning")
    ws = Workspace(pid)
    meta = ws.load_meta()
    sel = _default_round(pid, ws)
    return html.Div([
        dcc.Store(id="pp-pid", data=pid),
        dcc.Store(id="pp-round", data=sel),
        dcc.Store(id="pp-sig", data=_state_sig(pid, ws, sel)),
        dcc.Store(id="gate-kind", data=None),
        html.Div([
            html.H5([html.I(className="bi bi-file-earmark-text me-2"), pid],
                    className="mb-0 me-2"),
            dbc.Badge(meta["journal"], color="secondary", className="status-pill me-1"),
            dbc.Badge(meta.get("maturity", "-"), color="info",
                      className="status-pill me-1"),
            html.Span(id="pp-msg", className="small text-muted ms-2"),
        ], className="d-flex align-items-center mb-3"),
        html.Div(id="pp-live", children=_live(pid, sel)),
        dcc.Interval(id="pp-int", interval=2500),
        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle(id="rev-modal-title")),
            dbc.ModalBody(id="rev-modal-body"),
        ], id="rev-modal", size="xl", scrollable=True, is_open=False),
        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle(id="gate-modal-title")),
            dbc.ModalBody(id="gate-modal-body"),
            dbc.ModalFooter([
                dbc.Button([html.I(className="bi bi-save me-1"), "저장"],
                           id="gm-save", color="primary", size="sm", disabled=True),
                dbc.Button([html.I(className="bi bi-clock-history me-1"), "임시저장"],
                           id="gm-draft", color="secondary", size="sm", outline=True),
                dbc.Button([html.I(className="bi bi-filetype-txt me-1"),
                            "내보내기(txt)"],
                           id="gm-export", color="success", size="sm", outline=True),
                dbc.Button("닫기", id="gm-close", size="sm", outline=True,
                           color="secondary"),
            ]),
        ], id="gate-modal", size="xl", scrollable=True, is_open=False),
        dcc.Download(id="gm-download"),
    ])


# ── 콜백 ─────────────────────────────────────────────────────────────────

@dash.callback(Output("pp-live", "children"),
               Output("pp-sig", "data"),
               Input("pp-int", "n_intervals"), Input("pp-round", "data"),
               State("pp-pid", "data"), State("pp-sig", "data"),
               prevent_initial_call=True)
def tick(_n, sel, pid, prev_sig):
    ws = Workspace(pid)
    sel = sel or _default_round(pid, ws)
    sig = _state_sig(pid, ws, sel)
    if sig == prev_sig:
        return no_update, no_update
    return _live(pid, sel), sig


@dash.callback(Output("pp-msg", "children", allow_duplicate=True),
               Input("pp-cancel", "n_clicks"), State("pp-pid", "data"),
               prevent_initial_call=True)
def cancel_running(n, pid):
    if not n:
        return no_update
    return "중단 요청됨" if cancel_job(pid) else "실행 중인 작업 없음"


@dash.callback(Output("pp-round", "data"),
               Output("pp-msg", "children"),
               Input("pp-tabs", "active_tab"), State("pp-pid", "data"),
               State("pp-round", "data"), prevent_initial_call=True)
def switch_tab(tab, pid, cur):
    if not tab:
        return no_update, no_update
    if tab == "new":
        ws = Workspace(pid)
        if _running(pid):
            return no_update, "이미 작업 실행 중"
        can_adv, why = _can_advance(ws)
        if not can_adv:
            return no_update, why
        if not start_job(pid, "review"):
            return no_update, "이미 작업 실행 중"
        return ws.current_round() + 1, f"round {ws.current_round() + 1} 리뷰 시작"
    n = int(tab[1:])
    if n == cur:
        # 탭 컴포넌트가 인터벌마다 재생성되며 mount 시 동일 값으로 발화하는
        # 콜백 루프를 차단한다.
        return no_update, no_update
    return n, no_update


@dash.callback(Output("rev-modal", "is_open"),
               Output("rev-modal-title", "children"),
               Output("rev-modal-body", "children"),
               Input({"t": "revbox", "side": ALL}, "n_clicks"),
               State("pp-pid", "data"), State("pp-round", "data"),
               prevent_initial_call=True)
def open_rev(clicks, pid, sel):
    if not ctx.triggered_id or not any(c for c in clicks if c):
        return no_update, no_update, no_update
    side = ctx.triggered_id["side"]
    ws = Workspace(pid)
    sel = sel or _default_round(pid, ws)
    color = CLAUDE_COLOR if side == "claude" else GEMINI_COLOR
    title = [html.I(className="bi bi-list-check me-2", style={"color": color}),
             f"{side.capitalize()} 리뷰 결과 · round {sel}"]
    return True, title, _findings_body(pid, ws, sel, side)


def _conflict_card(cf):
    return dbc.Card(dbc.CardBody([
        html.Div([dbc.Badge("Claude", color="dark", className="me-2"),
                  cf.claude_item.claim], className="small mb-2"),
        html.Div([dbc.Badge("Gemini", color="dark", className="me-2"),
                  cf.gemini_item.claim], className="small mb-2"),
        html.Div(f"사유: {cf.reason}", className="text-muted small")
        if cf.reason else None,
    ]), className="mb-2 border-warning card-clean")


@dash.callback(Output("gate-modal", "is_open"),
               Output("gate-modal-title", "children"),
               Output("gate-modal-body", "children"),
               Output("gm-save", "style"),
               Output("gm-save", "children"),
               Output("gm-save", "disabled"),
               Output("gate-kind", "data"),
               Input({"t": "kchip", "kind": ALL}, "n_clicks"),
               State("pp-pid", "data"), State("pp-round", "data"),
               prevent_initial_call=True)
def open_kind(clicks, pid, sel):
    if not ctx.triggered_id or not any(c for c in clicks if c):
        return (no_update,) * 7
    kind = ctx.triggered_id["kind"]
    ws = Workspace(pid)
    sel = sel or ws.current_round()
    rd = ws.rounds / f"round-{sel:02d}"
    cj = rd / "consensus.json"
    if not cj.exists():
        return (no_update,) * 7
    result = ConsensusResult.model_validate_json(cj.read_text(encoding="utf-8"))
    approvals, draft = {}, {}
    ap = rd / "approvals.yaml"
    if ap.exists():
        _ap = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
        approvals = _ap.get("decisions", {})
        draft = _ap.get("draft", {})

    def _prev(iid):
        # 확정(decisions) 위에 임시저장(draft) 값을 덮어써 복원한다
        return {**approvals.get(iid, {}), **draft.get(iid, {})}
    show_save = {}
    # 공통/단독: 모든 항목 선택 시 clientside 가 저장 버튼을 활성화 (초기 비활성).
    # 상충: 읽기 전용이라 '확인함' 버튼으로 즉시 점검 완료 처리.
    save_kids = [html.I(className="bi bi-save me-1"), "저장"]
    save_disabled = True
    if kind == "conflict":
        save_kids = [html.I(className="bi bi-check2 me-1"), "확인함"]
        save_disabled = False
    if kind == "consensus":
        title = [html.I(className="bi bi-people-fill me-2"),
                 f"둘 다 지적한 것 검토 · round {sel} ({len(result.consensus)}건)"]
        cards = [_consensus_card(i, _prev(i.id))
                 for i in result.consensus]
        body = html.Div(([_bulk_toolbar("consensus")] + cards) if cards
                        else [html.P("둘 다 지적한 항목이 없다.", className="placeholder-text")])
    elif kind == "single":
        singles = result.singles_claude + result.singles_gemini
        title = [html.I(className="bi bi-person me-2"),
                 f"한쪽만 지적한 것 검토 · round {sel} ({len(singles)}건)"]
        cards = [_single_card("Claude", i, _prev(i.id))
                 for i in result.singles_claude] + [
                 _single_card("Gemini", i, _prev(i.id))
                 for i in result.singles_gemini]
        body = html.Div(([_bulk_toolbar("single")] + cards) if cards
                        else [html.P("한쪽만 지적한 항목이 없다.", className="placeholder-text")])
    else:
        title = [html.I(className="bi bi-exclamation-diamond me-2"),
                 f"의견 엇갈림 · round {sel} ({len(result.conflicts)}건)"]
        body = html.Div([
            html.P("두 모델이 반대 방향으로 지적한 항목이다. "
                   "자동 수정하지 않으며 판단 자료로만 제공한다.",
                   className="text-muted small mb-3"),
        ] + ([_conflict_card(cf) for cf in result.conflicts]
             or [html.P("엇갈린 의견이 없다.", className="placeholder-text")]))
    if kind == "consensus":
        n_items = len(result.consensus)
    elif kind == "single":
        n_items = len(result.singles_claude) + len(result.singles_gemini)
    else:
        n_items = len(result.conflicts)
    if n_items == 0:
        save_kids = [html.I(className="bi bi-check2 me-1"), "확인함"]
        save_disabled = False
    return True, title, body, show_save, save_kids, save_disabled, kind


# 항목 선택 상태에 따라 저장 버튼 활성/비활성 (clientside: 서버 왕복 없이 즉시 반응)
clientside_callback(
    """
    function(values, kind){
        var nou = window.dash_clientside.no_update;
        if(kind === 'conflict'){ return nou; }   // 확인 버튼은 항상 활성 유지
        if(!values || values.length === 0){ return nou; }
        // 항목 중 하나라도 미선택(null/undefined)이면 저장 비활성
        return values.some(function(v){ return v === null || v === undefined || v === ''; });
    }
    """,
    Output("gm-save", "disabled", allow_duplicate=True),
    Input({"t": "gdec", "id": ALL}, "value"),
    State("gate-kind", "data"),
    prevent_initial_call=True,
)


# 일괄 '전부 고치기 / 전부 안 고침': 모든 라디오 값을 한 번에 설정
clientside_callback(
    """
    function(nAcc, nSkip, cur){
        var ctx = window.dash_clientside.callback_context;
        if(!ctx.triggered.length || !cur || cur.length === 0){
            return window.dash_clientside.no_update;
        }
        var pid = ctx.triggered[0].prop_id;
        var val = pid.indexOf('gm-all-accept') === 0 ? 'accept' : 'skip';
        return cur.map(function(){ return val; });
    }
    """,
    Output({"t": "gdec", "id": ALL}, "value", allow_duplicate=True),
    Input("gm-all-accept", "n_clicks"),
    Input("gm-all-skip", "n_clicks"),
    State({"t": "gdec", "id": ALL}, "value"),
    prevent_initial_call=True,
)


@dash.callback(Output("gate-modal", "is_open", allow_duplicate=True),
               Output("pp-msg", "children", allow_duplicate=True),
               Input("gm-save", "n_clicks"),
               State({"t": "gdec", "id": ALL}, "value"),
               State({"t": "gtxt", "id": ALL}, "value"),
               State("pp-pid", "data"), State("pp-round", "data"),
               State("gate-kind", "data"), prevent_initial_call=True)
def save_gate(_n, dec_values, txt_values, pid, sel, kind):
    dec_ids = [s["id"]["id"] for s in ctx.states_list[0]]
    txt_ids = [s["id"]["id"] for s in ctx.states_list[1]]
    decs = dict(zip(dec_ids, dec_values))
    txts = dict(zip(txt_ids, txt_values))

    ws = Workspace(pid)
    sel = sel or ws.current_round()
    rd = ws.rounds / f"round-{sel:02d}"
    result = ConsensusResult.model_validate_json(
        (rd / "consensus.json").read_text(encoding="utf-8"))
    singles = {i.id: i for i in result.singles_claude + result.singles_gemini}

    data = {}
    ap = rd / "approvals.yaml"
    if ap.exists():
        data = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
    decisions = data.get("decisions", {})
    data.pop("draft", None)   # 최종 저장 시 임시저장분 정리

    if kind == "conflict":
        data["decisions"] = decisions
        data["conflict_reviewed"] = True
        (rd / "approvals.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000),
            encoding="utf-8")
        return False, "엇갈린 의견 확인 완료"

    for item in result.consensus:
        if item.id not in decs:
            continue
        dec = decs.get(item.id) or "skip"
        entry = {"decision": dec, "type": "consensus"}
        txt = (txts.get(item.id) or "").strip()
        if dec == "accept" and txt and txt != item.revised_text.strip():
            entry["revised_text"] = txt
        decisions[item.id] = entry

    for sid, item in singles.items():
        if sid not in decs:
            continue
        if decs.get(sid) == "accept":
            txt = (txts.get(sid) or "").strip()
            decisions[sid] = {
                "decision": "accept", "type": "single",
                "claim": item.claim, "quote": item.location.quote,
                "suggestion": txt or item.suggestion,
            }
        else:
            decisions[sid] = {"decision": "skip", "type": "single"}

    data["decisions"] = decisions
    (rd / "approvals.yaml").write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8")
    label = "둘 다 지적" if kind == "consensus" else "한쪽만 지적"
    accepted = sum(1 for d in decisions.values() if d.get("decision") == "accept")
    return False, f"{label} 검토 저장 (고치기 누적 {accepted}건)"


@dash.callback(Output("gate-modal", "is_open", allow_duplicate=True),
               Input("gm-close", "n_clicks"), prevent_initial_call=True)
def close_gate(_n):
    return False


@dash.callback(Output("pp-msg", "children", allow_duplicate=True),
               Input("gm-draft", "n_clicks"),
               State({"t": "gdec", "id": ALL}, "value"),
               State({"t": "gtxt", "id": ALL}, "value"),
               State("pp-pid", "data"), State("pp-round", "data"),
               prevent_initial_call=True)
def draft_gate(_n, dec_values, txt_values, pid, sel):
    """임시저장: 현재까지의 결정·수정문을 approvals.yaml 의 draft 영역에 저장.

    확정(decisions)은 건드리지 않아 완료 판정/반영 로직에 영향이 없고,
    모달을 닫지 않으므로 이어서 작업할 수 있다. 다시 열면 draft 값이 복원된다.
    """
    if not _n:
        return no_update
    dec_ids = [s["id"]["id"] for s in ctx.states_list[0]]
    txt_ids = [s["id"]["id"] for s in ctx.states_list[1]]
    decs = dict(zip(dec_ids, dec_values))
    txts = dict(zip(txt_ids, txt_values))

    ws = Workspace(pid)
    sel = sel or ws.current_round()
    rd = ws.rounds / f"round-{sel:02d}"
    result = ConsensusResult.model_validate_json(
        (rd / "consensus.json").read_text(encoding="utf-8"))
    consensus_ids = {i.id for i in result.consensus}
    single_ids = {i.id for i in result.singles_claude + result.singles_gemini}

    data = {}
    ap = rd / "approvals.yaml"
    if ap.exists():
        data = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
    draft = data.get("draft", {})

    saved = 0
    for iid in set(dec_ids) | set(txt_ids):
        dec = decs.get(iid)
        txt = (txts.get(iid) or "").strip()
        if dec is None and not txt:
            draft.pop(iid, None)      # 손 뗀 항목은 임시저장분에서 제거
            continue
        if iid in consensus_ids:
            entry = {"type": "consensus"}
            if txt:
                entry["revised_text"] = txt
        elif iid in single_ids:
            entry = {"type": "single"}
            if txt:
                entry["suggestion"] = txt
        else:
            continue
        if dec is not None:
            entry["decision"] = dec
        draft[iid] = entry
        saved += 1

    data["draft"] = draft
    (rd / "approvals.yaml").write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8")
    return f"임시저장됨 ({saved}건) — 다시 열면 이어서 작업"


@dash.callback(Output("gm-download", "data"),
               Input("gm-export", "n_clicks"),
               State("pp-pid", "data"), State("pp-round", "data"),
               State("gate-kind", "data"), prevent_initial_call=True)
def export_gate_txt(_n, pid, sel, kind):
    """지금 열린 카테고리의 지적+제안을 텍스트 파일로 내보낸다(브라우저 다운로드)."""
    if not _n or not kind:
        return no_update
    ws = Workspace(pid)
    sel = sel or ws.current_round()
    rd = ws.rounds / f"round-{sel:02d}"
    result = ConsensusResult.model_validate_json(
        (rd / "consensus.json").read_text(encoding="utf-8"))
    label = {"consensus": "둘 다 지적", "single": "한쪽만 지적",
             "conflict": "의견 엇갈림"}.get(kind, kind)
    lines = [f"[{pid}] round {sel} · {label}", "=" * 60]

    def emit(it, who=""):
        tag = f"[{it.id}]" + (f" ({who})" if who else "")
        lines.append(f"\n{tag} {it.severity} · {it.category}")
        if it.location.section:
            lines.append(f"  위치: {it.location.section}")
        if it.location.quote:
            lines.append(f"  인용: {it.location.quote}")
        lines.append(f"  지적: {it.claim}")
        lines.append(f"  제안: {it.suggestion}")

    if kind == "consensus":
        for it in result.consensus:
            lines.append(f"\n[{it.id}] {it.severity} · {it.category}")
            if it.section:
                lines.append(f"  위치: {it.section}")
            lines.append(f"  지적: {it.claim}")
            lines.append(f"  제안(수정안): {it.revised_text}")
    elif kind == "single":
        for it in result.singles_claude:
            emit(it, "Claude")
        for it in result.singles_gemini:
            emit(it, "Gemini")
    else:
        for cf in result.conflicts:
            lines.append(f"\n[상충] {cf.claude_item.id} vs {cf.gemini_item.id}")
            lines.append(f"  Claude 지적: {cf.claude_item.claim}")
            lines.append(f"  Gemini 지적: {cf.gemini_item.claim}")
            if cf.reason:
                lines.append(f"  사유: {cf.reason}")

    text = "\n".join(lines) + "\n"
    return dict(content=text, filename=f"{pid}_round{sel}_{kind}_review.txt")


@dash.callback(Output("pp-msg", "children", allow_duplicate=True),
               Input("hex-apply", "n_clicks"), State("pp-pid", "data"),
               prevent_initial_call=True)
def do_apply(n, pid):
    if not n:
        return no_update
    return "원고 반영 시작됨" if start_job(pid, "apply") else "이미 작업 실행 중"


@dash.callback(Output("pp-round", "data", allow_duplicate=True),
               Output("pp-msg", "children", allow_duplicate=True),
               Input("btn-next-round", "n_clicks"), State("pp-pid", "data"),
               prevent_initial_call=True)
def next_round(n, pid):
    if not n:
        return no_update, no_update
    ws = Workspace(pid)
    can_adv, why = _can_advance(ws)
    if not can_adv:
        return no_update, why
    if not start_job(pid, "review"):
        return no_update, "이미 작업 실행 중"
    nxt = ws.current_round() + 1
    return nxt, f"round {nxt} 리뷰 시작"


@dash.callback(Output("pp-msg", "children", allow_duplicate=True),
               Input("btn-export2", "n_clicks"), State("pp-pid", "data"),
               prevent_initial_call=True)
def do_export(n, pid):
    if not n:
        return no_update
    out, cm = service.run_export(pid)
    return f"내보내기 완료: {out.name} (Word 메모 {cm}개)"


dash.register_page(__name__, path_template="/paper/<pid>", name="논문",
                   layout=layout)
