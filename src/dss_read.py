"""dss_read.py — OpenDSS 엔진(dss_python · BSD)으로 .dss 를 열어 「OpenDSS 가 최종으로 쓰는 값」 을 JSON 으로 낸다.

    python dss_read.py <master.dss> [--vb=12.66]        → stdout 에 JSON (dss_python 이 깔린 파이썬)
    앱 · dss_convert.py 는 read_dss() 를 같은 프로세스에서 부른다 (12-03).

글자를 읽지 않는다. 기본값 · like · switch · Edit · BatchEdit · 선로 형상 · 단위는 엔진이 이미 반영한 값을 받는다.
선로 · 전원 임피던스는 엔진이 만든 Yprim(기본 주파수 · Ω · S)에서 정상분을 뽑는다.
"""
import json, sys
import numpy as np
from dss import DSS

C = DSS.ActiveCircuit
DSS.AllowEditor = False      # 파일 속 show · summary 명령이 맥 편집기 창을 띄우지 않게 (IEEE 118 · 12-01)
def cmd(s): DSS.Text.Command = s
A = (lambda a: np.array([[1, 1, 1], [1, a * a, a], [1, a, a * a]]))(np.exp(2j * np.pi / 3))
Ainv = np.linalg.inv(A)

def seq_pi(warn):
    """지금 고른 2단자 3상 요소의 Yprim → 정상분 직렬 Z1 [Ω] · 전체 B1 [S].
    도체가 4개(3상 + 중성선)면 중성선을 먼저 없앤다 (속성분류 LineGeometry · LineCode).
      양 끝 중성선이 노드 0 (접지)  → 중성선 전압 0 → 그 행 · 열을 뺀다 (Kron 축약과 같은 결과)
      양 끝 중성선이 다른 노드 (안 적으면 4) → 떠 있음 → 중성선 전류 0 으로 소거 (Schur 보수)"""
    e = C.ActiveCktElement; n = e.NumConductors
    y = np.array(e.Yprim); Y = (y[0::2] + 1j * y[1::2]).reshape(2 * n, 2 * n)
    if n == 4:
        neu = []
        for bs in e.BusNames:
            nodes = bs.split(".")[1:]
            neu.append((nodes[3] if len(nodes) >= 4 else "4") == "0")
        p = [0, 1, 2, 4, 5, 6]; q = [3, 7]
        if all(neu): Y = Y[np.ix_(p, p)]
        elif not any(neu):
            Y = Y[np.ix_(p, p)] - Y[np.ix_(p, q)] @ np.linalg.inv(Y[np.ix_(q, q)]) @ Y[np.ix_(q, p)]
            warn.append(f"{e.Name} — 중성선이 떠 있어 전류 0 으로 소거 (같은 노드에 다른 설비가 붙어 있으면 다를 수 있음)")
        else: raise ValueError(f"{e.Name} — 중성선이 한쪽만 접지 · 막음")
        n = 3
    elif n != 3: raise ValueError(f"{e.Name} 도체 {n}개 — 평형 3상(3도체 · 또는 중성선 1개)만")
    Zs = np.linalg.inv(-Y[:n, n:2 * n]); Ysh = Y[:n, :n] + Y[:n, n:2 * n]
    z1 = (Ainv @ Zs @ A)[1, 1]; y1 = (Ainv @ Ysh @ A)[1, 1]
    zd = np.ptp(np.diag(Zs))
    return z1, 2 * y1.imag, bool(zd > 1e-9 * max(abs(np.diag(Zs)).max(), 1e-12))

