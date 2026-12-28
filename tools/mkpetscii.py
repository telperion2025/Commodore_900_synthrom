#!/usr/bin/env python3
"""mkpetscii.py - generate the synthetic ROM's PETSCII-style character set.

Source: src/petscii/glyphs.txt, 8x8 text art drawn for this project (see
its header; nothing is copied from a Commodore character ROM).  Two
outputs, both written between marker lines in src/rom/boot.asm:

  1. the PETSCII table (always assembled): two sets of 128 glyphs,
     8 bytes each, bit 7 = leftmost pixel, at PETSCII_BASE:
       set 0 = upper-case/graphics, screen codes 0x00..0x7F
       set 1 = lower/upper-case,    screen codes 0x00..0x7F
     Screen codes 0x80..0xFF are the reverse of 0x00..0x7F; the ROM's
     showcase draws them by complementing, so they are not stored.
  2. --console: the hi-res console records (docs/02 section 3.14 layout,
     66 bytes per code at 0x5000 + code*66) drawn from the PETSCII glyphs
     instead of Spleen, for the PETSCII build (tools/assemble.py
     --petscii).  ASCII maps to the lower/upper-case set; the eight ASCII
     characters PETSCII lacks (backslash ^ _ ` { | } ~) use the extra
     glyphs in glyphs.txt's [ascii] section so Unix text still reads
     right.

Each 8x8 glyph fills the whole 16x22 cell: pixels doubled across, rows
stretched (scanline s shows source row s*8//22), so block and line
graphics join up between cells as on a Commodore screen.  The console
records are also moved 1 px right, centring the text glyphs (which leave
column 7 blank) in the cell; that also keeps their stems off the
even-pixel grid of a doubled 8x8 font, which check_rom_bytes.py showed
coincide in 16+ byte runs with the C900 EPROM's own hi-res glyphs.

Usage:
  python3 tools/mkpetscii.py               print the table block
  python3 tools/mkpetscii.py --write       replace the table block in boot.asm
  python3 tools/mkpetscii.py --check       exit 1 if boot.asm's block differs
  python3 tools/mkpetscii.py --console     print the PETSCII console font block
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
SRC = os.path.join(ROOT, 'src', 'petscii', 'glyphs.txt')
ASM = os.path.join(ROOT, 'src', 'rom', 'boot.asm')

PETSCII_BASE = 0x2E00  # address of the table in the ROM
FONT_BASE = 0x5000  # hi-res font, as in mkfont.py
REC = 66
ROWS = 22
BEGIN = '; ---- BEGIN GENERATED PETSCII (tools/mkpetscii.py --write; do not edit) ----'
END = '; ---- END GENERATED PETSCII ----'
FONT_BEGIN = '; ---- BEGIN GENERATED FONT (tools/mkfont.py --write; do not edit) ----'
FONT_END = '; ---- END GENERATED FONT ----'


def parse(path=SRC):
    """-> {section: {code: (name, [8 row bytes])}}"""
    secs = {}
    sec = None
    cur = None
    with open(path, encoding='ascii') as f:
        # A line is one of four things: a comment, a section name in
        # brackets, a row of eight "#" and "." characters, or a line with a
        # code and a name that starts a new glyph. A row can begin with "#"
        # like a comment, so the length and the characters decide.
        for n, line in enumerate(f, 1):
            line = line.rstrip('\n')
            if not line.strip() or (line.startswith('#')
                                     and not (len(line) == 8 and set(line) <= set('#.'))):
                continue
            if line.startswith('['):
                sec = secs.setdefault(line.strip('[]'), {})
                continue
            if set(line) <= set('#.') and len(line) == 8:
                if cur is None or len(cur[2]) == 8:
                    raise SystemExit('%s:%d: stray bitmap row' % (path, n))
                cur[2].append(int(line.replace('#', '1').replace('.', '0'), 2))
                continue
            if cur is not None and len(cur[2]) != 8:
                raise SystemExit('%s:%d: glyph %02X has %d rows'
                                 % (path, n, cur[0], len(cur[2])))
            code, _, name = line.partition(' ')
            cur = (int(code, 16), name, [])
            if cur[0] in sec:
                raise SystemExit('%s:%d: duplicate code %02X' % (path, n, cur[0]))
            sec[cur[0]] = (name, cur[2])
    if cur is not None and len(cur[2]) != 8:
        raise SystemExit('%s: last glyph short' % path)
    return secs


def sets(secs=None):
    """-> (upper, lower): 128 x 8-byte glyph lists, and the names."""
    secs = secs or parse()
    up = secs['upper']
    missing = [c for c in range(128) if c not in up]
    if missing:
        raise SystemExit('[upper] lacks codes %s' % missing)
    upper = [list(up[c][1]) for c in range(128)]
    names = [up[c][0] for c in range(128)]
    # The second set starts as a copy of the first. The [lower] section
    # replaces the glyphs that differ, and the capital letters move up by
    # 0x40.
    lower = [list(g) for g in upper]
    lnames = list(names)
    for c, (name, rows) in secs.get('lower', {}).items():
        lower[c] = list(rows)
        lnames[c] = name
    for c in range(0x01, 0x1B):          # capitals move to 0x41..0x5A
        lower[0x40 + c] = list(upper[c])
        lnames[0x40 + c] = names[c]
    return (upper, names), (lower, lnames)


# Text of the block for boot.asm: the two sets, the flag for the PETSCII
# build, and two small tables that spare the ROM a multiplication and a
# loop for every line it draws.
def table_block(petscii_build=False):
    (upper, names), (lower, lnames) = sets()
    out = [BEGIN,
           '; PETSCII-style character set, drawn for this project',
           '; (src/petscii/glyphs.txt; no Commodore bitmap copied).',
           '; Two sets of 128 glyphs x 8 bytes, bit 7 = leftmost pixel:',
           '; set 0 upper-case/graphics, set 1 lower/upper-case.',
           '        org 0x%04X' % PETSCII_BASE,
           'petscii_tab:']
    for s, (glyphs, nm) in enumerate(((upper, names), (lower, lnames))):
        out.append('        ; ---- set %d' % s)
        for c in range(128):
            out.append('        db %s ; %02X %s' % (
                ','.join('0x%02x' % b for b in glyphs[c]), c, nm[c]))
    out += ['petscii_flag:',
            '        dw %d                    ; 1 = PETSCII build (showcase on)'
            % (1 if petscii_build else 0),
            'ps_rowmap:                      ; scanline s -> source row s*8//22',
            '        dw ' + ','.join(str(s * 8 // ROWS) for s in range(ROWS)),
            'ps_dbl:                         ; byte -> pixels doubled to a word']
    dbl = [double(b) for b in range(256)]
    for i in range(0, 256, 8):
        out.append('        dw ' + ','.join('0x%04x' % w for w in dbl[i:i + 8]))
    out.append(END)
    return '\n'.join(out) + '\n'


# Make a 16-bit word from a byte, with every pixel twice as wide.
def double(b):
    w = 0
    for i in range(8):
        if b & (0x80 >> i):
            w |= 0xC000 >> (2 * i)
    return w


def stretch(rows):
    """8 row bytes -> 22 scanline words (pixels doubled, rows stretched)."""
    return [double(rows[s * 8 // ROWS]) for s in range(ROWS)]


# ASCII code to screen code in the lower/upper-case set. Codes that are
# missing here have no PETSCII form and come from the [ascii] section.
ASCII_TO_LOWER_SET = {}
for _c in range(0x20, 0x40):
    ASCII_TO_LOWER_SET[_c] = _c                 # space .. ?
ASCII_TO_LOWER_SET[0x40] = 0x00                 # @
for _c in range(0x41, 0x5B):
    ASCII_TO_LOWER_SET[_c] = _c                 # A..Z -> 0x41..0x5A
ASCII_TO_LOWER_SET[0x5B] = 0x1B                 # [
ASCII_TO_LOWER_SET[0x5D] = 0x1D                 # ]
for _c in range(0x61, 0x7B):
    ASCII_TO_LOWER_SET[_c] = _c - 0x60          # a..z -> 0x01..0x1A


def console_glyphs():
    """{ascii code: 8 row bytes} for 0x20..0x7E.  None of them inks
    column 7, so console_block can centre them in the cell."""
    secs = parse()
    _, (lower, _) = sets(secs)
    extra = secs.get('ascii', {})
    g = {}
    for c in range(0x20, 0x7F):
        if c in ASCII_TO_LOWER_SET:
            g[c] = lower[ASCII_TO_LOWER_SET[c]]
        elif c in extra:
            g[c] = extra[c][1]
        else:
            raise SystemExit('no glyph for ASCII %02X' % c)
        if any(b & 1 for b in g[c]):
            raise SystemExit('console glyph %02X inks column 7' % c)
    return g


# Text of the hi-res font block for the PETSCII build. It takes the place
# of the block that mkfont.py makes, with the same layout.
def console_block():
    g = console_glyphs()
    out = [FONT_BEGIN,
           '; Hi-res console font (PETSCII build): the PETSCII-style glyphs',
           '; of src/petscii/glyphs.txt, lower/upper-case set, pixels doubled',
           '; across, rows stretched to the 22 scanlines, centred (1 px right:',
           '; the text glyphs leave column 7 blank).  One 66-byte',
           '; record per code at font_base + code*66; word 4 = (code<<8)|0x10,',
           '; words 9..30 = scanlines (docs/02 section 3.14).',
           '        org 0x%04X' % (FONT_BASE + 0x20 * REC),
           'font_first:']
    for c in range(0x20, 0x7F):
        words = [0] * 33
        words[4] = (c << 8) | 0x0010
        words[9:9 + ROWS] = [w >> 1 for w in stretch(g[c])]  # one pixel to the right
        data = []
        for w in words:
            data += [w >> 8, w & 0xFF]
        ch = chr(c)
        out.append('        ; 0x%02X %s' % (c, repr(ch)))
        for i in range(0, REC, 22):
            out.append('        db ' + ','.join('0x%02x' % b
                                                for b in data[i:i + 22]))
    out.append(FONT_END)
    return '\n'.join(out) + '\n'


# Replace the text from one marker line to the other. Both must be there.
def splice(text, begin, end, block):
    a = text.index(begin)
    b = text.index(end, a) + len(end) + 1
    return text[:a] + block + text[b:]


def petscii_source(text):
    """boot.asm text -> the PETSCII build's source: showcase flag on and
    the hi-res console font drawn from the PETSCII glyphs."""
    text = splice(text, BEGIN, END, table_block(petscii_build=True))
    return splice(text, FONT_BEGIN, FONT_END, console_block())


def main(argv):
    block = table_block()
    if '--console' in argv:
        sys.stdout.write(console_block())
        return 0
    if '--write' in argv or '--check' in argv:
        with open(ASM) as f:
            text = f.read()
        new = splice(text, BEGIN, END, block)
        if '--check' in argv:
            if new != text:
                print('boot.asm PETSCII block differs from mkpetscii output')
                return 1
            return 0
        with open(ASM, 'w') as f:
            f.write(new)
        return 0
    sys.stdout.write(block)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
