"""S14 gate (docs/02 section 3.14): the power-on diagnostics drawn on the
video console, with the synthetic ROM's own hi-res font.

On the lores and hires configs the real ROM draws its banner, memory-test
and register-test lines on the console card (the SCC stays silent, S8).
The synthetic ROM does the same, from its own code and, on hires, its own
clean-room font (Spleen 5x8, BSD-2-Clause, third_party/spleen/), generated
into boot.asm by tools/mkfont.py.

Checks (synth-only pins always run; real-ROM comparison is local-only,
EPROMs never committed):
  - font: boot.asm's generated block equals tools/mkfont.py's output from
    the committed BDF; 95 records tagged (code<<8)|0x10 at 0x5000+code*66,
    blank space, pairwise-distinct glyphs; vdraw's font base matches;
  - lores: screen rows 1..7 carry the seven diagnostics lines, every
    other row blank; every cell attr 0x20, blank cells char 0x07; CRTC
    R1/R6 = 80/25 and cursor R14/R15 = 0x280 (row 8 col 0); SCC empty;
  - hires: the bitmap decodes (by template match against the ROM's own
    font) to the seven lines on rows 0..6 and the '_' cursor on row 7,
    every other cell blank, no undecodable cell; SCC empty;
  - scratch cells 0x080620..0x080625 are zero when disk_boot starts;
  - with the EPROMs present: lores screen text, attribute and character
    census and cursor identical to the real ROM's; hires decoded text
    (real ROM decoded with its own chargen by the oracle) identical.
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402

z8asm._load_kit()  # puts the oracle repo on sys.path
from c900.machine import make_machine  # noqa: E402

ORACLE = z8asm.oracle_repo()
ROM_DIR = z8asm.rom_dir()
ROM_LO = os.path.join(ROM_DIR, 'EPROM_C_900_boot-L_V_1.0.bin')
ROM_HI = os.path.join(ROM_DIR, 'EPROM_C_900_boot-H_V_1.0.bin')
IMAGE = os.path.join(ORACLE, 'assets', 'Coherent.0.7.3.Vol1.Hi.Res.bin')
MKFONT = os.path.join(HERE, '..', 'tools', 'mkfont.py')

FONT_BASE = 0x5000
LINES = [  # what the ROM prints with 1 MB of memory
    'Commodore C900 diagnostics V1.0 (6/14/85)',
    'Memory test: 1024K OK',
    'CIO1 (U78) register test: OK',
    'CIO2 (U66) register test: OK',
    'SCC  (U74) register test: OK',
    'MMU  (U2) test: OK',
    'Automatic boot in progress',
]
DONE = 'Automatic boot in progress'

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


def assemble():
    src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
    with open(src) as f:
        a = Assembler()
        img = a.assemble(f.read())
    return img, a.labels


def font_templates(img):
    """{22 scanline words: char} from the ROM's own font records."""
    tpl = {}
    for c in range(0x20, 0x7F):
        b = FONT_BASE + c * 66
        words = tuple((img[b + 18 + 2 * i] << 8) | img[b + 19 + 2 * i]
                      for i in range(22))
        tpl[words] = chr(c)
    return tpl


# Read the picture back as text: compare each cell with every glyph of the
# font. A cell that matches none becomes "?".
def hires_decode(vram, tpl):
    rows = []
    for r in range(24):
        line = ''
        for col in range(64):
            base = 0x1200 + r * 0x1000 + col * 2
            w = tuple((vram[base + s * 0x80] << 8) | vram[base + s * 0x80 + 1]
                      for s in range(22))
            line += tpl.get(w, '?')
        rows.append(line)
    return rows


def boot(config, img, real, maxsteps=9_000_000):
    """Boot to the automatic-boot line; return (board, cpu, screen rows)."""
    if real:
        cpu, bus, board = make_machine(config=config, hd_image=IMAGE,
                                       boot_roms=(ROM_LO, ROM_HI))
    else:
        cpu, bus, board = make_machine(config=config, hd_image=IMAGE,
                                       boot_roms=None)
        board.reset(rom_image=img)
    tpl = font_templates(img) if (config == 'hires' and not real) else None

    def screen():
        if tpl is not None:
            return hires_decode(board.video.vram, tpl)
        return board.video.text()

    rows = []
    for i in range(1, maxsteps + 1):
        board.step()
        if i % 50_000 == 0:
            rows = screen()
            if any(DONE in r for r in rows):
                break
    return board, cpu, rows


# Checks on the font in the image. No machine is started.
def test_font(img, labels):
    r = subprocess.run([sys.executable, MKFONT, '--check'],
                       capture_output=True, text=True)
    check('S14 font: boot.asm block matches mkfont output from the BDF',
          r.returncode == 0, (r.stdout + r.stderr).strip())
    check('S14 font: first record at font_base + 0x20*66',
          labels.get('font_first') == FONT_BASE + 0x20 * 66,
          hex(labels.get('font_first', 0)))
    tags = all(img[FONT_BASE + c * 66 + 8] == c and
               img[FONT_BASE + c * 66 + 9] == 0x10
               for c in range(0x20, 0x7F))
    check('S14 font: 95 records tagged (code<<8)|0x10', tags)
    tpl = font_templates(img)
    check('S14 font: 95 pairwise-distinct glyphs', len(tpl) == 95,
          str(len(tpl)))
    check('S14 font: space glyph blank', tpl.get((0,) * 22) == ' ')


