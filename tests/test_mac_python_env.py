# -*- coding: utf-8 -*-
"""맥 : Finder 로 켠 앱(짧은 PATH)에서도 mwpython 이 쓸 Python 을 바로 고르나 (2026-12-04).

    python tests/test_mac_python_env.py

짧은 PATH 를 흉내 내 `engine_path.mac_python_env` 가 진짜 설치 자리를 PYTHONHOME 으로 주는지 본다.
mwpython 이 있으면 그 환경으로 작은 파일 하나를 실제로 돌려 「ok」 를 받는지도 본다.
"""
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import engine_path                                  # noqa: E402

if platform.system() != "Darwin":
    print("  ⏭  맥이 아니라 건너뛴다"); sys.exit(0)

short = {"HOME": os.environ.get("HOME", ""), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
env, note = engine_path.mac_python_env(short)
home = Path(env.get("PYTHONHOME", ""))
assert note and home.is_dir(), (note, env)
assert str(home) != "/usr", "대리 파일 자리(/usr)를 그대로 넘겼다"
assert any((home / "bin" / f"python{v}").is_file() for v in engine_path._MW_PY_VERS), home
print(" ", note)

# 이미 정해 둔 PYTHONHOME 은 건드리지 않는다
assert engine_path.mac_python_env({**short, "PYTHONHOME": "/x"}) == ({**short, "PYTHONHOME": "/x"}, None)

try:
    mw = engine_path.find_mwpython()
except engine_path.EngineNotFound:
    mw = None
if mw:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write("print('ok')\n")
    out = subprocess.run([str(mw), f.name], env=env, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().endswith("ok"), (out.stdout[-300:], out.stderr[-300:])
    print("  mwpython 짧은 PATH + PYTHONHOME → ok")
print("✅ 전부 통과")
