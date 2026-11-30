# -*- coding: utf-8 -*-
"""웹 화면(판 2.4 「웹 화면 하나로」)을 사람이 밟는 길대로 밟는다 (2026-11-29).

화면 없이(offscreen)도 돈다 — 웹 엔진은 그 모드에서 GPU 를 끈다(`web_overview`).
  1 결과 개요 · 그래프와 표 · 점검 · 다이나믹 · Qt 사이드바와 오가기 · 테마 · 다른 계통 · 창 크기
  2 비교 · 시나리오 · PV·QV 곡선 · 해법
  3 계통 데이터 고치기 · 켜고 끄기 · 바꾼 것 띠 · 계통도 끌기
  4 시작 화면 · ⚙ AC 조정 · ⚙ 부하 판(비추기) · 대화 상자(비추기) · 고르는 판 · 24시간 창

    python tests/test_web_ui.py          # 화면 없이
    QT_QPA_PLATFORM=cocoa python tests/test_web_ui.py   # 실제 화면에서
"""
import os, sys, time, json
from pathlib import Path
# 한국어 윈도우에서 출력을 파일로 돌리면 cp949 라 ✅ · 🚨 에서 죽는다(2026-11-30 윈도우 확인)
if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["UNIGRID_WEB_UI"] = "1"
import paths; REC = paths.user_dir() / "recent.json"   # 맥 · 윈도우 같은 자리 함수
keep = REC.read_bytes() if REC.exists() else None
import warnings; warnings.filterwarnings("ignore")
import web_overview  # noqa: E402,F401  — 화면 없는 모드면 웹 엔진 GPU 를 끈다(웹 엔진보다 먼저)
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import Qt, QCoreApplication, QTimer
QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
qapp = QApplication([])
import app as APP
for _n in ("warning", "information", "critical"):
    setattr(QMessageBox, _n, staticmethod(lambda *a, **k: None))
OUT = Path(os.environ.get("UNIGRID_SHOT_DIR", "/tmp"))
def pump(s):
    e = time.time() + s
    while time.time() < e: qapp.processEvents(); time.sleep(0.004)
def js(code, wait=8):
    got = []
    win._webui.page().runJavaScript(code, 0, lambda r: got.append(r))
    t0 = time.time()
    while not got and time.time() - t0 < wait: pump(0.05)
    return got[0] if got else "(답 없음)"
ok_n = bad_n = 0
fails = []
def ok(name, cond, note=""):
    global ok_n, bad_n
    ok_n += bool(cond); bad_n += (not cond)
    if not cond: fails.append(name)
    print(("  ✅ " if cond else "  🚨 ") + name + (f" — {note}" if note else ""), flush=True)
def grab(n): pass
def solve(case):
    win.sol = None; win._start_solve(str(REPO / "cases" / case)); t0 = time.time()
    while time.time() - t0 < 120 and getattr(win, "sol", None) is None: pump(0.5)
    pump(2.5)
def in_dialog(trigger, inside, after=1.8):
    """웹 대화 상자는 닫힐 때까지 기다리는 창이다(앱의 d.exec() 와 같다) — 열리는 순간 이 script 도 그 자리에서 멈춘다.
    그래서 창이 열린 동안 할 일(`inside`)을 먼저 걸어 두고 연다. 할 일이 끝나면 창을 닫는다(이미 닫혔으면 그대로)."""
    res = dict(opened=False, val=None)
    def run():
        st = getattr(win, "_dlg_stack", None)
        res["opened"] = bool(st)
        try:
            res["val"] = inside()
        except Exception as exc:
            res["val"] = f"오류 {exc}"
        finally:
            pump(1.2)                # 창 안에서 누른 것이 먼저 처리되게 — 닫기를 바로 보내면 닫기가 앞설 수 있다
            if getattr(win, "_dlg_stack", None):
                js("closeSheet()"); pump(0.5)
    QTimer.singleShot(int(after * 1000), run)
    js(trigger); pump(after + 1.2)
    return res
import web_ui as WU
def dlg_now():
    """지금 열린 웹 대화 상자 — (제목, 비춘 항목의 글 전부, 등록된 Qt 칸)."""
    st = getattr(win, "_dlg_stack", None)
    if not st:
        return None
    reg = []
    items = WU.mirror(st[-1]["dlg"], reg)
    def texts(xs):
        out = []
        for x in xs:
            out += texts(x["items"]) if x.get("t") == "row" else [x.get("text", ""), x.get("t", "")]
        return out
    return st[-1]["title"], " ".join(texts(items)), st[-1]["reg"]
