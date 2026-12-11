# -*- coding: utf-8 -*-
"""결과 개요 · 점검 · 다이나믹 개요를 웹(HTML · ECharts)으로 그린다 (2026-11-28 · 혼합 방식 B).

숫자는 `overview.summary` · `app.viol()` 를 그대로 쓴다 — 계산 쪽은 안 건드린다.
기본으로 `app.center()` 가 이 화면들을 쓴다. `UNIGRID_WEB_OVERVIEW=0` 이면 옛 Qt 화면(`overview.py`).
웹 → 파이썬은 JS 콘솔 메시지로 넘긴다(`unigrid:card:<키>:x:y:w:h` · `unigrid:time:<k>` · `unigrid:details`).
그래프 라이브러리 = `src/web/echarts.min.js` (ECharts 5.5.0 · Apache 2.0 · 인터넷 없이 읽음).
"""
from __future__ import annotations

import json
import math
import re
import os
import time
from pathlib import Path

# ⚠️ 화면 없이 띄우는 시험(`QT_QPA_PLATFORM=offscreen`)에서는 GPU 가 없어 Chromium 의 화면 합성
#    스레드(VizCompositorThread)가 죽었다(SIGSEGV · 2026-11-28 · shot_motion 등 셋). 그때만 GPU 를 끈다.
#    웹 엔진은 첫 웹 화면을 만들 때 이 값을 읽으므로 이 모듈을 불러올 때 넣으면 된다.
if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

import numpy as np

import overview as OV
import charts
import topology as T

WEB = Path(__file__).resolve().parent / "web"
HEAT_SHOW = 8       # 시간대별 위반 — 많이 넘은 순으로 이만큼만


def _clean(x):
    """JSON 에 못 넣는 NaN · numpy 값을 고친다."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    return x


# ── 값 모으기 ────────────────────────────────────────────────────
def _common(app):
    return dict(dark=bool(app.dark), c=app.c, amb=OV.AMB, amb_text=OV.AMB_TEXT, ac=OV.AC_COL, dc=OV.DC_COL)


def _loads(sol, t, cap=16):
    br = sol.at("Branch", t)
    if not br.size:
        return []
    iF, iT = OV._col(sol, "Branch", "From"), OV._col(sol, "Branch", "To")
    iL, iC = OV._col(sol, "Branch", "Loading[%]"), OV._col(sol, "Branch", "Capacity[MVA]")
    rows = [(f"{int(r[iF])}–{int(r[iT])}", round(float(r[iL]), 1)) for r in br
            if iL >= 0 and OV.checks._rated(r, iC, iL)]
    return sorted(rows, key=lambda r: -r[1])[:cap]


def _topo(sol):
    gk = T.build_graph(sol)
    n = dict(n_ac=sum(k == "AC" for k in gk.kind), n_dc=sum(k == "DC" for k in gk.kind),
             n_icn=sum(k == "IC" for _a, _b, k in gk.edges), n_lcc=len(gk.lcc), topo=None)
    if len(gk.keys) <= T.SPREAD_MAX:
        n["topo"] = dict(xy=T.spread_layout(gk).tolist() if len(gk.keys) > T.WIDE_MIN else None,
                         nodes=[[gk.label[i], gk.kind[i]] for i in range(len(gk.keys))],
                         edges=[[a, b, k] for a, b, k in gk.edges])
    return n


def _bus(sol, t):
    names, vm, vmin, vmax, kind = charts._bus_table(sol, t)
    return dict(names=names, vm=[round(float(x), 4) for x in vm],
                lo=[float(x) for x in vmin], hi=[float(x) for x in vmax], kind=kind)


def _kpi_extra(sol):
    """카드 오른쪽 작은 그림의 값 (2026-12-01) — 반복마다 불평형 · 발전기 대수 · 한계에 닿은 발전기 대수.
    `gen_limit` 은 발전기마다 한 줄(5열 = 유효 · 9열 = 무효 한계에 닿음)이다. 옛 엔진이면 비어 0 대."""
    mh = [float(x) for x in (getattr(sol, "mis_history", []) or []) if x is not None and float(x) > 0]
    g = getattr(sol, "gen_limit", None)
    g = g if g is not None and len(g) else []
    return dict(mis_hist=mh[-30:], n_gen=len(g), n_gen_hit=sum(1 for r in g if int(r[5]) or int(r[9])))


def data_snapshot(app):
    sol, t = app.sol, app.t
    s = OV.summary(sol, t)
    d = _common(app)
    d["range_warn"] = [x for k, x in getattr(sol, "range_warnings", []) if k == t]   # 값이 정상 범위 밖 (2026-12-11)
    d.update(conv=s["converged"], iters=s["iters"], mis=s["mis"],
             n_v=s["n_v"], n_l=s["n_l"], n_near=s["n_near"], n_reach=s["n_reach"],
             n_gen_lim=s["n_gen_lim"], n_ic_lim=s["n_ic_lim"], n_ic=s["n_ic"],
             top=s["top"], vmin_all=s["vmin"], vmax_all=s["vmax"],
             work=[list(r[:7]) for r in s["work"]], bus=_bus(sol, t), loads=_loads(sol, t),
             near_pu=OV.NEAR_PU, near_load=OV.NEAR_LOAD, **_kpi_extra(sol))
    d.update(_topo(sol))
    return d


def data_check(app):
    sol, t = app.sol, app.t
    s = OV.summary(sol, t)
    viol = app.viol()
    d = _common(app)
    near_l = [[n, v] for n, v in _loads(sol, t, cap=10_000) if OV.NEAR_LOAD <= v < 100.0]
    d.update(n_ic_lim=s["n_ic_lim"], n_ic=s["n_ic"], n_gen_lim=s["n_gen_lim"], top=s["top"],
             vmin_all=s["vmin"], vmax_all=s["vmax"],
             vrows=[list(r[:7]) for r in s["work"] if r[0] == "넘음" and r[1] == "전압"],
             lrows=[list(r[:7]) for r in s["work"] if r[0] == "넘음" and r[1] == "선로"],
             near_v=[[r[2], r[3].replace(" pu", "")] for r in s["work"] if r[0] == "근접"],
             near_l=near_l, near_pu=OV.NEAR_PU, near_load=OV.NEAR_LOAD,
             bus=_bus(sol, t), loads=_loads(sol, t),
             dev={nm: [[str(x) for x in viol.get(nm, ([], []))[0]],
                       [[str(x) for x in r] for r in viol.get(nm, ([], []))[1]]]
                  for nm in ("변환기 한계", "발전기 한계")})
    return d


def data_dyn(app):
    sol = app.sol
    n_t = int(getattr(sol, "n_time", 1) or 1)
    per = [OV.summary(sol, t) for t in range(n_t)]
    cells, worst = {}, {}
    wv = wl = None
    for t in range(n_t):
        for kind, name, val, _lim, ex, ratio in per[t]["rows"]:
            key = (kind, name)
            cells.setdefault(key, [None] * n_t)[t] = [float(ratio), val, ex]
            worst[key] = max(worst.get(key, 0.0), float(ratio))
            if kind == "전압" and (wv is None or ratio > wv[0]):
                wv = (ratio, t, name, val, ex)
            if kind == "선로" and (wl is None or ratio > wl[0]):
                wl = (ratio, t, name, val, ex)
    keys = sorted(cells, key=lambda k: -worst[k])
    tops = [per[t]["top"] for t in range(n_t)]
    count = [per[t]["n_v"] + per[t]["n_l"] for t in range(n_t)]
    t_bad = int(np.argmax(count)) if max(count) > 0 else None
    bt = charts._bus_table(sol, 0)
    lo_g = float(bt[2][0]) if len(bt[2]) and float(np.ptp(bt[2])) < 1e-9 else None
    hi_g = float(bt[3][0]) if len(bt[3]) and float(np.ptp(bt[3])) < 1e-9 else None
    hours = lambda f: [t for t in range(n_t) if f(per[t])]
    d = _common(app)
    d.update(n_t=n_t, conv=bool(getattr(sol, "converged", True)),
             hours_v=hours(lambda p: p["n_v"]), hours_l=hours(lambda p: p["n_l"]),
             hours_d=hours(lambda p: p["n_gen_lim"] + p["n_ic_lim"]),
             wv=[wv[1], wv[2], float(wv[4])] if wv else None,
             wl=[wl[1], wl[2], float(wl[3].split()[0])] if wl else None,
             rated=any(tp is not None for tp in tops),
             heat_keys=[[k[0], k[1]] for k in keys[:HEAT_SHOW]],
             heat=[cells[k] for k in keys[:HEAT_SHOW]], n_keys=len(keys),
             t_bad=t_bad, count=count,
             bad_row=(list(per[t_bad]["rows"][0][:3]) if t_bad is not None else None),
             bad_nv=(per[t_bad]["n_v"] if t_bad is not None else 0),
             bad_nl=(per[t_bad]["n_l"] if t_bad is not None else 0),
             vmin=[p["vmin"] for p in per], vmax=[p["vmax"] for p in per], lo=lo_g, hi=hi_g,
             over=[[float(r[2].split()[0]) for r in p["rows"] if r[0] == "전압"] for p in per],
             tops=[tp[0] if tp else None for tp in tops], top_names=[tp[1] if tp else "" for tp in tops])
    d.update(_topo(sol))
    return d


# ── 화면 하나 = QWebEngineView 하나 ─────────────────────────────────
def _html(script, d):
    return HEAD + "<script>const D=" + json.dumps(_clean(d), ensure_ascii=False, allow_nan=False) + ";" \
        + COMMON_JS + script + "</script></body></html>"


def html_of(kind, d):
    """앱 없이 브라우저로 볼 HTML (비교 페이지용)."""
    return _html({"snapshot": SNAP_JS, "check": CHECK_JS, "dyn": DYN_JS}[kind], d)


def _make_view(c, script, d, on_msg):
    """웹 화면 하나. JS 가 `console.log("unigrid:…")` 를 남기면 `on_msg(view, [조각…])` 을 부른다.
    (처음엔 `unigrid://` 주소로 넘겼는데 웹 엔진이 모르는 주소라며 막았다 · 2026-11-28)"""
    from PySide6.QtGui import QColor
    from PySide6.QtCore import QUrl
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, _lv, msg, _line, _src):
            if msg.startswith("unigrid:"):
                on_msg(view, msg.split(":")[1:])

    view = QWebEngineView()
    view.setPage(Page(view))
    view.page().setBackgroundColor(QColor(d.get("bgc") or c["bg"]))
    t0 = time.perf_counter()
    view.loadFinished.connect(lambda ok: print(f"[web_overview] 불러오기 {ok} · {time.perf_counter() - t0:.2f} s", flush=True))
    view.setHtml(_html(script, d), QUrl.fromLocalFile(str(WEB) + "/"))
    return view


def _view(app, script, d):
    """개요 · 점검 · 다이나믹 개요 — 카드 누름 · 시각 누름 · 자세히를 앱으로 넘긴다."""
    from PySide6.QtCore import QPoint, QRect, QTimer

    def on_msg(view, part):
        if part[0] == "card":
            key, x, y, w, h = part[1:6]
            host = getattr(app, "_center_w", None)
            if host is None or getattr(app, "_float", None) is not None:
                return
            r = QRect(view.mapTo(host, QPoint(int(float(x)), int(float(y)))),
                      QRect(0, 0, int(float(w)), int(float(h))).size())
            app._float = OV.FloatCard(app, key, r)
        elif part[0] == "time":     # 화면을 다시 그리면 이 view 가 지워진다 — 이 호출이 끝난 뒤에
            QTimer.singleShot(0, lambda k=int(part[1]): app.goto_time(k))
        elif part[0] == "details":
            QTimer.singleShot(0, app.open_details)
    return _make_view(app.c, script, d, on_msg)


# ── 자세히 화면의 그래프 (2026-11-29) — `charts.build` 가 부른다 ─────────────
def _is_dark(c):
    h = c.get("bg", "#ffffff").lstrip("#")
    return sum(int(h[k:k + 2], 16) for k in (0, 2, 4)) / 3 < 110


def chart_data(kind, sol, t=0, bus_row=0):
    """그래프 하나에 넣을 값. 못 그리면 None — 그때는 Qt 그래프(안내 상자 포함)가 그대로 맡는다."""
    if kind == "volt":
        b = _bus(sol, t)
        return dict(title="전압  [pu]  ·  x축 = 버스", bus=b) if b["names"] else None
    if kind == "angle":
        ac = sol.at("AC", t)
        if not ac.size:
            return None
        ang = ac[:, sol.cols("AC").index("Angle[deg]")]
        return dict(title="위상각  [deg]  ·  x축 = 버스", names=[f"{int(r[0])}" for r in ac],
                    y=[round(float(v), 4) for v in ang])
    if kind in ("flowP", "flowQ"):
        mat, used, names = charts.flow_matrix(sol, t, kind[-1])
        if mat is None:
            return None
        pts = [[j, i, round(float(mat[i, j]), 3)] for i in range(len(names)) for j in range(len(names)) if used[i, j]]
        return dict(title=("유효전력 P  [MW]" if kind == "flowP" else "무효전력 Q  [MVAr]") + "  ·  출발 × 도착 버스",
                    names=names, pts=pts)
    if kind == "load":
        br = sol.at("Branch", t)
        cols = sol.cols("Branch")
        if not br.size or "Loading[%]" not in cols:
            return None
        load = np.asarray(br[:, cols.index("Loading[%]")], dtype=float)
        ok = np.isfinite(load)
        if "Capacity[MVA]" in cols:
            ok &= np.asarray(br[:, cols.index("Capacity[MVA]")], dtype=float) > 0
        off = (np.asarray(br[:, cols.index("Status")], dtype=float) == 0
               if "Status" in cols else np.zeros(len(load), dtype=bool))
        if not ok.any():
            return None                       # 이유를 적는 Qt 안내 상자가 맡는다
        n_bad = int((~ok & ~off).sum())
        title = "선로 부하율  [%]" + (f"    ·    {n_bad}개는 정격이 없어 뺐습니다" if n_bad else "")
        return dict(title=title, names=charts.line_names(br),
                    ends=[[str(int(r[0])), str(int(r[1]))] for r in br],
                    y=[round(float(v), 2) if k else 0.0 for v, k in zip(load, ok)])
    if kind in ("vser", "aser"):
        which, row = charts._pick_bus(sol, bus_row)
        arr = sol.AC if which == "AC" else sol.DC
        if arr.size == 0 or row >= arr.shape[0] or (kind == "aser" and which == "DC"):
            return None
        cols = sol.cols(which)
        col = "VM[pu]" if kind == "vser" else "Angle[deg]"
        y = np.asarray(sol.series(which, cols.index(col), row), dtype=float)
        if y.size == 0:
            return None
        lab = f"{which} {int(arr[row, 0, 0])}"
        d = dict(title=(f"전압  [pu]   ·   {lab}" if kind == "vser" else f"위상각  [deg]   ·   {lab}"),
                 y=[round(float(v), 5) for v in y], color=charts.AC_RED if which == "AC" else charts.DC_BLUE)
        if kind == "vser":
            d.update(lo=float(arr[row, cols.index("Vmin[pu]"), 0]), hi=float(arr[row, cols.index("Vmax[pu]"), 0]))
        else:
            d.update(color=charts.ANGLE_GREEN, dashed=True)
        return d
    if kind == "freq":
        fr = np.asarray(sol.freq, dtype=float).ravel()
        if fr.size == 0:
            return None
        return dict(title="주파수  [Hz]", y=[round(float(v), 5) for v in fr], color=charts.AC_RED,
                    nom=float(sol.freq_nominal))
    return None


def chart_view(kind, c, sol, t=0, bus_row=0, on_pick=None):
    """자세히 화면의 그래프 하나를 웹으로. 못 그리면 None."""
    d = chart_data(kind, sol, t, bus_row)
    if d is None:
        return None
    d.update(kind=kind, c=c, dark=_is_dark(c), amb=OV.AMB, amb_text=OV.AMB_TEXT, ac=charts.AC_RED,
             dc=charts.DC_BLUE, lim=charts.LIMIT_GRAY, bgc=c["surface"])

    def on_msg(_view, part):
        if part[0] == "line" and on_pick is not None:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, lambda a=part[1], b=part[2]: on_pick(a, b))
    return _make_view(c, DETAIL_JS, d, on_msg)


def data_topo(sol):
    """계통도 크게 보기 — 퍼짐 배치 자리 · 시각마다 선 부하율 · 버스 전압 · 넘은 버스 (시연 링크용 · 2026-11-29)."""
    g = T.build_graph(sol)
    if not g.keys:
        return None
    name = str(sol.case_name)
    spread_ok = len(g.keys) <= T.SPREAD_MAX

    def placed(pos, pkey):           # 끌어 옮긴 자리는 배치마다 따로 적혀 있다 (`topology.topology_view` 와 같은 키)
        saved = T.load_places(pkey)
        return [[round(float(v), 4) for v in (saved.get(k) or pos[i])] for i, k in enumerate(g.keys)]
    layouts = dict(layered=placed(T.layered_layout(g), name))
    if spread_ok:
        layouts["spread"] = placed(T.spread_layout(g), f"{name}|퍼짐")
    moved = dict(layered=T.has_places(name), spread=T.has_places(f"{name}|퍼짐"))
    n_t = int(getattr(sol, "n_time", 1) or 1)
    vm_at = []
    for t in range(n_t):
        m = {}
        for which, pre in (("AC", "A"), ("DC", "D")):
            arr = sol.at(which, t)
            if arr.size:
                iv = sol.cols(which).index("VM[pu]")
                for r in arr:
                    m[f"{pre}{int(r[0])}"] = round(float(r[iv]), 4)
        vm_at.append([m.get(k) for k in g.keys])
    return dict(nodes=[[g.label[i], g.kind[i], g.role[i], bool(g.is_slack[i])] for i in range(len(g.keys))],
                layouts=layouts, layout=T.layout_for(g), moved=moved,
                edges=[[a, b, k] for a, b, k in g.edges],
                load=[{str(k): round(v, 1) for k, v in T.branch_loading(g, sol, t).items()} for t in range(n_t)],
                bad=[sorted(T.voltage_bad(g, sol, t)) for t in range(n_t)], vm=vm_at)


def spec_view(c, spec):
    """`charts.qchart_spec` 이 만든 설명서 하나를 웹 그래프로 (PV·QV 곡선 · 비교 · 24시간 창)."""
    d = dict(spec=_clean(spec), c=c, dark=_is_dark(c), amb=OV.AMB, amb_text=OV.AMB_TEXT, ac=charts.AC_RED,
             dc=charts.DC_BLUE, lim=charts.LIMIT_GRAY, bgc=c.get("plot") or c["surface"])
    v = _make_view(c, SPEC_JS, d, lambda _v, _p: None)
    v.setMinimumHeight(150)
    return v


def page(app):
    """스냅샷 결과 개요 — `overview.page` 자리."""
    app._ov_cards = {}
    return _view(app, SNAP_JS, data_snapshot(app))


def check_board(app):
    """점검 — `overview.check_board` 자리. 알림 카드(탭 자동 조정 등)는 기존 Qt 위젯을 아래에 붙인다."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    w = QWidget()
    v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(12)
    v.addWidget(_view(app, CHECK_JS, data_check(app)), 1)
    notes = app.check_page(parts="notes")
    if notes is not None:
        v.addWidget(notes)
    return w