def seq_ports(warn, buses, full=False):
    """지금 고른 요소의 Yprim → 계통 마디(모선.상)끼리 합친 뒤 → buses 순서의 정상분 n×n 어드미턴스 [S].
    도체마다 붙은 계통 마디(NodeRef)로 합치므로 단자 · 도체 짜임(단권변압기의 직렬 권선 등)에 상관없다.
    접지(마디 0) 도체는 뺀다 · 상(1 · 2 · 3)이 아닌 마디는 전류 0 으로 소거한다."""
    e = C.ActiveCktElement; ref = list(e.NodeRef); names = [x.lower() for x in C.YNodeOrder]
    m = len(ref); y = np.array(e.Yprim); Y = (y[0::2] + 1j * y[1::2]).reshape(m, m)
    uniq = sorted({r for r in ref if r > 0}); pos = {r: k for k, r in enumerate(uniq)}
    Yn = np.zeros((len(uniq), len(uniq)), complex)
    for a in range(m):
        for b in range(m):
            if ref[a] > 0 and ref[b] > 0: Yn[pos[ref[a]], pos[ref[b]]] += Y[a, b]
    lab = [names[r - 1] for r in uniq]
    keep, idx = [], {}
    for bu in buses:
        for ph in ("1", "2", "3"):
            k = lab.index(f"{bu}.{ph}"); idx[(bu, ph)] = len(keep); keep.append(k)
    elim = [k for k in range(len(lab)) if k not in keep]
    if elim:
        Yn = Yn[np.ix_(keep + elim, keep + elim)]; q = len(keep)
        Yn = Yn[:q, :q] - Yn[:q, q:] @ np.linalg.inv(Yn[q:, q:]) @ Yn[q:, :q]
        warn.append(f"{e.Name} — 상이 아닌 마디 {[lab[k] for k in elim]} 를 전류 0 으로 소거")
    else:
        Yn = Yn[np.ix_(keep, keep)]
    n = len(buses); P = np.zeros((n, n), complex)
    for i in range(n):
        for j in range(n):
            P[i, j] = (Ainv @ Yn[3 * i:3 * i + 3, 3 * j:3 * j + 3] @ A)[1, 1]
    return (P, Yn) if full else P


def seq_unbal(Yn, n):
    """상 행렬 → 대칭분 행렬의 비대각(정상 · 역상 · 영상 사이 결합) ÷ 정상분 · 상마다 다르면 0 이 아님"""
    worst = 0.0
    for i in range(n):
        for j in range(n):
            S = Ainv @ Yn[3 * i:3 * i + 3, 3 * j:3 * j + 3] @ A
            off = max(abs(S[a, b]) for a in range(3) for b in range(3) if a != b)
            worst = max(worst, off / max(abs(S[1, 1]), 1e-30))
    return worst

def nums(v):
    return [float(x) for x in v.replace("[", " ").replace("]", " ").replace("(", " ").replace(")", " ").replace(",", " ").split() if x]

def prop(name):
    return C.ActiveDSSElement.Properties(name).Val

def bus_of(s):
    name, *nodes = s.split(".")
    return name.lower(), nodes

CONTROLS = ("regcontrol", "capcontrol", "invcontrol", "expcontrol", "swtcontrol")


def open_state(e):
    """단자 열림 : 닫힘 · 열림 (한 단자의 세 상이 모두 열림) · 일부 (상마다 다름 = 불평형)"""
    st = [[bool(e.IsOpen(t + 1, p)) for p in (1, 2, 3)] for t in range(e.NumTerminals)]
    if not any(any(r) for r in st): return "닫힘"
    return "열림" if all(all(r) or not any(r) for r in st) else "일부"


def ctrl_state():
    """제어가 바꿀 수 있는 값 (탭 · 커패시터 단 · PV · ESS 출력 · 선로 개폐) — 제어 전 → 후 기록용"""
    s = {}
    for full in C.AllElementNames:
        cls = full.split(".")[0].lower(); C.SetActiveElement(full); e = C.ActiveCktElement
        if cls in ("transformer", "autotrans"): s[full] = "탭 " + " ".join(f"{x:g}" for x in nums(prop("Taps")))
        elif cls == "capacitor": s[full] = "단 " + prop("States").strip()
        elif cls == "pvsystem": C.PVSystems.Name = full.split(".", 1)[1]; s[full] = f"{C.PVSystems.kW:.6g} kW · {C.PVSystems.kvar:.6g} kvar"
        elif cls == "storage": s[full] = f"{float(prop('kW')):.6g} kW · {float(prop('kvar')):.6g} kvar · {prop('State')}"
        elif cls == "line": s[full] = open_state(e)
    return s


DEFAULT_VB = [0.208, 0.48, 12.47, 24.9, 34.5, 115.0, 230.0]   # Set Voltagebases 가 없을 때 쓰는 목록 (엔진 0.14.5 에서 꺼냄)

