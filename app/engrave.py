"""Draws the sheet: for the screen as SVG, for paper as a PDF. Verovio draws the music, Typst adds the title and makes the PDF.
Both bring their own fonts, so a laptop and a web server give exactly the same pages."""
import functools
import re
import tempfile
import threading
import unicodedata
from math import ceil
from pathlib import Path

import typst
import verovio

VEROVIO = str(Path(verovio.__file__).parent / "data")
WIDE, TALL, SIDE, TOP = 215.9, 279.4, 14, 13  # US Letter and its margins, in millimetres
one_at_a_time = threading.Lock()

PAGES = f"""
#set page(width: {WIDE}mm, height: {TALL}mm, margin: 0mm)
#set document(title: sys.inputs.title, author: "piano-sheet")
#set text(font: "Libertinus Serif")
#let room = {WIDE - 2 * SIDE}mm
#let heading = {{
  context {{
    let size = 25pt
    while size > 14pt and measure(text(size: size, sys.inputs.title)).width > room {{ size -= 0.5pt }}
    align(center, block(width: room, par(leading: 0.45em, text(size: size, sys.inputs.title))))
  }}
  if sys.inputs.credit != "" {{ v(5mm, weak: true); align(right, text(size: 10.5pt, sys.inputs.credit)) }}
}}
#for page in range(int(sys.inputs.pages)) {{
  if page > 0 {{ pagebreak() }}
  place(top + left, image(str(page) + ".svg", width: 100%))
  if page == 0 {{ place(top + left, dx: {SIDE}mm, dy: {TOP}mm, block(width: room, heading)) }}
  else {{ place(top + center, dy: 8mm, text(size: 9pt, str(page + 1))) }}
}}
"""


class DrawError(Exception):
    pass


def _open(music: str, **options) -> verovio.toolkit:
    kit = verovio.toolkit(False)
    kit.setResourcePath(VEROVIO)  # Verovio remembers this path for each thread
    kit.setOptions({"breaks": "auto", "footer": "none", "header": "none", "svgViewBox": True, "svgRemoveXlink": True, **options})
    if not kit.loadData(music):
        raise DrawError
    return kit


def screen(xml: str, width: int) -> list[str]:
    scale = 40 if width >= 700 else 32
    with one_at_a_time:
        kit = _open(xml, pageWidth=int(width * 100 / scale), pageHeight=12000, scale=scale, adjustPageHeight=True, spacingSystem=9,
                    pageMarginTop=40, pageMarginBottom=40, pageMarginLeft=30, pageMarginRight=30)
        return [kit.renderToSVG(p) for p in range(1, kit.getPageCount() + 1)]


@functools.lru_cache(maxsize=4)
def paper(xml: str, title: str, credit: str) -> bytes:
    title, credit = printable(title) or "Piano sheet", printable(credit)
    options = {
        "pageWidth": round(WIDE * 10), "pageHeight": round(TALL * 10), "scale": 100, "svgTextAsPaths": True,
        "pageMarginTop": TOP * 10, "pageMarginBottom": 130, "pageMarginLeft": SIDE * 10, "pageMarginRight": SIDE * 10,
        "justifyVertically": True, "justificationStaff": 0, "justificationBraceGroup": 0, "justificationMaxVertical": 0.3,
        "spacingStaff": 9, "spacingSystem": 5,
    }
    with one_at_a_time:
        # Verovio only leaves room for a title that it draws itself. So it gets a blank one of the right height, and Typst,
        # which knows how to break a long title and has every Vietnamese letter, writes the real one there.
        height = 13 + 6.5 * (ceil(len(title) / 78) - 1) + (8 if credit else 0)
        blank = (f'<pgHead func="first"><rend halign="center" valign="top"><rend fontsize="{(height * 100 - 250) / 30.8:.1f}pt">A</rend>'
                 '</rend></pgHead><pgHead func="all"/>')
        music = re.sub(r"(<scoreDef[^>]*>)", lambda start: start[1] + blank, _open(xml, **options).getMEI(), count=1)
        kit = _open(music, **options, header="encoded")
        pages = [_clean(kit.renderToSVG(p)) for p in range(1, kit.getPageCount() + 1)]
    with tempfile.TemporaryDirectory(prefix="piano-sheet-") as temp:
        for k, svg in enumerate(pages):
            Path(temp, f"{k}.svg").write_text(svg)
        Path(temp, "pages.typ").write_text(PAGES)
        return typst.compile(str(Path(temp, "pages.typ")), font_paths=_fonts(), ignore_system_fonts=True,
                             sys_inputs={"title": title, "credit": credit, "pages": str(len(pages))})


@functools.cache
def _fonts() -> typst.Fonts:
    return typst.Fonts(include_system_fonts=False, include_embedded_fonts=True)


def _clean(svg: str) -> str:
    """Takes out the blank title, and the outline that would make every word look bold."""
    start = svg.find('class="pgHead')
    if start > 0:
        start, depth = svg.rfind("<g", 0, start), 0
        for tag in re.finditer(r"<g\b[^>]*?(/?)>|</g>", svg[start:]):
            depth += -1 if tag[0] == "</g>" else not tag[1]
            if not depth:
                svg = svg[:start] + svg[start + tag.end():]
                break
    return re.sub(r'(<path id="text-[^"]*")', r'\1 style="stroke:none"', svg)


def printable(text: str) -> str:
    """Titles on YouTube are full of emoji and full-width letters. The font has Latin, Greek and Cyrillic, so the rest is left out."""
    def known(c):
        kind = unicodedata.category(c)
        return (kind[0] in "PNZ" and unicodedata.east_asian_width(c) not in "WF" or kind in ("Sm", "Sc")
                or unicodedata.name(c, "").startswith(("LATIN", "GREEK", "CYRILLIC", "COMBINING")))
    kept = "".join(c for c in unicodedata.normalize("NFKC", text) if known(c))
    return re.sub(r"\s+", " ", re.sub(r"[(\[{]\s*[)\]}]", " ", kept)).strip(" -|·•,")
