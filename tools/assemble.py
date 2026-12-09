#!/usr/bin/env python3
"""assemble.py - CLI front-end for z8asm (docs/01 section 2).

Usage:
  python3 tools/assemble.py SRC.asm -o OUT.bin [--split PREFIX]

Emits one 0x8000-byte ROM image, or with --split the interleaved EPROM
pair PREFIX-L.bin / PREFIX-H.bin (even bytes -> H, odd -> L).
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

import z8asm  # noqa: E402


def main():
    ap = argparse.ArgumentParser(prog='assemble.py')
    ap.add_argument('src')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--split', metavar='PREFIX',
                    help='also write PREFIX-L.bin / PREFIX-H.bin EPROM pair')
    args = ap.parse_args()
    with open(args.src) as f:
        source = f.read()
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
