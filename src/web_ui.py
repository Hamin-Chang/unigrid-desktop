# -*- coding: utf-8 -*-
"""창 전체를 덮는 웹 화면 — 판 2.4 「웹 화면 하나로」 (2026-11-29).

화면 코드는 `src/web/ui.html` 한 벌이다. **시연 사이트도 같은 파일**을 쓴다(값만 미리 계산한 JSON).
앱에서는 이 모듈이 ① 계산 결과를 그 화면에 넣고(`payload` → `__load`) ② 화면에서 누른 것을 받아 앱에 넘긴다.

지금 웹이 맡는 화면 = 결과 개요 · 그래프와 표 · 다이나믹 개요 · 다이나믹 그래프와 표 · 점검 (`WEB_OWNED`).
나머지(계통 데이터 · 시나리오 · PV·QV 곡선 · 비교 · 시작 화면)는 아직 Qt 화면이다 — 그 메뉴를 누르면
웹 화면을 걷고 Qt 화면을 보인다. 두 화면의 사이드바가 같은 꼴이라 내용만 바뀌어 보인다.

끄기 = 환경 변수 `UNIGRID_WEB_UI=0`. 화면 없이 띄우는 시험(offscreen)에서는 기본으로 꺼 둔다(Qt 화면 시험이 그대로 돈다).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

import charts
import web_overview as WO

UI = Path(__file__).resolve().parent / "web" / "ui.html"
WEB_OWNED = ("overview", "details", "dynamic", "dynamic-details", "check")
# 화면 내용을 **앱이 만들어** 넘기는 화면 (2단계 · 2026-11-29). 누른 것은 앱의 기존 함수를 부르고,
# 앱이 다시 그릴 때(`rebuild`) 새 내용을 넘긴다 — 계산 · 규칙은 앱 코드 그대로다.
SERVER = ("compare", "curve", "scenario", "data")
# ponytail: 계통 데이터 표는 칸을 전부 넘긴다 — 줄 × 열이 이보다 크면 Qt 표로 둔다. 큰 표까지 쓰려면 보이는 줄만 넘긴다.
MAX_GRID_CELLS = 40000
# ponytail: 모든 시각의 값을 한 번에 만든다 — 버스 × 시각이 이보다 크면 웹 화면을 안 쓰고 Qt 화면으로 둔다.
#           큰 계통까지 쓰려면 시각마다 필요할 때 만들어 넣는다.
MAX_BUS_HOURS = 20000
METHOD = {"nr": "Newton-Raphson", "gs": "Gauss-Seidel"}


def enabled():
    v = os.environ.get("UNIGRID_WEB_UI")
    if v is not None:
        return v != "0"
    return os.environ.get("QT_QPA_PLATFORM") != "offscreen" and os.environ.get("UNIGRID_WEB_OVERVIEW") != "0"


def route_of(app):
    """지금 앱 상태가 웹이 맡은 화면이면 그 이름, 아니면 None."""
    sol = getattr(app, "sol", None)
    if sol is None:
        return None
    if app.task == "PV·QV 곡선":
        return "curve"
    if app.task != "조류계산":
        return None
    if getattr(app, "pane", "결과") == "시나리오":
        return "scenario"
    nb = (sol.AC.shape[0] if sol.AC.size else 0) + (sol.DC.shape[0] if sol.DC.size else 0)
    if nb * int(getattr(sol, "n_time", 1) or 1) > MAX_BUS_HOURS:
        return None
    M = sys.modules[type(app).__module__]
    tab = M._tab_base(getattr(app, "table_tab", ""))
    if tab == "점검":
        return "check"
    if tab == "계통 데이터":           # 표는 웹 · ⚙ AC 조정 · ⚙ 부하 판은 아직 Qt
        if getattr(app, "base_case", None) is None or app.grid_key in (M.ADJ.KEY, M.LOAD_KEY):
            return None
        arr = M.SC._values(app.base_case, app.grid_key)
        return "data" if arr.size <= MAX_GRID_CELLS else None
    on = getattr(app, "overview_on", True)
    if app.mode == "스냅샷":
        return "overview" if on else "details"
    if app.mode == "다이나믹":
        return "dynamic" if on else "dynamic-details"
    return "compare" if app.mode == "비교" else None


def apply_state(app, route, hour, bus):
    """웹 화면 안에서 화면 · 시각 · 버스를 바꾼 것을 앱 상태에 적는다 — 화면은 다시 안 그린다."""
    M = sys.modules[type(app).__module__]
    app.task, app.pane = "조류계산", "결과"
    app.t, app.bus_row = int(hour), int(bus)
    if route == "check":
        app.table_tab, app.overview_on = "점검", False
        return
    if M._tab_base(getattr(app, "table_tab", "")) in ("점검", "계통 데이터"):
        app.table_tab = "AC 결과"
    app.mode = "다이나믹" if route.startswith("dynamic") else "스냅샷"
    app.overview_on = not route.endswith("details")


def payload(app):
    """화면에 넣을 값 전부 — `data`(개요 · 점검 · 다이나믹) · `det`(그래프 · 표 · 계통도 · 계통 데이터) · `js`(화면 코드)."""
    M = sys.modules[type(app).__module__]
    sol = app.sol
    n_t = int(getattr(sol, "n_time", 1) or 1)
    keep = app.t
    snap, check = [], []
    try:
        for t in range(n_t):
            app.t = t
            snap.append(WO.data_snapshot(app))
            check.append(WO.data_check(app))
    finally:
        app.t = keep
    dyn = WO.data_dyn(app)
    for d in snap + check + [dyn]:
        d.pop("c", None); d.pop("dark", None)
    data = dict(n_t=n_t, light=M.LIGHT, dark=M.DARK, head=WO.HEAD, snap=snap, check=check, dyn=dyn)

    names, _vm, _lo, _hi, kinds = charts._bus_table(sol, 0)
    nb = len(names)
    det = dict(
        hours=[{k: WO.chart_data(k, sol, t) for k in ("volt", "angle", "flowP", "flowQ", "load")} for t in range(n_t)],
        buses=[f"{kinds[i]} {names[i].replace('DC', '')}" for i in range(nb)],
        vser=[WO.chart_data("vser", sol, 0, r) for r in range(nb)],
        aser=[WO.chart_data("aser", sol, 0, r) for r in range(nb)],
        freq=WO.chart_data("freq", sol), topo=WO.data_topo(sol),
        lim=charts.LIMIT_GRAY, ac=charts.AC_RED, dc=charts.DC_BLUE)
    res = {}
    for tname, kind in (("AC 결과", "AC"), ("DC 결과", "DC"), ("선로 조류", "Branch")):
        cols = sol.cols(kind)
        pick = [(n, cols.index(n), bool(show)) for n, show in M.TABLE_SPECS[tname] if n in cols]
        res[tname] = dict(heads=[n for n, _i, _s in pick], show=[sh for _n, _i, sh in pick],      # show = 처음부터 보이는 열 (「열 선택」)
                          hours=[[[round(float(r[i]), 4) for _n, i, _s in pick] for r in sol.at(kind, t)] for t in range(n_t)])
    det["tables"] = res
    name, info = (list(getattr(app, "case", ("", ""))) + ["", ""])[:2]
    det["info"] = dict(baseMVA=float(sol.baseMVA), n_ac=int(sol.AC.shape[0]) if sol.AC.size else 0,
                       n_dc=int(sol.DC.shape[0]) if sol.DC.size else 0, freq_nom=float(sol.freq_nominal), version=M.VERSION,
                       case=Path(str(name)).stem, kind=str(info).split(" · ")[0],
                       method=getattr(sol, "method", "nr") or "nr", gs_why=_gs_why(app))
    js = dict(common=WO.COMMON_JS, snap=WO.SNAP_JS, check=WO.CHECK_JS, dyn=WO.DYN_JS, detail=WO.DETAIL_JS, topo=WO.TOPO_JS,
              spec=WO.SPEC_JS)
    return dict(data=WO._clean(data), det=WO._clean(det), js=js)


def _gs_why(app):
    """Gauss-Seidel 을 못 쓰는 계통이면 그 까닭 (해법 고르개가 흐리게 하고 보여 준다)."""
    case = getattr(app, "_case_for_solver", None)
    if case is None:
        return ""
    try:
        return sys.modules[type(app).__module__].ENGINE.gs_refusal(case) or ""
    except Exception:
        return ""


# ── 앱이 내용을 만드는 화면 (비교 · PV·QV 곡선 · 시나리오) ─────────────────
def _table_block(tb, warn):
    from PySide6.QtGui import QColor
    heads = [tb.horizontalHeaderItem(j).text() if tb.horizontalHeaderItem(j) else "" for j in range(tb.columnCount())]
    rows, bad = [], []
    for i in range(tb.rowCount()):
        row = []
        for j in range(tb.columnCount()):
            it = tb.item(i, j)
            row.append(it.text() if it is not None else "")
            if it is not None and it.foreground().color().name() == QColor(warn).name():
                bad.append([i, j])
        rows.append(row)
    return dict(type="table", heads=heads, rows=rows, bad=bad)


def _blocks_of(page, warn):
    """Qt 화면 한 장(그래프 · 표 · 안내)에서 내용을 읽어 온다 — 값을 다시 계산하지 않는다."""
    from PySide6.QtCharts import QChartView
    from PySide6.QtWidgets import QLabel, QTableWidget
    out, lay = [], page.layout()
    for k in range(lay.count() if lay is not None else 0):
        w = lay.itemAt(k).widget()
        if w is None:
            continue
        if isinstance(w, QChartView):
            out.append(dict(type="chart", spec=charts.qchart_spec(w)))
        elif isinstance(w, QTableWidget):
            out.append(_table_block(w, warn))
        else:
            texts = [w.text()] if isinstance(w, QLabel) else [x.text() for x in w.findChildren(QLabel)]
            texts = [t for t in texts if t]
            if texts:
                out.append(dict(type="empty", title=texts[0] if len(texts) > 1 else "", text="\n".join(texts[1:] or texts)))
    return out


def _scen_block(app):
    M = sys.modules[type(app).__module__]
    items, base = app.book.items, app.book.base()
    rows = []
    for k, s in enumerate(items):
        vmin = s.vmin()
        d = s.against(base) if (base is not None and not s.base) else float("nan")
        rows.append(dict(i=k, name=s.name, here=list(s.changes) == list(app.applied), solved=bool(s.solved),
                         checked=(k in app.overlay) if app.overlay else True, what=M.SC.describe(s.changes),
                         error=s.summary if s.error else "", vmin="—" if np.isnan(vmin) else f"{vmin:.4f} pu",
                         d="—" if np.isnan(d) else f"{d:+.4f}", worse=bool(not np.isnan(d) and d < -1e-6), base=bool(s.base)))
    return dict(type="scen", count=len(items), rows=rows)


def bar_model(app):
    """바꾼 것 띠 — 무엇을 바꿨는지 + [이 조건으로 계산] · [되돌리기] · [원본으로] (`app.change_bar` 와 같은 내용)."""
    M = sys.modules[type(app).__module__]
    SC = M.SC
    if not app.changes and not app.applied:
        return None
    pending = bool(app.changes)
    b = dict(pending=pending, tag=f"바꾼 것 {len(app.changes)}건" if pending else "지금 조건",
             what=SC.describe(app.changes if pending else app.applied), buttons=[])
    if pending:
        if app.task == "PV·QV 곡선":
            b["wait"], b["calm"] = "곡선은 이 조건으로 그립니다", True
        else:
            b["wait"] = f"아직 계산 안 함 — 지금 화면은 「{'원본' if not app.applied else SC.describe(app.applied)}」 결과입니다"
        if app.base_case is not None:
            try:
                msg = SC.splits(app.base_case, app.applied + app.changes)
            except Exception:
                msg = None
            if msg:
                b["warn"], b["warn_tip"] = "계통이 쪼개집니다", msg
        if app.task != "PV·QV 곡선":
            b["buttons"].append(dict(text="▶  이 조건으로 계산", act="bar_run", primary=True))
        b["buttons"].append(dict(text="↩ 되돌리기", act="bar_undo", tip="아직 계산 안 한 것만 물립니다."))
    if app.applied:
        b["buttons"].append(dict(text="⟲ 원본으로", act="bar_home", tip="파일을 열었을 때의 계통으로 돌아갑니다."))
    return b


def _grid_model(app):
    """계통 데이터 표 — 밑에 깔린 Qt 표(`app._grid_tb` · `_grid_frozen`)의 칸을 그대로 읽어 온다.

    칸을 고치면 그 Qt 칸에 글자를 넣는다(`_act` 의 grid_edit) → 앱의 `grid_edited` 가 규칙을 검사하고 바꾼 목록에 얹는다.
    고칠 수 있는 칸 · 경고 색 · 켜고 끄기는 전부 앱이 정한 그대로다.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor
    M = sys.modules[type(app).__module__]
    c = app.c
    tiles = []
    for key, label in M.GRID_TABLES:
        arr = M.SC._values(app.base_case, key)
        if arr.size and arr.ndim == 2 and not np.all(np.isnan(arr)):
            tiles.append(dict(key=key, label=label, n=int(arr.shape[0]), on=key == app.grid_key))
    ctl = [dict(type="button", text=f"⚙ AC 조정 {M.ADJ.count(app)}", act="grid_table", value=M.ADJ.KEY)]
    if app.has_load():
        ctl.append(dict(type="button", text=f"⚙ 부하 ×{getattr(app, '_load_pending', 1.0):.2f}", act="grid_table", value=M.LOAD_KEY))
    ctl += [dict(type="text", label="", value=app.grid_find or "", placeholder="버스 번호로 찾기 — 예: 38 39 40 (비우면 전부)",
                 act="grid_find", w=280), dict(type="space"), dict(type="button", text="열 선택", act="grid_cols")]
    tb, left = getattr(app, "_grid_tb", None), getattr(app, "_grid_frozen", None)
    P = dict(tiles=tiles, controls=ctl, variant=app.grid_key,
             hint="여기서 바꿔도 바로 풀지 않습니다 — 위의 [이 조건으로 계산] 을 눌러야 풉니다")
    if tb is None:
        P["blocks"] = [dict(type="empty", title="보여 줄 표가 없습니다", text="")]
        return P
    warn, muted = QColor(c["warn"]).name(), QColor(c["muted"]).name()

    def cell(it):
        if it is None:
            return ["", 0]
        fg = it.foreground().color().name()
        f = (1 if it.flags() & Qt.ItemIsEditable else 0) | (2 if fg == warn else 0) | (4 if fg == muted else 0)
        tip = it.toolTip()
        return [it.text(), f, tip] if tip.startswith("⚠️") else [it.text(), f]
    heads, rows = [], []
    lcols = left.columnCount() if left is not None else 0
    sw_col = lcols == 2 or (left is None and getattr(app, "_grid_lead", 0) == 1)
    if left is not None:
        heads += [left.horizontalHeaderItem(j).text() for j in range(lcols)]
    heads += [tb.horizontalHeaderItem(j).text() for j in range(tb.columnCount())]
    for at in range(tb.rowCount()):
        row = []
        host = left if left is not None else tb
        if sw_col:
            b = host.cellWidget(at, 0)
            row.append(["켜짐" if (b is not None and b.text() == "켜짐") else "꺼짐", 8])     # 8 = 켜고 끄는 단추
        if left is not None:
            row.append(cell(left.item(at, lcols - 1)))
        for k in range(1 if (left is None and sw_col) else 0, tb.columnCount()):
            row.append(cell(tb.item(at, k)))
        rows.append(row)
    # 웹 열 번호 → Qt 본문 표(`_grid_tb`)의 열 번호 (고칠 때 쓴다). 왼쪽 고정 표의 열은 -1.
    kmap = ([-1] * lcols if left is not None else ([-1] if sw_col else [])) + \
        list(range(1 if (left is None and sw_col) else 0, tb.columnCount()))
    P["blocks"] = [dict(type="grid", heads=heads, rows=rows, kmap=kmap, sticky=lcols if left is not None else (1 if sw_col else 0))]
    return P


