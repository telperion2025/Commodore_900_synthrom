"""PETSCII gate (docs/02 section 3.15): the PETSCII-style character set.

The set is drawn for this project (src/petscii/glyphs.txt) and generated
into boot.asm by tools/mkpetscii.py.  The default build carries the table
but shows nothing new; tools/assemble.py --petscii builds the variant
whose hi-res console uses the PETSCII-style glyphs and whose boot screen
shows both sets in full.

Checks:
  - generator: boot.asm's PETSCII block equals mkpetscii's output; table
    at 0x2E00, 2 x 128 x 8 bytes; flag 0 in the default build, 1 in the
    PETSCII build; set 1 = set 0 with lower case at 0x01..0x1A and the
    capitals at 0x41..0x5A;
  - PETSCII build font: 95 tagged, pairwise-distinct console records;
  - PETSCII build, hires: rows 0..7 decode (with its own console font)
    to the diagnostics lines and cursor, and every showcase cell on rows
    8..23 equals the generator's stretched glyph (reversed for codes
    0x80..0xFF), every other cell blank; SCC silent;
  - PETSCII build, lores: screen identical to the default build's (the
    lo-res card draws its own characters; the showcase is hires only).
The default build's behaviour is held by the S1..S14 gates unchanged.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import mkpetscii  # noqa: E402
import test_boot_s14 as s14  # noqa: E402
from z8asm import Assembler  # noqa: E402

# Results of this file. The count is in a list so that check can change it
# without a global statement.
PASS = [0]
FAILURES = []


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Assemble one of the two variants. Returns the image and the labels.
def build(petscii):
    with open(os.path.join(ROOT, 'src', 'rom', 'boot.asm')) as f:
        src = f.read()
    if petscii:
        src = mkpetscii.petscii_source(src)
    a = Assembler()
    return a.assemble(src), a.labels


# Checks on the bytes of the two images. No machine is started.
def test_table(img, labels, pimg, plabels):
    with open(mkpetscii.ASM) as f:
        text = f.read()
    check('PETSCII: boot.asm block matches mkpetscii output',
          mkpetscii.splice(text, mkpetscii.BEGIN, mkpetscii.END,
                           mkpetscii.table_block()) == text)
    base = labels.get('petscii_tab')
    check('PETSCII: table at 0x2E00', base == mkpetscii.PETSCII_BASE,
          hex(base or 0))
    (upper, _), (lower, _) = mkpetscii.sets()
    want = bytes(b for g in upper + lower for b in g)
    check('PETSCII: 2 x 128 x 8 table bytes in the image',
          img[base:base + 2048] == want)
    f = labels['petscii_flag']
    check('PETSCII: flag 0 in the default build', img[f:f + 2] == b'\0\0')
    pf = plabels['petscii_flag']
    check('PETSCII: flag 1 in the PETSCII build',
          pimg[pf:pf + 2] == b'\0\1')
    check('PETSCII: set 1 lower case at 0x01..0x1A, capitals at 0x41..0x5A',
          lower[0x41:0x5B] == upper[0x01:0x1B]
          and lower[0x01:0x1B] != upper[0x01:0x1B])
    tpl = s14.font_templates(pimg)
    check('PETSCII build: 95 pairwise-distinct console glyphs',
          len(tpl) == 95, str(len(tpl)))
    tags = all(pimg[s14.FONT_BASE + c * 66 + 8] == c and
               pimg[s14.FONT_BASE + c * 66 + 9] == 0x10
               for c in range(0x20, 0x7F))
    check('PETSCII build: 95 records tagged (code<<8)|0x10', tags)


# The 22 lines of one character cell in the hi-res video memory.
def cell(vram, r, col):
    base = 0x1200 + r * 0x1000 + col * 2
    return [(vram[base + s * 0x80] << 8) | vram[base + s * 0x80 + 1]
            for s in range(22)]


# Boot the PETSCII build and compare all cells below the text with glyphs
# that the generator computes on its own.
def test_hires(pimg):
    board, cpu, rows = s14.boot('hires', pimg, False)
    check('PETSCII hires: reaches the automatic-boot line',
          any(s14.DONE in r for r in rows), 'pc=%06x' % cpu.pc)
    want = s14.expected_rows(0, 24, 64, cursor_row=7)
    check('PETSCII hires: rows 0..7 = diagnostics lines + cursor',
          rows[:8] == want[:8], repr([r.rstrip() for r in rows[:8]]))
    (upper, _), (lower, _) = mkpetscii.sets()
    vram = board.video.vram
    bad = []
    for r in range(8, 24):
        for col in range(64):
            got = cell(vram, r, col)
            exp = [0] * 22  # blank unless the cell belongs to a grid
            for s, first in ((upper, 8), (lower, 40)):
                if first <= col < first + 16:
                    code = (r - 8) * 16 + (col - first)
                    exp = mkpetscii.stretch(s[code & 0x7F])
                    if code & 0x80:
                        exp = [w ^ 0xFFFF for w in exp]
            if got != exp:
                bad.append((r, col))
    check('PETSCII hires: showcase cells = stretched glyphs, rest blank',
          not bad, 'cells %s' % bad[:5])
    check('PETSCII hires: SCC silent', board.scc_console.text() == '')


def test_lores(img, pimg):
    _, _, drows = s14.boot('lores', img, False)
    _, _, prows = s14.boot('lores', pimg, False)
    check('PETSCII lores: screen identical to the default build',
          prows == drows)


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    img, labels = build(False)
    pimg, plabels = build(True)
    test_table(img, labels, pimg, plabels)
    test_hires(pimg)
    test_lores(img, pimg)
    print('test_petscii: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
