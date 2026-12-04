"""dss_convert.py — OpenDSS .dss 를 UNIGRID 케이스(ACDCCase)로 바꾼다 (v2 · 2026-11-30 · 엔진에게 물어 읽기 · 12-03 앱으로 옮김).

    python3 dss_convert.py <master.dss> <나올.xlsx> [--vb=12.66,0.48]
    앱에서는 load_case() 가 .dss 를 받으면 dss_to_case() 를 부른다.

1) dss_read.py 가 OpenDSS 엔진(dss_python · BSD)으로 파일을 열어 「OpenDSS 가 최종으로 쓰는 값」 을 낸다.
2) 여기서 그 값을 UNIGRID 엔진 표(ACDCCase)로 옮긴다. 엑셀이 필요하면 write_v2 로 쓴다.
   엔진(dss_python)이 이 파이썬에 있으면 같은 프로세스에서 읽는다(앱).
   없으면 환경 변수 UNIGRID_DSS_PYTHON 이 가리키는 파이썬으로 dss_read.py 를 subprocess 로 돌린다(엔진이 없는 시험용 파이썬).
"""
from __future__ import annotations
import copy, importlib.util, json, math, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
import unigrid_convert as UC          # noqa: E402
import write_v2                       # noqa: E402

THEV = "(전원 뒤)"
IGNORE = {"monitor", "energymeter", "sensor", "relay", "recloser", "fuse"}          # 무관 (49종 표)
CONTROLS = {"regcontrol", "capcontrol", "invcontrol", "expcontrol", "swtcontrol"}    # A1 : dss_read 가 제어까지 풀어 결과를 읽음 (12-01)
BLOCK = {"isource": "14 (③)", "vccs": "15 (③)", "indmach012": "20 (③)",
         "upfc": "22 (③)", "fault": "42 (켜진 Fault = 고장 상태 조류)", "vsconverter": "21 — OpenDSS VSConverter 는 제어 모드 · 참조값이 구현돼 있지 않은 고정 m · d 모델 (AC 전압원 = DC 전압 × m ÷ 2√2 + R · X · 소스 확인 12-01) · UNIGRID IC(제어되는 VSC)와 같은 장치가 아니라 막음 · VSC 가 든 실제 파일이 나오면 A1 (P · Q 고정 + DC 망)으로 열 것"}


E3 = {0: (0, 0, 1), 1: (0, 1, 0), 2: (1, 0, 0)}      # 전압 지수 → ZIP (Z, I, P) 자리


def load_zip(D: dict):
    """OpenDSS 부하 model → 엔진 ZIP 계수 ((Z_p, I_p, P_p), (Z_q, I_q, P_q)) · 속성분류 Load Model (12-01)."""
    m = D["model"]
    if m == 4:                                         # P ∝ V^CVRwatts · Q ∝ V^CVRvars
        e = (D["cvrw"], D["cvrv"])
        if any(min(abs(x - k) for k in E3) > 1e-9 for x in e):
            raise ValueError(f"Load.{D['name']} model=4 CVRwatts={e[0]:g} · CVRvars={e[1]:g} — 지수가 0 · 1 · 2 가 아님 : 속성분류 Load (③) · 막음")
        return E3[round(e[0])], E3[round(e[1])]
    tab = {1: ((0, 0, 1), (0, 0, 1)), 2: ((1, 0, 0), (1, 0, 0)), 3: ((0, 0, 1), (1, 0, 0)), 5: ((0, 1, 0), (0, 1, 0)),
           6: ((0, 0, 1), (0, 0, 1)), 7: ((0, 0, 1), (1, 0, 0))}
    if m in tab: return tab[m]
    if m == 8: return tuple(D["zipv"][:3]), tuple(D["zipv"][3:6])
    raise ValueError(f"Load.{D['name']} model={m} — 속성분류 Load 에 없는 model · 막음")


def band_zip(D: dict, band: str, gen: bool = False):
    """범위 밖 구간(band = 'low' | 'high')의 ZIP 계수 ((Z, I, P)_p, (Z, I, P)_q) — 소자 정격 kV 기준 pu u · 합이 1 이 아님.
    OpenDSS Load.pas · generator.pas (dss_capi master · 12-01 분류) :
      부하 1 · 3 · 4 low = 정전류 + 정임피던스 (u = Vminpu 에서 원래 값 · u = VLowpu 에서 정임피던스 값으로 이음) · high = Z / Vmaxpu²
      부하 5 low = 같은 꼴 (u = Vminpu 에서 정격 전류) · high = Z / Vmaxpu
      부하 6 · 7 P = Z / Vminpu² (또는 / Vmaxpu²) · Q = 정격 kvar × u²
      부하 8 = Z 몫 그대로 · I 몫은 부하 5 꼴 · P 몫은 부하 1 꼴
      발전기 1 = Z / Vminpu² (또는 / Vmaxpu²) · 4 · 5 = P 는 같고 Q = 정격 kvar × u² · 7 low = 정전류 × 1 / Vminpu · Q 부호 반대"""
    m, lo, hi = D["model"], D["vminpu"], D["vmaxpu"]
    Z = lambda k: (k, 0.0, 0.0)
    if D.get("pv"):                                    # PVSystem model 1 : Z (잇는 항 없음) · LimitCurrent = 아래만 정전류 · Q 부호 그대로 (PVsystem.pas)
        if D["limitcurrent"]: return ((0.0, 1 / lo, 0.0),) * 2
        k = 1 / (lo if band == "low" else hi) ** 2
        return Z(k), Z(k)
    if gen:
        if m == 7: return (0.0, 1 / lo, 0.0), (0.0, -1 / lo, 0.0)   # Q 부호가 뒤집힘 = OpenDSS DoCurrentLimitedPQ 그대로 (R10 · 12-01)
        k = 1 / (lo if band == "low" else hi) ** 2
        return (Z(k), Z(k)) if m == 1 else (Z(k), Z(1.0))
    vl = D["vlowpu"]; mP = (1 / lo - vl) / (lo - vl); mI = (1 - vl) / (lo - vl)
    P_ = (mP, vl * (1 - mP), 0.0) if band == "low" else Z(1 / hi ** 2)
    I_ = (mI, vl * (1 - mI), 0.0) if band == "low" else Z(1 / hi)
    if m in (1, 3, 4): return P_, P_
    if m == 5: return I_, I_
    if m in (6, 7): return Z(1 / (lo if band == "low" else hi) ** 2), Z(1.0)
    if m == 8:
        z = D["zipv"]
        f = lambda a, b, c: tuple(a * x + b * y + c * w for x, y, w in zip((1.0, 0.0, 0.0), I_, P_))
        return f(z[0], z[1], z[2]), f(z[3], z[4], z[5])
    raise ValueError(f"Load.{D['name']} model={m} — 범위 밖 구간이 없는 model")