def page_model(app, route):
    M = sys.modules[type(app).__module__]
    c = app.c
    if route == "data":
        return _grid_model(app)
    if route == "scenario":
        if len(app.book.items) < 2:
            return dict(blocks=[dict(type="steps", title="아직 비교할 시나리오가 없습니다",
                                     text="시나리오 = 조건을 바꿔 다시 푼 결과 하나입니다. 지금은 원본 하나뿐입니다.",
                                     steps=["「계통 데이터」 에서 값을 바꾸거나 선로 · 발전기를 끕니다",
                                            "위쪽 띠의 「이 조건으로 계산」 을 누릅니다",
                                            "푼 결과가 여기에 쌓이고, 원본과 나란히 비교할 수 있습니다"],
                                     button=dict(text="계통 데이터로 가기", act="nav_data"))])
        return dict(blocks=[_scen_block(app)])

    if route == "curve":
        why = app.curve_why()
        busy = bool(app.curve_busy)
        P = dict(controls=[
            dict(type="text", label="부하를 늘릴 버스", value=app.curve_load, placeholder="비우면 부하가 있는 버스 전부",
                 act="curve_load", tip="여기에 적은 버스의 부하만 함께 늘립니다", w=210),
            dict(type="text", label="곡선을 그릴 버스", value=app.curve_pick, placeholder="비우면 늘린 버스와 같게 (최대 8개)",
                 act="curve_pick", w=230),
            dict(type="seg", label="가로축", options=[["MW", "합계 부하"], ["lambda", "배수 λ"]], value=app.curve_x, act="curve_x"),
            dict(type="space"),
            dict(type="button", text="그리는 중…" if busy else "곡선 그리기", act="curve_run", primary=True,
                 disabled=bool(busy or why), tip=why or "버스가 많으면 몇 분 걸립니다")], variant=app.curve_x)
        cur = app.cur
        if why:
            P["blocks"] = [dict(type="empty", title="곡선을 그릴 수 없습니다", text=why)]
        elif app.curve_err:
            P["blocks"] = [dict(type="empty", title="곡선 실패", text=app.curve_err)]
        elif busy:
            P["blocks"] = [dict(type="busy", title="곡선을 그리는 중입니다…", text="부하를 조금씩 올리며 더는 안 풀리는 곳까지 갑니다.")]
        elif cur is None:
            P["blocks"] = [dict(type="empty", title="[곡선 그리기] 를 누르십시오",
                                text="부하를 늘려 가며 전압이 무너지는 지점(코 끝점)을 찾습니다.")]
        else:
            base = float(cur.load_MW[0]) if cur.load_MW.size else 0.0
            P["stats"] = [dict(k="지금 부하", v=f"{base:,.1f} MW"), dict(k="버틸 수 있는 부하", v=f"{cur.nose_MW:,.1f} MW"),
                          dict(k="남은 여유", v=f"{cur.nose_MW - base:,.1f} MW", bar=float(min(1.0, cur.lam_crit)),
                               sub=f"지금 부하의 {cur.lam_crit * 100:.1f} % 만큼 더"),
                          dict(k="코 끝점 최저 전압", v=f"{float(cur.v[:, min(cur.nose, cur.v.shape[1] - 1)].min()):.4f} p.u.")]
            if cur.switched.size:
                P["warn"] = (f"무효출력 한계에 걸린 발전기 {cur.switched.size}대\n버스 "
                             + ", ".join(str(int(b)) for b in cur.switched[:6]) + ("…" if cur.switched.size > 6 else ""))
            pick = app._bus_list(app.curve_pick)
            blocks = []
            with charts.qt_only():
                for w in (charts.curve_chart(c, cur, pick, app.curve_x), charts.curve_q_chart(c, cur, app.curve_x)):
                    if charts.is_chart(w):
                        blocks.append(dict(type="chart", spec=charts.qchart_spec(w)))
                    if w is not None:
                        w.deleteLater()
            P["blocks"] = blocks
        return P

    # 비교 — 앱의 비교 영역(`compare_area`)을 Qt 로 만들고 탭마다 그래프 · 표를 읽어 온다
    axis = app.compare_axis
    ctl = [dict(type="seg", label="무엇끼리 비교", options=[[a, a] for a in ("버스끼리", "시간끼리", "시나리오끼리")],
                value=axis, act="axis")]
    with charts.qt_only():
        tabs = app.compare_area()
        model_tabs = [dict(name=tabs.tabText(i), blocks=_blocks_of(tabs.widget(i), c["warn"])) for i in range(tabs.count())]
        corner = tabs.cornerWidget()
        corner_text = corner.text() if corner is not None else "볼 항목"
        tabs.deleteLater()
    if axis == "시나리오끼리":
        ctl.append(dict(type="note", text="아래 시나리오 목록에서 체크한 것을 겹쳐 그립니다 · "
                                          "전압 · 위상각은 x축이 버스, 주파수 · 손실은 x축이 시간입니다"))
    else:
        kinds = M.CI.kinds_needed(app.picked, axis)
        what = (" · ".join(M.CI.UNIT_NAME[k] for k in kinds) or "버스") if axis == "버스끼리" else "시간"
        b = app.target_button()
        ctl.append(dict(type="button", label=f"비교할 {what}", text=b.text(), act="pick_targets", disabled=not b.isEnabled(),
                        tip="누르면 이 계통에 있는 것 중에서 고릅니다 · 최대 50개"))
        b.deleteLater()
    ctl += [dict(type="space"), dict(type="button", text="이 비교 그림 저장  (PNG · PDF)", act="compare_save")]
    P = dict(controls=ctl, tabs=model_tabs, corner=dict(text=corner_text, act="pick_items"), variant=axis,
             needs_hour=bool(axis == "시나리오끼리"))
    if axis == "시나리오끼리" and len(app.book.items) >= 2:
        P["after"] = [_scen_block(app)]
    return P