# The screen as it should be: the lines from first_row on, blanks
# elsewhere, and on hi-res the cursor as an underscore.
def expected_rows(first_row, nrows, ncols, cursor_row=None):
    rows = [' ' * ncols] * nrows
    for i, s in enumerate(LINES):
        rows[first_row + i] = s.ljust(ncols)
    if cursor_row is not None:
        rows[cursor_row] = '_'.ljust(ncols)
    return rows


def test_lores(img):
    board, cpu, rows = boot('lores', img, False)
    v = board.video
    check('S14 lores: synth reaches the automatic-boot line',
          any(DONE in r for r in rows), 'pc=%06x' % cpu.pc)
    want = expected_rows(1, 25, 80)
    bad = [i for i in range(25) if i >= len(rows) or rows[i] != want[i]]
    check('S14 lores: screen = 7 diagnostics lines on rows 1..7, rest blank',
          not bad, 'rows %s' % bad[:5])
    attrs = {v.vram[i + 1] for i in range(0, 4000, 2)}
    check('S14 lores: every cell attr 0x20', attrs == {0x20}, str(attrs))
    blanks = sum(1 for i in range(0, 4000, 2) if v.vram[i] == 0x07)
    ink = sum(len(s) - s.count(' ') for s in LINES)
    spaces = sum(s.count(' ') for s in LINES)
    check('S14 lores: blank cells hold char 0x07',
          blanks == 2000 - ink - spaces, '%d' % blanks)
    check('S14 lores: CRTC R1/R6 = 80/25',
          v.crtc.regs[1] == 0x50 and v.crtc.regs[6] == 0x19)
    check('S14 lores: cursor R14/R15 = 0x280 (row 8 col 0)',
          v.crtc.cursor_address == 0x280, hex(v.crtc.cursor_address))
    check('S14 lores: SCC silent', board.scc_console.text() == '',
          repr(board.scc_console.text()[:40]))
    return board, rows


def test_hires(img):
    board, cpu, rows = boot('hires', img, False)
    check('S14 hires: synth reaches the automatic-boot line',
          any(DONE in r for r in rows), 'pc=%06x' % cpu.pc)
    want = expected_rows(0, 24, 64, cursor_row=7)
    bad = [i for i in range(24) if i >= len(rows) or rows[i] != want[i]]
    check('S14 hires: bitmap decodes to the 7 lines on rows 0..6 + cursor',
          not bad, 'rows %s' % bad[:5])
    check('S14 hires: no undecodable cell', not any('?' in r for r in rows))
    check('S14 hires: SCC silent', board.scc_console.text() == '',
          repr(board.scc_console.text()[:40]))
    return board, rows


def test_scratch_cleared(img, labels):
    """The seg-8 scratch cells are zero again when the disk boot starts
    (the boot later reuses that RAM; entry RAM identity is S8's gate)."""
    target = labels['disk_boot']
    for config in ('lores', 'hires'):
        cpu, bus, board = make_machine(config=config, hd_image=IMAGE,
                                       boot_roms=None)
        board.reset(rom_image=img)
        for _ in range(9_000_000):
            board.step()
            if cpu.pc == target:
                break
        cells = [board.mem[a] for a in range(0x080620, 0x080626)]
        check('S14 %s: scratch cells zero when the disk boot starts'
              % config, cpu.pc == target and not any(cells),
              'pc=%06x cells=%s' % (cpu.pc, cells))


# The same screens drawn by the original ROM.
def test_real(img, srows_lo, sboard_lo, srows_hi):
    rboard, rcpu, rrows = boot('lores', img, True)
    check('S14 lores: screen text identical to the real ROM',
          rrows == srows_lo, '%r' % [r.rstrip() for r in rrows[:9]])
    rv, sv = rboard.video, sboard_lo.video
    check('S14 lores: VRAM cells (char, attr) identical to the real ROM',
          rv.vram[:4000] == sv.vram[:4000])
    check('S14 lores: cursor identical to the real ROM',
          rv.crtc.cursor_address == sv.crtc.cursor_address,
          '%x vs %x' % (rv.crtc.cursor_address, sv.crtc.cursor_address))
    rboard, rcpu, rrows = boot('hires', img, True)
    check('S14 hires: decoded text identical to the real ROM',
          rrows == srows_hi, '%r' % [r.rstrip() for r in rrows[:9]])


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    img, labels = assemble()
    test_font(img, labels)
    sboard_lo, srows_lo = test_lores(img)
    _, srows_hi = test_hires(img)
    test_scratch_cleared(img, labels)
    if os.path.exists(ROM_LO) and os.path.exists(ROM_HI):
        test_real(img, srows_lo, sboard_lo, srows_hi)
    print('test_boot_s14: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
