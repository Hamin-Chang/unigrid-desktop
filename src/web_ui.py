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
    if sol is None or app.task != "조류계산" or getattr(app, "pane", "결과") != "결과":
        return None
    nb = (sol.AC.shape[0] if sol.AC.size else 0) + (sol.DC.shape[0] if sol.DC.size else 0)
    if nb * int(getattr(sol, "n_time", 1) or 1) > MAX_BUS_HOURS:
        return None
    M = sys.modules[type(app).__module__]
    tab = M._tab_base(getattr(app, "table_tab", ""))
    if tab == "점검":
        return "check"
    if tab == "계통 데이터":
        return None
    on = getattr(app, "overview_on", True)
    if app.mode == "스냅샷":
        return "overview" if on else "details"
    if app.mode == "다이나믹":
        return "dynamic" if on else "dynamic-details"
    return None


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
    import scenario as SC
    grids = []
    base = getattr(app, "base_case", None)
    for key, label in (M.GRID_TABLES if base is not None else []):
        arr = SC._values(base, key)
        if not (arr.size and arr.ndim == 2) or np.all(np.isnan(arr)):
            continue
        heads = M.GRID_HEADERS.get(key, [])
        sc = M.GRID_SCALES.get(key, {})
        ncol = min(arr.shape[1], len(heads)) if heads else arr.shape[1]
        grids.append(dict(label=label, heads=[heads[j] if j < len(heads) else f"{j + 1}열" for j in range(ncol)],
                          rows=[["" if v != v else f"{v * sc.get(j, 1.0):.6g}" for j, v in enumerate(r[:ncol])] for r in arr]))
    det["grids"] = grids
    res = {}
    for tname, kind in (("AC 결과", "AC"), ("DC 결과", "DC"), ("선로 조류", "Branch")):
        cols = sol.cols(kind)
        pick = [(n, cols.index(n)) for n, show in M.TABLE_SPECS[tname] if n in cols and (show or n in ("Vmin[pu]", "Vmax[pu]"))]
        res[tname] = dict(heads=[n for n, _i in pick],
                          hours=[[[round(float(r[i]), 4) for _n, i in pick] for r in sol.at(kind, t)] for t in range(n_t)])
    det["tables"] = res
    name, info = (list(getattr(app, "case", ("", ""))) + ["", ""])[:2]
    det["info"] = dict(baseMVA=float(sol.baseMVA), n_ac=int(sol.AC.shape[0]) if sol.AC.size else 0,
                       n_dc=int(sol.DC.shape[0]) if sol.DC.size else 0, freq_nom=float(sol.freq_nominal), version=M.VERSION,
                       case=Path(str(name)).stem, kind=str(info).split(" · ")[0],
                       method=METHOD.get(getattr(sol, "method", "nr"), "Newton-Raphson"))
    js = dict(common=WO.COMMON_JS, snap=WO.SNAP_JS, check=WO.CHECK_JS, dyn=WO.DYN_JS, detail=WO.DETAIL_JS, topo=WO.TOPO_JS)
    return dict(data=WO._clean(data), det=WO._clean(det), js=js)


# ── 앱 창에 얹기 ─────────────────────────────────────────────────
def _on_msg(app, part):
    from PySide6.QtCore import QTimer
    cmd = part[0]
    if cmd == "ready":
        app._webui_ready = True
        _push(app)
    elif cmd == "state":
        apply_state(app, part[1], int(part[2]), int(part[3]))
        app._webui_state = dict(route=part[1], hour=int(part[2]), bus=int(part[3]), dark=bool(app.dark))
    elif cmd == "nav":                      # 아직 Qt 가 맡은 화면으로
        def leave(r=part[1]):
            if r == "compare":
                app.task, app.pane = "조류계산", "결과"
                app.table_tab, app.overview_on = "AC 결과", True
                app.set_mode("비교")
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
        v.page().runJavaScript("window.__goto(" + json.dumps(app._webui_state) + ")")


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
    app._webui_state = dict(route=route, hour=int(app.t), bus=int(getattr(app, "bus_row", 0)), dark=bool(app.dark))
    _push(app)
    v.setGeometry(app.rect())
    v.show(); v.raise_(); v.setFocus()