def _anchor(app, rect):
    """웹 단추 자리에 보이지 않는 Qt 위젯을 둔다 — 앱의 고르는 판(Qt)이 그 아래에 뜬다."""
    from PySide6.QtWidgets import QWidget
    a = getattr(app, "_web_anchor", None)
    if a is None:
        a = app._web_anchor = QWidget(app)
        a.hide()
    try:
        x, y, w, h = (int(float(v)) for v in rect.split(","))
    except ValueError:
        x, y, w, h = 0, 0, 10, 10
    a.setGeometry(x, y, max(1, w), max(1, h))
    return a


def _act(app, name, value, rect):
    items = app.book.items
    k = int(value) if value.isdigit() else None
    if name == "axis":
        app.set_axis(value)
    elif name == "pick_targets":
        app.open_target_pick(_anchor(app, rect))
    elif name == "pick_items":
        app.open_item_pick(_anchor(app, rect))
    elif name == "compare_save":
        app.save_compare_figures()
    elif name == "curve_load":
        app.curve_load = value
    elif name == "curve_pick":
        app.set_curve_pick(value)
    elif name == "curve_x":
        app.set_curve_x(value)
    elif name == "curve_run":
        app.run_curve()
    elif name == "nav_data":
        app.nav_go("계통 데이터")
    elif name == "scen_show" and k is not None and k < len(items):
        app.show_scenario(items[k])
    elif name == "scen_drop" and k is not None and k < len(items):
        app.drop_scenario(items[k])
    elif name == "scen_rename" and k is not None and k < len(items):
        app.rename_scenario(items[k])
    elif name == "scen_overlay":
        i, on = value.split("|")
        app.toggle_overlay(int(i), on == "1")
        app.rebuild()
    elif name == "grid_table":
        app.set_grid_table(value)
    elif name == "grid_find":
        app.set_find(value)
    elif name == "grid_cols":
        app.pick_grid_columns()
    elif name == "grid_flip":
        rows = getattr(app, "_grid_rows", [])
        if value.isdigit() and int(value) < len(rows):
            app.flip_row(rows[int(value)])
    elif name == "grid_edit":               # 값 = 화면 줄|Qt 표 열|새 글자 — 밑의 Qt 칸에 넣으면 앱이 규칙을 검사한다
        at, k, txt = value.split("|", 2)
        tb = getattr(app, "_grid_tb", None)
        it = tb.item(int(at), int(k)) if tb is not None else None
        if it is not None and it.text() != txt:
            it.setText(txt)
    elif name in ("bar_run", "bar_undo", "bar_home"):
        dict(bar_run=app.run_changes, bar_undo=app.undo_changes, bar_home=app.reset_to_base)[name]()
    elif name.startswith("topo_"):
        import topology as T
        sol = app.sol
        nm = str(sol.case_name)
        pkey = lambda lay: nm if lay == "layered" else f"{nm}|퍼짐"
        if name == "topo_layout":
            T.LAYOUT = value
        elif name == "topo_move":
            lay, js_pos = value.split("|", 1)
            g = T.build_graph(sol)
            T.save_places(pkey(lay), {k: xy for k, xy in zip(g.keys, json.loads(js_pos))})
        elif name == "topo_reset":
            T.clear_places(pkey(value))
        elif name == "topo_bus":
            app.show_bus_profile(T.build_graph(sol), int(value))
        elif name == "topo_edge":
            g = T.build_graph(sol)
            if g.edges[int(value)][2] in ("AC", "변압기", "DC"):
                app.show_line_profile(g, int(value))
        if name in ("topo_move", "topo_reset", "topo_layout"):      # 들고 있는 값의 계통도 자리를 맞춘다
            topo = WO._clean(WO.data_topo(sol))
            app._webui_payload["det"]["topo"] = topo
            if name == "topo_reset":
                app._webui.page().runJavaScript("window.__topo(" + json.dumps(topo, ensure_ascii=False) + ")")
    elif name == "method":
        if value != (getattr(app, "solver", "nr") or "nr") and getattr(app, "_last_path", None):
            app._start_solve(app._last_path, getattr(app, "_case_for_solver", None), value)