def dyn_page(app):
    """다이나믹 개요 — `overview.dyn_page` 자리."""
    app._ov_cards = {}
    return _view(app, DYN_JS, data_dyn(app))


# ── HTML · CSS · JS ──────────────────────────────────────────────
HEAD = r"""<!doctype html><html><head><meta charset="utf-8">
<script src="echarts.min.js"></script>
<style>
:root{--r:18px}
*{box-sizing:border-box;margin:0}
html,body{height:100%}
body{font-family:-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;background:var(--bg);color:var(--text);overflow-x:hidden;line-height:1.45;-webkit-font-smoothing:antialiased}
.wrap{display:grid;grid-template-columns:61fr 39fr;gap:18px;min-height:100vh;padding:2px 2px 4px}
.wrap.snap,.wrap.dyn{grid-template-rows:auto auto minmax(280px,1fr)}
.wrap.half{grid-template-columns:1fr 1fr;align-content:start}
.wrap.detail{display:block;min-height:0;padding:0}
.kpis{grid-column:1/3;display:grid;grid-template-columns:repeat(4,1fr);gap:18px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:18px 22px;
      transition:transform .18s ease,box-shadow .18s ease;opacity:0;transform:translateY(10px);
      animation:rise .5s cubic-bezier(.2,.8,.2,1) forwards;min-width:0}
.card.click{cursor:pointer}
.card.click:hover{transform:translateY(-3px);box-shadow:0 14px 34px rgba(16,24,40,.10)}
@keyframes rise{to{opacity:1;transform:none}}
.kpi{padding:16px 20px}
.kpi .t{font-size:16px;font-weight:600;color:var(--text);display:flex;align-items:center;gap:10px}
.kpi .ic{width:36px;height:36px;border-radius:10px;display:grid;place-items:center;flex:none;background:var(--soft)}
.kpi .row{display:flex;align-items:center;gap:16px;margin-top:10px}
.kpi .v{font-size:38px;font-weight:750;line-height:1;flex:none;letter-spacing:-.5px;font-variant-numeric:tabular-nums}
.kpi .m{flex:1;min-width:0}
.kpi .n{font-size:15px;color:var(--muted);margin-top:8px}
.m .lab{display:flex;justify-content:space-between;gap:6px;font-size:12.5px;font-weight:600;margin-bottom:5px;white-space:nowrap}
.m .trk{position:relative;height:10px;border-radius:5px;background:var(--soft)}
.m .trk>i{display:block;height:100%;border-radius:5px}
.m .trk>b{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--text)}
.m .strip{position:relative;height:18px;border-radius:6px;background:var(--soft)}
.m .strip>i{position:absolute;top:4px;width:4px;height:10px;border-radius:2px;margin-left:-2px}
.m .seg{display:flex;gap:3px}.m .seg>i{flex:1;height:12px;border-radius:3px;background:var(--soft)}
.m .spark{display:flex;align-items:flex-end;gap:3px;height:26px}.m .spark>i{flex:1;max-width:14px;border-radius:2px 2px 0 0}
.kpi.warn .ic{background:var(--warnbg);color:var(--ambt)} .kpi.ok .ic{background:var(--okbg);color:#1f8a4c}
.kpi.warn .v{color:var(--ambt)}
.wrap.snap.rw{grid-template-rows:auto auto auto minmax(280px,1fr)}
.rwarn{grid-column:1/-1;display:flex;align-items:center;gap:12px;padding:12px 20px;background:var(--warnbg);border:1.5px solid var(--amb);font-size:15px}
.rwarn .ico{width:20px;height:20px;flex:none;color:var(--ambt)} .rwarn b{flex:none} .rwarn .t{flex:1;min-width:0} .rwarn .link{flex:none;margin:0}
h3{font-size:18px;font-weight:700;display:flex;align-items:center;gap:8px}
.cnt{font-size:13.5px;font-weight:700;padding:2px 8px;border-radius:999px;background:var(--soft);color:var(--muted)}
.cnt.warn{background:var(--warnbg);color:var(--ambt)}
.sub{font-size:14.5px;color:var(--muted)}
.head{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px;gap:12px}
table{width:100%;border-collapse:collapse;font-size:15px;font-variant-numeric:tabular-nums}
th{color:var(--muted);font-size:14px;font-weight:600;text-align:left;padding:7px 10px;border-bottom:1px solid var(--border);white-space:nowrap}
td{padding:8px 10px;border-bottom:1px solid var(--hair);opacity:0;animation:rise .4s ease forwards}
tr:hover td{background:var(--soft)}
.tag{display:inline-block;padding:2px 10px;border-radius:999px;font-size:13.5px;font-weight:700}
.tag.넘음{background:var(--warnbg);color:var(--ambt)} .tag.도달{background:#ffe3e3;color:#c0392b}
.tag.근접{background:#fff9db;color:#9a7b00}
.bar{height:6px;border-radius:3px;background:var(--hair);overflow:hidden;width:90px}
.bar i{display:block;height:100%;background:var(--amb);width:0;transition:width .8s cubic-bezier(.2,.8,.2,1)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.chip{font-size:14px;padding:4px 10px;border-radius:8px;background:var(--soft);color:var(--text);opacity:0;animation:rise .35s ease forwards}
.empty{display:grid;place-items:center;text-align:center;padding:22px 10px;color:var(--muted);font-size:15px}
.empty b{display:block;font-size:26px;color:#1f8a4c;margin-bottom:6px}
.empty .ti{font-size:16px;font-weight:700;color:var(--text);margin-bottom:2px}
.sum{position:relative;overflow:hidden}
.sum .big{font-size:24px;font-weight:750;margin-top:12px}
.sum .lab{font-size:14.5px;color:var(--muted)}
#topo{position:absolute;right:-30px;bottom:-30px;width:62%;height:85%;opacity:.9}
.btn{position:relative;z-index:2;margin-top:14px;display:inline-block;background:var(--accent);color:var(--onacc);
     border-radius:9px;padding:8px 15px;font-weight:600;font-size:14.5px;cursor:pointer}
.link{float:right;margin-top:6px;font-size:13px;font-weight:600;color:var(--muted);cursor:pointer}
.link:hover{color:var(--text)}
.dark{background:#15171c;border-color:#15171c;color:#f2f2f4}
.dark .sub{color:rgba(255,255,255,.72)}
.chart{width:100%;height:calc(100% - 46px);min-height:220px}
.legend{display:flex;gap:12px;font-size:14px;color:inherit}
.legend i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;vertical-align:middle}
</style></head><body><div class="wrap" id="w"></div>
"""

