"""mp_eval.py — MATPOWER 케이스 파일(.m) 본문을 MATLAB 처럼 차례로 계산한다 (2026-12-04).

왜 있나
    MATPOWER 케이스는 자료 파일이 아니라 함수다. 배전 계통 24개(case33bw · case69 · case141 …)는
    숫자 표 아래에 단위를 바꾸는 코드를 달아 두고, MATPOWER 는 그 줄을 실행한다.
        mpc.bus(:, [PD, QD]) = mpc.bus(:, [PD, QD]) / 1e3;                     kW → MW
        mpc.branch(:, [BR_R BR_X]) = mpc.branch(:, [BR_R BR_X]) / (Vbase^2 / Sbase);   Ω → pu
    예전 변환기는 표만 긁어 그 줄이 안 돌았고, 그래서 `case_guard` 가 이 파일들을 막았다(08-03).
    case533mt 는 표 칸에 `50/3` · `135/sqrt(3)` 같은 식이 있어 숫자로 못 읽었다.

무엇을 하나
    케이스 파일에 나오는 문장 꼴만 계산한다 — 표 정의 · 변수 넣기 · 표의 행 · 열 골라 바꾸기 ·
    idx_bus / idx_brch / idx_gen 열 이름 · if … end · 사칙연산 · 수학 함수 몇 개.
    그 밖의 문장(다른 함수 부르기 · 반복문 · system …)이 나오면 ValueError 로 막는다.
    파일 속 코드를 그대로 실행하지 않는다.

    python src/mp_eval.py      → 자기 점검 (assert)
"""
from __future__ import annotations

import re

import numpy as np

# MATPOWER idx_bus · idx_brch · idx_gen 의 열 번호 (1부터) — MATPOWER 8.0 lib/idx_*.m
_IDX = {
    "idx_bus": "PQ PV REF NONE BUS_I BUS_TYPE PD QD GS BS BUS_AREA VM VA BASE_KV ZONE VMAX VMIN "
               "LAM_P LAM_Q MU_VMAX MU_VMIN",
    "idx_brch": "F_BUS T_BUS BR_R BR_X BR_B RATE_A RATE_B RATE_C TAP SHIFT BR_STATUS PF QF PT QT "
                "MU_SF MU_ST ANGMIN ANGMAX MU_ANGMIN MU_ANGMAX",
    "idx_gen": "GEN_BUS PG QG QMAX QMIN VG MBASE GEN_STATUS PMAX PMIN PC1 PC2 QC1MIN QC1MAX QC2MIN "
               "QC2MAX RAMP_AGC RAMP_10 RAMP_30 RAMP_Q APF MU_PMAX MU_PMIN MU_QMAX MU_QMIN",
}
_IDX_VAL = {"idx_bus": [1, 2, 3, 4] + list(range(1, 18)),       # PQ=1 PV=2 REF=3 NONE=4, 그 뒤 열 번호
            "idx_brch": list(range(1, 22)),
            "idx_gen": list(range(1, 26))}

_FUNCS = {"sin": np.sin, "cos": np.cos, "tan": np.tan, "asin": np.arcsin, "acos": np.arccos,
          "atan": np.arctan, "sqrt": np.sqrt, "abs": np.abs, "exp": np.exp, "log": np.log,
          "log10": np.log10, "isinf": np.isinf, "isnan": np.isnan,
          "find": lambda m: np.flatnonzero(np.ravel(m)).astype(float) + 1}
_CONST = {"Inf": np.inf, "inf": np.inf, "NaN": np.nan, "nan": np.nan, "pi": np.pi,
          "true": 1.0, "false": 0.0}


def _strip_comment(line: str) -> str:
    q = False
    for i, c in enumerate(line):
        if c == "'":
            q = not q
        elif c == "%" and not q:
            return line[:i]
    return line