# ── 앱 창에 얹기 ─────────────────────────────────────────────────
def _on_msg(app, part):
    from PySide6.QtCore import QTimer
    cmd = part[0]
    if cmd == "ready":
        app._webui_ready = True
        _push(app)
    elif cmd == "state":
        if part[1] in SERVER:               # 내용은 앱이 만든다 — 시각만 따라간다(시나리오끼리 비교가 시각을 쓴다)
            if int(part[2]) != int(app.t):
                QTimer.singleShot(0, lambda k=int(part[2]): app.set_time(k))
            return
        apply_state(app, part[1], int(part[2]), int(part[3]))
        app._webui_state = dict(route=part[1], hour=int(part[2]), bus=int(part[3]), dark=bool(app.dark), bar=bar_model(app))
    elif cmd == "act":
        from urllib.parse import unquote
        name, value, rect = part[1], unquote(part[2]) if len(part) > 2 else "", part[3] if len(part) > 3 else ""
        QTimer.singleShot(0, lambda: _act(app, name, value, rect))
    elif cmd == "nav":                      # 아직 Qt 가 맡은 화면으로
        def leave(r=part[1]):
            if r == "compare":
                app.task, app.pane = "조류계산", "결과"
                app.table_tab, app.overview_on = "AC 결과", True
                app.set_mode("비교")
            elif r in WEB_OWNED:            # 앱이 내용을 만드는 화면에서 결과 화면으로 돌아올 때
                apply_state(app, r, app.t, getattr(app, "bus_row", 0))
                app.rebuild()
            else:
                app.nav_go({"data": "계통 데이터", "scenario": "시나리오", "curve": "PV·QV 곡선"}.get(r, "결과"))
        QTimer.singleShot(0, leave)
    elif cmd == "theme":
        if (part[1] == "dark") != bool(app.dark):
            QTimer.singleShot(0, app.toggle_theme)
    elif cmd == "line":
        QTimer.singleShot(0, lambda a=part[1], b=part[2]: app.pick_line_by_bus(a, b))
    elif cmd in ("open", "export", "excel", "about"):
        fn = dict(open=app.do_import, export=app.do_export, excel=app.open_convert,
                  about=lambda: sys.modules[type(app).__module__].AboutDialog(app, app.c).exec())[cmd]
        QTimer.singleShot(0, fn)