COMMON_JS = r"""
const C=Object.assign({},D.c,{muted:D.c.text}), DK=D.dark;   // 회색 글 없음(2026-12-01 사용자 「연한 글씨 AI 티」) — 위계는 크기 · 굵기로
const css={bg:C.bg,surface:C.surface,border:C.border,text:C.text,muted:C.muted,accent:C.accent,onacc:C.on_accent,
  soft:C.accent_soft,hair:C.hair||C.border,amb:D.amb,ambt:DK?'#f5b73b':D.amb_text,
  warnbg:DK?'rgba(245,163,0,.16)':'#fff3d6',okbg:DK?'rgba(31,138,76,.18)':'#e3f6ea'};
for(const k in css)document.documentElement.style.setProperty('--'+k,css[k]);
const W=document.getElementById('w');
function el(h){const t=document.createElement('template');t.innerHTML=h.trim();return t.content.firstChild}
function send(m){console.log('unigrid:'+m)}
function go(key,node){const r=node.getBoundingClientRect();send(`card:${key}:${r.left}:${r.top}:${r.width}:${r.height}`)}
let delay=0;
function add(node,key){node.style.animationDelay=(delay+=60)+'ms';if(key){node.classList.add('click');node.onclick=()=>go(key,node)}W.append(node);return node}
function stop(id){document.getElementById(id).addEventListener('click',e=>e.stopPropagation())}
const charts=[];addEventListener('resize',()=>charts.forEach(c=>c.resize()));
function chart(id){const c=echarts.init(document.getElementById(id));charts.push(c);return c}
// 누르면 계통도에서 그 대상을 강조 (2026-11-30) — 대상 글 = 'AC 106' · 'DC 3' · '206–210'. 바깥 화면(ui.html)이 계통도 창을 띄운다.
const busTarget=(kind,name)=>`${kind} ${String(name).replace(/^DC/,'')}`;
function focusOn(t){send('focus:'+t)}
// 범주 축 그래프 — 점이 아니라 그 열 어디를 눌러도 그 버스
function clickColumn(ch,si,n,f){ch.getZr().on('click',e=>{if(!ch.containPixel('grid',[e.offsetX,e.offsetY]))return;
  const q=ch.convertFromPixel({seriesIndex:si},[e.offsetX,e.offsetY]),i=q?Math.round(q[0]):-1;if(i>=0&&i<n)focusOn(f(i))})}

// 숫자 카드 넷 — [키, 제목, 숫자, 단위, 설명, 경고, 기호, 좋음, 작은 그림(html · 없으면 빈 글)]
function kpis(K){const kr=el('<div class="kpis"></div>');W.append(kr);
  for(const [key,t,v,u,n,warn,ic,ok,m] of K){
    const c=el(`<div class="card kpi ${warn?'warn':ok?'ok':''}"><div class="t"><span class="ic">${ico(ic)}</span>${t}</div>
      <div class="row"><div class="v"><span class="num" data-v="${v??''}">${v==null?'—':0}</span> <small style="font-size:15px">${v==null?'':u}</small></div>${m?`<div class="m">${m}</div>`:''}</div>
      <div class="n">${n}</div></div>`);
    c.style.animationDelay=(delay+=60)+'ms';if(key){c.classList.add('click');c.onclick=()=>go(key,c)}kr.append(c)}
  document.querySelectorAll('.num').forEach(s=>{if(s.dataset.v==='')return;const end=+s.dataset.v,t0=performance.now();
    (function f(t){const k=Math.min(1,(t-t0)/700);s.textContent=Math.round(end*(1-Math.pow(1-k,3)));if(k<1)requestAnimationFrame(f)})(t0)})}

// 넘은 줄 표 — 줄 = [상태, 종류, 대상, 값, 한계, 넘은 양, 비율]
function violTable(rows,{n=6,kind=true,status=true,focus=false}={}){
  const cols=[status&&'상태',kind&&'종류','대상','값','한계','넘은 양 · 여유','넘은 비율'].filter(Boolean);
  const t=el(`<table><thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead><tbody></tbody></table>`);
  const tb=t.querySelector('tbody'), rmax=Math.max(1e-9,...rows.map(r=>r[6]));
  rows.slice(0,n).forEach((r,i)=>{const cells=[status&&`<span class="tag ${r[0]}">${r[0]}</span>`,kind&&r[1],r[2],r[3],r[4],r[5],
      r[0]=='넘음'?`<div class="bar"><i data-w="${100*r[6]/rmax}"></i></div>`:''].filter(x=>x!==false);
    const tr=el(`<table><tr>${cells.map(x=>`<td style="animation-delay:${300+i*70}ms">${x}</td>`).join('')}</tr></table>`).querySelector('tr');
    if(focus){tr.style.cursor='pointer';tr.title='누르면 계통도에서 위치';tr.onclick=e=>{e.stopPropagation();focusOn(r[2])}}
    tb.append(tr)});
  setTimeout(()=>t.querySelectorAll('.bar i').forEach(b=>b.style.width=b.dataset.w+'%'),500);
  return t}
function empty(mark,title,note){return `<div class="empty"><div><b>${ico(mark)}</b><div class="ti">${title}</div>${note}</div></div>`}
function chips(items){return `<div class="chips">${items.map((x,i)=>`<span class="chip" style="animation-delay:${400+i*40}ms">${x}</span>`).join('')}</div>`}

// 버스 전압 — 버스 순서대로 점 + 선 · 한계 점선
function voltChart(id,B){
  const n=B.names.length, bad=B.vm.map((v,i)=>v>B.hi[i]+1e-9||v<B.lo[i]-1e-9), ch=chart(id);
  ch.setOption({animationDuration:900,animationEasing:'cubicOut',grid:{left:46,right:14,top:14,bottom:40},
    tooltip:{trigger:'axis',backgroundColor:'#22252c',borderWidth:0,textStyle:{color:'#fff'},
      formatter:p=>{const i=p[0].dataIndex;return `<b>${B.kind[i]} ${B.names[i]}</b><br>전압 ${B.vm[i].toFixed(4)} pu<br>한계 ${B.lo[i]} – ${B.hi[i]} pu${bad[i]?'<br><b style="color:'+D.amb+'">넘음</b>':''}<br><span style="opacity:.6">누르면 계통도에서 위치</span>`}},
    xAxis:{type:'category',data:B.names,axisLabel:{color:'rgba(255,255,255,.72)',fontSize:13},axisLine:{lineStyle:{color:'rgba(255,255,255,.2)'}}},
    yAxis:{type:'value',scale:true,axisLabel:{color:'rgba(255,255,255,.72)',fontSize:13},splitLine:{lineStyle:{color:'rgba(255,255,255,.07)'}}},
    dataZoom:[{type:'inside'}],
    series:[
     {type:'line',data:B.hi,step:'middle',symbol:'none',lineStyle:{type:'dashed',color:'rgba(255,255,255,.35)',width:1},silent:true},
     {type:'line',data:B.lo,step:'middle',symbol:'none',lineStyle:{type:'dashed',color:'rgba(255,255,255,.35)',width:1},silent:true},
     {type:'line',data:B.vm,showAllSymbol:true,symbolSize:n>150?0:7,lineStyle:{color:'rgba(255,255,255,.55)',width:1.4},
      itemStyle:{color:p=>bad[p.dataIndex]?D.amb:(B.kind[p.dataIndex]=='DC'?D.dc:D.ac)},emphasis:{scale:1.8},animationDelay:i=>i*12}]});
  clickColumn(ch,2,n,i=>busTarget(B.kind[i],B.names[i]));
  stop(id)}

// 선로 부하율 — 높은 것부터 가로 막대 · 100 % 점선
function loadBars(id,rows,n=10){
  const L=rows.slice(0,n).reverse(), ch=chart(id);
  ch.setOption({animationDuration:700,animationEasing:'cubicOut',grid:{left:56,right:50,top:6,bottom:18},
    tooltip:{trigger:'axis',axisPointer:{type:'shadow'},formatter:p=>`선로 ${p[0].name}<br>부하율 ${p[0].value} %<br><span style="opacity:.6">누르면 계통도에서 위치</span>`},
    xAxis:{type:'value',max:v=>Math.ceil(Math.max(140,v.max*1.05)/20)*20,axisLabel:{color:C.muted,fontSize:13,formatter:'{value}%'},splitLine:{lineStyle:{color:css.hair}}},
    yAxis:{type:'category',data:L.map(r=>r[0]),axisLabel:{color:C.text,fontSize:12.5},axisLine:{show:false},axisTick:{show:false}},
    series:[{type:'bar',data:L.map(r=>({value:r[1],itemStyle:{color:r[1]>100?D.amb:C.accent,borderRadius:[0,5,5,0]}})),
      barWidth:9,showBackground:true,backgroundStyle:{color:css.hair,borderRadius:5},
      label:{show:true,position:'right',formatter:'{c}%',color:C.text,fontSize:13,fontWeight:600},animationDelay:i=>(L.length-i)*70,
      markLine:{symbol:'none',silent:true,data:[{xAxis:100}],lineStyle:{color:C.muted,type:'dashed'},label:{formatter:'100%',color:C.muted}}}]});
  ch.getZr().on('click',e=>{if(!ch.containPixel('grid',[e.offsetX,e.offsetY]))return;     // 막대 줄 어디를 눌러도 그 선로
    const q=ch.convertFromPixel({seriesIndex:0},[e.offsetX,e.offsetY]),i=q?Math.round(q[1]):-1;if(i>=0&&i<L.length)focusOn(L[i][0])});
  stop(id)}

// 요약 카드 뒤 계통도 — force 배치 · 끌기 · 확대
function topoChart(id){if(!D.topo)return;const ch=chart(id),XY=D.topo.xy,col=k=>k=='DC'?'#7fb2e5':k=='AC'?'#ef7f7f':'#b9bec8';
  // 버스가 많으면(xy 가 오면) 계통도와 같은 배치 — 칸에 맞추되 가로세로 비율은 지킨다
  const fit=()=>{const x=XY.map(p=>p[0]),y=XY.map(p=>p[1]),w=Math.max(...x)-Math.min(...x),h=Math.max(...y)-Math.min(...y)||1,W=ch.getWidth()-30,H=ch.getHeight()-30,s=Math.min((W-24)/w,(H-24)/h);   // 30 = 카드 밖으로 나간 몫(#topo 의 right · bottom)
    return {left:(W-w*s)/2,top:(H-h*s)/2,width:w*s,height:h*s}};
  ch.setOption({series:[{type:'graph',...(XY?{layout:'none',...fit(),symbolSize:4}:{layout:'force',force:{repulsion:38,edgeLength:16,gravity:.12},symbolSize:6}),roam:true,
    data:D.topo.nodes.map(([lab,k],i)=>({id:String(i),name:lab,...(XY?{x:XY[i][0]*1000,y:XY[i][1]*1000}:{}),itemStyle:{color:col(k)}})),
    links:D.topo.edges.map(([a,b,k])=>({source:a,target:b,lineStyle:{color:k=='IC'?'#c9a0ff':k=='REC'||k=='INV'?'#5fbf9f':(DK?'#4a4f5a':'#cfd4dc'),type:k=='IC'?'dashed':'solid',width:1.2}})),
    label:{show:false},emphasis:{focus:'adjacency',label:{show:true,fontSize:12.5,color:C.text}}}]});stop(id)}
function parts(){return [`AC ${D.n_ac}`].concat(D.n_dc?[`DC ${D.n_dc}`]:[]).concat(D.n_icn?[`IC ${D.n_icn}`]:[]).concat(D.n_lcc?[`LCC ${D.n_lcc}`]:[]).join(' · ')}
"""


