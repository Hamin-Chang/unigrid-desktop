# -*- coding: utf-8 -*-
"""PSS/E 2단자 DC → LCC 링크 · 다단자 DC → LCC · VSC DC 선로 → IC (2026-12-11). 계산은 안 하고 옮긴 값만 본다.

    python tests/test_psse_lcc.py

값 = PSS/E 33판 IEEE 300 예제의 2단자 DC 한 회선(인버터 쪽 100 MW) · MATPOWER t_psse_case3 의 첫 회선(정류기 쪽 1490.65 MW).
"""
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
import unigrid_convert as U                        # noqa: E402
from load_case import ACDCCase, check_lcc          # noqa: E402

L = U._parse_line


def near(a, b, tol=1e-9):
    assert abs(a - b) <= tol * max(abs(b), 1.0), (a, b)


# ① SETVL < 0 = 인버터 쪽 전력 100 MW · RCOMP 0 → 인버터 전압 460 kV · I = 100/460 kA
a = U._psse_lcc(L("'1  ', 1, 6.2, -100.0, 460.0, 300.0, 0.0, 0.1, I, 0.0, 0, 0.0"),
                L("119, 4, 20.0, 15.0, 0.0, 6.8, 115.0, 0.7478, 0.99365, 1.5, 0.51, 0.00625, 0, 0, 0, 1, 0.0"),
                L("120, 4, 18.0, 20.0, 0.0, 6.8, 115.0, 0.7478, 0.935, 1.5, 0.51, 0.00625, 0, 0, 0, 1, 0.0"),
                {119: 115.0, 120: 115.0})
cur = 100 / 460
near(a["cur"], cur); near(a["vi"], 460); near(a["p"], 100 + 6.2 * cur ** 2); near(a["im"], 0.1 * cur)
near(a["rec"]["t"], 0.7478 / 0.99365); near(a["inv"]["t"], 0.7478 / 0.935)
assert (a["rec"]["ang"], a["inv"]["ang"], a["rec"]["nb"], a["cc"]) == (15, 20, 4, False)

# ② SETVL > 0 = 정류기 쪽 전력 · RCOMP 3.942 → 인버터 전압 = 525 − 3.942·I · XCAP 은 X_c 에서 뺀다 · 큰따옴표 이름
b = U._psse_lcc(L('"1   ",1, 7.8543, 1490.65, 525.00, 400.00, 3.9420, 0.15560,\'I\', 0.00, 20, 1.0'),
                L("301, 2,13.0, 7.5, 0.0111, 3.88, 500.0,0.44,1.06275,1.1,0.9,0.00525, 0, 0, 0,'1 ', 2.0034"),
                L("3021, 2,21.0,18.5, 0.0, 3.047, 230.0,0.95652,1.075,1.1,0.8,0.00625, 0, 152, 3021,'T4', 2.0"),
                {301: 500.0, 3021: 230.0})
near((b["vi"] + 7.8543 * b["cur"]) * b["cur"], 1490.65); near(b["p"], 1490.65)
near(b["vi"], 525 - 3.942 * b["cur"]); near(b["rec"]["xc"], 3.88 - 2.0034); near(b["inv"]["xc"], 3.047 - 2.0)

# ③ 전류 일정(MDC 2) · 값이 모자란 파일(XC = 0)은 LCC 로 안 바꾼다
c = U._psse_lcc(L("'1', 2, 8.0, 1800.0, 500.0, 0, 0, 0.1, I, 0, 20, 1"), L("1, 2, 20, 5, 0, 3.9, 500, 0.44, 1.0, 1, 1, 1, 0, 0, 0, '1', 0.0"),
                L("2, 2, 20, 18, 0, 3.0, 230, 0.95, 1.0, 1, 1, 1, 0, 0, 0, '1', 0.0"), {1: 500.0, 2: 230.0})
assert c["cc"] and c["cur"] == 1.8 and c["vi"] == 500
assert U._psse_lcc(L("'D', 1, 0.0, 4, 500, 0, 0, 0, I, 0, 20, 1"), L("3, 1, 25, 15, 0, 0, 345, 1, 1, 1.5, 0.51, 0.1, 0, 0, 0, '1', 0"),
                   L("4, 1, 25, 15, 0, 0, 345, 1, 1, 1.5, 0.51, 0.1, 0, 0, 0, '1', 0"), {3: 345.0, 4: 345.0}) is None