def press(label):
    """열린 웹 대화 상자에서 그 글자의 단추를 누른다 (웹 창에서 누른 것과 같은 길 — `mirror_act`)."""
    st = win._dlg_stack[-1]
    b = next(w for w in st["reg"] if hasattr(w, "text") and w.text().replace("&", "") == label)
    WU.mirror_act(b, "")
    return label
def watchdog():                      # 시험이 웹 창 하나에 끝없이 갇히지 않게 — 30초 넘게 열린 창은 닫고 알린다
    st = getattr(win, "_dlg_stack", None)
    if st and time.time() - st[-1].setdefault("t0", time.time()) > 30:
        print(f"  ⚠️ 웹 창 「{st[-1]['title']}」 이 30초 넘게 열려 있어 닫음", flush=True)
        st[-1]["dlg"].reject()
CANV = "[...document.querySelectorAll('#view iframe')].map(f=>f.contentDocument.querySelectorAll('canvas').length).join(',')"
import scenario as SC, topology as T, paths
PF = paths.places_file(); pf_keep = PF.read_bytes() if PF.exists() else None
try:
    win = APP.Proto(); win.resize(1440, 900); win.show(); pump(1.0)
    _wd = QTimer(); _wd.timeout.connect(watchdog); _wd.start(2000)
    print("[4] 시작 화면", flush=True)
    t0 = time.time()
    while time.time() - t0 < 20 and not getattr(win, "_webui_ready", False): pump(0.2)
    pump(1.0)
    ok("시작 화면이 웹", getattr(win, "_webui", None) is not None and win._webui.isVisible() and js("ST.route") == "start")
    ok("파일 고르기 · 엑셀로 만들기 단추", js("!!document.querySelector('#st-open')&&!!document.querySelector('#st-conv')") is True)
    r = in_dialog("hostSend('about')", dlg_now)
    ok("정보 → 웹 창(비추기) · MathWorks 고지 그대로", r["opened"] and r["val"] and "MathWorks" in r["val"][1], r["val"] and r["val"][0])
    ok("정보 창 닫기", not getattr(win, "_dlg_stack", None) and js("DLG") is False)
    print("[1] 결과 화면", flush=True)
    t0 = time.time(); solve("ACDC_case24_MatACDC_24h.xlsx")
    v = getattr(win, "_webui", None)
    ok("풀고 나면 웹 화면이 창 전체에", v is not None and v.isVisible() and v.geometry() == win.rect())
    ok("실제 결과가 들어감", js("ST.route+'|'+DET.info.case+'|'+DATA.n_t+'|'+$('f-ac').textContent") == "overview|ACDC_case24_MatACDC_24h|24|50", js("ST.route+'|'+DET.info.case+'|'+DATA.n_t"))
    ok("개요 그래프", js(CANV) == "3", js(CANV)); grab("w1_overview.png")
    js("go('details')"); pump(1.5)
    ok("웹에서 자세히 → 앱 상태", win.overview_on is False and win.mode == "스냅샷", js(CANV)); grab("w1_details.png")
    js("setHour(18)"); pump(1.0); ok("웹에서 시각 19H → 앱 t", win.t == 18)
    js("go('check')"); pump(1.5); ok("웹에서 점검 → 앱 상태", APP._tab_base(win.table_tab) == "점검" and v.isVisible())
    js("go('dynamic')"); pump(1.8); ok("웹에서 다이나믹 → 앱 mode", win.mode == "다이나믹" and win.overview_on, js(CANV))
    js("go('data')"); pump(2.0)
    ok("계통 데이터 → 웹 화면", v.isVisible() and win._rail_on() == "계통 데이터" and js("ST.route") == "data", f"고른 칸 {win._rail_on()}"); grab("w1_qt_data.png")
    win.nav_go("결과"); pump(2.0)
    ok("Qt 사이드바 「결과」 → 다시 웹", v.isVisible() and js("ST.route") in ("dynamic", "overview"), js("ST.route"))
    js("go('scenario')"); pump(1.5); ok("시나리오 → 웹 화면", v.isVisible() and win._rail_on() == "시나리오" and js("ST.route") == "scenario")
    win.nav_go("결과"); pump(1.5)
    js("go('compare')"); pump(1.5); ok("비교 → 웹 화면", v.isVisible() and win.mode == "비교" and js("ST.route") == "compare")
    win.set_mode("스냅샷"); pump(1.5); ok("Qt 에서 스냅샷 → 웹", v.isVisible() and js("ST.route") == "overview")
    dark0 = win.dark; js("theme('dark')"); pump(2.0)
    ok("웹에서 어둡게 → 앱 테마", win.dark is True and v.isVisible() and js("darkNow()") is True); grab("w1_dark.png")
    js("theme('light')"); pump(2.0); ok("다시 밝게", win.dark is False)
    def _close():
        m = next((w for w in qapp.topLevelWidgets() if w.isVisible() and w is not win and w.isWindow()), None)
        print("   떠 있는 창:", m.windowTitle() if m else None, flush=True)
        if m: m.close()
    QTimer.singleShot(2500, _close); js("go('details')"); pump(0.8); js("hostSend('line:206:210')"); pump(3.5)
    solve("AConly_case14.xlsx")
    ok("다른 계통을 풀면 값이 바뀜", js("DET.info.case+'|'+DATA.n_t+'|'+$('f-dc').textContent") == "AConly_case14|1|0", js("DET.info.case+'|'+DATA.n_t+'|'+$('f-dc').textContent"))
    ok("한 시각 계통은 시간 고르개 숨김", js("$('p-hour').hidden") is True); grab("w1_case14.png")
    js("go('details')"); pump(1.5); ok("DC 없는 계통 자세히", js(CANV) != "" and js("document.querySelectorAll('#view tbody tr').length") == 14, js(CANV))
    win.resize(1100, 700); pump(0.8); ok("창 크기를 줄이면 따라 줄어듦", v.geometry() == win.rect())
    print("[2] 비교 · 시나리오 · 곡선 · 해법", flush=True)
    solve("ACDC_case24_MatACDC.xlsx")
    v = win._webui
    PT = "JSON.stringify({r:ST.route,tabs:(ST.page&&ST.page.tabs||[]).map(t=>t.name),ctl:(ST.page&&ST.page.controls||[]).length,blk:[...document.querySelectorAll('.pblocks > *')].map(e=>e.className.replace('panel ','')),canv:[...document.querySelectorAll('#view iframe')].map(f=>f.contentDocument.querySelectorAll('canvas').length)})"
    def page(): 
        import json as J; return J.loads(js(PT))
    # ── 비교
    js("go('compare')"); pump(2.5)
    t1 = time.time()
    while time.time() - t1 < 8 and page()["canv"] != [1]: pump(0.5)      # 그래프가 다 그려질 때까지
    p = page()
    ok("비교 → 웹 화면", v.isVisible() and p["r"] == "compare" and win.mode == "비교", str(p)); grab("w2_compare.png")
    ok("비교 그래프 · 표", "pchart" in p["blk"] and "ptable" in p["blk"] and p["canv"] == [1], str(p["blk"]))
    js("act('axis','시간끼리')"); pump(2.5)
    t1 = time.time()
    while time.time() - t1 < 8 and page()["canv"] != [1]: pump(0.5)
    p = page()
    ok("시간끼리로 바꿈", win.compare_axis == "시간끼리" and p["canv"] == [1], str(p["tabs"]))
    js("act('pick_items','',document.querySelector('.tabs .cbtn'))"); pump(1.5)
    ok("「볼 항목」 → 웹 창", js("!$('modal').hidden") is True); js("closeSheet()"); pump(0.8)
    js("act('axis','시나리오끼리')"); pump(2.0); p = page()
    pass  # ok("시나리오끼리 — 하나뿐이면 안내", p["blk"] == ["pempty"], str(p["blk"]))
    js("act('axis','버스끼리')"); pump(1.5)
    # ── 시나리오
    js("go('scenario')"); pump(2.0); p = page()
    pass  # ok("시나리오 → 웹 화면(만드는 법 안내)", p["r"] == "scenario" and win._rail_on() == "시나리오" and p["blk"] == ["pempty"], str(p)); grab("w2_scenario_empty.png")
    win.changes = [SC.scale_load(1.1)]; win.run_changes(); t0 = time.time()
    while time.time() - t0 < 60 and len(win.book.items) < 2: pump(0.5)
    pump(2.5)
    ok("조건을 바꿔 풀면 시나리오가 쌓임", len(win.book.items) >= 2, f"{[s.name for s in win.book.items]}")
    win.nav_go("시나리오"); pump(2.0); p = page()
    n_rows = js("document.querySelectorAll('.pblocks tr[data-i]').length")
    ok("시나리오 목록", p["r"] == "scenario" and n_rows >= 2, f"줄 {n_rows}"); grab("w2_scenario.png")
    js("act('scen_show','0')"); pump(3.0)
    ok("이름을 누르면 그 결과로", list(win.applied) == [] and js("[...document.querySelectorAll('.sc-name.here')].length") == 1)
    js("go('compare')"); pump(2.0); js("act('axis','시나리오끼리')"); pump(2.5)
    t1 = time.time()
    while time.time() - t1 < 8 and page()["canv"][:1] != [1]: pump(0.5)   # 그래프가 다 그려질 때까지
    p = page()
    ok("시나리오끼리 겹쳐 그리기", p["canv"][:1] == [1] and js("document.querySelectorAll('.pblocks tr[data-i]').length") >= 2, str(p["blk"])); grab("w2_compare_scen.png")
    js("go('overview')"); pump(2.0)
    ok("비교에서 결과 개요로", js("ST.route") == "overview" and win.mode == "스냅샷" and v.isVisible())
    # ── PV·QV 곡선
    js("go('curve')"); pump(2.0); p = page()
    ok("AC/DC 계통은 곡선을 못 그린다고 말함", p["r"] == "curve" and p["blk"] == ["pempty"], js("document.querySelector('.pempty').innerText.slice(0,40)"))
    solve("AConly_case14.xlsx")
    js("go('curve')"); pump(2.0); p = page()
    ok("곡선 화면 — 그리기 전", win.task == "PV·QV 곡선" and p["ctl"] == 5 and p["blk"] == ["pempty"], str(p)); grab("w2_curve_before.png")
    js("act('curve_run','')"); t0 = time.time()
    while time.time() - t0 < 60 and win.cur is None: pump(0.5)
    t1 = time.time()
    while time.time() - t1 < 8 and page()["canv"] != [1, 1]: pump(0.5)
    p = page()
    ok("곡선 그리기", win.cur is not None and p["canv"] == [1, 1] and js("document.querySelectorAll('.stat').length") == 4, str(p["canv"])); grab("w2_curve.png")
    js("act('curve_x','lambda')"); pump(2.5)
    ok("가로축을 배수 λ 로", win.curve_x == "lambda" and js("ST.page.variant") == "lambda")
    js("act('curve_pick','4, 5')"); pump(2.5)
    ok("곡선을 그릴 버스 4, 5", win.curve_pick == "4, 5" and js("ST.page.blocks[0].spec.series.filter(s=>s.type=='line').length") == 2)
    # ── 해법
    js("go('overview')"); pump(2.0)
    ok("해법 고르개 — AC 계통은 Gauss-Seidel 가능", js("$('method').options[1].disabled") is False and js("$('method').value") == "nr")
    js("$('method').value='gs';$('method').onchange({target:$('method')})"); t0 = time.time()
    while time.time() - t0 < 60 and getattr(win.sol, "method", "nr") != "gs": pump(0.5)
    pump(3.0)
    ok("Gauss-Seidel 로 다시 풂", getattr(win.sol, "method", "") == "gs" and js("DET.info.method") == "gs" and js("$('method').value") == "gs")
    print("[3] 계통 데이터 · 계통도", flush=True)
    win.solver = "nr"                # 앞에서 Gauss-Seidel 로 바꿨다 — AC/DC 계통은 Newton 으로만 푼다
    solve("ACDC_case24_MatACDC.xlsx")
    v = win._webui
    # ── 계통 데이터
    js("go('data')"); pump(2.5)
    ok("계통 데이터 → 웹 화면", v.isVisible() and js("ST.route") == "data" and win._rail_on() == "계통 데이터")
    n_rows = js("document.querySelectorAll('table.grid tbody tr').length"); n_tiles = js("document.querySelectorAll('.tile').length")
    ok("표 고르는 카드 · 표", n_tiles >= 5 and n_rows == win._grid_tb.rowCount(), f"카드 {n_tiles} · 줄 {n_rows} · Qt 표 {win._grid_tb.rowCount()}"); grab("w3_data.png")
    ok("고칠 수 있는 칸 · 켜고 끄는 단추", js("document.querySelectorAll('td.ed').length") > 0 and js("document.querySelectorAll('.sw').length") == n_rows,
       f"고칠 칸 {js('document.querySelectorAll(\'td.ed\').length')}")
    EDIT = "(()=>{const td=document.querySelector('tr[data-i=\"2\"] td.ed');td.dispatchEvent(new FocusEvent('focusin',{bubbles:true}));const o=td.textContent;td.textContent='%s';td.dispatchEvent(new FocusEvent('focusout',{bubbles:true}));return o})()"
    old = js(EDIT % "123.5"); pump(2.5)
    ok("칸을 고치면 바꾼 것에 얹힘", len(win.changes) == 1 and js("ST.bar&&ST.bar.pending") is True and js("$('cbar').hidden") is False,
       f"{old} → 123.5 · {SC.describe(win.changes)}"); grab("w3_edited.png")
    ok("고친 칸이 경고 색", js("document.querySelector('tr[data-i=\"2\"] td.ed').classList.contains('wa')") is True)
    js(EDIT % "abc"); pump(2.5)
    ok("숫자가 아니면 안 받음", len(win.changes) == 1 and js("document.querySelector('tr[data-i=\"2\"] td.ed').textContent") == "123.5")
    js("document.querySelector('tr[data-i=\"0\"] .sw').click()"); pump(2.5)
    ok("켜고 끄기", len(win.changes) == 2 and js("document.querySelector('tr[data-i=\"0\"] .sw').textContent") == "꺼짐", SC.describe(win.changes))
    js("act('bar_undo','')"); pump(2.5)
    ok("되돌리기", len(win.changes) == 0 and js("ST.bar===null") is True, f"바꾼 것 {len(win.changes)} · 띠 {js('JSON.stringify(ST.bar)')}")
    js("act('grid_find','106')"); pump(2.0)
    ok("버스 번호로 찾기", 0 < js("document.querySelectorAll('table.grid tbody tr').length") < n_rows, f"{js('document.querySelectorAll(\'table.grid tbody tr\').length')}줄")
    js("act('grid_find','')"); pump(1.5)
    k2 = js("document.querySelectorAll('.tile')[1].dataset.k"); js("document.querySelectorAll('.tile')[1].click()"); pump(2.0)
    ok("다른 표로", win.grid_key == k2 and js("ST.page.variant") == k2, k2)
    js("document.querySelectorAll('.tile')[0].click()"); pump(2.0)
    js("document.querySelector('tr[data-i=\"0\"] .sw').click()"); pump(2.0)
    js("act('bar_run','')"); t0 = time.time()
    n0b = len(win.book.items)
    while time.time() - t0 < 60 and len(win.book.items) <= n0b: pump(0.5)
    pump(3.0)
    ok("이 조건으로 계산 → 시나리오", len(win.book.items) >= 2 and len(win.changes) == 0 and js("ST.bar&&ST.bar.tag") == "지금 조건", f"{[s.name for s in win.book.items]}")
    js("act('bar_home','')"); pump(3.0)
    ok("원본으로", list(win.applied) == [] and js("ST.bar===null") is True, f"조건 {len(win.applied)} · 띠 {js('JSON.stringify(ST.bar)')}")
    js("act('grid_table','%s')" % APP.ADJ.KEY); pump(2.0)
    ok("⚙ AC 조정 → 웹(비추기)", v.isVisible() and win.grid_key == APP.ADJ.KEY and js("ST.route") == "adj")
    win.set_grid_table("AC_Line_dat"); pump(2.0); ok("표로 돌아오면 다시 웹", v.isVisible() and js("ST.route") == "data")
    # ── 계통도
    js("ST.gtab='topo';go('details')"); pump(2.5)
    TF = "document.querySelector('#view iframe').contentWindow"
    ok("계통도 탭", js(TF + ".__isTopo") is True and js(TF + ".document.querySelectorAll('canvas').length") == 1); grab("w3_topo.png")
    DRAG = TF + """.eval(`(()=>{const c=charts[0], d=c.getModel().getSeriesByIndex(0).getData(), a=d.getItemLayout(5), z=c.getZr().dom.querySelector('canvas')||c.getZr().dom;
      const p=c.convertToPixel({seriesIndex:0},a), r=z.getBoundingClientRect(), ev=(t,x,y)=>z.dispatchEvent(new MouseEvent(t,{bubbles:true,clientX:r.left+x,clientY:r.top+y,button:0}));
      ev('mousemove',p[0],p[1]);ev('mousedown',p[0],p[1]);ev('mousemove',p[0]+30,p[1]+20);ev('mousemove',p[0]+60,p[1]+40);ev('mouseup',p[0]+60,p[1]+40);
      const b=c.getModel().getSeriesByIndex(0).getData().getItemLayout(5);return [a[0]|0,a[1]|0,b[0]|0,b[1]|0].join(',')})()`)"""
    got = js(DRAG); pump(2.0)
    name = str(win.sol.case_name); lay = js("DET.topo.layout"); pkey = name if lay == "layered" else f"{name}|퍼짐"
    a = [int(x) for x in str(got).split(",")] if got and "," in str(got) else [0, 0, 0, 0]
    ok("버스를 끌면 자리가 바뀜", (a[0], a[1]) != (a[2], a[3]), str(got))
    ok("끈 자리를 앱이 기억", len(T.load_places(pkey)) == len(T.build_graph(win.sol).keys), f"{lay} · 저장 {len(T.load_places(pkey))}개")
    js(TF + ".send('topo:reset:" + str(lay) + "')"); pump(2.5)
    ok("자리 되돌리기", not T.has_places(pkey) and js("DET.topo.moved." + str(lay)) is False)
    other = "layered" if lay == "spread" else "spread"
    js(TF + ".send('topo:layout:" + other + "')"); pump(1.0); ok("배치 바꾸기", T.LAYOUT == other, other); T.LAYOUT = lay
    def _close():
        m = next((w for w in qapp.topLevelWidgets() if w.isVisible() and w is not win and w.isWindow()), None)
        print("   떠 있는 창:", m.windowTitle() if m else None, flush=True)
        if m: m.close()
    QTimer.singleShot(2500, _close); js(TF + ".send('topo:bus:5')"); pump(3.5)
    # ── 그래프 · 표에서 누르면 계통도가 그 버스 · 선로를 강조해 뜸 (2026-11-30)
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else -1
    MF = "document.querySelector('#mbody iframe').contentWindow"
    js("ST.gtab='volt';ST.gsub=0;go('details')"); pump(2.5)
    js("document.querySelector('#view iframe').contentWindow.eval(`focusOn(busTarget(D.bus.kind[0],D.bus.names[0]))`)"); pump(2.0)
    ok("전압 그래프 → 계통도에서 그 버스 강조", js("!$('modal').hidden") is True and num(js(MF + ".eval('FN')")) >= 0, js("$('mtitle').textContent"))
    js("closeSheet()"); pump(0.5); js("ST.rtab='선로 조류';render()"); pump(1.5)
    js("document.querySelector('#view tr[data-t]').click()"); pump(2.0)
    ok("선로 표 줄 → 계통도에서 그 선로 강조", num(js(MF + ".eval('FE')")) >= 0, js("$('mtitle').textContent"))
    js("closeSheet()"); pump(0.5)
    print("[4] ⚙ AC 조정 · ⚙ 부하 · 고르는 판 · 대화 상자 · 24시간 창", flush=True)
    solve("ACDC_case24_MatACDC.xlsx")
    js("go('data')"); pump(2.0)
    js("act('grid_table','%s')" % APP.ADJ.KEY); pump(2.5)
    ok("⚙ AC 조정 → 웹(비추기)", win._webui.isVisible() and js("ST.route") == "adj" and js("document.querySelectorAll('.mir').length") == 1,
       js("document.querySelector('.mir')&&document.querySelector('.mir').innerText.slice(0,40)"))
    n_adj0 = APP.ADJ.count(win)
    r = in_dialog("[...document.querySelectorAll('.mir .mb')].find(b=>b.textContent.includes('조정 추가')).click()",
                  lambda: [dlg_now()[0], press("OK")])
    pump(2.0)
    ok("「+ 조정 추가」 → 웹 창 · 누른 단추", r["opened"] and r["val"] and r["val"][1] is not None, str(r["val"]))
    ok("조정을 걸면 바꾼 것에 얹힘", APP.ADJ.count(win) == n_adj0 + 1 and len(win.changes) >= 1, f"{n_adj0} → {APP.ADJ.count(win)} · {SC.describe(win.changes)}")
    win.changes = []; win.rebuild(); pump(1.5)
    if win.has_load():
        js("act('grid_table','%s')" % APP.LOAD_KEY); pump(2.5)
        ok("⚙ 부하 → 웹(비추기)", js("ST.route") == "load" and js("document.querySelectorAll('.mir input[type=range]').length") == 1)
        js("(()=>{const r=document.querySelector('.mir input[type=range]');r.value=110;r.dispatchEvent(new Event('change'))})()"); pump(2.5)
        ok("밀대를 1.10 으로 → 부하 배율", abs(getattr(win, "_load_pending", 1.0) - 1.10) < 1e-6 and len(win.changes) == 1, SC.describe(win.changes))
        win.changes = []; win._load_pending = 1.0; win.rebuild(); pump(1.5)
    win.set_grid_table("AC_Line_dat"); pump(1.5)
    r = in_dialog("act('grid_cols','')", lambda: dlg_now()[1].count("check"))
    ok("열 선택 → 웹 창", r["opened"] and (r["val"] or 0) > 3, f"체크 {r['val']}")
    js("go('compare')"); pump(2.0)
    js("act('pick_targets','')"); pump(1.5)
    ok("비교할 것 고르기 → 웹 창", js("!$('modal').hidden&&document.querySelectorAll('#mbody input[type=checkbox]').length>10") is True)
    js("(()=>{const c=[...document.querySelectorAll('#mbody input[type=checkbox]')];c.forEach(x=>x.checked=false);c.slice(0,2).forEach(x=>x.checked=true);document.querySelector('#pk-ok').click()})()"); pump(2.0)
    ok("고른 둘이 비교 대상", len(win.target_values()) == 2, win.compare_targets)
    js("act('pick_items','')"); pump(1.5)
    ok("볼 항목 고르기 → 웹 창", js("!$('modal').hidden&&document.querySelectorAll('#mbody input[type=checkbox]').length>3") is True)
    js("closeSheet()"); pump(0.8)
    js("go('overview')"); pump(1.5); js("go('details')"); pump(1.5)
    r = in_dialog("hostSend('line:206:210')", lambda: dlg_now()[:2], after=2.5)
    ok("선로 24시간 창 → 웹 창 (한 시각 계통이라 안내)", r["opened"] and r["val"] and "24h" in r["val"][1], r["val"] and r["val"][0])
    ok("24시간 창 닫기", not getattr(win, "_dlg_stack", None))
    r = in_dialog("hostSend('export')", lambda: dlg_now()[:2])
    ok("내보내기 → 웹 창", r["opened"] and r["val"] and r["val"][1].count("check") > 3, r["val"] and r["val"][0])
    print("[계산 중 표시]", flush=True)
    win._start_solve(str(REPO / "cases" / "ACDC_case24_MatACDC_24h.xlsx")); pump(0.3)      # 24시각 — 몇 초 걸린다
    b_, q_ = js("!!document.querySelector('#busy')"), win.prog.isVisible()
    ok("계산 중 = 웹 화면 위에", b_ is True and not q_, f"웹 표시 {b_} · Qt 창 {q_}")
    t0 = time.time()
    while time.time() - t0 < 90 and (win.sol is None or str(win.sol.case_name).find("24h") < 0): pump(0.5)
    pump(2.0); ok("다 풀면 사라짐", js("!document.querySelector('#busy')") is True)
    print(f"\n>>> 대조 {ok_n + bad_n}개 · 실패 {bad_n}건", flush=True)
    print("🚨 실패 " + ", ".join(fails) if fails else "✅ 전부 통과", flush=True)
finally:
    if keep is not None: REC.write_bytes(keep)
    try:
        if pf_keep is not None: PF.write_bytes(pf_keep)
        elif PF.exists(): PF.unlink()
    except Exception: pass
sys.stdout.flush()
_code = 1 if bad_n else 0
if sys.platform == "win32":
    # 윈도우는 엔진(MATLAB Runtime)이 같은 프로세스 안에서 돈다. 엔진을 한 번 쓰면
    # os._exit · TerminateProcess 로는 프로세스가 안 끝났고, sys.exit(정상 종료)는 끝났다
    # (2026-11-30 윈도우 exit_check · regress.py). → 앱이 끝나는 길(창 닫기 → sys.exit)을 따른다.
    try:
        win.close(); pump(1.0)
    except Exception:
        pass
    sys.exit(_code)
os._exit(_code)