# ── 아이콘 (2026-11-30) — Tabler Icons 3.19.0 (MIT · web/icons/LICENSE) 의 SVG 를 묶음 하나로 ──
# 화면에서는 ico('gauge') → <svg class="ico"><use href="#i-gauge"/></svg>. 선 색 = 글자색(currentColor).
# ui.html 의 묶음도 이 함수로 만든다(web/icons/build_sprite.py). 아이콘을 더하면 SVG 를 넣고 그 script 를 다시 돌린다.
ICON_DIR = WEB / "icons"
ICON_CSS = (".ico{width:1.15em;height:1.15em;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;"
            "stroke-linejoin:round;vertical-align:-.2em;flex:none}")


def icon_sprite() -> str:
    out = []
    for f in sorted(ICON_DIR.glob("*.svg")):
        inner = re.sub(r"\s+", " ", re.search(r"<svg[^>]*>(.*)</svg>", f.read_text(encoding="utf-8"), re.S).group(1)).strip()
        if f.stem.endswith("-filled"):
            inner = f'<g fill="currentColor" stroke="none">{inner}</g>'
        out.append(f'<symbol id="i-{f.stem}" viewBox="0 0 24 24">{inner}</symbol>')
    return '<svg id="sprite" xmlns="http://www.w3.org/2000/svg" style="display:none">' + "".join(out) + "</svg>"


# 그래프 · 카드 iframe 은 따로 된 문서라 묶음을 자기 안에 넣는다
COMMON_JS = ("if(!document.getElementById('sprite'))document.body.insertAdjacentHTML('beforeend',"
             + json.dumps(icon_sprite() + "<style>" + ICON_CSS + ".kpi .ic .ico{width:21px;height:21px}"
                          ".empty b .ico{width:34px;height:34px}</style>", ensure_ascii=False) + ");\n"
             + "const ico=n=>`<svg class=\"ico\" aria-hidden=\"true\"><use href=\"#i-${n}\"/></svg>`;\n" + COMMON_JS)

# ── 스냅샷 결과 개요 ──
SNAP_JS = r"""
W.classList.add('snap');
const ndev=D.n_gen_lim+D.n_ic_lim, nviol=D.n_v+D.n_l;
// 수렴했지만 값이 정상 범위 밖 (2026-12-11) — 맨 위 띠. 셋까지 적고, 더 있으면 눌러서 편다.
const RW=D.range_warn||[];
if(RW.length){W.classList.add('rw');let open=false;const b=add(el('<div class="card rwarn"></div>'));
  const draw=()=>{b.innerHTML=`${ico('alert-circle')}<b>수렴했지만 값이 정상 범위 밖이다</b><span class="t">${(open?RW:RW.slice(0,3)).join(' · ')}${!open&&RW.length>3?` 외 ${RW.length-3}건`:''}</span>${RW.length>3?`<span class="link">${open?'접기':'전부 보기 →'}</span>`:''}`};
  draw(); if(RW.length>3){b.style.cursor='pointer';b.onclick=()=>{open=!open;draw()}}}
// 카드 오른쪽 작은 그림 (2026-12-01 사용자 「빈 공간」 → 후보 B) — 모두 계산 결과 값
const lab=(a,b,c)=>`<div class="lab"><span>${a}</span><span>${b}</span><span>${c}</span></div>`;
const OKC=DK?'#3fb46f':'#1f8a4c';
function mConv(){const h=D.mis_hist||[];if(h.length<2)return'';             // 반복마다 불평형 (로그 높이)
  const L=h.map(x=>Math.log10(x)),hi=Math.max(...L),lo=Math.min(...L),r=hi-lo||1;
  return lab('시작','불평형',`반복 ${h.length-1}`)+`<div class="spark">${L.map((x,i)=>`<i style="height:${18+82*(x-lo)/r}%;background:${i==h.length-1?(D.conv?OKC:css.amb):'var(--muted)'};opacity:${i==h.length-1?1:.35}"></i>`).join('')}</div>`}
function mVolt(){const B=D.bus;if(!B||!B.vm.length)return'';                // 버스마다 점 — 자기 한계 안 어디쯤인가
  const bin={};B.vm.forEach((v,i)=>{const lo=B.lo[i],hi=B.hi[i],w=hi-lo||1,p=Math.max(-.04,Math.min(1.04,(v-lo)/w)),k=Math.round(p*200);
    const lv=(v<lo||v>hi)?2:Math.min(hi-v,v-lo)<D.near_pu?1:0;bin[k]=Math.max(bin[k]??0,lv)});
  const C3=['var(--muted)',css.amb,css.ambt];
  return lab('하한',`버스 ${B.vm.length}`,'상한')+`<div class="strip">${Object.entries(bin).map(([k,lv])=>`<i style="left:${4+k/200*92}%;background:${C3[lv]};opacity:${lv?1:.45}"></i>`).join('')}</div>`}
function mLoad(){if(!D.top)return'';const x=D.top[0],mx=Math.max(100,x);       // 가장 무거운 선로 부하율
  const c=x>100?css.ambt:x>=D.near_load?css.amb:OKC;
  return lab('0 %',`선로 ${D.top[1]}`,`${mx.toFixed(0)} %`)+`<div class="trk"><i style="width:${Math.max(2,x/mx*100)}%;background:${c}"></i>${x>100?`<b style="left:${100/mx*100}%"></b>`:''}</div>`}
function mDev(){const ng=D.n_gen,ni=D.n_ic,N=ng+ni;if(!N)return'';           // 설비마다 칸 — 한계에 닿으면 칠함
  const hit=D.n_gen_hit+D.n_ic_lim,t=ni?`발전기 ${D.n_gen_hit}/${ng} · 변환기 ${D.n_ic_lim}/${ni}`:`발전기 ${D.n_gen_hit}/${ng} 대`;
  if(N>24)return lab('',t,'')+`<div class="trk"><i style="width:${Math.max(hit?2:0,hit/N*100)}%;background:${css.amb}"></i></div>`;
  const on=[...Array(ng)].map((_,i)=>i<D.n_gen_hit).concat([...Array(ni)].map((_,i)=>i<D.n_ic_lim));
  return lab('',t,'')+`<div class="seg">${on.map(o=>`<i style="${o?'background:'+css.amb:''}"></i>`).join('')}</div>`}
kpis([
 ['conv','① 수렴',D.iters,D.iters?'회':'—',D.mis!=null?`불평형 ${D.mis.toExponential(1)}`:'반복 기록 없음',!D.conv,D.conv?'circle-check':'alert-circle',D.conv,mConv()],
 ['kvolt','② 버스 전압',D.n_v,'곳',`넘음 · 근접 ${D.n_near}`,D.n_v>0,'bolt',D.n_v==0&&D.n_near==0,mVolt()],
 ['kload','③ 열 용량',D.top?D.n_l:null,D.top?'곳':'—',D.top?`넘음 · 최대 ${D.top[0].toFixed(0)} %`:'선로 정격이 안 적힘',D.n_l>0,'temperature',!!D.top&&D.n_l==0,mLoad()],
 ['kdev','④ 설비 한계',ndev,'대',D.n_gen+D.n_ic?'한계에 닿은 발전기 · 변환기':D.n_ic?`발전기 ${D.n_gen_lim} · 변환기 ${D.n_ic_lim}/${D.n_ic}`:`발전기 ${D.n_gen_lim}`,ndev>0,'gauge',ndev==0,mDev()]]);

const tc=add(el(`<div class="card"><div class="head"><h3>살펴볼 곳</h3>
  <span class="sub">넘음 ${nviol} · 한계 도달 ${D.n_reach} · 근접 ${D.n_near} — 줄을 누르면 전부</span></div></div>`),'viol');
if(D.work.length){tc.append(violTable(D.work));
  if(D.work.length>6)tc.append(el(`<div class="sub" style="margin-top:8px">+ ${D.work.length-6}건 더 — 누르면 전부 보입니다</div>`))}
else tc.insertAdjacentHTML('beforeend',empty('circle-check','살펴볼 곳이 없습니다','한계를 넘거나 가까운 곳이 없습니다'));

const r0=D.work.find(r=>r[0]=='넘음');
add(el(`<div class="card sum"><div id="topo"></div><div style="position:relative;z-index:1">
  <div style="font-size:19px;font-weight:750">${nviol?nviol+'건 위반':'위반 없음'}</div>
  <div class="lab">${nviol?'한계를 넘은 곳 · 가장 큰 것부터':'모든 버스 · 선로가 한계 안'}</div>
  ${r0?`<div class="big">${r0[2]} <span style="color:var(--ambt)">${r0[3]}</span></div><div class="lab">가장 많이 넘은 ${r0[1]=='선로'?'선로':'버스 전압'}</div>`
     :D.top?`<div class="big">${D.top[1]} ${D.top[0].toFixed(0)} %</div><div class="lab">가장 무거운 선로</div>`:''}
  <div class="big" style="font-size:18px">${parts()}</div><div class="lab">계통 구성</div>
  <span class="btn">계통도 보기 ↗</span></div></div>`),'topo');

add(el(`<div class="card dark"><div class="head"><h3>버스 전압</h3>
  <span class="sub">${D.vmin_all.toFixed(3)} – ${D.vmax_all.toFixed(3)} pu · 휠로 확대 · 점에 올리면 값</span></div><div id="volt" class="chart"></div></div>`),'volt');
add(el(`<div class="card"><div class="head"><h3>선로 부하율</h3>
  <span class="sub">${D.n_l?`<b style="color:var(--ambt)">${D.n_l}곳</b> 이 100 % 넘음 · 높은 것부터`:'100 % 넘은 선로 없음 · 높은 것부터'}</span></div>
  <div id="load" class="chart"></div></div>`),'load');
voltChart('volt',D.bus);loadBars('load',D.loads);topoChart('topo');
"""