def _statements(text: str) -> list[str]:
    """본문 → 문장 목록. 주석을 떼고 `...` 를 잇고, 괄호 밖의 ; · 줄바꿈에서 자른다."""
    lines = [_strip_comment(l) for l in text.splitlines()]
    s = ""
    for l in lines:
        s += (l.rstrip()[:-3] + " ") if l.rstrip().endswith("...") else (l + "\n")
    out, cur, depth, q = [], "", 0, False
    for c in s:
        if c == "'":
            q = not q
        if not q:
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif c in ";\n" and depth == 0:
                if cur.strip():
                    out.append(cur.strip())
                cur = ""
                continue
        cur += c
    if cur.strip():
        out.append(cur.strip())
    return out


# ---------------- 식 계산 ----------------
_TOK = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)"
                  r"|(\.\*|\./|\.\^|==|~=|<=|>=|&&|\|\||[-+*/^()\[\],:<>&|~]))")


class _P:
    """작은 식 계산기 (Pratt). 값은 float 또는 numpy 배열."""

    def __init__(self, src: str, env: dict):
        self.env, self.src = env, src
        self.t, pos = [], 0
        while pos < len(src):
            if src[pos:].strip() == "":
                break
            m = _TOK.match(src, pos)
            if not m or m.end() == pos:
                raise ValueError(f"읽지 못한 글자 : {src[pos:pos + 20]!r}")
            sp = src[pos:m.start(m.lastindex)]
            self.t.append((m.lastindex, m.group(m.lastindex), " " in sp))
            pos = m.end()
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None, False)

    def take(self, want=None):
        k = self.peek()
        if want is not None and k[1] != want:
            raise ValueError(f"'{want}' 가 와야 하는데 {k[1]!r} : {self.src}")
        self.i += 1
        return k

    def done(self):
        if self.i != len(self.t):
            raise ValueError(f"식 뒤에 남은 글자 {self.t[self.i][1]!r} : {self.src}")

    _BIN = {"||": 1, "|": 1, "&&": 2, "&": 2, "==": 3, "~=": 3, "<": 3, ">": 3, "<=": 3, ">=": 3,
            "+": 4, "-": 4, "*": 5, "/": 5, ".*": 5, "./": 5, "^": 7, ".^": 7}

    def expr(self, rbp=0):
        left = self.unary()
        while True:
            op = self.peek()[1]
            bp = self._BIN.get(op)
            if bp is None or bp <= rbp:
                return left
            self.take()
            right = self.expr(bp - 1 if op in ("^", ".^") else bp)
            left = _binop(op, left, right)

    def unary(self):
        op = self.peek()[1]
        if op in ("-", "+", "~"):
            self.take()
            v = self.expr(6)
            return -v if op == "-" else (v if op == "+" else (np.asarray(v) == 0).astype(float))
        return self.atom()

    def atom(self):
        kind, tok, _ = self.take()
        if kind == 1:
            return float(tok)
        if tok == "(":
            v = self.expr()
            self.take(")")
            return v
        if tok == "[":
            return self.vector()
        if kind == 2:
            if self.peek()[1] == "(":
                self.take("(")
                args = self.args()
                if tok in _FUNCS:
                    if len(args) != 1:
                        raise ValueError(f"{tok} 는 인자 하나만 받는다 : {self.src}")
                    return _FUNCS[tok](args[0])
                return _index(self.env, tok, args)
            if tok in self.env:
                return self.env[tok]
            if tok in _CONST:
                return _CONST[tok]
            raise ValueError(f"모르는 이름 {tok!r} : {self.src}")
        raise ValueError(f"읽지 못한 {tok!r} : {self.src}")

    def args(self):
        out = []
        while True:
            if self.peek()[1] == ":" and self.t[self.i + 1][1] in (",", ")"):
                self.take()
                out.append(slice(None))
            else:
                out.append(self.expr())
            if self.take()[1] == ")":
                return out

    def vector(self):
        """[a, b] · [a b] — 한 줄 벡터만 (열 이름 고르기에 쓰인다)."""
        out = []
        while self.peek()[1] != "]":
            out.append(self.expr())
            if self.peek()[1] == ",":
                self.take()
        self.take("]")
        return np.concatenate([np.ravel(v) for v in out]) if out else np.zeros(0)


