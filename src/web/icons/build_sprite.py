# ui.html 안의 아이콘 묶음을 이 폴더의 SVG 로 다시 만든다 (2026-11-30).
#   python src/web/icons/build_sprite.py
# 묶음 = ui.html 의 <!--icons--> … <!--/icons--> 사이. 그래프 iframe 쪽은 web_overview.py 가 import 때 같은 함수로 만든다.
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))          # src/
from web_overview import icon_sprite, ICON_CSS       # noqa: E402

ui = HERE.parent / "ui.html"
t = ui.read_text(encoding="utf-8")
a, b = t.index("<!--icons-->") + len("<!--icons-->"), t.index("<!--/icons-->")
ui.write_text(t[:a] + icon_sprite() + "<style>" + ICON_CSS + "</style>" + t[b:], encoding="utf-8")
print("ui.html 아이콘 묶음 갱신 ·", len(list(HERE.glob("*.svg"))), "개")