# ── 점검 ──
CHECK_JS = r"""
W.classList.add('half');
const V=D.vrows, Lr=D.lrows;
kpis([
 [null,'전압 위반',V.length,'곳',V.length?`최대 ${V[0][5]} pu`:`근접 ${D.near_v.length}`,V.length>0,'bolt',!V.length],
 [null,'과부하 선로',D.top?Lr.length:null,D.top?'곳':'—',D.top?`최대 ${D.top[0].toFixed(0)} %`:'선로 정격이 안 적힘',Lr.length>0,'temperature',!!D.top&&!Lr.length],
 [null,'변환기 한계',D.n_ic_lim,'대',D.n_ic?`변환기 ${D.n_ic}대 중`:'변환기 없음',D.n_ic_lim>0,'arrows-exchange',D.n_ic>0&&D.n_ic_lim==0],
 [null,'발전기 한계',D.n_gen_lim,'대','출력 한계에 닿은 발전기',D.n_gen_lim>0,'building-factory-2',D.n_gen_lim==0]]);

function section(title,n){return add(el(`<div class="card"><div class="head"><h3>${title}<span class="cnt ${n?'warn':''}">${n}</span></h3></div></div>`))}
function rowsOrEmpty(c,rows,near,nearNote,title,note){
  if(!rows.length&&!near.length){c.insertAdjacentHTML('beforeend',empty('circle-check',title,note));return}
  if(rows.length)c.append(violTable(rows,{n:99,kind:false,status:false,focus:true}));
  else c.insertAdjacentHTML('beforeend',`<div class="sub" style="font-weight:700">${ico('circle-check')} ${title}</div>`);
  if(near.length)c.insertAdjacentHTML('beforeend',`<div class="sub" style="margin-top:12px;font-weight:700">근접 ${near.length}곳 · ${nearNote}</div>${chips(near)}`)}

rowsOrEmpty(section('전압 위반',V.length),V,D.near_v.map(r=>`${r[0]}  ${r[1]}`),`한계까지 ${D.near_pu} pu 안`,
  '전압이 모두 한계 안입니다','한계를 넘거나 한계에 가까운 버스가 없습니다');
add(el(`<div class="card dark"><div class="head"><h3>버스 전압</h3><span class="sub">${D.vmin_all.toFixed(3)} – ${D.vmax_all.toFixed(3)} pu · 휠로 확대</span></div>
  <div id="volt" class="chart" style="height:260px"></div></div>`));
if(D.top){
  rowsOrEmpty(section('과부하 선로',Lr.length),Lr,D.near_l.map(r=>`${r[0]}  ${r[1].toFixed(0)} %`),`부하율 ${D.near_load} % 이상`,
    '과부하 선로가 없습니다',`가장 무거운 선로 ${D.top[1]} 가 ${D.top[0].toFixed(0)} % 입니다`);
  add(el(`<div class="card"><div class="head"><h3>선로 부하율</h3><span class="sub">높은 것부터 · 점선 = 100 %</span></div>
    <div id="load" class="chart" style="height:260px"></div></div>`));
}else{const c=section('과부하 선로',0);c.style.gridColumn='1/3';
  c.insertAdjacentHTML('beforeend',empty('ruler-off','부하율을 잴 수 없습니다','선로에 정격(용량)이 안 적혀 있습니다 — 계통 데이터의 rateA 열에 넣으면 판정합니다'))}
for(const nm of ['변환기 한계','발전기 한계']){const [cols,rows]=D.dev[nm];const c=section(nm,rows.length);
  if(rows.length)c.insertAdjacentHTML('beforeend',`<table><thead><tr>${cols.map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${
    rows.map((r,i)=>`<tr>${r.map(x=>`<td style="animation-delay:${300+i*60}ms">${x}</td>`).join('')}</tr>`).join('')}</tbody></table>`);
  else c.insertAdjacentHTML('beforeend',`<div class="sub"><span style="color:#1f8a4c">${ico('circle-check')}</span>&nbsp; 한계에 닿은 ${nm=='변환기 한계'?'변환기':'발전기'}가 없습니다</div>`)}
voltChart('volt',D.bus);if(D.top)loadBars('load',D.loads,8);
"""