# 🚨 OpenDSS 엔진(DSS C-API)은 처음 import 한 thread 에서만 부를 수 있다 — 다른 thread 에서 부르면
#    앱 전체가 죽는다(Illegal instruction · 2026-12-03 : 계산 thread 에서 .dss 를 연 뒤 「엑셀로 만들기」(화면 thread) 에서 꺼짐).
#    ⇒ import 와 모든 호출을 이 thread 하나에서만 한다. 다른 곳에서 `import dss` / `import dss_read` 를 하지 않는다.
_ENGINE = ThreadPoolExecutor(1, thread_name_prefix="opendss")


def _read_on_engine(master: str, vb):
    import dss_read                                   # noqa: E402 — 엔진 thread 안에서 import
    return dss_read.read_dss(master, vb)


def read(master: Path, vb: list[str] | None) -> dict:
    """OpenDSS 엔진에게 값을 물어 읽음. 이 파이썬에 엔진(dss_python)이 있으면 같은 프로세스의 엔진 thread 에서(앱 · 12-03), 없으면 UNIGRID_DSS_PYTHON 파이썬 subprocess 로(시험)."""
    if importlib.util.find_spec("dss") is not None:  # import 하지 않고 있는지만 본다 (import 하면 이 thread 에 묶임)
        try:
            return _ENGINE.submit(_read_on_engine, str(master), vb).result()
        except Exception as ex:                       # subprocess 판과 같은 글로 (stderr 마지막 줄 = 「종류: 글」 의 끝 줄)
            raise RuntimeError("OpenDSS 쪽 읽기에서 멈춤 : " + f"{type(ex).__name__}: {ex}".strip().splitlines()[-1]) from ex
    py = os.environ.get("UNIGRID_DSS_PYTHON")
    if not py:
        raise RuntimeError("OpenDSS 엔진(dss_python)이 없어 .dss 를 읽을 수 없음 : pip install dss_python==0.15.7")
    args = [py, str(HERE / "dss_read.py"), str(master)] + ([f"--vb={','.join(vb)}"] if vb else [])
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode:
        last = [l for l in r.stderr.strip().splitlines() if l.strip()]
        raise RuntimeError("OpenDSS 쪽 읽기에서 멈춤 : " + (last[-1] if last else "?"))
    return json.loads(r.stdout.strip().splitlines()[-1])   # 12-02 : 파일 속 Plot 같은 명령이 찍는 글이 앞에 섞여도 마지막 줄(JSON 한 줄)만 읽음


def dss_to_case(master: Path, vb=None, sbase_mva: float = 10.0, freq: float = 60.0):
    """.dss 하나 → UNIGRID 케이스 (앱 · 시험이 부르는 입구 · 12-03).
    범위 밖(Vminpu ~ Vmaxpu 밖) 소자의 구간은 OpenDSS 가 푼 모선 전압으로 정한다 → 그 구간의 ZIP 으로 한 번 더 옮김.
    (12-01 바깥 되풀이 B 의 「풀기」 를 UNIGRID 대신 이미 끝난 OpenDSS 풀이로 · 되풀이 없음 · UNIGRID 로 푼 뒤 check_vrange 로 확인)"""
    R = read(master, vb)
    case, info, num = to_case(master, vb, sbase_mva, freq, R=copy.deepcopy(R))
    if info["전압범위"] and R.get("vbus"):
        bands = band_of(info, {num[n]: v for n, v in R["vbus"].items() if n in num})
        if bands: case, info, num = to_case(master, vb, sbase_mva, freq, bands=bands, R=copy.deepcopy(R))
    return case, info, num