# 고른 파일로 계통이 안 만들어짐 = master 가 아닌 부분 파일(Lines.dss 등)을 고름 (2026-12-03)
NO_CIRCUIT = ("이 파일에는 계통을 만드는 줄(New Circuit)이 없다 — 선로 · 부하만 담은 부분 파일로 보인다 · "
              "같은 폴더에서 「New Circuit.이름」 줄이 든 master 파일을 고른다 (예 : Master.dss)")


def read_dss(master, vbases=None) -> dict:
    """OpenDSS 엔진에 .dss 를 넣고 변환에 쓸 값을 모두 읽어 dict 로 (12-03 · 앱이 같은 프로세스에서 부름 · 막으면 ValueError)."""
    cmd("Clear")
    try:
        cmd(f'Redirect "{master}"')
    except Exception:
        if DSS.NumCircuits == 0: raise ValueError(NO_CIRCUIT) from None
        raise
    if DSS.NumCircuits == 0: raise ValueError(NO_CIRCUIT)
    if vbases: cmd(f"Set Voltagebases=[{' '.join(vbases)}]")
    cmd("CalcVoltageBases")
    warn = []
    vb = sorted(round(float(v), 6) for v in C.Settings.VoltageBases)
    if vb == DEFAULT_VB and not vbases:
        # 12-03 : 파일에 Set Voltagebases 가 없으면 전원(Circuit · Vsource) basekv 를 기본 목록에 더한다
        #         → 전원 쪽 모선의 기준전압 = Circuit basekv (기본 목록만 쓰면 12.66 kV 계통이 12.47 kV 기준이 됨)
        src = set(); i = C.Vsources.First
        while i: src.add(round(float(C.Vsources.BasekV), 6)); i = C.Vsources.Next
        new = sorted(set(DEFAULT_VB) | src)
        cmd(f"Set Voltagebases=[{' '.join(f'{v:g}' for v in new)}]"); cmd("CalcVoltageBases")
        warn.append(f"Set Voltagebases 가 없다 → 전원 basekv {sorted(src)} kV 를 OpenDSS 기본 목록 {DEFAULT_VB} kV 에 더해 모선마다 가까운 값을 기준전압으로 골랐다")
    C.Solution.BuildYMatrix(1, 1)
    # 제어 (A1 · 12-01) : 켜진 제어가 있으면 OpenDSS 가 제어까지 풀고, 바뀐 운전 상태(탭 · 단 · P · Q · 개폐)를 그대로 읽는다
    ctrls = [n for n in C.AllElementNames if n.split(".")[0].lower() in CONTROLS and (C.SetActiveElement(n) or True) and C.ActiveCktElement.Enabled]
    ctrl_log = []
    if ctrls:
        if int(C.Solution.Mode) != 0: raise ValueError(f"제어 {len(ctrls)}개가 있는데 Solution Mode 가 Snapshot 이 아님 — 시간에 따라 제어가 움직임 · 속성분류 제어 (③) · 막음")
        before = ctrl_state()
        cmd("Set Tolerance=0.00000001")
        if C.Solution.MaxIterations < 1000: C.Solution.MaxIterations = 1000   # 허용오차 1e-8 이면 기본 15번으로 모자랄 수 있음
        try: cmd("Solve mode=snap")
        except Exception: pass                         # 제어 반복 한도 · 발산은 아래에서 우리 말로
        if not C.Solution.Converged or C.Solution.ControlIterations >= C.Solution.MaxControlIterations:
            bad = []                                   # 흔한 까닭 : 인버터 kvarMax > kVA → Q 가 kVA 를 넘어 P = √(음수) = NaN (K6)
            for full in C.AllElementNames:
                cls = full.split(".")[0].lower()
                if cls in ("pvsystem", "storage"):
                    C.SetActiveElement(full); kva, qm, qa = (float(prop(p)) for p in ("kVA", "kvarMax", "kvarMaxAbs"))
                    if max(qm, qa) > kva + 1e-9: bad.append(f"{full} (kvarMax {qm:g} · kvarMaxAbs {qa:g} > kVA {kva:g})")
            hint = f" · 인버터 {len(bad)}대의 kvarMax 가 kVA 보다 큼 → Q 가 kVA 를 넘으면 OpenDSS 가 P = √(음수) 로 깨짐 : {', '.join(bad[:3])}{' …' if len(bad) > 3 else ''}" if bad else ""
            raise ValueError(f"제어 {len(ctrls)}개까지 풀었는데 OpenDSS 가 수렴하지 않음 (조류 반복 {C.Solution.Iterations} · 제어 반복 {C.Solution.ControlIterations}/{C.Solution.MaxControlIterations}) "
                             f"— 옮길 운전 상태가 없음 · 막음{hint}")
        after = ctrl_state()
        ctrl_log = [f"{k} : {before[k]} → {after[k]}" for k in before if before[k] != after.get(k)]
        warn.append(f"제어 {len(ctrls)}개 ({', '.join(sorted({n.split('.')[0] for n in ctrls}))}) — OpenDSS 가 제어까지 풀고(제어 반복 {C.Solution.ControlIterations}번) "
                    f"바뀐 운전 상태 {len(ctrl_log)}곳을 고정 값으로 옮김 (A1) · UNIGRID 에서는 제어가 움직이지 않음")
        C.Solution.BuildYMatrix(1, 1)
    buses = {C.Buses(i).Name.lower(): C.Buses(i).kVBase * (3 ** 0.5) for i in range(C.NumBuses)}   # 선간 kV

    def get(o): cmd(f"get {o}"); return DSS.Text.Result
    S = C.Solution                                     # 전역 설정 (Set …) · 속성분류.csv class Options (12-01)
    settings = {"loadmult": S.LoadMult, "genmult": S.GenMult, "loadmodel": int(S.LoadModel), "year": int(S.Year),
                "mode": int(S.Mode), "cktmodel": int(C.Settings.CktModel), "freq": S.Frequency, "basefreq": float(get("basefrequency"))}
    out = {"buses": buses, "warn": warn, "settings": settings, "controls": ctrls, "ctrl_log": ctrl_log, "vsource": [], "lines": [], "loads": [], "pvs": [], "xfmrs": [], "others": []}
    for full in C.AllElementNames:
        cls, name = full.split(".", 1); cls = cls.lower()
        C.SetActiveElement(full); e = C.ActiveCktElement
        if not e.Enabled: out["others"].append([cls, name, "꺼짐"]); continue
        bn = [bus_of(b) for b in e.BusNames]
        if cls == "vsource":
            V = C.Vsources; V.Name = name
            b2 = bn[1]; grounded = b2[0] == bn[0][0] and b2[1] and all(x == "0" for x in b2[1])
            rec = {"name": name, "bus": bn[0][0], "basekv": V.BasekV, "pu": V.pu, "angle": V.AngleDeg, "phases": V.Phases,
                   "freq": V.Frequency, "basefreq": C.Solution.Frequency, "sequence": prop("Sequence").lower(), "bus2접지": bool(grounded)}
            if V.Phases == 3 and grounded:
                z1, _, _ = seq_pi(warn); rec.update(r=z1.real, x=z1.imag)
            out["vsource"].append(rec)
        elif cls == "line":
            os_ = open_state(e)                        # SwtControl · Open 명령으로 열린 단자
            if os_ != "닫힘": out["others"].append([cls, name, "열림" if os_ == "열림" else "일부 상만 열림 (불평형)"]); continue
            L = C.Lines; L.Name = name
            nph = L.Phases
            if nph == 4 and L.Geometry:                     # 형상 선로 : 도체 4 = 3상 + 중성선 (reduce=no)
                G = C.LineGeometries; G.Name = L.Geometry; nph = G.Phases
            if nph != 3: out["others"].append([cls, name, f"{L.Phases}상"]); continue
            z1, b1, unbal = seq_pi(warn)
            out["lines"].append({"name": name, "bus1": bn[0][0], "bus2": bn[1][0], "nodes": [bn[0][1], bn[1][1]],
                                 "r": z1.real, "x": z1.imag, "b": b1, "switch": bool(L.IsSwitch),
                                 "normamps": L.NormAmps, "emergamps": L.EmergAmps, "상별다름": unbal})
        elif cls == "load":
            D = C.Loads; D.Name = name
            out["loads"].append({"name": name, "bus": bn[0][0], "nodes": bn[0][1], "phases": D.Phases, "kw": D.kW, "kvar": D.kvar,
                                 "model": D.Model, "vminpu": D.Vminpu, "vmaxpu": D.Vmaxpu, "vlowpu": float(prop("VLowpu")),
                                 "zipv": list(D.ZIPV), "kv": D.kV, "cvrw": D.CVRwatts, "cvrv": D.CVRvars,
                                 "status": int(D.Status), "loadmult": C.Solution.LoadMult, "mode": int(C.Solution.Mode)})
        elif cls == "generator":
            G = C.Generators; G.Name = name
            out.setdefault("gens", []).append({"name": name, "bus": bn[0][0], "nodes": bn[0][1], "phases": G.Phases, "kw": G.kW,
                                 "kvar": G.kvar, "model": G.Model, "kv": G.kV, "vpu": float(prop("Vpu")),
                                 "maxkvar": float(prop("Maxkvar")), "minkvar": float(prop("Minkvar")), "kva": G.kVArated,
                                 "vminpu": G.Vminpu, "vmaxpu": G.Vmaxpu, "dispmode": prop("DispMode").lower(),
                                 "dispvalue": float(prop("DispValue"))})
        elif cls == "pvsystem":
            P = C.PVSystems; P.Name = name
            out["pvs"].append({"cls": "PVSystem", "type": 3, "name": name, "bus": bn[0][0], "nodes": bn[0][1], "phases": e.NumPhases,   # 속성분류 PVSystem (12-01)
                               "kw": P.kW, "kvar": P.kvar, "kva": P.kVArated, "kv": float(prop("kV")),   # 최종 출력 (효율 · 온도 · %Pmpp · 한계 반영)
                               "model": int(float(prop("Model"))), "vminpu": float(prop("VMinpu")), "vmaxpu": float(prop("VMaxpu")),
                               "limitcurrent": prop("LimitCurrent").lower() in ("yes", "true"),
                               "usermodel": prop("UserModel").strip().lower(), "controlmode": prop("ControlMode").strip().lower()})
        elif cls == "storage":                         # 속성분류 Storage (12-01) · 최종 kW · kvar = 속성 읽기 (상태 · SOC · 한계 반영)
            out.setdefault("stores", []).append({"cls": "Storage", "type": 4, "name": name, "bus": bn[0][0], "nodes": bn[0][1], "phases": e.NumPhases,
                               "kw": float(prop("kW")), "kvar": float(prop("kvar")), "kva": float(prop("kVA")), "kv": float(prop("kV")),
                               "model": int(float(prop("Model"))), "vminpu": float(prop("VMinpu")), "vmaxpu": float(prop("VMaxpu")),
                               "limitcurrent": prop("LimitCurrent").lower() in ("yes", "true"),
                               "usermodel": prop("UserModel").strip().lower(), "controlmode": prop("ControlMode").strip().lower(),
                               "dispmode": prop("DispMode").strip().lower(), "state": prop("State").strip().lower(),
                               "kvarmax": float(prop("kvarMax")), "kvarmaxabs": float(prop("kvarMaxAbs"))})
        elif cls in ("capacitor", "reactor"):          # 속성분류 Capacitor · Reactor (12-01) · 엔진 Yprim → 정상분
            if e.NumPhases != 3: out["others"].append([cls, name, f"{e.NumPhases}상"]); continue
            shunt = len(bn) == 1 or bn[1][0] == bn[0][0]
            if shunt and len(bn) == 2:                 # Bus2 노드 = 모두 0 (접지) 또는 모두 같은 비상 마디 (비접지 중성점)
                n2 = [str(x) for x in list(e.NodeOrder)[3:6]]     # 실제 연결 (bus2=n.4 는 n.4.2.3 이 됨 · 적은 글자로는 못 봄)
                if len(set(n2)) != 1 or n2[0] in ("1", "2", "3"):
                    raise ValueError(f"{cls}.{name} Bus2 노드 {'.'.join(n2)} — 상마다 다른 마디에 붙음 (불평형) : 속성분류 {cls} Bus2 (④) · 막음")
            buses = [bn[0][0]] if shunt else [bn[0][0], bn[1][0]]
            P, Yn = seq_ports(warn, buses, full=True)
            rec = {"cls": cls, "name": name, "shunt": shunt, "buses": buses, "nodes": [b[1] for b in bn],
                   "Y": [[[P[i, j].real, P[i, j].imag] for j in range(len(buses))] for i in range(len(buses))],
                   "상별다름": seq_unbal(Yn, len(buses)) > 1e-9, "normamps": float(prop("NormAmps")), "emergamps": float(prop("EmergAmps"))}
            out.setdefault("shunts" if shunt else "series", []).append(rec)
        elif cls in ("transformer", "autotrans"):
            w = int(float(prop("Windings"))); nph = e.NumPhases
            if nph != 3: out["others"].append([cls, name, f"{nph}상"]); continue
            if w not in (2, 3): out["others"].append([cls, name, f"{w}권선"]); continue
            wb = [bn[k][0] for k in range(w)]
            P = seq_ports(warn, wb)
            rec = {"cls": cls, "name": name, "w": w, "buses": wb, "bus1": wb[0], "bus2": wb[1], "kvs": nums(prop("kVs")), "taps": nums(prop("Taps")),
                   "kvas": nums(prop("kVAs")), "Y": [[[P[i, j].real, P[i, j].imag] for j in range(w)] for i in range(w)]}
            try: rec["normhkva"], rec["emerghkva"] = float(prop("NormHkVA")), float(prop("EmergHkVA"))
            except Exception: rec["normhkva"] = rec["emerghkva"] = 0.0
            try: rec["noload"], rec["imag"] = float(prop("%NoLoadLoss")), float(prop("%IMag"))
            except Exception: rec["noload"] = rec["imag"] = 0.0
            out["xfmrs"].append(rec)
        else:
            out["others"].append([cls, name, ""])
    out["vbus"] = solved_vbus(bool(ctrls), warn)
    return json.loads(json.dumps(out, ensure_ascii=False, default=float))   # subprocess 로 받던 것과 같은 꼴(list · float · str 키)로


