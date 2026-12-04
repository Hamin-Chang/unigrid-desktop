# -*- coding: utf-8 -*-
"""MATPOWER 표 뒤 코드가 MATPOWER 처럼 계산되나 (2026-12-04 · test_case_guard.py 를 갈음).

  case33bw.m 은 부하를 kW, 선로를 Ω 로 적고 표 뒤 코드로 MW · pu 로 바꾼다.
  예전 변환기는 그 줄을 안 돌려 부하 1000배 · 임피던스 16배가 됐고, 그래서 막아 두었다.
  이제 `mp_eval` 이 그 줄을 계산한다.

      python tests/test_matpower_postcode.py
"""
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
from load_case import load_case                     # noqa: E402

MP = Path("/Users/hamin/Desktop/GML/01_핵심_연구프로젝트/ACDC/01_Unigrid/matpower8.0/data")
if not MP.is_dir():
    print(f"  ⏭  MATPOWER 자료 폴더가 없어 건너뛴다 ({MP})")
    sys.exit(0)

c = load_case(str(MP / "case33bw.m"))
P = c.tables["AC_PLoad_dat"].to_numpy(float)[:, 1].sum() / 1e6
assert abs(P - 3.715) < 1e-9, P                      # MATPOWER case33bw 총부하 3.715 MW
R = c.tables["AC_Line_dat"].to_numpy(float)[0, 3]
assert abs(R - 0.0922) < 1e-9, R                     # 표의 첫 선로 0.0922 Ω 그대로 (UNIGRID 선로 칸은 Ω)

c = load_case(str(MP / "case533mt_hi.m"))
assert abs(c.tables["Base_dat"].to_numpy(float)[0, 0] - 50 / 3) < 1e-12   # baseMVA = 50/3

c = load_case(str(MP / "case14.m"))
assert c.tables["AC_Bus_dat"].shape[0] == 14

# mpc.dcline → 양 끝 발전기 (MATPOWER toggle_dcline 과 같게 · 12-04) — 켜진 3회선 × 2 대 · to 쪽 P = PF − 손실
g = load_case(str(MP.parent / "lib/t/t_case9_dcline.m")).tables["AC_gen_dat"].to_numpy(float)
assert g.shape[0] == 3 + 6, g.shape
import numpy as np                                   # 파일의 PT 칸은 MATPOWER 도 안 쓴다 (ext2int 가 다시 셈)
assert np.allclose(g[3:, 5] / 1e6, [-10, -2, -10, 8.9, 2, 9.5]), g[3:, 5]
assert (g[3:, 11] == 1e12).all() and set(g[3:, 2]) <= {2, 3}

with tempfile.NamedTemporaryFile("w", suffix=".m", delete=False) as f:
    f.write("function mpc = x\nmpc.baseMVA = 100;\nmpc.bus = [1 3 0 0 0 0 1 1 0 10 1 1.1 0.9];\n"
            "mpc.gen = [1 0 0 9 -9 1 100 1 9 0];\nmpc.branch = [1 1 0.1 0.1 0 0 0 0 0 0 1 -360 360];\n"
            "system('echo hi');\n")
try:
    load_case(f.name)
    raise AssertionError("system(...) 줄이 막히지 않았다")
except ValueError as exc:
    assert "읽지 못했다" in str(exc)
print("✅ 전부 통과")
