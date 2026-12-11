"""load_acdc_case.py — AC/DC 하이브리드 계통 Excel을 수정 가능한 table(case)로 로딩.

MATLAB의 load_ACDC_data.m와 동일한 의미로 13개 시트를 numeric matrix로 읽는다.
사용자는 이 case의 table을 수정한 뒤 run_acdc(case)로 반복 계산할 수 있다.

    from load_acdc_case import load_acdc_case
    from run_acdc import run_acdc
    case = load_acdc_case("grids/ACDC_matacdc_case24_ieee_rts1996_3zones.xlsx")
    case.AC_PLoad_dat["Time_1"] *= 1.01     # 부하 파라미터 수정
    result = run_acdc(case)

주의: 각 시트의 numeric matrix는 MATLAB load_ACDC_data 출력과 1:1 대응해야 한다.
배포 전 반드시 MATLAB 결과와 대조 검증할 것(가이드 문서 참조).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


# runpfACDC_py.m 인자 순서와 동일 (= load_ACDC_data 출력 순서)
TABLE_ORDER = (
    "Base_dat",
    "AC_Bus_dat",
    "AC_Line_dat",
    "AC_gen_dat",
    "AC_3wtrans_dat",
    "DC_Bus_dat",
    "DC_Line_dat",
    "DC_gen_dat",
    "IC_dat",
    "DCDC_Conv_dat",
    "AC_PLoad_dat",
    "AC_QLoad_dat",
    "DC_PLoad_dat",
)

# 내부 키 → Excel 시트 이름
SHEET_MAP = {
    "Base_dat": "Sbase,frequency",
    "AC_Bus_dat": "AC Bus Data",
    "AC_Line_dat": "AC Line Data",
    "AC_gen_dat": "AC Gen Data",
    "AC_3wtrans_dat": "AC 3w Transformer Data",
    "DC_Bus_dat": "DC Bus Data",
    "DC_Line_dat": "DC Line Data",
    "DC_gen_dat": "DC Gen Data",
    "IC_dat": "ACDC IC Data",
    "DCDC_Conv_dat": "MVDC LVDC Converter Data",
    "AC_PLoad_dat": "AC P Consume Data",
    "AC_QLoad_dat": "AC Q Consume Data",
    "DC_PLoad_dat": "DC P Consume Data",
}

# 부하 시트: readmatrix 후 첫 행(시간 라벨)을 제거 (load_ACDC_data와 동일)
LOAD_SHEETS = {"AC_PLoad_dat", "AC_QLoad_dat", "DC_PLoad_dat"}

TABLE_NAMES = set(TABLE_ORDER)


@dataclass
class ACDCCase:
    case_name: str
    mode: float
    tables: dict[str, pd.DataFrame]

    def __getattr__(self, name: str) -> Any:
        tables = self.__dict__.get("tables", {})
        if name in tables:
            return tables[name]
        raise AttributeError(f"{type(self).__name__} has no attribute {name!r}")

    def __setattr__(self, name: str, value: Any) -> None:
        if name in TABLE_NAMES:
            self.tables[name] = value
            return
        super().__setattr__(name, value)

    def copy(self) -> "ACDCCase":
        return ACDCCase(
            case_name=self.case_name,
            mode=self.mode,
            tables={k: v.copy(deep=True) for k, v in self.tables.items()},
        )


def _looks_v2(sheet_names: set[str]) -> bool:
    """새 서식(v2) 파일인가.

    가리는 표시는 **시트 이름**이다 — v2 는 `Sbase,frequency` 를 `Base` 로 바꾸고
    `읽어보기` 시트를 둔다. 열 머리글이 아니라 시트로 가리는 이유:
    파일을 열자마자, 표를 하나도 읽기 전에 알 수 있어야 하기 때문이다.

    🚨 두 서식은 **값의 단위가 다르다**(v1 은 W, v2 는 MW). 잘못 가리면
    백만 배 어긋난 계통이 조용히 만들어진다 — 그래서 헷갈릴 수 없는 표시를 쓴다.
    """
    return "Base" in sheet_names or "읽어보기" in sheet_names


def _load_v2(path: Path, sheet_names: set[str]) -> ACDCCase:
    """새 서식 파일을 읽는다. 값은 **엔진이 아는 자리·단위**로 되돌아온다."""
    import read_v2                                     # 늦게 부른다 (서로 부르는 꼴 방지)

    tables: dict[str, pd.DataFrame] = {}
    for key, arr in read_v2.read_tables(path).items():
        frame = pd.DataFrame(arr)
        if key in LOAD_SHEETS and not frame.empty:
            frame = _name_load_columns(frame)
        tables[key] = frame
    for key in TABLE_ORDER:                            # 빠진 것이 없게
        tables.setdefault(key, pd.DataFrame())
    return ACDCCase(case_name=path.name, mode=read_v2.read_mode(path), tables=tables)


def load_acdc_case(excel_path: str | Path) -> ACDCCase:
    path = Path(excel_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Excel 파일을 찾을 수 없습니다: {path}")

    available = set(pd.ExcelFile(path).sheet_names)
    if _looks_v2(available):
        return _load_v2(path, available)

    if "ACDC LCC Data" in available:
        raise ValueError("ACDC LCC Data 시트는 새 서식(v2) 파일에서만 읽습니다.")

    mode = _read_mode(path)

    tables: dict[str, pd.DataFrame] = {}
    for key in TABLE_ORDER:
        sheet = SHEET_MAP[key]
        if sheet not in available:
            # 그 모드에 없는 시트(예: DC-only 파일엔 AC Gen/AC 3W 시트가 없음)는
            # 빈 표로 둔다. Mode에 맞는 솔버가 그 계열 테이블을 안 읽으므로 무해하다.
            tables[key] = pd.DataFrame()
            continue
        matrix = _read_numeric_sheet(path, sheet)
        if key in LOAD_SHEETS:
            matrix = _drop_first_row(matrix)            # 시간 라벨 행 제거
            matrix = _name_load_columns(matrix)
        tables[key] = matrix

    return ACDCCase(case_name=path.name, mode=mode, tables=tables)


# .dss 변환이 막히면 오류 글이 이 머리로 시작한다 → 앱이 보고 「변환 실패」 상자(원인은 자세히 보기)를 띄운다 (app.py _convert_fail_box · 2026-12-03)
DSS_FAIL = "OpenDSS 변환 실패\n"


def dss_cause(exc: Exception) -> str:
    """변환기 오류 → 원인 글. 파이썬 오류 이름을 빼고, 걸린 소자(PVSystem.pv1 (…), …)는 한 줄에 하나씩."""
    s = re.sub(r"^OpenDSS 쪽 읽기에서 멈춤 : \w+: ", "", str(exc).strip())
    s = re.sub(r" : (?=[A-Za-z]+\.\S+ \()", " :\n  ", s)
    return re.sub(r", (?=[A-Za-z]+\.\S+ \()", "\n  ", s)


def load_case(path: str | Path) -> ACDCCase:
    """입력 파일 확장자를 보고 알맞은 로더로 ACDCCase를 만든다.

        .xlsx / .xls → UniGrid Excel (load_acdc_case)
        .m           → MATPOWER m-file (unigrid_convert.matpower_to_case, AC-only)
        .raw         → PSS/E raw       (unigrid_convert.psse_to_case, AC-only)
        .dss         → OpenDSS master  (dss_convert.dss_to_case, AC-only · 정상분)

    변환 파서는 순환 import를 피하려고 필요할 때 지연 import한다.

    (2026-12-04) 예전에는 여기서 `case_guard` 가 표 뒤 코드가 있는 .m 을 막았다.
    이제 `matpower_to_case` 가 그 코드를 `mp_eval` 로 계산하므로 막지 않는다.
    """
    ext = Path(path).expanduser().suffix.lower()
    if ext in (".xlsx", ".xls"):
        case = load_acdc_case(path)
    elif ext == ".m":
        from unigrid_convert import matpower_to_case
        case = matpower_to_case(path)
    elif ext == ".raw":
        from unigrid_convert import psse_to_case
        case = psse_to_case(path)
    elif ext == ".dss":
        from dss_convert import dss_to_case
        try:
            case, _info, _num = dss_to_case(Path(path).expanduser().resolve())
        except Exception as exc:
            raise ValueError(DSS_FAIL + dss_cause(exc)) from exc
    else:
        raise ValueError(
            f"지원하지 않는 입력 형식입니다: '{ext}'. .xlsx / .xls / .m / .raw / .dss 만 지원합니다."
        )
    case.tables["DC_Bus_dat"] = dc_bus_8(case.tables.get("DC_Bus_dat", pd.DataFrame()))
    check_lcc(case.tables.get("LCC_dat"), case.mode)
    return case


# LCC 표의 칸(0부터) → 화면 이름. `check_lcc` 가 쓴다.
_LCC_COL = {2: "Role", 3: "From (AC)", 4: "To (DC)", 5: "Status", 6: "Control Mode",
            7: "I set-point", 8: "P set-point", 9: "V_DC reference", 10: "Current margin",
            11: "Bridges", 12: "X_c", 13: "T (valve/AC)", 17: "alpha_min", 18: "gamma_min",
            28: "Droop m"}
_LCC_ALWAYS = (2, 3, 4, 5, 6, 11, 12, 13)
_LCC_BY_MODE = {0: (7,), 1: (8,), 3: (9,), 4: (7, 9, 28)}     # CC · CP · CV · Droop


def check_lcc(frame: pd.DataFrame | None, mode: float = 0.0) -> None:
    """LCC 표에 꼭 있어야 할 칸이 비었으면 어느 LCC 의 무엇인지 말하고 막는다 (2026-12-11).

    엔진은 빈칸을 거의 안 가려서(Droop 과 링크가 아닌 인버터의 CC 만 막는다) NaN 이 그대로
    계산에 들어간다. 짝이 안 맞는 링크 · 없는 모선 번호 · 못 쓰는 모드는 엔진이 막으므로 여기서 안 본다.
    """
    if frame is None or frame.size == 0:
        return
    a = frame.to_numpy(dtype=float)
    a = np.pad(a, ((0, 0), (0, max(0, 30 - a.shape[1]))), constant_values=np.nan)
    a = a[~np.isnan(a).all(axis=1)]                    # 「데이터 없음」 NaN 줄
    if not len(a):
        return
    if np.isnan(a[:, 0]).all():
        raise ValueError("ACDC LCC Data 시트의 열 이름이 앱 서식과 다릅니다 (첫 열은 'LCC #' 입니다).")
    if mode != 0 and (a[:, 5] == 1).any():
        raise ValueError("LCC 는 AC/DC 혼합 계통(Mode 0)에서만 계산합니다.")
    bad = []
    for i, r in enumerate(a, 1):
        if r[5] == 0:                                  # 꺼진 LCC
            continue
        who = f"LCC {r[0]:g}" if np.isfinite(r[0]) else f"LCC 표 {i}번째 줄"
        rec, md = r[2] == 0, r[6]
        link = np.isfinite(r[1]) and r[1] != 0
        if md == 2:
            bad.append(f"{who} : Control Mode 2 는 쓰지 않습니다. 인버터 CC 는 0 으로 적습니다.")
            continue
        need = list(_LCC_ALWAYS) + [17 if rec else 18]
        if np.isfinite(md) and not (link and not rec and md == 0):   # 링크 인버터 CC 는 지령이 없다
            need += _LCC_BY_MODE.get(int(md), ())
        if link and not rec:
            need.append(10)
        miss = [_LCC_COL[c] for c in need if not np.isfinite(r[c])]
        if miss:
            bad.append(f"{who} : 비어 있는 칸 — {', '.join(miss)}")
    on = a[a[:, 5] == 1]
    for k in np.unique(on[np.isfinite(on[:, 1]) & (on[:, 1] != 0), 1]):
        role = sorted(on[on[:, 1] == k, 2])
        if role != [0, 1]:
            bad.append(f"링크 {k:g} : 켜진 정류기 {role.count(0)}대 · 인버터 {role.count(1)}대 — "
                       "한 대씩이어야 합니다. 링크를 끄려면 둘 다 끕니다.")
    if bad:
        raise ValueError("ACDC LCC Data 시트를 확인해 주십시오.\n  " + "\n  ".join(bad))


def dc_bus_8(frame: pd.DataFrame) -> pd.DataFrame:
    """DC Bus Data 를 늘 8열(Bus | Z_p | I_p | P_p | V0 | V_base | VM min | VM max)로 맞춘다.

    앱 2.3 (알고리즘 v17) 부터 DC 부하가 ZIP 이다(`format_v2` DC Bus Data 머리말).
    옛 6열은 2열 `Nominal Current` 가 0 일 때만 바꾼다 — 그때 정전력(0·0·1)과 답이 같다.
    0 이 아니면 8열로는 옮길 수 없어(그 항은 8열에 없다) 조용히 버리지 않고 막는다.
    """
    if frame.size == 0 and frame.shape[1] not in (6, 8):
        return frame                                   # 시트가 없는 계통(AC 전용 등)
    a = frame.to_numpy(dtype=float)
    if a.shape[1] not in (6, 8):
        raise ValueError(f"DC Bus Data 열이 {a.shape[1]}개입니다. 6열(옛) 또는 8열만 읽습니다.")
    blank = np.isnan(a).all(axis=1)                    # 「데이터 없음」 NaN 줄은 그대로 둔다
    if a.shape[1] == 6:
        nom = a[~blank, 1]
        bad = np.isfinite(nom) & (nom != 0)
        if bad.any():
            raise ValueError(
                f"DC Bus Data 의 Nominal Current 가 0 이 아닌 버스가 {int(bad.sum())}곳 있습니다.\n"
                "  앱 2.3 은 DC 부하를 Z_p · I_p · P_p (ZIP 비율) 로 받습니다.\n"
                "  → Nominal Current 열을 지우고 Z_p · I_p · P_p 열을 넣어 주십시오.")
        out = np.full((a.shape[0], 8), np.nan)
        out[:, 0] = a[:, 0]
        out[:, 4:8] = a[:, 2:6]
    else:
        out = a.copy()
    for j, d in ((1, 0.0), (2, 0.0), (3, 1.0)):       # 빈 비율 = 정전력
        out[np.isnan(out[:, j]) & ~blank, j] = d
    return pd.DataFrame(out)


def _read_mode(path: Path) -> float:
    raw = pd.read_excel(path, sheet_name="Mode", header=None)
    numeric = pd.to_numeric(raw.stack(), errors="coerce").dropna()
    if numeric.empty:
        # ACDC Hybrid는 보통 Mode=0. 값이 없으면 0으로 간주.
        return 0.0
    return float(numeric.iloc[0])


def _read_numeric_sheet(path: Path, sheet_name: str) -> pd.DataFrame:
    """MATLAB readmatrix와 동일하게 시트를 numeric body로 읽는다.

    - 텍스트 헤더 행/열은 NaN이 되어 전부-NaN 행/열로 제거됨(readmatrix 동작).
    - 내부의 부분 NaN은 보존.
    """
    raw = pd.read_excel(path, sheet_name=sheet_name, header=None)
    ncols = raw.shape[1]
    numeric = raw.apply(pd.to_numeric, errors="coerce")
    # 텍스트 헤더 행만 제거(전부-NaN 행). 열은 위치 보존을 위해 유지한다
    # (readmatrix는 헤더가 있는 열을 위치 그대로 NaN으로 유지하므로).
    numeric = numeric.dropna(axis=0, how="all")
    if numeric.shape[0] == 0 and ncols > 0:
        # 헤더만 있고 데이터가 없는 시트(예: 컨버터/DC발전기 없는 계통)는
        # MATLAB readmatrix가 1×N NaN 행으로 준다. 컴파일된 전처리기 일부가
        # `any(isnan(...))`로 '데이터 없음'을 감지하므로 그 형태를 맞춘다.
        numeric = pd.DataFrame([[float("nan")] * ncols])
    numeric = numeric.reset_index(drop=True)
    numeric.columns = range(numeric.shape[1])
    # 모든 수치 표를 float로 통일한다. 정수로 읽힌 열(부하·정수 파라미터 등)에
    # 실수를 곱하면(예: case.AC_PLoad_dat *= 1.1) pandas가 dtype 불일치 경고를
    # 내며 향후 에러가 되므로, 처음부터 float64로 둔다(엔진도 MATLAB 전달 시 float).
    return numeric.astype("float64")


def _drop_first_row(matrix: pd.DataFrame) -> pd.DataFrame:
    if matrix.empty:
        return matrix
    return matrix.iloc[1:, :].reset_index(drop=True)


def _name_load_columns(matrix: pd.DataFrame) -> pd.DataFrame:
    if matrix.empty:
        return matrix
    cols = ["Bus"] + [f"Time_{i}" for i in range(1, matrix.shape[1])]
    matrix = matrix.copy()
    matrix.columns = cols
    return matrix


if __name__ == "__main__":
    import sys

    case = load_acdc_case(sys.argv[1] if len(sys.argv) > 1 else "grids/ACDC_matacdc_case24_ieee_rts1996_3zones.xlsx")
    print("case:", case.case_name, "| mode:", case.mode)
    for key in TABLE_ORDER:
        df = case.tables[key]
        print(f"  {key:16s}: {df.shape}")