def to_case(master: Path, vb=None, sbase_mva: float = 10.0, freq: float = 60.0, bands: dict | None = None, R: dict | None = None):
    """bands = {'Load.이름' | 'Generator.이름': 'low' | 'high'} — 범위 밖 소자를 그 구간의 ZIP 으로 옮긴다 · R = read() 결과 (없으면 읽음)."""
    bands = bands or {}
    R = R or read(master, vb); warn = list(R["warn"]); dropped = []
    if len(R["vsource"]) != 1: raise ValueError(f"전압원 {len(R['vsource'])}개 — 지원 범위 표 13 (두 번째 전압원은 ③) · 막음")
    vs = R["vsource"][0]; sbus = vs["bus"]
    if vs["phases"] != 3: raise ValueError(f"Vsource.{vs['name']} {vs['phases']}상 — 속성분류 Vsource Phases (④) · 막음")
    if abs(vs["freq"] - vs["basefreq"]) > 1e-9: raise ValueError(f"Vsource.{vs['name']} 주파수 {vs['freq']} Hz ≠ 기본 {vs['basefreq']} Hz — 막음")
    if not vs["sequence"].startswith("pos"): raise ValueError(f"Vsource.{vs['name']} Sequence={vs['sequence']} — 속성분류 Vsource Sequence (④) · 막음")
    if not vs["bus2접지"]: raise ValueError(f"Vsource.{vs['name']} Bus2 가 접지가 아님 (직렬 전압원) — 속성분류 Vsource Bus2 (③) · 막음")
    # ---- 전역 설정 (Set …) : 기본값이 아니면 결과가 달라지는 것 · 속성분류 Options (12-01)
    st = R["settings"]
    if st["loadmodel"] != 1: raise ValueError("Set LoadModel=Admittance — 부하 · 발전기를 모두 어드미턴스로 푼다 : 속성분류 Options Loadmodel (③) · 막음")
    if st["cktmodel"] != 0: raise ValueError("Set CktModel=Positive — 정상분 전용 회로 해석 : 속성분류 Options Cktmodel (③) · 막음")
    if abs(st["freq"] - st["basefreq"]) > 1e-9: raise ValueError(f"Set Frequency={st['freq']:g} ≠ BaseFrequency {st['basefreq']:g} Hz — 속성분류 Options frequency (③) · 막음")
    if st["year"] != 0: raise ValueError(f"Set Year={st['year']} — 부하 증가 배수(%growth)가 붙을 수 있음 (어느 풀이에서 곱하는지 확인 안 함) : 속성분류 Options year (③) · 막음")
    if abs(st["genmult"] - 1) > 1e-12 and (R.get("gens") or R["pvs"] or R.get("stores")):
        raise ValueError(f"Set GenMult={st['genmult']:g} — 발전기 kW 배수 (kvar · PVSystem 에 곱하는지 확인 안 함) : 속성분류 Options Genmult (③) · 막음")
    # Algorithm : 맥 엔진(0.14.5)은 NCIM 을 몰라 조용히 Normal 로 바꾸므로 엔진 값이 아니라 master 글에서 찾는다 (12-01)
    #   ponytail: master 파일만 봄 · redirect 한 파일 속 Set Algorithm 은 못 찾음
    if re.search(r"(?im)^\s*set\b[^!\n]*\balgorithm\s*=\s*ncim", Path(master).read_text(encoding="utf-8", errors="replace")):
        warn.append("Set Algorithm=NCIM — 변환은 Normal 규칙(전원 임피던스 넣음 · Vminpu 밖 부하 정전류 · 정임피던스)으로 함 · "
                    "EPRI NCIM 결과는 두 처리가 다를 수 있음(IEEE 118 비교 12-01 · EPRI 문서에 적힌 것 없음)")

    # ---- 막는 것 · 아직 안 만든 것
    for cls, name, why in R["others"]:
        if why == "꺼짐": dropped.append(f"{cls}.{name} — 꺼져 있음 (Enabled=false)"); continue
        if why == "열림": dropped.append(f"{cls}.{name} — 단자가 열려 있음 (선로 빠짐)"); continue
        if cls in IGNORE or cls in CONTROLS: continue
        if why.endswith("권선"):
            w = int(why[:-2])
            if w == 3: raise ValueError(f"{cls}.{name} — 3권선 : 속성분류 Transformer (① · 변환기에 아직 안 만듦 · 다음 판)")
            raise ValueError(f"{cls}.{name} — {w}권선 : 속성분류 Transformer Windings (③) · 막음")
        if why: raise ValueError(f"{cls}.{name} — {why} : 지원 범위 표 ④ (1상 · 2상) · 막음")
        if cls in BLOCK: raise ValueError(f"{cls}.{name} — 지원 범위 표 {BLOCK[cls]} · 막음")
        raise ValueError(f"{cls}.{name} — 지원 범위 표 ① · ② 이지만 변환기에 아직 안 만듦")

    # ---- switch : 양쪽 모선을 하나로 합침 (속성분류 Line 15)
    parent = {}
    def root(b):
        while parent.get(b, b) != b: b = parent[b]
        return b
    for L in R["lines"]:
        if L["switch"]:
            parent[root(L["bus2"])] = root(L["bus1"])
            dropped.append(f"Line.{L['name']} switch — 양쪽 모선 합침 ({L['bus2']} → {root(L['bus1'])})")
    lines = [L for L in R["lines"] if not L["switch"]]
    shunts, series = R.get("shunts", []), R.get("series", [])     # Capacitor · Reactor (12-01)
    for X in shunts + series:
        if X["상별다름"]: warn.append(f"{X['cls']}.{X['name']} — 상마다 값이 다르다 · 정상분 값으로 옮김")
    for X in series:
        for nd in X["nodes"]:
            if nd and nd[:3] != ["1", "2", "3"]: raise ValueError(f"{X['cls']}.{X['name']} 노드 {nd} — 상 순서가 1.2.3 이 아님 · 막음")
    for L in lines:
        for nd in L["nodes"]:
            if nd and nd[:3] != ["1", "2", "3"]: raise ValueError(f"Line.{L['name']} 노드 {nd} — 상 순서가 1.2.3 이 아님 · 막음")
        if L["상별다름"]: warn.append(f"Line.{L['name']} — 상마다 임피던스가 다르다 · 정상분 값으로 옮김")
    # ---- 부하 · PV
    loads = R["loads"]; pvs = R["pvs"] + R.get("stores", [])     # 인버터 자원 (PVSystem · Storage) = 같은 길
    for D in loads:
        if D["phases"] != 3: raise ValueError(f"Load.{D['name']} {D['phases']}상 — 지원 범위 표 ④ · 막음")
        D["zip"] = load_zip(D)                         # (Z_p, I_p, P_p), (Z_q, I_q, P_q) · 못 옮기면 여기서 막음
        if f"Load.{D['name']}" in bands: D["zip"] = band_zip(D, bands[f"Load.{D['name']}"])
        if D["model"] == 8 and len(D["zipv"]) > 6 and D["zipv"][6] > 0:
            warn.append(f"Load.{D['name']} ZIPV 차단 전압 {D['zipv'][6]} pu — 그 아래에서 OpenDSS 는 부하 0 · UNIGRID 엔진에는 없음(③ · 결과 전압 확인)")
    if loads and loads[0]["mode"] != 0:
        warn.append(f"Solution Mode = {loads[0]['mode']} (Snapshot 아님) — 부하 곡선은 옮기지 않고 기준 kW · kvar 로 옮김 (시계열)")
    rng = sorted({(D["vminpu"], D["vmaxpu"]) for D in loads if D["model"] != 2})
    if rng:
        warn.append(f"부하 모델이 맞는 전압 범위 Vminpu ~ Vmaxpu = {', '.join(f'{a:g} ~ {b:g}' for a, b in rng)} pu — 그 밖에서 OpenDSS 는 "
                    "정임피던스로 바뀐다 · UNIGRID 엔진은 바뀌지 않음(③) → OpenDSS 가 푼 전압으로 구간을 정해 그 구간의 ZIP 으로 옮김 (dss_to_case)")
    for P in pvs:                                      # 속성분류 PVSystem · Storage (12-01)
        P["pv"] = True; el = f"{P['cls']}.{P['name']}"
        if P["phases"] != 3: raise ValueError(f"{el} {P['phases']}상 — ④ · 막음")
        if P["model"] not in (1, 2) or P["usermodel"] not in ("", "none"):
            raise ValueError(f"{el} model={P['model']} · UserModel={P['usermodel'] or '없음'} — 사용자 모델 : 속성분류 {P['cls']} Model (③) · 막음")
        if P["controlmode"] == "gfm": raise ValueError(f"{el} ControlMode=GFM — 계통 형성 인버터 : 속성분류 {P['cls']} (③) · 막음")
        if P["cls"] == "Storage":
            if P["dispmode"] != "default": raise ValueError(f"{el} DispMode={P['dispmode']} — 출력이 곡선 · 부하 수준 · 가격에 달림 : 속성분류 Storage (③) · 막음")
            if P["limitcurrent"]:                      # ESS 는 범위 밖 정임피던스 뒤에 전류만 제한 → 평형 snapshot 에서는 안 걸림 (E10 · 12-01 · PV 와 다름)
                P["limitcurrent"] = False
                warn.append(f"{el} LimitCurrent — ESS 는 범위 밖 정임피던스를 그대로 쓰고 전류만 |S| ÷ Vminpu 로 제한 · 평형 snapshot 에서는 안 걸림 → 보통 model 1 로 옮김")
            warn.append(f"{el} 상태 {P['state']} · 출력 {P['kw']:g} kW · {P['kvar']:g} kvar (엔진 최종 값 · SOC · 대기 손실 반영)")
            if min(P["kvarmax"], P["kvarmaxabs"]) < P["kva"] - 1e-9:
                warn.append(f"{el} kvarMax {P['kvarmax']:g} · kvarMaxAbs {P['kvarmaxabs']:g} < kVA {P['kva']:g} — Q 가 여기서 잘린다 "
                            "(안 적었으면 kWrated 기본 25 로 정해진 값일 수 있음 · 파일 확인)")
    prng = sorted({(P["vminpu"], P["vmaxpu"]) for P in pvs if P["model"] == 1})
    if prng:
        warn.append(f"PV 모델이 맞는 전압 범위 {', '.join(f'{a:g} ~ {b:g}' for a, b in prng)} pu — 그 밖에서 OpenDSS 는 정임피던스로 바뀐다 · "
                    "UNIGRID 엔진은 바뀌지 않음(③) → OpenDSS 가 푼 전압으로 구간을 정해 그 구간의 ZIP 으로 옮김 (dss_to_case)")
    gens = R.get("gens", [])
    for G in gens:                                     # 속성분류 Generator (12-01)
        if G["phases"] != 3: raise ValueError(f"Generator.{G['name']} {G['phases']}상 — ④ · 막음")
        if G["model"] not in (1, 2, 3, 4, 5, 7): raise ValueError(f"Generator.{G['name']} model={G['model']} — 속성분류 Generator Model (③) · 막음")
        if G["dispmode"] != "default" or abs(G["dispvalue"]) > 0:
            raise ValueError(f"Generator.{G['name']} DispMode={G['dispmode']} · DispValue={G['dispvalue']:g} — 켜짐이 부하 수준 · 가격에 달림 : 속성분류 Generator (③) · 막음")
    grng = sorted({(G["vminpu"], G["vmaxpu"]) for G in gens if G["model"] not in (2, 3)})
    if grng:
        warn.append(f"발전기 모델이 맞는 전압 범위 {', '.join(f'{a:g} ~ {b:g}' for a, b in grng)} pu — 그 밖에서 OpenDSS 는 정임피던스로 바뀐다 · "
                    "UNIGRID 엔진은 바뀌지 않음(③) → OpenDSS 가 푼 전압으로 구간을 정해 그 구간의 ZIP 으로 옮김 (dss_to_case)")

    # ---- 모선 번호
    xfmrs = R.get("xfmrs", [])
    # 전원과 끊긴 섬 (열린 선로 · 개폐기 뒤) : OpenDSS 에서도 전압 0 → 빼고 기록 (K5 · 12-01)
    adj = defaultdict(set)
    for bs_ in [(L["bus1"], L["bus2"]) for L in lines] + [tuple(X["buses"]) for X in xfmrs + series]:
        for a_ in bs_:
            for b_ in bs_:
                if a_ != b_: adj[root(a_)].add(root(b_))
    live, todo = {root(sbus)}, [root(sbus)]
    while todo:
        for v in adj[todo.pop()] - live: live.add(v); todo.append(v)
    def cut(lst, key, kind):
        keep = [x for x in lst if all(root(b) in live for b in key(x))]
        dropped.extend(f"{kind}.{x['name']} — 전원과 끊긴 섬 (OpenDSS 에서도 전압 0)" for x in lst if not all(root(b) in live for b in key(x)))
        return keep
    lines = cut(lines, lambda L: (L["bus1"], L["bus2"]), "Line"); xfmrs = cut(xfmrs, lambda X: X["buses"], "Transformer")
    series = cut(series, lambda X: X["buses"], "직렬 소자"); shunts = cut(shunts, lambda X: X["buses"][:1], "shunt 소자")
    loads = cut(loads, lambda D: (D["bus"],), "Load"); gens = cut(gens, lambda G: (G["bus"],), "Generator"); pvs = cut(pvs, lambda P: (P["bus"],), "PV · ESS")
    used = {root(b) for L in lines for b in (L["bus1"], L["bus2"])} | {root(b) for X in xfmrs + series for b in X["buses"]} | {root(sbus)}
    names = [root(sbus)] + sorted(used - {root(sbus)}, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else 0, s))
    allint = all(n.isdigit() for n in names)
    num = {n: (int(n) if allint else i + 1) for i, n in enumerate(names)}
    names.append(THEV); num[THEV] = max(num.values()) + 1
    for X in xfmrs:                                   # 3권선 → 보조 모선(star) 하나 + 2권선 셋
        if X["w"] == 3:
            X["star"] = f"({X['name']} star)"; names.append(X["star"]); num[X["star"]] = max(num.values()) + 1
    for b in [root(D["bus"]) for D in loads] + [root(P["bus"]) for P in pvs] + [root(G["bus"]) for G in gens] + [root(X["buses"][0]) for X in shunts]:
        if b not in num: raise ValueError(f"부하 · PV 모선 {b} 가 선로에 이어져 있지 않다")
    kv = {n: R["buses"].get(n, 0.0) for n in names if n != THEV and not n.endswith(" star)")}; kv[THEV] = kv[root(sbus)]
    for X in xfmrs:
        if X["w"] == 3: kv[X["star"]] = kv[root(X["buses"][0])]
    if any(v <= 0 for v in kv.values()): raise ValueError("기준 전압이 0 인 모선이 있다 — Set Voltagebases 를 주어라 (--vb=)")
    v0 = vs["pu"] * vs["basekv"] / kv[THEV]           # 전원 전압을 그 모선 기준 전압의 pu 로
    warn.append(f"전원 임피던스 {vs['r']:.6g} + j{vs['x']:.6g} Ω (엔진 Yprim) → 전원 뒤 모선 {num[THEV]} 을 Slack 으로 두고 가지로 넣음")

    nb = len(names)
    Base = np.array([[sbase_mva, freq, 1.0, 0.95, 1.05, 0.0, 3.6e-2]])
    Bus = np.zeros((nb, 17))
    for i, n in enumerate(names):
        Bus[i, 0] = num[n]; Bus[i, 5] = 1.0; Bus[i, 8] = 1.0
        Bus[i, 11] = v0 if n == THEV else 1.0; Bus[i, 12] = vs["angle"] if n == THEV else 0.0
        Bus[i, 13] = kv[n] * 1e3; Bus[i, 14], Bus[i, 15], Bus[i, 16] = 0.9, 1.1, 1
    rows = [dict(a=THEV, b=root(sbus), r=vs["r"], x=vs["x"], bsh=0.0, rateA=9999.0, rateB=0.0)]
    for L in lines:
        k = kv[root(L["bus1"])]
        rows.append(dict(a=root(L["bus1"]), b=root(L["bus2"]), r=L["r"], x=L["x"], bsh=L["b"],
                         rateA=math.sqrt(3) * k * L["normamps"] / 1e3 if L["normamps"] else 9999.0,
                         rateB=math.sqrt(3) * k * L["emergamps"] / 1e3 if L["emergamps"] else 0.0))
    # 2권선 변압기 · 단권 : 엔진 Yprim 의 정상분 2단자 → MATPOWER π (From 쪽 탭 N = |N| e^{jφ}) + 남는 shunt 는 모선 Gs · Bs
    #   |N| = (kV1·t1 / Vb1) ÷ (kV2·t2 / Vb2) (정격 · 탭) · φ · 직렬 y · shunt 는 Yprim 에서 나온다
    gsh = defaultdict(complex)
    for X in [X for X in xfmrs if X["w"] == 3]:
        # 3권선 : 정상분 3단자 Y 를 star 등가(권선 k : 모선 k —탭 N_k— y_k — star)로 맞춘다
        #   |N_k| = kV_k·t_k / Vb_k · φ_k 는 Y_k1 / Y_1k 에서 · y_k 는 비대각 셋에서 · 남는 대각은 모선 shunt
        bs = [root(b) for b in X["buses"]]; Vb = [kv[b] for b in bs]; st = X["star"]
        Yp = np.array([[complex(*X["Y"][i][j]) * Vb[i] * Vb[j] / sbase_mva for j in range(3)] for i in range(3)])
        nm = np.array([X["kvs"][k] * X["taps"][k] / Vb[k] for k in range(3)])
        ph = np.array([0.0] + [np.angle(Yp[k, 0] / Yp[0, k]) / 2 for k in (1, 2)])
        p = {(i, j): -Yp[i, j] * np.exp(-1j * (ph[i] - ph[j])) * nm[i] * nm[j] for i in range(3) for j in range(3) if i != j}
        sq = []
        for k in range(3):
            i, j = [m for m in range(3) if m != k]
            r = np.sqrt(p[(k, i)] * p[(k, j)] / p[(i, j)]); sq.append(r if r.real >= 0 else -r)
        ysum_sq = sum(sq); y = np.array([q * ysum_sq for q in sq]); S = y.sum()
        rec = np.array([[(-y[i] * y[j] / S * np.exp(1j * (ph[i] - ph[j])) / (nm[i] * nm[j])) if i != j else 0 for j in range(3)] for i in range(3)])
        off = max(abs(rec[i, j] - Yp[i, j]) for i in range(3) for j in range(3) if i != j) / max(abs(Yp[0, 1]), 1e-30)
        if off > 1e-6: warn.append(f"{X['cls']}.{X['name']} — star 맞춤 비대각 오차 {off:.1e}")
        for k in range(3):
            sh = Yp[k, k] - (y[k] - y[k] ** 2 / S) / nm[k] ** 2; gsh[bs[k]] += sh
            if abs(sh) > 1e-6 * abs(y[k]) and not (X["noload"] or X["imag"]):
                warn.append(f"{X['cls']}.{X['name']} — 권선 {k + 1} 에 shunt {abs(sh):.2e} pu 가 남음 (확인 필요)")
            z = 1 / y[k]; zb = min(Vb[k], kv[st]) ** 2 / sbase_mva
            rows.append(dict(a=bs[k], b=st, r=z.real * zb, x=z.imag * zb, bsh=0.0, tap=nm[k], shift=np.degrees(ph[k]), tr=1,
                             rateA=X["kvas"][k] / 1e3 if X["kvas"][k] else 9999.0, rateB=0.0))
        warn.append(f"{X['cls']}.{X['name']} — 3권선 → 보조 모선 {num[st]} + 2권선 셋 (위상 {', '.join(f'{np.degrees(v):+.1f}°' for v in ph)})")
    for X in [X for X in xfmrs if X["w"] == 2]:
        a_, b_ = root(X["bus1"]), root(X["bus2"]); Vb1, Vb2 = kv[a_], kv[b_]
        (kv1, kv2), (t1, t2) = X["kvs"][:2], X["taps"][:2]
        nmag = (kv1 * t1 / Vb1) / (kv2 * t2 / Vb2)
        Ys_ = [[complex(*X["Y"][i][j]) for j in range(2)] for i in range(2)]
        Vb = (Vb1, Vb2)
        yp = [[Ys_[i][j] * Vb[i] * Vb[j] / sbase_mva for j in range(2)] for i in range(2)]
        phi = np.angle(yp[0][1] / yp[1][0]) / 2
        N = nmag * np.exp(1j * phi); ys = -yp[1][0] * N
        resid = abs(yp[0][1] + ys / np.conj(N)) / abs(ys)
        sh_t, sh_f = yp[1][1] - ys, yp[0][0] - ys / nmag ** 2
        if resid > 1e-6: warn.append(f"{X['cls']}.{X['name']} — π 꼴 맞춤 오차 {resid:.1e} (탭 · 위상 확인 필요)")
        if (abs(sh_t) + abs(sh_f)) > 1e-6 * abs(ys) and not (X["noload"] or X["imag"]):
            warn.append(f"{X['cls']}.{X['name']} — 철손 · 자화가 없는데 shunt {abs(sh_f):.2e} · {abs(sh_t):.2e} pu 가 남음 (탭비 식 확인 필요)")
        gsh[a_] += sh_f; gsh[b_] += sh_t
        z = 1 / ys; zb = min(Vb1, Vb2) ** 2 / sbase_mva
        rows.append(dict(a=a_, b=b_, r=z.real * zb, x=z.imag * zb, bsh=0.0, tap=nmag, shift=np.degrees(phi), tr=1,
                         rateA=X["normhkva"] / 1e3 if X["normhkva"] else 9999.0, rateB=X["emerghkva"] / 1e3 if X["emerghkva"] else 0.0))
        if abs(phi) > 1e-9: warn.append(f"{X['cls']}.{X['name']} — 위상차 {np.degrees(phi):+.2f}° 를 Phase shift 칸에")
    # Capacitor · Reactor : 정상분 y [S] → pu · shunt 는 모선 Gs · Bs · 직렬은 선로 줄 (y_s = −Y12) + 남는 shunt 는 양쪽 모선
    for X in shunts:
        b = root(X["buses"][0]); gsh[b] += complex(*X["Y"][0][0]) * kv[b] ** 2 / sbase_mva
    for X in series:
        a_, b_ = root(X["buses"][0]), root(X["buses"][1]); Y = [[complex(*X["Y"][i][j]) for j in range(2)] for i in range(2)]
        ys = -Y[0][1]; gsh[a_] += (Y[0][0] + Y[0][1]) * kv[a_] ** 2 / sbase_mva; gsh[b_] += (Y[1][1] + Y[1][0]) * kv[b_] ** 2 / sbase_mva
        if abs(kv[a_] - kv[b_]) > 1e-9: raise ValueError(f"{X['cls']}.{X['name']} — 양쪽 기준 전압이 다르다 ({kv[a_]:g} · {kv[b_]:g} kV) · 막음")
        z = 1 / ys; k = kv[a_]
        rows.append(dict(a=a_, b=b_, r=z.real, x=z.imag, bsh=0.0,
                         rateA=math.sqrt(3) * k * X["normamps"] / 1e3 if X["normamps"] else 9999.0,
                         rateB=math.sqrt(3) * k * X["emergamps"] / 1e3 if X["emergamps"] else 0.0))
    for i, n in enumerate(names):
        if n in gsh and abs(gsh[n]) > 1e-12:
            Bus[i, 1] += gsh[n].real * sbase_mva; Bus[i, 2] += gsh[n].imag * sbase_mva
    Line = np.zeros((len(rows), 13))
    for i, w in enumerate(rows):
        Line[i, :6] = [i + 1, num[w["a"]], num[w["b"]], w["r"], w["x"], w["bsh"]]
        Line[i, 6] = w.get("tap", 0.0); Line[i, 7] = w.get("shift", 0.0)
        Line[i, 8] = w["rateA"]; Line[i, 9] = w["rateB"]; Line[i, 11] = w.get("tr", 0); Line[i, 12] = 1.0
    # 초기 각 : 모두 0° 로 시작하면 위상 변위(Δ 3차 −30° 등) 뒤 모선에서 뉴턴법이 발산한다(T7a ~ c · 12-01)
    #   → 전원에서 가지를 따라가며 θ_To = θ_From − φ (From 쪽 탭 N = |N| e^{jφ})
    ang, adj = {THEV: vs["angle"]}, defaultdict(list)
    for w in rows:
        s_ = w.get("shift", 0.0); adj[w["a"]].append((w["b"], -s_)); adj[w["b"]].append((w["a"], s_))
    todo = [THEV]
    while todo:
        u = todo.pop()
        for v, d in adj[u]:
            if v not in ang: ang[v] = ang[u] + d; todo.append(v)
    for i, n in enumerate(names): Bus[i, 12] = ang.get(n, 0.0)
    Gen = [[num[THEV], 1, 3, 0, 0, 0, 0, v0, 1, sbase_mva, 1e-6, 0, 0, 0, 0]]
    neg = []
    for P in pvs:                                      # 출력 = 엔진 최종 kW · kvar (효율 · 온도 · %Pmpp · kvar 한계 · kVA 한계 · cut-out 반영 · 12-01)
        el = f"{P['cls']}.{P['name']}"
        if P["model"] == 2 or el in bands:            # 2 = 정어드미턴스 · 범위 밖 = 그 구간 → 음의 부하 ZIP (배수 없음)
            neg.append({"name": f"({el})", "bus": P["bus"], "kv": P["kv"], "kw": -P["kw"], "kvar": -P["kvar"], "model": 0, "status": 1,
                        "loadmult": 1.0, "zip": ((1, 0, 0), (1, 0, 0)) if P["model"] == 2 else band_zip(P, bands[el])})
            continue
        Gen.append([num[root(P["bus"])], P["type"], 0, 0, 0, P["kw"] * 1e3, P["kvar"] * 1e3, 1.0, 1, P["kva"] / 1e3, 1e-6, 0, 0, P["kva"] * 1e3, 0])
    # 발전기 : model 1 · 4 · 7 = Mode 0 (PQ) · 3 = Mode 2 (PV · Vg = Vpu × kV ÷ 모선 기준) · 2 · 5 = 음의 부하(ZIP)
    #   엔진은 발전기 모선의 V0(부하 ZIP 기준 · PV 전압)를 그 모선 발전기 Vg 의 평균으로 둔다 → 모선마다 한 값으로 맞춤
    nan = float("nan"); vt = {THEV: v0}
    for G in gens:
        b = root(G["bus"])
        if f"Generator.{G['name']}" in bands:            # 범위 밖 → 그 구간의 음의 부하 ZIP (배수 없음)
            neg.append({"name": f"(Generator.{G['name']})", "bus": G["bus"], "kv": G["kv"], "kw": -G["kw"], "kvar": -G["kvar"],
                        "model": 0, "status": 1, "loadmult": 1.0, "zip": band_zip(G, bands[f"Generator.{G['name']}"], gen=True)})
            if G["model"] == 7 and abs(G["kvar"]) > 0:
                warn.append(f"Generator.{G['name']} model 7 전류 제한 — OpenDSS 는 이때 Q 부호를 뒤집는다(kvar {G['kvar']:g} → 흡수) · OpenDSS 와 같게 옮김")
            continue
        if G["model"] == 3:
            vg = G["vpu"] * G["kv"] / kv[b]
            if b in vt and abs(vt[b] - vg) > 1e-9: raise ValueError(f"모선 {b} 에 전압 설정이 다른 PV 발전기가 있다 ({vt[b]:.6g} · {vg:.6g}) · 막음")
            vt[b] = vg
            Gen.append([num[b], 2, 2, 0, 0, G["kw"] * 1e3, G["kvar"] * 1e3, vg, 1, G["kva"] / 1e3, 1e-6,
                        G["maxkvar"] * 1e3, G["minkvar"] * 1e3, nan, nan])
        elif G["model"] in (1, 4, 7):
            Gen.append([num[b], 2, 0, 0, 0, G["kw"] * 1e3, G["kvar"] * 1e3, 1.0, 1, G["kva"] / 1e3, 1e-6, nan, nan, nan, nan])
        else:                                          # 2 정어드미턴스 · 5 Q 정리액턴스 → 음의 부하 (배수 없음)
            neg.append({"name": f"(Generator.{G['name']})", "bus": G["bus"], "kv": G["kv"], "kw": -G["kw"], "kvar": -G["kvar"],
                        "model": 0, "status": 1, "loadmult": 1.0, "zip": ((1, 0, 0), (1, 0, 0)) if G["model"] == 2 else ((0, 0, 1), (1, 0, 0))})
            warn.append(f"Generator.{G['name']} model={G['model']} → 음의 부하 ZIP 항으로 넣음")
    for g in Gen:
        b = next(n for n in names if num[n] == g[0]); g[7] = vt.get(b, 1.0)
        # 엔진은 모선 모드 = 그 모선 발전기 Mode 의 평균(preprocess_AC_gen.m 86) → PV(2) + PQ(0) 이면 1(Droop)로 읽혀 특이 행렬(G10)
        #   → PV 모선의 PQ 행은 Mode 2 + Qmax = Qmin = 그 Q : 모선 합 Q 한계 = PV 발전기 한계 + PQ 의 고정 Q (OpenDSS 와 같은 꼴)
        if b in vt and b != THEV and g[2] == 0:
            g[2] = 2; g[11] = g[12] = g[6]
            warn.append(f"모선 {b} : PV 발전기와 같은 모선의 PQ 발전기 행을 Mode 2 · Q 한계 = 고정 Q 로 바꿈 (엔진 모선 모드 = 평균)")
    for i, n in enumerate(names):
        if n in vt and n != THEV: Bus[i, 11] = vt[n]
    # 부하 : 모선마다 ZIP 하나(V0 = 1) — 부하마다 vn = 부하 kV ÷ 모선 기준 kV 로 환산해 항별로 더함
    #   P(V) = Σ P0 (z (V/vn)² + i (V/vn) + p) = Zs V² + Is V + Ps → P_L0 = Zs + Is + Ps · 계수 = 각 항 ÷ P_L0
    #   배수 : Status Variable 만 LoadMult 를 곱함 · model 6 · 7 은 Q 에 배수 안 곱함(엔진 설명 글)
    acc = defaultdict(lambda: np.zeros(6))
    for D in loads + neg:
        b = root(D["bus"]); vn = D["kv"] / kv[b]; mult = D["loadmult"] if D["status"] == 0 else 1.0
        P0, Q0 = D["kw"] * 1e3 * mult, D["kvar"] * 1e3 * (1.0 if D["model"] in (6, 7) else mult)
        (zp, ip, pp), (zq, iq, pq) = D["zip"]
        acc[b] += [P0 * zp / vn ** 2, P0 * ip / vn, P0 * pp, Q0 * zq / vn ** 2, Q0 * iq / vn, Q0 * pq]
        if abs(vn - 1) > 1e-9: warn.append(f"Load.{D['name']} 정격 {D['kv']:g} kV ≠ 모선 기준 {kv[b]:g} kV → ZIP 항을 전압비로 환산")
        if abs(mult - 1) > 1e-12: warn.append(f"Load.{D['name']} LoadMult {mult:g} 를 곱함")
    PL, QL = {}, {}
    for b, a in acc.items():
        i = names.index(b); V0 = vt.get(b, 1.0)            # 엔진 ZIP 기준 전압 = 그 모선 V0 → Zs V² = Zs V0² (V/V0)²
        for k, (tot, cols) in enumerate(((a[:3], (3, 4, 5)), (a[3:], (6, 7, 8)))):
            tot = tot * np.array([V0 ** 2, V0, 1.0]); s = tot.sum()
            if abs(s) < 1e-9 * max(1.0, abs(tot).sum()):
                if abs(tot).sum() > 1e-6: raise ValueError(f"모선 {b} 부하 ZIP 항 합이 0 (서로 상쇄) — 한 모선 ZIP 하나로 못 옮김 · 막음")
                continue                                    # 이 모선에 그 전력이 없음 → 기본 계수(정전력) 그대로
            Bus[i, list(cols)] = tot / s
            (PL if k == 0 else QL)[num[b]] = s
    # 풀이 뒤 확인할 전압 범위 (속성분류 Load 17 · 18 · Generator 8 · 9) : Vminpu ~ Vmaxpu 는 소자 정격 kV 기준 → 모선 기준 pu 로
    #   부하 model 2 · 발전기 model 2 · 3 은 꺾임 없음 → 뺌. 한 모선에 여럿이면 가장 좁은 범위
    vr = {}                                            # {소자: (모선 번호, 아래 끝, 위 끝)} 모선 기준 pu
    for el, X, use in [(f"Load.{D['name']}", D, D["model"] != 2) for D in loads] + \
                      [(f"Generator.{G['name']}", G, G["model"] not in (2, 3)) for G in gens] + \
                      [(f"{P['cls']}.{P['name']}", P, P["model"] == 1) for P in pvs]:
        if not use: continue
        b = root(X["bus"]); vn = X["kv"] / kv[b]
        nohi = (el.startswith("Gen") and X["model"] == 7) or (X.get("pv") and X["limitcurrent"])   # 전류 제한 = 위 구간 없음
        vr[el] = (num[b], X["vminpu"] * vn, math.inf if nohi else X["vmaxpu"] * vn)
    bids = Bus[:, 0]
    tables = {"Base_dat": UC._mat(Base), "AC_Bus_dat": UC._mat(Bus), "AC_Line_dat": UC._mat(Line),
              "AC_gen_dat": UC._mat(np.array(Gen, float)), "AC_3wtrans_dat": UC._empty_table(33),
              "AC_PLoad_dat": UC._mat(np.column_stack([bids, [PL.get(int(b), 0.0) for b in bids]])),
              "AC_QLoad_dat": UC._mat(np.column_stack([bids, [QL.get(int(b), 0.0) for b in bids]]))}
    case = UC._assemble_ac_case(master.name, tables)
    info = {"모선": nb, "선로": len(lines), "커패시터 · 리액터 (shunt · 직렬)": (len(shunts), len(series)), "변압기": len(xfmrs), "부하": len(loads), "PV": sum(P["cls"] == "PVSystem" for P in pvs), "ESS": sum(P["cls"] == "Storage" for P in pvs),
            "PV · ESS 합 kW · kvar (엔진 최종)": (round(sum(P["kw"] for P in pvs), 6), round(sum(P["kvar"] for P in pvs), 6)), "발전기": len(gens),
            "부하 합 kW": round(sum(D["kw"] for D in loads), 6), "부하 합 kvar": round(sum(D["kvar"] for D in loads), 6),
            "기준 전압 kV": sorted({round(v, 4) for v in kv.values()}),
            "전원 모선": f"{sbus} (Slack = 그 뒤 모선 {num[THEV]} · V0 {v0:.6f} pu)",
            "모선 번호": "이름 그대로(정수)" if allint else "1 부터 새로 붙임", "dropped": dropped, "warn": warn, "전압범위": vr, "구간": dict(bands),
            "제어": len(R.get("controls", [])), "제어 전 → 후": R.get("ctrl_log", [])}
    return case, info, num


