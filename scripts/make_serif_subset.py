"""Builds the 明體 (Noto Serif TC) subset the note paper is set in (DESIGN.md §9.1).

    pip install fonttools brotli                 # only for this script; Haven itself does not need them
    python scripts/make_serif_subset.py                          # looks for the font in the usual places
    python scripts/make_serif_subset.py --source path/to/NotoSerifTC-VF.ttf

Source font: Noto Serif TC, the variable font (wght 200-900), licensed under the SIL
Open Font License 1.1 (web/fonts/OFL.txt). Where to get it, either one:
  - Windows 10/11 ships it as C:\\Windows\\Fonts\\NotoSerifTC-VF.ttf (version 2.002,
    the file the committed subset was made from);
  - https://github.com/notofonts/noto-cjk/tree/main/Serif (Variable/TTF/NotoSerifTC-VF.ttf)
    or https://fonts.google.com/noto/specimen/Noto+Serif+TC. Only download the .ttf/.otf
    font file; nothing here needs an executable.

What it writes: web/fonts/haven-serif-500.woff2 and web/fonts/haven-serif-700.woff2,
static instances at weight 500 and 700. The character set is:
  - Big5 level-1 常用字 (0xA440-0xC67E, 5,401 characters). Big5 level 1 was built from
    教育部「常用國字標準字體表」(4,808 字) plus common additions; it is used here because
    Python's own big5 codec makes the list reproducible offline, with no list file to fetch;
  - Big5 symbols and punctuation (0xA140-0xA3BF), ASCII, Latin-1 punctuation, general
    punctuation, CJK symbols and full-width forms;
  - every character in the web/ front-end and in haven/templates.py and haven/human_fields.py,
    so every label the paper shows is in the subset.
A character outside the subset (a rare name, for example) falls back to the next font in
the --font-serif stack in web/style.css; the browser does this per character.

Last run (2026-11-30, fonttools 4.69.1, source 2.002, about one minute): 6,000 characters
asked for (Big5 level 1 5,401, Big5 symbols 406, ASCII and punctuation 322, front-end text 601,
overlapping), 5,983 with a glyph in the font; haven-serif-500.woff2 = 1,188 KB,
haven-serif-700.woff2 = 1,213 KB, together about 2.4 MB. The script prints the numbers again
every run; update this paragraph when they change.
"""

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "web" / "fonts"
WEIGHTS = (500, 700)
CANDIDATES = [
    Path("C:/Windows/Fonts/NotoSerifTC-VF.ttf"),
    Path.home() / "AppData/Local/Microsoft/Windows/Fonts/NotoSerifTC-VF.ttf",
    Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-VF.ttc"),
    Path.home() / "Library/Fonts/NotoSerifTC-VF.ttf",
]
TEXT_SOURCES = ["web/*.js", "web/*.html", "haven/templates.py", "haven/human_fields.py"]


def big5_range(lead_lo: int, lead_hi: int, first: int, last: int) -> set[str]:
    chars = set()
    for lead in range(lead_lo, lead_hi + 1):
        for trail in list(range(0x40, 0x7F)) + list(range(0xA1, 0xFF)):
            code = (lead << 8) | trail
            if first <= code <= last:
                try:
                    chars.add(bytes([lead, trail]).decode("big5"))
                except UnicodeDecodeError:
                    pass
    return chars


def charset() -> tuple[set[str], dict[str, int]]:
    parts = {
        "big5_level1": big5_range(0xA4, 0xC6, 0xA440, 0xC67E),
        "big5_symbols": big5_range(0xA1, 0xA3, 0xA140, 0xA3BF),
        "ascii_and_punctuation": {chr(c) for r in ((0x20, 0x7E), (0xA0, 0xBF), (0xD7, 0xD7), (0x2010, 0x2027),
                                                   (0x2030, 0x203B), (0x3000, 0x303F), (0xFF01, 0xFF5E))
                                  for c in range(r[0], r[1] + 1)},
        "ui_text": {ch for pattern in TEXT_SOURCES for f in REPO.glob(pattern)
                    for ch in f.read_text(encoding="utf-8") if ord(ch) > 0x7F},
    }
    chars = set().union(*parts.values())
    return chars, {k: len(v) for k, v in parts.items()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", type=Path, help="Noto Serif TC variable font (.ttf)")
    args = parser.parse_args()
    try:
        from fontTools import subset, version
        from fontTools.ttLib import TTFont
        from fontTools.varLib import instancer
    except ImportError:
        print("needs fonttools and brotli: pip install fonttools brotli", file=sys.stderr)
        return 2
    source = args.source or next((p for p in CANDIDATES if p.is_file()), None)
    if not source or not source.is_file():
        print("Noto Serif TC not found; pass --source (see the note at the top of this script)", file=sys.stderr)
        return 2

    chars, counts = charset()
    OUT.mkdir(exist_ok=True)
    print(f"source: {source} (fonttools {version})")
    print("characters:", len(chars), counts)
    for weight in WEIGHTS:
        font = TTFont(source, fontNumber=0)
        font = instancer.instantiateVariableFont(font, {"wght": weight}, updateFontNames=False)
        options = subset.Options()
        options.flavor = "woff2"
        options.layout_features = ["*"]       # keep vert, palt and the rest
        options.name_IDs = ["*"]              # keep the copyright and licence names
        options.notdef_outline = True
        options.hinting = False               # CJK outlines carry no useful hinting; saves space
        sub = subset.Subsetter(options)
        sub.populate(text="".join(sorted(chars)))
        sub.subset(font)
        target = OUT / f"haven-serif-{weight}.woff2"
        font.flavor = "woff2"
        font.save(target)
        covered = len(set(chr(c) for c in font.getBestCmap()) & chars)
        print(f"{target.relative_to(REPO)}: {target.stat().st_size / 1024:,.0f} KB, {covered} of the characters have a glyph")
    return 0


if __name__ == "__main__":
    sys.exit(main())