# ── 다이나믹 개요 ──
DYN_JS = r"""
W.classList.add('dyn');
const N=D.n_t, H=[...Array(N).keys()].map(k=>`${k+1} H`);
kpis([
 [null,'① 수렴',N,'시각',D.conv?'모두 수렴':'수렴 못 한 시각 있음',!D.conv,D.conv?'circle-check':'alert-circle',D.conv],
 [null,'② 버스 전압',D.hours_v.length,'시간',D.wv?`최대 ${D.wv[2]>=0?'+':''}${D.wv[2].toFixed(3)} · ${D.wv[0]+1} H`:'넘은 시각 없음',D.hours_v.length>0,'bolt',!D.hours_v.length],
 [null,'③ 열 용량',D.rated?D.hours_l.length:null,D.rated?'시간':'—',D.rated?(D.wl?`최대 ${D.wl[2].toFixed(0)} % · ${D.wl[0]+1} H`:'넘은 시각 없음'):'선로 정격이 안 적힘',D.hours_l.length>0,'temperature',D.rated&&!D.hours_l.length],
 [null,'④ 설비 한계',D.hours_d.length,'시간','한계에 닿은 시각',D.hours_d.length>0,'gauge',!D.hours_d.length]]);

// 시간대별 위반 — ECharts heatmap · 칸을 누르면 그 시각의 개요로
const hc=add(el(`<div class="card"><div class="head"><h3>시간대별 위반<span class="cnt ${D.n_keys?'warn':''}">${D.n_keys}</span></h3>
  <span class="sub">칸이 진할수록 많이 넘음 · 누르면 그 시각으로</span></div></div>`));
if(D.n_keys){const hgt=34+26*D.heat_keys.length;
  hc.insertAdjacentHTML('beforeend',`<div id="heat" style="width:100%;height:${hgt}px"></div>`+
    (D.n_keys>D.heat_keys.length?`<div class="sub" style="margin-top:4px">+ ${D.n_keys-D.heat_keys.length}곳 더 — 많이 넘은 순으로 ${D.heat_keys.length}곳만 보입니다</div>`:''));
  const Y=D.heat_keys.map(k=>k[1]+(k[0]=='선로'?'  선로':'')), pts=[];
  D.heat.forEach((row,r)=>row.forEach((cell,k)=>pts.push({value:[k,r,cell?cell[0]:0],cell,
    itemStyle:{color:cell?`rgba(245,163,0,${Math.min(1,.30+cell[0]*2.2)})`:css.hair,borderRadius:4,borderColor:C.surface,borderWidth:2}})));
  const hm=chart('heat');
  hm.setOption({grid:{left:120,right:6,top:22,bottom:4},animationDuration:600,
    tooltip:{formatter:p=>`${Y[p.value[1]]} · ${p.value[0]+1} H<br>${p.data.cell?p.data.cell[1]+'  ('+p.data.cell[2]+')':'한계 안'}<br><span style="opacity:.6">누르면 이 시각의 개요로</span>`},
    xAxis:{type:'category',data:H,position:'top',axisLabel:{color:C.muted,fontSize:12.5},axisLine:{show:false},axisTick:{show:false},splitArea:{show:false}},
    yAxis:{type:'category',data:Y,inverse:true,axisLabel:{color:C.text,fontSize:13},axisLine:{show:false},axisTick:{show:false}},
    series:[{type:'heatmap',data:pts,animationDelay:i=>(i%N)*15,
      markArea:D.t_bad!=null?{silent:true,itemStyle:{color:'rgba(245,163,0,.10)'},data:[[{xAxis:H[D.t_bad]},{xAxis:H[D.t_bad]}]]}:undefined}]});
  hm.on('click',p=>send('time:'+p.value[0]));stop('heat')}
else hc.insertAdjacentHTML('beforeend',empty('circle-check',`${N}개 시각 모두 한계 안입니다`,'전압 · 선로 용량을 넘은 시각이 없습니다'));

// 가장 나쁜 시각
const nh=new Set(D.hours_v.concat(D.hours_l)).size, b=D.bad_row;
add(el(`<div class="card sum"><div id="topo"></div><div style="position:relative;z-index:1">
  ${D.t_bad!=null?`<div style="font-size:19px;font-weight:750">${D.t_bad+1} H 가 가장 나쁨</div>
    <div class="lab">위반 ${D.count[D.t_bad]}건 — 전압 ${D.bad_nv} · 선로 ${D.bad_nl}</div>
    <div class="big">${b[1]} <span style="color:var(--ambt)">${b[2]}</span></div><div class="lab">그 시각에 가장 많이 넘은 ${b[0]=='선로'?'선로':'버스 전압'}</div>`
   :`<div style="font-size:19px;font-weight:750">위반 없음</div><div class="lab">${N}개 시각 모두 한계 안</div>`}
  <div class="big" style="font-size:18px">${nh} / ${N} 시각</div><div class="lab">위반이 있는 시각</div>
  ${D.t_bad!=null?'<span class="btn" id="gobad">그 시각 개요 보기 →</span>':''}</div></div>`));
if(D.t_bad!=null)document.getElementById('gobad').onclick=()=>send('time:'+D.t_bad);

// 시간대별 버스 전압 범위 — 가장 낮은 ~ 가장 높은 버스 사이 띠 · 넘은 버스 = 주황 점
add(el(`<div class="card dark"><div class="head"><h3>시간대별 버스 전압 범위</h3>
  <span class="legend"><span><i style="background:${D.amb}"></i>한계를 넘은 버스</span></span></div>
  <div class="sub" style="margin:-4px 0 4px">그 시각의 가장 높은 버스와 가장 낮은 버스 사이 · 누르면 그 시각으로</div>
  <div id="env" class="chart" style="height:calc(100% - 66px)"></div></div>`));
const env=chart('env'), dots=[];D.over.forEach((a,k)=>a.forEach(v=>dots.push([k,v])));
const ml=[];if(D.hi!=null)ml.push({yAxis:D.hi,label:{formatter:'상한'}});if(D.lo!=null)ml.push({yAxis:D.lo,label:{formatter:'하한'}});
env.setOption({animationDuration:900,grid:{left:46,right:30,top:10,bottom:26},
  tooltip:{trigger:'axis',backgroundColor:'#22252c',borderWidth:0,textStyle:{color:'#fff'},
    formatter:p=>{const k=p[0].dataIndex;return `<b>${k+1} H</b><br>${D.vmin[k].toFixed(4)} – ${D.vmax[k].toFixed(4)} pu<br><span style="opacity:.6">누르면 이 시각의 개요로</span>`}},
  xAxis:{type:'category',data:H,boundaryGap:false,axisLabel:{color:'rgba(255,255,255,.72)',fontSize:13},axisLine:{lineStyle:{color:'rgba(255,255,255,.2)'}}},
  yAxis:{type:'value',scale:true,axisLabel:{color:'rgba(255,255,255,.72)',fontSize:13},splitLine:{lineStyle:{color:'rgba(255,255,255,.07)'}}},
  series:[
   {type:'line',data:D.vmin,stack:'b',symbol:'none',lineStyle:{color:'rgba(255,255,255,.75)',width:1.4},
    markLine:ml.length?{symbol:'none',silent:true,lineStyle:{type:'dashed',color:'rgba(255,255,255,.4)'},label:{color:'rgba(255,255,255,.5)',fontSize:12.5},data:ml}:undefined},
   {type:'line',data:D.vmax.map((v,k)=>v-D.vmin[k]),stack:'b',symbol:'none',lineStyle:{color:'rgba(255,255,255,.75)',width:1.4},
    areaStyle:{color:'rgba(255,255,255,.16)'},tooltip:{show:false}},
   {type:'scatter',data:dots,symbolSize:8,itemStyle:{color:D.amb,shadowBlur:8,shadowColor:D.amb},z:5}]});
env.getZr().on('click',e=>{const p=env.convertFromPixel({seriesIndex:0},[e.offsetX,e.offsetY]);if(p&&p[0]>=0&&p[0]<N)send('time:'+Math.round(p[0]))});stop('env');

// 시간대별 최대 부하율 — 시각마다 가장 무거운 선로 하나
add(el(`<div class="card"><div class="head"><h3>시간대별 최대 부하율</h3></div>
  <div class="sub" style="margin:-4px 0 4px">${D.hours_l.length?`<b style="color:var(--ambt)">${D.hours_l.length}시간</b> 이 100 % 넘음`:'100 % 넘은 시각 없음'} · 시각마다 가장 무거운 선로</div>
  <div id="hours" class="chart" style="height:calc(100% - 90px)"></div><span class="link" id="det">그래프 · 표 자세히 →</span></div>`));
document.getElementById('det').onclick=()=>send('details');
if(D.rated){const hb=chart('hours');
  hb.setOption({animationDuration:700,grid:{left:44,right:10,top:10,bottom:24},
    tooltip:{trigger:'axis',axisPointer:{type:'shadow'},formatter:p=>{const k=p[0].dataIndex,v=D.tops[k];return `<b>${k+1} H</b><br>${v!=null?D.top_names[k]+'  '+v.toFixed(0)+' %':'정격 없음'}<br><span style="opacity:.6">누르면 이 시각의 개요로</span>`}},
    xAxis:{type:'category',data:H,axisLabel:{color:C.muted,fontSize:12.5},axisTick:{show:false},axisLine:{lineStyle:{color:css.hair}}},
    yAxis:{type:'value',max:v=>Math.ceil(Math.max(120,v.max*1.08)/50)*50,axisLabel:{color:C.muted,fontSize:13,formatter:'{value}%'},splitLine:{lineStyle:{color:css.hair}}},
    series:[{type:'bar',data:D.tops.map(v=>({value:v,itemStyle:{color:v>100?D.amb:C.accent,borderRadius:[4,4,0,0]}})),barMaxWidth:18,
      animationDelay:i=>i*35,markLine:{symbol:'none',silent:true,data:[{yAxis:100}],lineStyle:{color:C.muted,type:'dashed'},label:{formatter:'100%',color:C.muted,position:'insideEndTop'}}}]});
  hb.on('click',p=>send('time:'+p.dataIndex));stop('hours')}
else document.getElementById('hours').outerHTML=empty('ruler-off','부하율을 잴 수 없습니다','선로에 정격(용량)이 안 적혀 있습니다 — 계통 데이터의 rateA 열에 넣으면 그려집니다');
topoChart('topo');
"""

