# -*- coding: utf-8 -*-
"""ACDC LCC Data 시트 (22열) — 저장했다 다시 열어도 같은가 · 빈칸을 막나. 계산은 안 한다.

    python tests/test_lcc_sheet.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
import format_v2 as F                              # noqa: E402
import read_v2                                     # noqa: E402
from load_case import check_lcc, load_case         # noqa: E402
from write_v2 import write_case                    # noqa: E402

N = np.nan
#      LCC Link Role AC DC St Md  I    P    V    Im  B  Xc    T
REC = [1, 1, 0, 1, 1, 1, 0, 0.4, N, N, N, 4, 31.4, 0.48, N, N, N, 5, N] + [N] * 11
INV = [2, 1, 1, 2, 2, 1, 0, N, N, N, 0.06, 4, 31.4, 0.45, N, N, N, N, 18.0] + [N] * 11


def row(base, **kw):
    r = list(base)
    for k, v in kw.items():
        r[int(k[1:]) - 1] = v                      # c8=… → 8열(1부터)
    return r


def refused(*rows):
    try:
        check_lcc(pd.DataFrame(rows))
    except ValueError as exc:
        return str(exc)
    return ""


sheet = F.BY_NAME["ACDC LCC Data"]
assert len(sheet.cols) == 22 and len({c.v1_col for c in sheet.cols}) == 22

# 저장 → 다시 열기
case = load_case(REPO / "cases/ACDC_CIGRE_MVACMVDCLVDC.xlsx")
full = np.array([row(REC, c28=0.5), row(INV, c7=4, c8=0.4, c10=500, c29=0.01, c30=0.02)])
case.tables["LCC_dat"] = pd.DataFrame(full)
out = write_case(case, Path(tempfile.mkdtemp()) / "lcc.xlsx")
back = load_case(out).tables["LCC_dat"].to_numpy()
assert back.shape == (2, 30), back.shape
assert np.array_equal(back, full, equal_nan=True)

# 변환 손실을 적으면 33열까지 넘어간다 (비우면 위처럼 30열 그대로)
full = np.hstack([full, [[0.5, 1, 2], [N, N, N]]])
case.tables["LCC_dat"] = pd.DataFrame(full)
back = load_case(write_case(case, out.with_name("loss.xlsx"))).tables["LCC_dat"].to_numpy()
assert np.array_equal(back, full, equal_nan=True), back.shape

# LCC 가 없는 계통은 그대로 열린다
load_case(REPO / "cases/ACDC_CIGRE_MVACMVDCLVDC.xlsx")
case.tables["LCC_dat"] = pd.DataFrame()
t = load_case(write_case(case, out.with_name("none.xlsx"))).tables["LCC_dat"].to_numpy()
assert np.isnan(t).all()

# 빈칸
assert refused(REC, INV) == ""
assert "I set-point" in refused(row(REC, c8=N), INV)
assert "P set-point" in refused(row(REC, c7=1), INV)
assert "Current margin" in refused(REC, row(INV, c11=N))
assert "V_DC reference" in refused(REC, row(INV, c7=3))
assert "Droop m" in refused(REC, row(INV, c7=4, c8=0.4, c10=500))
assert "T (valve/AC)" in refused(row(REC, c14=N), INV)
assert "alpha_min" in refused(row(REC, c18=N), INV)
assert "gamma_min" in refused(REC, row(INV, c19=N))
assert "Status" in refused(row(REC, c6=N), INV)
assert "Control Mode 2" in refused(REC, row(INV, c7=2))
assert refused(row(REC, c6=0, c8=N), row(INV, c6=0)) == ""    # 꺼진 LCC 는 안 본다
assert "링크 1" in refused(row(REC, c6=0), INV)              # 링크 한쪽만 껐다
solo = row(INV, c2=N, c11=N)
assert "I set-point" in refused(solo)                        # 링크가 아닌 인버터 CC
assert refused(row(solo, c8=0.1)) == ""
assert refused(row(solo, c7=3, c10=300)) == ""               # CV 는 출발 전류가 없어도 된다
try:
    check_lcc(pd.DataFrame([REC, INV]), 1.0)             # AC 전용 계통
    raise SystemExit("Mode 1 을 안 막는다")
except ValueError:
    pass
# 상태 이름 — 소호각이 최솟값인 beta 만 CEA 로 (두 시각 : 최솟값 · 최솟값보다 큼)
import app_engine                                 # noqa: E402
cube = np.zeros((2, 13, 2))
cube[:, 5, :] = [[1, 1], [6, 6]]
cube[1, 9, :] = [18.0000001, 18.5]
app_engine._lcc_beta_to_cea(cube, np.array([REC, INV]))
assert cube[:, 5, :].tolist() == [[1, 1], [5, 6]], cube[:, 5, :]
# 설비 한계 — CC 인버터의 CEA 는 안 세고, CV 인버터의 CEA · 정류기 CIA · 경고는 센다
from types import SimpleNamespace                 # noqa: E402
import checks                                     # noqa: E402


def limits(table, states, warns=(0, 0)):
    c = np.zeros((2, 13, 1))
    c[:, 0, 0], c[:, 2, 0], c[:, 5, 0], c[:, 6, 0] = [1, 2], [0, 1], states, warns
    sol = SimpleNamespace(LCC=c, case_tables={"LCC_dat": np.array(table)}, at=lambda w, t: c[:, :, t],
                          cols=lambda w: app_engine.COLUMNS["LCC"][13])
    return [r[1] for r in checks.lcc_limit_rows(sol, 0)]


assert limits([REC, INV], [1, 5]) == []
assert limits([REC, row(INV, c7=3, c10=500)], [1, 5]) == ["소호각 최솟값(CEA) 도달"]
assert limits([REC, INV], [2, 7]) == ["점호각 최솟값(CIA) 도달", "최소 전류 도달"]
assert limits([REC, INV], [1, 1], (0, 2)) == ["⚠️ 전류가 최솟값보다 작음"]
print("✅ 전부 통과")