def _binop(op, a, b):
    if op in ("*", "/", "^") and np.ndim(a) and np.ndim(b) and np.size(a) > 1 and np.size(b) > 1:
        raise ValueError(f"행렬 곱 '{op}' 는 계산하지 않는다 (원소별 .{op} 만)")
    f = {"+": np.add, "-": np.subtract, "*": np.multiply, ".*": np.multiply, "/": np.divide,
         "./": np.divide, "^": np.power, ".^": np.power, "==": np.equal, "~=": np.not_equal,
         "<": np.less, ">": np.greater, "<=": np.less_equal, ">=": np.greater_equal,
         "&": np.logical_and, "&&": np.logical_and, "|": np.logical_or, "||": np.logical_or}[op]
    r = f(a, b)
    return r.astype(float) if isinstance(r, np.ndarray) and r.dtype == bool else (
        float(r) if np.ndim(r) == 0 else r)


def _ix(arg, n):
    """MATLAB 첨자(1부터 · ':' · 논리) → numpy 첨자."""
    if isinstance(arg, slice):
        return np.arange(n)
    a = np.ravel(np.asarray(arg, dtype=float))
    i = a.astype(int) - 1
    if np.any(a != np.round(a)) or np.any(i < 0) or np.any(i >= n):
        raise ValueError(f"첨자가 표 범위 밖이다 (1 ~ {n})")
    return i


def _table(env, name):
    t = env.get(name)
    if not isinstance(t, np.ndarray) or t.ndim != 2:
        raise ValueError(f"{name} 는 표가 아니다")
    return t


def _index(env, name, args):
    t = _table(env, name)
    if len(args) != 2:
        raise ValueError(f"{name}(…) 는 행 · 열 두 첨자만 받는다")
    v = t[np.ix_(_ix(args[0], t.shape[0]), _ix(args[1], t.shape[1]))]
    return float(v[0, 0]) if v.size == 1 else (v.ravel() if 1 in v.shape else v)


def _matrix(body: str, env: dict) -> np.ndarray:
    rows = []
    for chunk in re.split(r"[;\n]", body):
        parts = [p for p in re.split(r"[,\s]+", chunk.strip()) if p]
        if parts:
            rows.append([_num(p, env) for p in parts])
    if not rows:
        return np.zeros((0, 0))
    w = max(len(r) for r in rows)
    return np.array([r + [0.0] * (w - len(r)) for r in rows], dtype="float64")


def _num(tok: str, env: dict) -> float:
    try:
        return float(tok)
    except ValueError:
        return float(_eval(tok, env))


def _eval(src: str, env: dict):
    p = _P(src, env)
    v = p.expr()
    p.done()
    return v