def _make(app):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QColor
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, _lv, msg, _line, _src):
            if msg.startswith("unigrid:host:"):
                try:
                    _on_msg(app, msg.split(":")[2:])
                except Exception as exc:                 # 웹 화면 때문에 앱이 서면 안 된다
                    print(f"[web_ui] {msg} 처리 실패: {exc}", flush=True)

    v = QWebEngineView(app)
    v.setPage(Page(v))
    v.page().setBackgroundColor(QColor(app.c["bg"]))
    app._webui_ready = False
    u = QUrl.fromLocalFile(str(UI)); u.setQuery("host")
    v.load(u)
    return v


def _push(app):
    if not getattr(app, "_webui_ready", False):
        return                              # 화면이 다 뜨면 `ready` 가 와서 다시 부른다
    v = app._webui
    if not app._webui_sent:
        p = dict(app._webui_payload, state=app._webui_state)
        v.page().runJavaScript("window.__load(" + json.dumps(p, ensure_ascii=False, allow_nan=False) + ")")
        app._webui_sent = True
    else:
        v.page().runJavaScript("window.__goto(" + json.dumps(app._webui_state, ensure_ascii=False, allow_nan=False) + ")")


def sync(app):
    """화면을 다시 그릴 때마다 부른다 — 웹이 맡은 화면이면 얹고, 아니면 걷는다."""
    route = route_of(app) if enabled() else None
    v = getattr(app, "_webui", None)
    if route is None:
        if v is not None:
            v.hide()
        return
    if v is None:
        v = app._webui = _make(app)
    if getattr(app, "_webui_sol", None) is not app.sol:          # 새로 푼 결과 — 값을 다시 만든다
        app._webui_sol = app.sol
        app._webui_payload = payload(app)
        app._webui_sent = False
    app._webui_state = dict(route=route, hour=int(app.t), bus=int(getattr(app, "bus_row", 0)), dark=bool(app.dark),
                            bar=bar_model(app))
    if route in SERVER:
        app._webui_state["page"] = WO._clean(page_model(app, route))
    _push(app)
    v.setGeometry(app.rect())
    v.show(); v.raise_(); v.setFocus()