# ── 자세히 화면의 그래프 하나 (2026-11-29) — 종류 = D.kind ──
DETAIL_JS = r"""
W.classList.add('detail'); document.body.style.background=C.surface;
W.innerHTML='<div id="c" style="width:100%;height:100vh"></div>';
const ch=chart('c'), K=D.kind, T=C.text, M=C.muted, HAIR=css.hair;
const tip={backgroundColor:DK?'#22252c':'#ffffff',borderColor:HAIR,textStyle:{color:T,fontSize:13},confine:true};
const ax=o=>Object.assign({axisLabel:{color:M,fontSize:13},axisLine:{lineStyle:{color:HAIR}},axisTick:{show:false},
  splitLine:{lineStyle:{color:HAIR}}},o);
const base={animationDuration:800,animationEasing:'cubicOut',
  title:{text:D.title,left:'center',top:6,textStyle:{color:T,fontSize:14,fontWeight:600}},
  grid:{left:58,right:26,top:44,bottom:44},tooltip:Object.assign({trigger:'axis'},tip),dataZoom:[{type:'inside'}]};
const dash=(data,color,name)=>({type:'line',data,step:'middle',symbol:'none',name,silent:true,
  lineStyle:{type:'dashed',color,width:1}});
let opt=base;
if(K==='volt'){
  const B=D.bus, bad=B.vm.map((v,i)=>v>B.hi[i]+1e-9||v<B.lo[i]-1e-9);
  opt=Object.assign({},base,{
    tooltip:Object.assign({trigger:'axis',formatter:p=>{const i=p[0].dataIndex;return `<b>${B.kind[i]} ${B.names[i]}</b><br>전압 ${B.vm[i].toFixed(4)} pu<br>한계 ${B.lo[i]} – ${B.hi[i]} pu${bad[i]?'<br><b style="color:'+D.amb+'">넘음</b>':''}<br><span style="opacity:.6">누르면 계통도에서 위치</span>`}},tip),
    xAxis:ax({type:'category',data:B.names,splitLine:{show:false}}),yAxis:ax({type:'value',scale:true,name:'pu',nameTextStyle:{color:M}}),
    series:[dash(B.hi,D.lim,'한계'),dash(B.lo,D.lim,'한계'),
      {type:'line',data:B.vm,showAllSymbol:true,symbolSize:B.names.length>150?0:7,lineStyle:{color:T,width:1.3},
       itemStyle:{color:p=>bad[p.dataIndex]?D.amb:(B.kind[p.dataIndex]=='DC'?D.dc:D.ac)},emphasis:{scale:1.8},animationDelay:i=>i*10}]});
  clickColumn(ch,2,B.names.length,i=>busTarget(B.kind[i],B.names[i]));
}else if(K==='angle'){
  clickColumn(ch,0,D.names.length,i=>busTarget('AC',D.names[i]));      // 위상각은 AC 버스만
  opt=Object.assign({},base,{xAxis:ax({type:'category',data:D.names,splitLine:{show:false}}),
    yAxis:ax({type:'value',scale:true,name:'deg',nameTextStyle:{color:M}}),
    series:[{type:'line',data:D.y,name:'위상각',showAllSymbol:true,symbolSize:6,itemStyle:{color:'#1f9d55'},
      lineStyle:{type:'dashed',color:'#1f9d55',width:1.4},animationDelay:i=>i*10}]});
}else if(K==='flowP'||K==='flowQ'){
  const N=D.names, m=Math.max(1e-9,...D.pts.map(p=>Math.abs(p[2]))), unit=K==='flowP'?'MW':'MVAr';
  opt=Object.assign({},base,{grid:{left:74,right:26,top:44,bottom:84},
    tooltip:Object.assign({trigger:'item',formatter:p=>`출발 ${N[p.value[1]]} → 도착 ${N[p.value[0]]}<br><b>${p.value[2].toFixed(2)} ${unit}</b><br><span style="opacity:.6">누르면 계통도에서 그 선로</span>`},tip),
    xAxis:ax({type:'category',data:N,name:'도착',nameLocation:'middle',nameGap:24,nameTextStyle:{color:M},splitArea:{show:false},splitLine:{show:false}}),
    yAxis:ax({type:'category',data:N,name:'출발',nameLocation:'middle',nameGap:46,inverse:true,nameTextStyle:{color:M},splitLine:{show:false}}),
    dataZoom:[{type:'inside',xAxisIndex:0},{type:'inside',yAxisIndex:0}],
    visualMap:{min:-m,max:m,calculable:false,orient:'horizontal',left:'center',bottom:4,itemHeight:120,itemWidth:10,
      text:[`+${m.toFixed(0)}`,`−${m.toFixed(0)}`],textStyle:{color:M,fontSize:12.5},inRange:{color:[D.dc,DK?'#2a2e37':'#f1f3f6',D.ac]}},
    series:[{type:'heatmap',data:D.pts,itemStyle:{borderColor:C.surface,borderWidth:1},emphasis:{itemStyle:{borderColor:T,borderWidth:1.5}},animationDuration:600}]});
  ch.on('click',p=>focusOn(`${N[p.value[1]]}–${N[p.value[0]]}`));
}else if(K==='load'){
  opt=Object.assign({},base,{grid:{left:58,right:26,top:44,bottom:60},
    tooltip:Object.assign({trigger:'axis',axisPointer:{type:'shadow'},formatter:p=>`${p[0].name}<br><b>${p[0].value} %</b><br><span style="opacity:.6">누르면 계통도에서 그 선로</span>`},tip),
    xAxis:ax({type:'category',data:D.names,axisLabel:{color:M,fontSize:11,rotate:45},splitLine:{show:false}}),
    yAxis:ax({type:'value',max:v=>Math.ceil(Math.max(120,v.max*1.08)/20)*20,axisLabel:{color:M,fontSize:13,formatter:'{value}%'}}),
    series:[{type:'bar',barMaxWidth:16,data:D.y.map(v=>({value:v,itemStyle:{color:v>100?D.amb:C.accent,borderRadius:[3,3,0,0]}})),
      animationDelay:i=>i*12,markLine:{symbol:'none',silent:true,data:[{yAxis:100}],lineStyle:{color:D.amb,type:'dashed'},
      label:{formatter:'100%',color:M,position:'insideEndTop'}}}]});
  clickColumn(ch,0,D.ends.length,i=>`${D.ends[i][0]}–${D.ends[i][1]}`);
}else{                                  // vser · aser · freq — x축 = 시간
  const X=D.y.map((_,k)=>`${k+1}`), ml=[];
  if(D.hi!=null)ml.push({yAxis:D.hi,name:'상한'}); if(D.lo!=null)ml.push({yAxis:D.lo,name:'하한'});
  if(D.nom!=null)ml.push({yAxis:D.nom,name:`기준 ${D.nom} Hz`,lineStyle:{color:T,type:'dashed'}});
  const vals=D.y.concat(ml.map(m=>m.yAxis)), lo=Math.min(...vals), hi=Math.max(...vals), pad=Math.max((hi-lo)*.15,K==='freq'?.02:.005);
  opt=Object.assign({},base,{xAxis:ax({type:'category',data:X,name:'시간 [h]',nameLocation:'middle',nameGap:28,nameTextStyle:{color:M},splitLine:{show:false}}),
    yAxis:ax({type:'value',min:v=>Math.floor((lo-pad)*100)/100,max:v=>Math.ceil((hi+pad)*100)/100}),
    series:[{type:'line',data:D.y,showAllSymbol:true,symbolSize:7,itemStyle:{color:D.color},
      lineStyle:{color:D.color,width:1.6,type:D.dashed?'dashed':'solid'},animationDelay:i=>i*25,
      markLine:ml.length?{symbol:'none',silent:true,lineStyle:{color:D.lim,type:'dashed'},label:{color:M,fontSize:12.5,formatter:p=>p.name},data:ml}:undefined}]});
}
ch.setOption(opt);
"""

# ── 계통도 크게 보기 (시연 링크용 · 2026-11-29) — D.topo · D.t ──
TOPO_JS = r"""
W.classList.add('detail'); document.body.style.background=C.surface;
W.innerHTML=`<div id="c" style="width:100%;height:100vh"></div>
 <div style="position:fixed;left:12px;top:10px;display:flex;gap:8px;z-index:3;font:12px inherit">
  <div id="lay" style="display:flex;background:${css.soft};border:1px solid ${css.border};border-radius:9px;padding:2px"></div>
  <button id="reset" style="border:1px solid ${css.border};background:${C.surface};color:${C.text};border-radius:9px;padding:5px 10px;font:600 12px inherit;cursor:pointer">자리 되돌리기</button></div>`;
window.__isTopo=true;
const G=D.topo, t=D.t, L=G.load[t]||{}, BAD=new Set(G.bad[t]||[]), VM=G.vm[t]||[], ch=chart('c');
let LAY=G.layouts[G.layout]?G.layout:Object.keys(G.layouts)[0];
const heat=p=>p==null?(DK?'#4a4f5a':'#c9ced6'):p>100?D.amb:`rgba(${DK?'210,216,226':'46,61,87'},${.25+Math.min(p,100)/100*.75})`;
const col=k=>k=='DC'?'#1f6fd0':k=='AC'?'#d1342f':'#8a94a3';
const many=G.nodes.length>80;
// 강조할 대상 (2026-11-30) — D.focus = {bus:[종류, 번호]} 또는 {line:[번호, 번호]}. 그래프 · 표에서 누른 것.
const F=D.focus||{}, lab=s=>String(s).replace(/^DC/,'');
let FN=-1, FE=-1;
if(F.bus){FN=G.nodes.findIndex(n=>n[0]==lab(F.bus[1])&&n[1]==F.bus[0]);if(FN<0)FN=G.nodes.findIndex(n=>n[0]==lab(F.bus[1]))}
if(F.line){const a=lab(F.line[0]),b=lab(F.line[1]);
  FE=G.edges.findIndex(e=>{const x=G.nodes[e[0]][0],y=G.nodes[e[1]][0];return (x==a&&y==b)||(x==b&&y==a)})}
const ENDS=FE>=0?[G.edges[FE][0],G.edges[FE][1]]:[], HOT=i=>i===FN||ENDS.includes(i);
const FTXT=FN>=0?`${G.nodes[FN][1]} ${G.nodes[FN][0]}`:FE>=0?`선로 ${G.nodes[ENDS[0]][0]}–${G.nodes[ENDS[1]][0]}`:'';
const nodes=()=>G.nodes.map((n,i)=>{const sz=n[1]=='3권선'?6:(n[3]?13:9);return {name:String(i),x:G.layouts[LAY][i][0]*1000,y:G.layouts[LAY][i][1]*1000,
  symbolSize:i===FN?sz*2.2:HOT(i)?sz*1.5:sz,symbol:n[1]=='3권선'?'diamond':n[3]?'rect':'circle',
  itemStyle:i===FN?{color:BAD.has(i)?D.amb:col(n[1]),borderColor:C.text,borderWidth:3,shadowBlur:22,shadowColor:BAD.has(i)?D.amb:col(n[1])}
    :{color:BAD.has(i)?D.amb:col(n[1]),borderColor:C.surface,borderWidth:1.5,shadowBlur:BAD.has(i)?12:0,shadowColor:D.amb},
  label:HOT(i)?{silent:true,show:true,formatter:n[0],position:'right',fontSize:13,fontWeight:700,color:C.text}
    :{silent:true,show:!many,formatter:n[0],position:'right',fontSize:10.5,color:C.muted}}});
// 그림 칸을 버스 자리의 가로세로 비율에 맞춘다 (2026-11-30). ECharts 는 자리 전체를 칸에 가로 · 세로 따로 늘려 맞추고
// 점 크기는 가로 배율로만 되돌려서(`_getNodeGlobalScale` = scaleX), 비율이 다르면 원이 타원 · 정사각형이 직사각형이 된다.
const PAD={l:20,r:20,t:70,b:20};
function box(){const P=G.layouts[LAY];let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
  for(const [x,y] of P){x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y)}
  const W=ch.getWidth()-PAD.l-PAD.r,H=ch.getHeight()-PAD.t-PAD.b,dw=Math.max(x1-x0,(y1-y0)*.05,1e-3),dh=Math.max(y1-y0,(x1-x0)*.05,1e-3),
    s=Math.min(W/dw,H/dh),w=dw*s,h=dh*s;
  return {left:PAD.l+(W-w)/2,top:PAD.t+(H-h)/2,width:w,height:h}}
addEventListener('resize',()=>ch.setOption({series:[box()]}));
// LCC (2026-12-11) — 초록 선 + 네모 안 사이리스터 + REC(정류기) · INV(인버터). 선은 전력이 가는 쪽으로 이어져 있다(앞 → 뒤).
// ECharts 는 선 위 글을 선을 따라 눕히되 거꾸로 서지 않게 돌린다 → 선이 왼쪽으로 가면 그림을 좌우로 뒤집어 방향을 맞춘다.
const isLcc=e=>e[2]==='REC'||e[2]==='INV', LC=DK?'#4cc9a0':'#0f7a5a', back=e=>G.layouts[LAY][e[1]][0]<G.layouts[LAY][e[0]][0];
const thy=left=>'data:image/svg+xml,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 22 22"><g${left?' transform="matrix(-1 0 0 1 22 0)"':''} stroke="${LC}" stroke-width="1.6"><rect x="1.5" y="1.5" width="19" height="19" fill="${C.surface}"/><path d="M2 11H20M15.8 6.6V15.4"/><path d="M6.4 6.8V15.2L15 11Z" fill="${LC}"/></g></svg>`);
// VSC (2026-12-11) — 네모를 비스듬히 갈라 AC 버스 쪽 반에 ~ · DC 버스 쪽 반에 = (선 = AC 버스 → DC 버스). 글이 눕지 않게 안 돌린다.
const VC=DK?'#b58ee6':'#8a5cc4';
const vsc=e=>{const P=G.layouts[LAY],a=P[e[0]],d=P[e[1]],r=a[0]>d[0],b=a[1]>d[1],x=r?15:7,y=b?15.4:6.6,X=22-x,Y=22-y;   // a · d = AC · DC 버스 자리, (x, y) = ~ 자리
  return 'data:image/svg+xml,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="66" height="66" viewBox="0 0 22 22"><g fill="none" stroke="${VC}" stroke-width="1.4"><rect x="1.5" y="1.5" width="19" height="19" fill="${C.surface}" stroke-width="1.6"/><path d="${r===b?'M1.5 20.5L20.5 1.5':'M1.5 1.5L20.5 20.5'}"/><path d="M${x-3.4} ${y}q1.7 -4 3.4 0t3.4 0"/><path d="M${X-3} ${Y-1.4}h6M${X-3} ${Y+1.4}h6"/></g></svg>`)};
const links=()=>G.edges.map((e,i)=>{const ic=e[2]=='IC',lcc=isLcc(e),w=ic||lcc?1.6:(L[i]!=null?1.2+Math.min(L[i],150)/40:1.2),c=ic?VC:lcc?LC:heat(L[i]);
  return {source:String(e[0]),target:String(e[1]),
    lineStyle:i===FE?{color:L[i]>100?D.amb:lcc?LC:C.text,width:w+4,type:ic?'dashed':'solid',opacity:1,shadowBlur:14,shadowColor:L[i]>100?D.amb:C.text}
      :{color:c,width:w,type:ic?'dashed':'solid',opacity:1},
    ...(lcc||ic?{label:{show:true,...(ic?{rotate:0}:{}),position:'middle',distance:0,verticalAlign:'middle',formatter:'{t| }\n{i|}\n{t|'+(ic?'VSC':e[2])+'}',rich:{
      i:{width:22,height:22,backgroundColor:{image:ic?vsc(e):thy(back(e))}},t:{color:ic?VC:LC,...(ic?{backgroundColor:C.surface}:{}),fontSize:10.5,fontWeight:700,lineHeight:14,align:'center'}}}}:{})}});
// 강조한 것을 가운데로 · 조금 확대
const mid=()=>{const P=G.layouts[LAY],k=FN>=0?[FN]:ENDS;return [k.reduce((s,i)=>s+P[i][0],0)/k.length*1000,k.reduce((s,i)=>s+P[i][1],0)/k.length*1000]};
ch.setOption({animationDurationUpdate:300,
  title:{text:`계통도 · ${t+1} H${FTXT?' · '+FTXT+' 강조':''}`,subtext:'선 색 = 부하율 · 주황 = 한계를 넘은 버스 · 버스를 끌면 자리가 기억됩니다 · 누르면 24시간 그래프',left:'center',top:6,
    textStyle:{color:C.text,fontSize:13,fontWeight:600},subtextStyle:{color:C.muted,fontSize:11}},
  tooltip:{confine:true,backgroundColor:DK?'#22252c':'#fff',borderColor:css.hair,textStyle:{color:C.text,fontSize:13},
    formatter:p=>{if(p.dataType==='edge'){const e=G.edges[p.dataIndex],v=L[p.dataIndex];
      return `${G.nodes[e[0]][0]} — ${G.nodes[e[1]][0]}<br>${e[2]}${v!=null?`<br>부하율 <b>${v} %</b>`:''}`}
      const n=G.nodes[p.dataIndex],v=VM[p.dataIndex];return `<b>${n[1]} ${n[0]}</b>${n[3]?' · slack':''}${v!=null?`<br>전압 ${v.toFixed(4)} pu`:''}${BAD.has(p.dataIndex)?'<br><b style="color:'+D.amb+'">한계 넘음</b>':''}`}},
  series:[{type:'graph',layout:'none',roam:true,draggable:true,scaleLimit:{min:.4,max:8},...box(),data:nodes(),
    links:links(),
    emphasis:{focus:'adjacency',label:{show:true,color:C.text}}}]});
if(FN>=0||FE>=0){ch.setOption({series:[{center:mid(),zoom:1.6}]});
  // 처음에 이웃만 밝게 (+ 버스면 값 말풍선) — 마우스가 움직이면 풀리지만 위 크기 · 테두리 강조는 남는다
  // ⚠️ showTip 은 선로(edge)를 못 가리킨다 — dataIndex 를 버스 번호로 읽어 엉뚱한 버스에 뜬다(2026-11-30 확인)
  setTimeout(()=>{if(FN>=0){ch.dispatchAction({type:'highlight',seriesIndex:0,dataIndex:FN});ch.dispatchAction({type:'showTip',seriesIndex:0,dataIndex:FN})}
    else ch.dispatchAction({type:'highlight',seriesIndex:0,dataType:'edge',dataIndex:FE})},450)}
// 배치 고르기 · 자리 되돌리기
const NAME={spread:'퍼짐',layered:'층'};
function bar(){const b=document.getElementById('lay');b.innerHTML='';for(const k of ['spread','layered']){if(!G.layouts[k])continue;
  const x=document.createElement('button');x.textContent=NAME[k];x.style.cssText=`border:0;border-radius:7px;padding:4px 12px;font:600 12px inherit;cursor:pointer;background:${k===LAY?C.text:'transparent'};color:${k===LAY?C.surface:C.muted}`;
  x.onclick=()=>{if(k===LAY)return;LAY=k;G.layout=k;ch.setOption({series:[Object.assign({data:nodes(),links:links()},box(),FN>=0||FE>=0?{center:mid()}:{})]});bar();send('topo:layout:'+k)};b.append(x)}
  document.getElementById('reset').style.opacity=G.moved&&G.moved[LAY]?1:.45}
bar(); document.getElementById('reset').onclick=()=>send('topo:reset:'+LAY);
// 끌기 — 놓으면 그 배치의 자리 전부를 알린다(앱이 계통마다 · 배치마다 기억한다). 거의 안 움직였으면 누른 것이다.
let down=null;
ch.on('mousedown',p=>{down=p.dataType==='node'||p.dataType==='edge'?{t:p.dataType,i:p.dataIndex,x:p.event.offsetX,y:p.event.offsetY}:null});
ch.getZr().on('mouseup',e=>{if(!down)return;const d=down;down=null;const far=Math.hypot(e.offsetX-d.x,e.offsetY-d.y)>4;
  if(d.t==='node'&&far){const data=ch.getModel().getSeriesByIndex(0).getData();
    G.layouts[LAY]=G.nodes.map((_,i)=>{const q=data.getItemLayout(i);return [+(q[0]/1000).toFixed(4),+(q[1]/1000).toFixed(4)]});
    G.moved=G.moved||{};G.moved[LAY]=true;bar();send('topo:move:'+LAY+':'+JSON.stringify(G.layouts[LAY]));
    if(G.edges.some(e=>isLcc(e)||e[2]==='IC'))ch.setOption({series:[{data:nodes(),links:links(),...box()}]})}
  else if(!far)send(d.t==='node'?'topo:bus:'+d.i:'topo:edge:'+d.i)});
"""