_LHS_IX = re.compile(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\s*\((.*)\)$", re.S)


def _split_assign(st: str):
    depth = 0
    for i, c in enumerate(st):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "=" and depth == 0 and st[i + 1:i + 2] != "=" and st[i - 1:i] not in ("=", "~", "<", ">"):
            return st[:i].strip(), st[i + 1:].strip()
    return None, None


def run(text: str) -> dict:
    """케이스 파일 본문을 차례로 계산해 변수 dict 를 돌려준다. 이름의 `mpc.` 는 뗀다
    (`mpc.bus` → 'bus' · 옛 꼴 `bus = [...]` 도 'bus'). 못 읽는 문장이 있으면 ValueError."""
    env: dict = {}
    active = [True]                        # if … end 쌓기
    for st in _statements(text):
        try:
            head = st.split(None, 1)[0]
            if head == "function" or head == "return":
                continue
            if head == "if":
                active.append(active[-1] and bool(np.all(np.asarray(_eval(st[2:], env)) != 0)))
                continue
            if st == "end":
                if len(active) == 1:
                    continue                # 함수 끝의 end
                active.pop()
                continue
            if not active[-1]:
                continue
            if st == "define_constants":
                for k in _IDX:
                    env.update(zip(_IDX[k].split(), map(float, _IDX_VAL[k])))
                continue
            lhs, rhs = _split_assign(st)
            if lhs is None:
                raise ValueError("계산하지 않는 문장")
            if rhs in _IDX and lhs.startswith("["):
                names = [n for n in re.split(r"[\s,\[\]]+", lhs) if n]
                env.update(zip(names, map(float, _IDX_VAL[rhs])))
                continue
            name = lhs[4:] if lhs.startswith("mpc.") else lhs
            if rhs.startswith("'") or rhs.startswith("{"):
                continue                    # 글자 · cell (version · bus_name …) — 계산에 안 쓴다
            if re.fullmatch(r"[A-Za-z_]\w*", name):
                env[name] = _matrix(rhs[1:-1], env) if rhs.startswith("[") and rhs.endswith("]") \
                    else _eval(rhs, env)
                env["mpc." + name] = env[name]
                continue
            m = _LHS_IX.match(lhs)
            if m:
                tname = m.group(1)[4:] if m.group(1).startswith("mpc.") else m.group(1)
                t = _table(env, tname)
                a = _P(m.group(2) + ")", env)
                args = a.args()
                a.done()
                if len(args) != 2:
                    raise ValueError("표 바꾸기는 행 · 열 두 첨자만")
                r, c = _ix(args[0], t.shape[0]), _ix(args[1], t.shape[1])
                v = np.asarray(_eval(rhs, env), dtype=float)
                t[np.ix_(r, c)] = v.reshape(len(r), len(c)) if v.size == len(r) * len(c) else v
                continue
            raise ValueError("계산하지 않는 문장")
        except ValueError as exc:
            raise ValueError(f"MATPOWER 파일의 이 줄을 읽지 못했다 : {st[:120]}\n  ({exc})") from None
    return env


if __name__ == "__main__":
    e = run("""function mpc = t
    mpc.baseMVA = 50/3;
    fixed = 0;
    mpc.bus = [ 1 3 100 50 0 0 1 1 0 135/sqrt(3) 1 1.1 0.9;
                2 1 200 0 0 0 1 1 0 12.66 1 1.1 0.9 ];
    mpc.gen = [1 0 0 Inf -Inf 1 100 1 Inf -Inf];
    mpc.branch = [1 2 1 2 0 0 0 0 0 0 1 -360 360];
    [PQ, PV, REF, NONE, BUS_I, BUS_TYPE, PD, QD, GS, BS, BUS_AREA, VM, ...
        VA, BASE_KV, ZONE, VMAX, VMIN, LAM_P, LAM_Q, MU_VMAX, MU_VMIN] = idx_bus;
    [F_BUS, T_BUS, BR_R, BR_X] = idx_brch;
    Vbase = mpc.bus(2, BASE_KV) * 1e3;      %% in Volts
    Sbase = mpc.baseMVA * 1e6;
    mpc.branch(:, [BR_R BR_X]) = mpc.branch(:, [BR_R BR_X]) / (Vbase^2 / Sbase);
    mpc.bus(:, [PD, QD]) = mpc.bus(:, [PD, QD]) / 1e3;
    pf = 0.85;
    mpc.bus(:, QD) = mpc.bus(:, PD) * sin(acos(pf));
    if fixed
        mpc.gen(1, 4) = 0;
    end
    """)
    assert abs(e["baseMVA"] - 50 / 3) < 1e-12
    assert abs(e["bus"][0, 9] - 135 / np.sqrt(3)) < 1e-12
    zb = 12660.0 ** 2 / (50 / 3 * 1e6)
    assert abs(e["branch"][0, 2] - 1 / zb) < 1e-15 and abs(e["branch"][0, 3] - 2 / zb) < 1e-15
    assert abs(e["bus"][1, 2] - 0.2) < 1e-12
    assert abs(e["bus"][1, 3] - 0.2 * np.sin(np.arccos(0.85))) < 1e-12
    assert np.isinf(e["gen"][0, 3])                       # fixed = 0 → if 안은 안 돈다
    for bad in ("x = system('ls');", "for i = 1:3\n x = i;\nend", "mpc.bus = load('a.mat');"):
        try:
            run(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    print("mp_eval 자기 점검 통과")