def band_of(info: dict, vm: dict) -> dict:
    """풀이 결과 vm = {모선 번호: |V| pu} → 범위 밖 소자의 구간 {소자: 'low' | 'high'}"""
    out = {}
    for el, (b, lo, hi) in info["전압범위"].items():
        if b in vm and vm[b] < lo - 1e-9: out[el] = "low"
        elif b in vm and vm[b] > hi + 1e-9: out[el] = "high"
    return out


def check_vrange(info: dict, vm: dict) -> list[str]:
    """풀이 뒤 확인 : 넣은 구간(info['구간'])과 결과 전압의 구간이 다른 소자 → 이 결과는 OpenDSS 와 다름 (바깥 되풀이를 더 돌려야 함)"""
    now, put = band_of(info, vm), info["구간"]
    return [f"{el} 모선 {info['전압범위'][el][0]} |V| {vm[info['전압범위'][el][0]]:.4f} pu — 넣은 구간 {put.get(el, '안')} · 결과 구간 {now.get(el, '안')} : "
            "다시 변환해야 OpenDSS 와 같음" for el in sorted(set(now) | set(put)) if now.get(el) != put.get(el)]

def main(argv):
    master, out = Path(argv[1]).resolve(), Path(argv[2]).resolve()
    vb = next((a.split("=")[1].split(",") for a in argv[3:] if a.startswith("--vb=")), None)
    case, info, num = dss_to_case(master, vb)
    out.parent.mkdir(parents=True, exist_ok=True)
    saved = write_v2.write_case(case, out)
    log = [f"입력 : {master}", f"출력 : {saved}", "읽은 길 : OpenDSS 엔진(dss_python)에게 최종 값을 물어 읽음 (v2)", ""]
    log += [f"{k} : {v}" for k, v in info.items() if k not in ("dropped", "warn", "전압범위", "구간", "제어 전 → 후")]
    if info["제어 전 → 후"]: log += ["", "제어가 바꾼 운전 상태 (제어 전 → OpenDSS 가 제어까지 푼 뒤 · 뒤 값을 옮김)"] + [f"  - {x}" for x in info["제어 전 → 후"]]
    log += [f"범위 밖 구간 (OpenDSS 전압으로 정함) : {len(info['구간'])}개 / 확인할 소자 {len(info['전압범위'])}개"] + [f"  - {k} : {v}" for k, v in info["구간"].items()]
    log += ["", "옮기지 않은 것"] + ([f"  - {d}" for d in info["dropped"]] or ["  - 없음"])
    log += ["", "주의"] + ([f"  - {w}" for w in info["warn"]] or ["  - 없음"])
    if any(not n.isdigit() for n in num if n != THEV):
        log += ["", "모선 이름 → 번호"] + [f"  {n} → {k}" for n, k in num.items()]
    out.with_name(out.stem + "_옮김기록.txt").write_text("\n".join(log), encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main(sys.argv)
