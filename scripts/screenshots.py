"""README용 스크린샷(SVG)을 실제 서버 데이터로 만든다.

    python scripts/screenshots.py [--out docs/screenshots] NAME=URI [NAME=URI ...]

첫 번째 서버로 Q·S 모드를, 모든 서버로 A 모드를 그린다. 접속할 수 없는 서버는 A 모드에 DOWN으로 나온다.
터미널을 캡처하지 않고 TUI와 같은 화면 버퍼(ui.Buffer)를 그대로 SVG로 옮기므로 색과 정렬이 실제 화면과 같다.
화면에 보일 작업이 있도록 먼저 scripts/loadgen.py 로 부하를 걸어 두세요.
"""

from __future__ import annotations

import argparse
import html
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pymongo.errors import PyMongoError  # noqa: E402

from mongodbtop.app import App  # noqa: E402
from mongodbtop.collector import (  # noqa: E402
    CollectError, Collector, ConnectOpts, ErrorMsg, SnapshotMsg, connect)
from mongodbtop.model import Mode  # noqa: E402
from mongodbtop.ui import Buffer, Style, UiState, draw  # noqa: E402

# 어두운 터미널 테마 (VS Code 기본 터미널 색)
BG, FG = "#1e1e1e", "#cccccc"
PALETTE = {
    "black": "#000000", "red": "#f14c4c", "green": "#23d18b", "yellow": "#f5f543",
    "blue": "#3b8eea", "magenta": "#d670d6", "cyan": "#29b8db", "white": "#e5e5e5",
    "gray": "#cccccc", "darkgray": "#808080",
}
CW, CH = 8.4, 18  # 칸 크기(px)
PAD, BAR = 14, 30  # 여백, 창 제목 표시줄 높이
FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono','Liberation Mono',monospace"


def colors(s: Style) -> Tuple[str, Optional[str]]:
    """(글자색, 배경색 또는 None)."""
    fg = PALETTE.get(s.fg, FG) if s.fg else FG
    bg = PALETTE.get(s.bg) if s.bg else None
    if s.reverse:
        fg, bg = (bg or BG), fg
    return fg, bg


def to_svg(buf: Buffer, title: str) -> str:
    w = PAD * 2 + buf.w * CW
    h = BAR + PAD * 2 + buf.h * CH
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
        f'viewBox="0 0 {w:.0f} {h:.0f}" role="img" aria-label="{html.escape(title)}">',
        f'<rect width="100%" height="100%" rx="8" fill="{BG}"/>',
        f'<rect width="100%" height="{BAR}" rx="8" fill="#2d2d2d"/>',
        f'<rect y="{BAR - 8}" width="100%" height="8" fill="#2d2d2d"/>',
    ]
    for i, c in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):
        out.append(f'<circle cx="{PAD + 6 + i * 20}" cy="{BAR / 2}" r="6" fill="{c}"/>')
    out.append(
        f'<text x="{w / 2:.0f}" y="{BAR / 2 + 4.5}" fill="#9d9d9d" font-family="{FONT}" '
        f'font-size="13" text-anchor="middle">{html.escape(title)}</text>'
    )
    out.append(f'<g font-family="{FONT}" font-size="14">')
    for y, row in enumerate(buf.cells):
        top = BAR + PAD + y * CH
        base = top + CH * 0.76
        x = 0
        while x < buf.w:
            style = row[x][1]
            end = x + 1
            while end < buf.w and row[end][1] == style:
                end += 1
            fg, bg = colors(style)
            x0 = PAD + x * CW
            if bg:
                out.append(f'<rect x="{x0:.1f}" y="{top}" width="{(end - x) * CW:.1f}" height="{CH}" fill="{bg}"/>')
            extra = (' font-weight="bold"' if style.bold else "") + (
                ' text-decoration="underline"' if style.underline else "")
            # 단어(공백이 아닌 칸의 연속)마다 위치를 지정한다: SVG는 연속 공백을 하나로 줄이고,
            # 글꼴마다 글자 폭이 달라도 textLength로 칸에 정확히 맞춘다. 전각 문자는 2칸("" 포함).
            i = x
            while i < end:
                if row[i][0] == " ":
                    i += 1
                    continue
                j = i
                while j < end and row[j][0] != " ":
                    j += 1
                word = "".join(c for c, _ in row[i:j])
                out.append(
                    f'<text x="{PAD + i * CW:.1f}" y="{base:.1f}" fill="{fg}"{extra} '
                    f'textLength="{(j - i) * CW:.1f}" lengthAdjust="spacingAndGlyphs">{html.escape(word)}</text>'
                )
                i = j
            x = end
    out.append("</g></svg>")
    return "\n".join(out) + "\n"


def sample(app: App, collectors: List[Collector], mode: Mode, servers: List[int]) -> None:
    for i in servers:
        c = collectors[i]
        try:
            app.on_message(SnapshotMsg(i, c.collect(mode, False)))
        except CollectError as e:
            app.on_message(ErrorMsg(i, str(e)))


def shot(app: App, out: Path, name: str, w: int, h: int) -> None:
    buf = Buffer(w, h)
    draw(app, buf, UiState())
    path = out / f"{name}.svg"
    path.write_text(to_svg(buf, f"mongodbtop — {app.mode.title}"), encoding="utf-8")
    print(f"wrote {path}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("targets", nargs="+", metavar="NAME=URI")
    p.add_argument("--out", default="docs/screenshots")
    p.add_argument("--width", type=int, default=132)
    p.add_argument("--height", type=int, default=20)
    p.add_argument("--overview-width", type=int, default=176, help="A 모드는 열이 많아 더 넓게")
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    names, collectors = [], []
    for t in a.targets:
        name, _, uri = t.partition("=")
        names.append(name)
        _, client = connect(uri, ConnectOpts())
        collectors.append(Collector(client))
    try:
        collectors[0].client.admin.command("ping")
    except PyMongoError as e:
        print(f"error: cannot connect to {names[0]}: {e}", file=sys.stderr)
        return 1

    app = App(names, Mode.QUERIES, 2.0, False)
    W, H = a.width, a.height

    # S: 이력이 쌓이도록 여러 번 수집
    app.mode = Mode.STATUS
    for _ in range(12):
        sample(app, collectors, Mode.STATUS, [0])
        time.sleep(1)
    shot(app, out, "status", W, H)

    app.mode = Mode.QUERIES
    app.selected = 0
    sample(app, collectors, Mode.QUERIES, [0])
    time.sleep(1)
    sample(app, collectors, Mode.QUERIES, [0])
    shot(app, out, "queries", W, H)

    # A: 모든 서버 (초당 값은 두 번째 샘플부터)
    app.mode = Mode.OVERVIEW
    app.selected = 0
    every = list(range(len(names)))
    sample(app, collectors, Mode.OVERVIEW, every)
    time.sleep(2)
    sample(app, collectors, Mode.OVERVIEW, every)
    shot(app, out, "overview", a.overview_width, 12)

    for c in collectors:
        c.client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
