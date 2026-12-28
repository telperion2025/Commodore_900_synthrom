#!/usr/bin/env python3
"""check_chargen.py - gate: the PETSCII-style set is not the C64 chargen.

The PETSCII glyphs (src/petscii/glyphs.txt) are drawn for this project.
This gate compares them, glyph by glyph, with the C64 character ROM
(901225-01, fetched at run time with a pinned MD5, never committed):

  - a LETTER, DIGIT or SYMBOL glyph equal to the C64's glyph at the same
    screen code is a finding;
  - so is any run of >= 2 consecutive equal glyphs among them;
  - purely geometric graphics (lines, blocks, quadrants, checkerboards,
    the listed GEOMETRIC codes) may coincide: their shape is fixed by
    what they are (a left half block is the left four columns), and they
    are reported as a count only.

Output names only screen codes and counts, never bitmaps.

Usage: python3 tools/check_chargen.py --chargen FILE
Exit 0 = clean, 1 = findings, 2 = setup error.
"""

import argparse
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mkpetscii  # noqa: E402

C64_MD5 = '12a4202f5331d45af846af6c58fba946'    # chargen 901225-01

# Screen codes whose glyphs are geometry: lines, blocks, quadrants,
# box-drawing pieces, checkerboards and triangles, same in both sets
# except where a set redefines the code.
GEOMETRIC = (set([0x20, 0x40, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48,
                  0x4C, 0x4D, 0x4E, 0x4F, 0x50, 0x52, 0x54, 0x59, 0x5B,
                  0x5C, 0x5D, 0x5F])
             | set(range(0x60, 0x80)))
LOWER_GEOMETRIC = (GEOMETRIC - {0x5F, 0x69, 0x7A}) | {0x5E}


# Compare both sets with the reference and print the codes that are equal.
def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('--chargen', required=True)
    args = ap.parse_args(argv)
    try:
        ref = open(args.chargen, 'rb').read()
    except OSError as e:
        print('setup: %s' % e)
        return 2
    # Without the exact file the result would mean nothing.
    if hashlib.md5(ref).hexdigest() != C64_MD5 or len(ref) != 4096:
        print('setup: chargen pin mismatch')
        return 2
    (upper, _), (lower, _) = mkpetscii.sets()  # the names are not needed
    findings = 0
    geo = 0
    for s, (glyphs, geom) in enumerate(((upper, GEOMETRIC),
                                        (lower, LOWER_GEOMETRIC))):
        same = []
        for c in range(128):
            # The character ROM has 256 glyphs of 8 bytes for each set. The
            # first 128 are the normal ones and the rest are the same in
            # reverse.
            r = list(ref[s * 2048 + c * 8: s * 2048 + c * 8 + 8])
            if glyphs[c] == r:
                if c in geom:
                    geo += 1
                else:
                    same.append(c)
        if same:
            findings += len(same)
            print('set %d: %d letter/symbol glyphs equal the C64 chargen: %s'
                  % (s, len(same), ' '.join('%02X' % c for c in same)))
    print('geometric glyphs equal to the C64 chargen (allowed): %d' % geo)
    print('letter/symbol findings: %d' % findings)
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