# ── 설명서(D.spec)로 그리는 그래프 (2026-11-29) — 선 · 점 · 막대 · 기준선 ──
SPEC_JS = r"""
W.classList.add('detail'); document.body.style.background=D.bgc||C.surface;
W.innerHTML='<div id="c" style="width:100%;height:100vh"></div>';
const S=D.spec, ch=chart('c'), T=C.text, M=C.muted, HAIR=css.hair, catx=S.x.kind==='cat';
const fx=(f,v)=>f==null?(Math.abs(v)>=100?v.toFixed(1):+v.toPrecision(5)):v.toFixed(f);
const names=[...new Set(S.series.filter(s=>s.legend&&s.name).map(s=>s.name).concat(S.marks.filter(m=>m.legend&&m.name).map(m=>m.name)))];
const series=S.series.map((s,i)=>s.type==='bar'?{type:'bar',name:s.name,data:s.data,stack:s.stack?'a':undefined,barMaxWidth:22,
    itemStyle:{color:s.color,borderRadius:s.stack?0:[3,3,0,0]},animationDelay:j=>j*14}
  :s.type==='dots'?{type:'scatter',name:s.name,data:s.data,symbolSize:Math.max(5,s.size*.85),itemStyle:{color:s.color},z:4,animationDelay:j=>Math.min(j*10,700)}
  :{type:'line',name:s.name,data:s.data,showSymbol:false,lineStyle:{color:s.color,width:Math.max(1.2,s.width),type:s.dashed?'dashed':'solid'},itemStyle:{color:s.color},z:3});
S.marks.forEach(m=>series.push({type:'line',name:m.name||'',data:[],itemStyle:{color:m.color},lineStyle:{color:m.color,type:'dashed'},
  markLine:{symbol:'none',silent:true,lineStyle:{color:m.color,type:'dashed',width:1.2},label:{show:!!m.name,formatter:m.name,color:M,fontSize:12.5,position:'insideEndTop'},
    data:[m.y!=null?{yAxis:m.y}:{xAxis:catx?m.x-1:m.x}]}}));
const big=series.reduce((a,s)=>a+(s.data?s.data.length:0),0)>4000;
ch.setOption({animation:!big,animationDuration:900,animationEasing:'cubicOut',
  title:{text:S.title,left:'center',top:6,textStyle:{color:T,fontSize:13,fontWeight:600}},
  legend:S.legend&&names.length?{data:names,type:'scroll',orient:'vertical',right:6,top:34,textStyle:{color:M,fontSize:11},icon:'circle'}:undefined,
  grid:{left:62,right:S.legend&&names.length?Math.min(190,30+Math.max(...names.map(n=>n.length))*9):26,top:40,bottom:S.x.title?52:36},
  tooltip:{trigger:catx?'axis':'item',confine:true,backgroundColor:DK?'#22252c':'#fff',borderColor:HAIR,textStyle:{color:T,fontSize:13},
    axisPointer:{type:catx&&S.series.some(s=>s.type==='bar')?'shadow':'line'},
    valueFormatter:v=>Array.isArray(v)?fx(S.y&&S.y.fmt,v[1]):(v==null?'—':fx(S.y&&S.y.fmt,v)),
    formatter:catx?undefined:p=>`${p.seriesName}<br>${fx(S.x.fmt,p.value[0])} , <b>${fx(S.y&&S.y.fmt,p.value[1])}</b>`},
  dataZoom:[{type:'inside'}],
  xAxis:catx?{type:'category',data:S.x.data,name:S.x.title||'',nameLocation:'middle',nameGap:30,nameTextStyle:{color:M},
      axisLabel:{color:M,fontSize:12.5,interval:S.x.sparse?0:'auto',hideOverlap:true},axisLine:{lineStyle:{color:HAIR}},axisTick:{show:false}}
    :{type:'value',min:S.x.min,max:S.x.max,name:S.x.title||'',nameLocation:'middle',nameGap:30,nameTextStyle:{color:M},
      axisLabel:{color:M,fontSize:12.5,formatter:v=>fx(S.x.fmt,v)},axisLine:{lineStyle:{color:HAIR}},splitLine:{lineStyle:{color:HAIR}}},
  yAxis:{type:'value',min:S.y?S.y.min:undefined,max:S.y?S.y.max:undefined,name:S.y&&S.y.title||'',nameTextStyle:{color:M},
    axisLabel:{color:M,fontSize:12.5,formatter:v=>fx(S.y&&S.y.fmt,v)},axisLine:{lineStyle:{color:HAIR}},splitLine:{lineStyle:{color:HAIR}}},
  series});
"""
