#!/usr/bin/env python3
"""assemble.py - CLI front-end for z8asm (docs/01 section 2).

Usage:
  python3 tools/assemble.py SRC.asm -o OUT.bin [--split PREFIX] [--petscii]

Emits one 0x8000-byte ROM image, or with --split the interleaved EPROM
pair PREFIX-L.bin / PREFIX-H.bin (even bytes -> H, odd -> L).

--petscii builds the PETSCII variant (tools/mkpetscii.py): the hi-res
console draws text with the PETSCII-style glyphs instead of Spleen, and
the boot screen shows both PETSCII-style sets in full.  The default build
is unchanged by the option's existence.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

import z8asm  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mkpetscii  # noqa: E402


# Read the source, assemble it, and write the image and, if asked for, the
# two halves for the EPROMs. Returns the exit code: 1 for an error in the
# source.
def main():
    ap = argparse.ArgumentParser(prog='assemble.py')
    ap.add_argument('src')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--split', metavar='PREFIX',
                    help='also write PREFIX-L.bin / PREFIX-H.bin EPROM pair')
    ap.add_argument('--petscii', action='store_true',
                    help='PETSCII build: PETSCII-style console font and '
                         'the full-set showcase on the hi-res screen')
    args = ap.parse_args()
    with open(args.src) as f:
        source = f.read()
    # The variant is made in the source text: two generated blocks are
    # replaced before the assembler sees them. boot.asm itself does not
    # change.
    if args.petscii:
        source = mkpetscii.petscii_source(source)
    a = z8asm.Assembler()
    try:
        img = a.assemble(source)
    except z8asm.AsmError as e:
        print('assemble: error: %s' % e, file=sys.stderr)
        return 1
    with open(args.out, 'wb') as f:
        f.write(img)
    print('assemble: %s <- %s (0x%X bytes, %d labels)'
          % (args.out, args.src, len(img), len(a.labels)))
    if args.split:
        lo, hi = z8asm.Assembler.split(img)
        with open(args.split + '-L.bin', 'wb') as f:
            f.write(lo)
        with open(args.split + '-H.bin', 'wb') as f:
            f.write(hi)
        print('assemble: %s-L.bin / %s-H.bin (0x%X bytes each)'
              % (args.split, args.split, len(lo)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