# ④ 케이스에 얹기 — 링크 둘이면 DC 버스 넷 · 선로 둘 · LCC 넷, 빈칸 검사도 통과
case = ACDCCase("t", 1.0, {k: pd.DataFrame() if k not in U._EMPTY_DC_COLS else U._empty_table(U._EMPTY_DC_COLS[k]) for k in U.TABLE_ORDER})
U._add_dc(case, [a, c])
t = case.tables["LCC_dat"].to_numpy()
assert case.mode == 0 and len(case.tables["DC_Bus_dat"]) == 4 and len(case.tables["DC_Line_dat"]) == 2 and t.shape == (4, 33)
assert t[:, 1].tolist() == [1, 1, 2, 2] and t[:, 2].tolist() == [0, 1, 0, 1] and t[:, 6].tolist() == [1, 3, 0, 3]
check_lcc(case.tables["LCC_dat"], case.mode)
# ⑤ 다단자 DC — 정류기 100 MW 하나 · 전압을 맡은 인버터(400 kV) 하나 · 전력 인버터(−40 MW) 하나, DC 선로 10 Ω 둘
net = U._psse_mtdc([
    "'M', 3, 3, 2, 1, 12, 0.0, 0", "11, 4, 20, 8, 0, 10, 500, 0.4, 1.0, 1, 1, 1, 100.0, 1, 0, 1",
    "12, 4, 20, 18, 0, 10, 500, 0.4, 1.0, 1, 1, 1, 400.0, 1, 0, 1", "13, 4, 20, 17, 0, 10, 500, 0.4, 1.0, 1, 1, 1, -40.0, 1, 0, 1",
    "1, 11, 1, 1, 'A', 0, 0, 1", "2, 12, 1, 1, 'B', 0, 0, 1", "3, 13, 1, 1, 'C', 0, 0, 1", "1, 2, '1', 10.0, 0", "2, 3, '1', 10.0, 0"],
    {11: 500.0, 12: 500.0, 13: 500.0}, "t")
m = net[0]
assert [(x["role"], x["mode"], x["dc"]) for x in m["lcc"]] == [(0, 1, 0), (1, 3, 1), (1, 0, 2)] and m["inv_p"] == [13]
near(m["lcc"][0]["p"], 100); near(m["lcc"][1]["v"], 400)
i3 = m["lcc"][2]["i"]; near((400 - 10 * i3) * i3, 40, 1e-6)         # 전력 인버터의 전류 지령 = 그 버스 전압에서 40 MW

# ⑥ VSC DC 선로 — 11번 100 MW 를 AC 로 내보냄(역률 0.8) · 12번 DC 전압 200 kV + AC 전압 1.02
v = U._psse_vsc(L("'V', 1, 0.5"), L("11, 2, 2, 100.0, 0.8, 50.0, 0.1, 10.0, 200, 1200, 1, 1, 1, 0, 100"),
                L("12, 1, 1, 200.0, 1.02, 60.0, 0.2, 10.0, 200, 1200, 1, 1, 1, 0, 100"), {11: 500.0, 12: 230.0}, "t")
e1, e2 = v["ends"]
near(e1["p"], 100); near(e1["q"], 75); near(e1["loss"], 0.1); near(e2["loss"], 0.16)      # 손실 = (A + B · 500 A) kW
assert (e1["ac"], e1["dc"], e2["ac"], e2["dc"], e2["vac"], v["vbase"]) == (0, 0, 2, 2, 1.02, 200)
case.tables["AC_Bus_dat"] = pd.DataFrame([[12] + [0.0] * 4 + [1.0, 0, 0, 1, 0, 0, 1.0, 0, 230e3, .9, 1.1, 1]])
U._add_dc(case, [a], net, [v], {11: 500.0, 12: 230.0})
ic = case.tables["IC_dat"].to_numpy()
assert ic[:, :2].tolist() == [[11, 6], [12, 7]] and ic[0, 7] == -100e6 and len(case.tables["DC_Bus_dat"]) == 7   # DC 버스 번호는 이어 붙인다
assert len(case.tables["LCC_dat"]) == 5 and case.tables["AC_Bus_dat"].iloc[0, 11] == 1.02
check_lcc(case.tables["LCC_dat"], case.mode)
assert U._psse_vsc(L("'V', 0, 0.5"), L("11, 2, 2, 100"), L("12, 1, 1, 200"), {}, "t") is None     # 멈춘 선로
print("✅ 전부 통과")