def main(master, vbases=None):
    print("\n" + json.dumps(read_dss(master, vbases), ensure_ascii=False))   # 12-02 : 파일 명령(Plot 등)이 줄바꿈 없이 찍은 글 뒤에 붙지 않게 새 줄에서 시작


def solved_vbus(solved: bool, warn: list):
    """OpenDSS 가 푼 모선 전압 {모선 이름: 정상분 |V| pu} — 범위 밖 소자의 구간을 이 전압으로 정한다 (12-03 · 바깥 되풀이 대신).
    제어가 있으면 이미 1e-8 로 풀었다(위). 없으면 run_opendss.py 와 같은 설정(1e-8 · 반복 1000 · snap)으로 푼다 — 위에서 읽은 값은 안 바뀜."""
    if not solved:
        cmd("Set Tolerance=0.00000001")
        if C.Solution.MaxIterations < 1000: C.Solution.MaxIterations = 1000
        try: cmd("Solve mode=snap")
        except Exception: pass
    if not C.Solution.Converged:
        warn.append("OpenDSS 풀이가 수렴하지 않음 → 범위 밖(Vminpu ~ Vmaxpu 밖) 소자의 구간을 못 정함 · 모두 범위 안으로 옮김")
        return None
    a = complex(-0.5, 3 ** 0.5 / 2); vb = {}
    for i in range(C.NumBuses):
        B = C.Buses(i); v = list(B.Voltages); nodes = list(B.Nodes)
        ph = [complex(v[2 * k], v[2 * k + 1]) for k, nd in enumerate(nodes) if nd in (1, 2, 3)]
        if len(ph) == 3: vb[B.Name.lower()] = abs((ph[0] + a * ph[1] + a * a * ph[2]) / 3) / (B.kVBase * 1e3)
    return vb

if __name__ == "__main__":
    main(sys.argv[1], [a.split("=")[1] for a in sys.argv[2:] if a.startswith("--vb=")][0].split(",") if any(a.startswith("--vb=") for a in sys.argv[2:]) else None)
