#!/usr/bin/env python3
"""mkfont.py - generate the synthetic ROM's hi-res glyph table.

The hi-res console of the synthetic ROM draws text with its OWN font: the
public Spleen 5x8 bitmap font (BSD-2-Clause, third_party/spleen/), each
pixel doubled to 2x2 and centred in the card's 16x22 glyph box (10x16 ink,
3 px left / 3 rows top margin).  Nothing here comes from the Commodore
EPROMs; only the record LAYOUT is shared with the emulator's glyph
decoder (docs/02 section 3.14):

  record for code c at FONT_BASE + c*66 (66 bytes = 33 big-endian words)
    word 4      = (c << 8) | 0x0010        record tag the decoder checks
    words 9..30 = the 22 scanline words, bit 15 = leftmost pixel
    all other words zero

Only codes 0x20..0x7E are emitted (the decoder reads exactly those).

Usage:
  python3 tools/mkfont.py              print the generated asm block
  python3 tools/mkfont.py --write      replace the block in src/rom/boot.asm
  python3 tools/mkfont.py --check      exit 1 if boot.asm's block differs
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
BDF = os.path.join(ROOT, 'third_party', 'spleen', 'spleen-5x8.bdf')
ASM = os.path.join(ROOT, 'src', 'rom', 'boot.asm')

FONT_BASE = 0x5000  # address of the record for code 0
REC = 66  # bytes in a record
ROWS = 22  # lines in a character cell
FIRST, LAST = 0x20, 0x7E
X_MARGIN = 3            # pixels left of the 10-px-wide doubled glyph
Y_MARGIN = 3            # scanlines above the 16-row doubled glyph
BEGIN = '; ---- BEGIN GENERATED FONT (tools/mkfont.py --write; do not edit) ----'
END = '; ---- END GENERATED FONT ----'


# Read a font in the BDF text format. Returns for each character code the
# box (width, height, offsets) and the rows of the picture as numbers.
def parse_bdf(path):
    glyphs = {}
    code = bbx = bitmap = None
    with open(path, encoding='ascii') as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            if p[0] == 'ENCODING':
                code = int(p[1])
            elif p[0] == 'BBX':
                bbx = tuple(int(v) for v in p[1:5])
            elif p[0] == 'BITMAP':
                bitmap = []
            elif p[0] == 'ENDCHAR':
                glyphs[code] = (bbx, bitmap)
                bitmap = None
            elif bitmap is not None:  # between BITMAP and ENDCHAR
                bitmap.append(int(p[0], 16))
    return glyphs


def glyph_words(bbx, bitmap):
    """22 scanline words for one 5x8 glyph, doubled and centred."""
    # The margins below fit only this size, so another font is an error.
    if bbx != (5, 8, 0, -1) or len(bitmap) != 8:
        raise ValueError('unexpected glyph box %r' % (bbx,))
    words = [0] * ROWS
    for r, row in enumerate(bitmap):
        w = 0
        # The rows are bytes with the first pixel in the top bit. Each
        # pixel becomes two pixels in each of two lines.
        for x in range(5):
            if row & (0x80 >> x):
                for dx in (0, 1):
                    w |= 0x8000 >> (X_MARGIN + 2 * x + dx)
        words[Y_MARGIN + 2 * r] = w
        words[Y_MARGIN + 2 * r + 1] = w
    return words


def font_table():
    """{code: 22 scanline words} for codes 0x20..0x7E."""
    g = parse_bdf(BDF)
    table = {c: glyph_words(*g[c]) for c in range(FIRST, LAST + 1)}
    # The emulator reads text from the screen by comparing cells with this
    # font. That works only if the blank is empty and no two characters
    # look alike.
    if any(table[0x20]):
        raise ValueError('space glyph must be blank')
    if len({tuple(w) for w in table.values()}) != LAST - FIRST + 1:
        raise ValueError('glyphs are not pairwise distinct')
    return table


# The 66 bytes for one character, in the layout described at the top.
def record_bytes(code, words):
    rec = [0] * 33
    rec[4] = (code << 8) | 0x0010
    rec[9:9 + ROWS] = words
    out = bytearray()
    for w in rec:
        out += bytes((w >> 8, w & 0xFF))
    return bytes(out)


# The complete text between the two marker lines, ready for boot.asm.
def asm_block():
    table = font_table()
    lines = [
        BEGIN,
        '; Hi-res console font: Spleen 5x8 2.3.0, Copyright (c) 2018-2026',
        '; Frederic Cambus, BSD-2-Clause (third_party/spleen/LICENSE).',
        '; Pixels doubled 2x2, centred in the 16x22 glyph box. One 66-byte',
        '; record per code at font_base + code*66; word 4 = (code<<8)|0x10,',
        '; words 9..30 = scanlines (docs/02 section 3.14).',
        '        org 0x%04X' % (FONT_BASE + FIRST * REC),
        'font_first:',
    ]
    for c in range(FIRST, LAST + 1):
        rec = record_bytes(c, table[c])
        lines.append('        ; 0x%02X %r' % (c, chr(c)))
        for i in range(0, REC, 22):
            lines.append('        db ' + ','.join('0x%02x' % b
                                                for b in rec[i:i + 22]))
    lines.append(END)
    return '\n'.join(lines) + '\n'


# Replace the old block in the source, or add the block at the end if the
# source has none yet.
def splice(src, block):
    if BEGIN in src:
        head = src[:src.index(BEGIN)]
        tail = src[src.index(END) + len(END) + 1:]
        return head + block + tail
    return src.rstrip('\n') + '\n\n' + block


# Without an option the block goes to the screen. --write changes boot.asm,
# and --check compares only, for the tests.
def main(argv):
    block = asm_block()
    if '--write' in argv or '--check' in argv:
        with open(ASM) as f:
            src = f.read()
        new = splice(src, block)
        if '--check' in argv:
            if new != src:
                print('mkfont: src/rom/boot.asm font block is stale '
                      '(run tools/mkfont.py --write)', file=sys.stderr)
                return 1
            print('mkfont: font block up to date')
            return 0
        with open(ASM, 'w') as f:
            f.write(new)
        print('mkfont: wrote font block into %s' % ASM)
        return 0
    sys.stdout.write(block)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
