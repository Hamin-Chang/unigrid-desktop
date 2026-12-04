# -*- coding: utf-8 -*-
"""PSS/E 2권선 변압기 탭 = MATPOWER psse_convert_xfmr.m 72 ~ 74행 (2026-12-04).

  예전엔 WINDV2(4번째 줄)를 안 읽어 탭 = WINDV1 이었다 (KPG193 raw 192대가 1.0094 대신 1.10).
      python tests/test_psse_tap.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from unigrid_convert import _psse_transformers   # noqa: E402

def tap(cw, w1, n1, w2, n2, kf=345.0, kt=154.0):
    rec = [f"1, 2, 0,'1',{cw},1,1,0,0,2,'T',1", "0.0, 0.1, 100", f"{w1}, {n1}, 0, 100, 100, 100", f"{w2}, {n2}"]
    return _psse_transformers(rec, 100.0, {1.0, 2.0}, {1.0: kf, 2.0: kt})[0][0, 9]

assert abs(tap(1, 1.1, 345, 1.08971, 154) - 1.1 / 1.08971) < 1e-12          # KPG193 raw 1–14
assert abs(tap(2, 336.375, 345, 154, 154) - 0.975) < 1e-12                   # kV : (W1/W2)·(kt/kf)
assert abs(tap(2, 475, 500, 230, 230, 500, 230) - 0.95) < 1e-12              # 3w_unigrid_easy 152–153 (그대로)
assert abs(tap(3, 0.95, 330, 1.02, 150) - 0.95 / 1.02 * 154 / 345 * 330 / 150) < 1e-12
assert abs(tap(3, 0.95, 0, 1.0, 0) - 0.95) < 1e-12                           # NOMV = 0 → 버스 기준 kV
print("✅ 전부 통과")
