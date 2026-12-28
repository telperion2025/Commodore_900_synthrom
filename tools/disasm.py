#!/usr/bin/env python3
"""disasm.py - minimal Z8001 disassembler for ROM analysis.

Decodes word1 against the MAME handler table (opmap.json via the oracle
kit), prints the mnemonic with trailing operand words. Used to decode
the official boot ROM's loader (docs/02 S4). Stdlib only.

Usage: python3 tools/disasm.py ROM.bin START END   (byte offsets, hex ok)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

import z8asm  # noqa: E402


# Turn the handler names into bit patterns: a mask with the fixed bits of
# the first word, and the value those bits must have.
def build_patterns(kit):
    import json
    path = os.path.join(kit._CORE_DIR, 'opmap.json')
    with open(path) as f:
        raw = json.load(f)
    pats = []
    for handler, mnem in raw['handlers']:
        if not handler:
            continue
        toks = handler.split('_')
        prefix = toks[0][1:]
        mask = 0
        val = 0
        nib = 3  # position in the word, 3 = the top four bits
        for ch in prefix:
            mask |= 0xF << (4 * nib)
            val |= int(ch, 16) << (4 * nib)
            nib -= 1
        for tok in toks[1:]:
            # These tokens stand for the words that follow, so the first
            # word is done.
            if tok in ('imm8', 'imm16', 'imm32', 'addr', 'dsp16'):
                break
            shift = 4 * nib
            if tok in ('dddd', 'ssss', 'aaaa', 'bbbb', 'rrrr', 'cccc',
                       'ddN0', 'ssN0', 'imm4', 'imm4m1', 'nmin1',
                       'imm1or2', 'x000', 'xxxx', 'dsp8', 'dsp12'):
                pass                            # wildcard nibble
            elif len(tok) == 4 and all(c in '01' for c in tok):
                mask |= 0xF << shift
                val |= int(tok, 2) << shift    # binary token = fixed bits
            elif len(tok) == 4 and all(c in '0123456789abcdef' for c in tok):
                mask |= 0xF << shift
                val |= int(tok, 16) << shift   # hex token = fixed nibble
            elif tok in ('0ccc', '1ccc', '00ii', '01ii', '00I0', '01I0',
                         '10I0', '11I0', '0dsp7', '1dsp7'):
                mask |= 0xF << shift            # partially fixed: keep wild
            nib -= 1
            if nib < 0:
                break
        pats.append((mask, val, handler, mnem))
    return pats


# Decode from start to end and return one line of text for each
# instruction. If several patterns fit, the one with the most fixed bits is
# the right one.
def disasm(img, start, end, pats):
    out = []
    a = start
    while a < end:
        w = (img[a] << 8) | img[a + 1]
        best = None
        for mask, val, handler, mnem in pats:
            if (w & mask) == val:
                if best is None or bin(mask).count('1') > bin(best[0]).count('1'):
                    best = (mask, val, handler, mnem)
        # Not an instruction of the table: print the word and try the next
        # one.
        if best is None:
            out.append('%04x: %04x  ???' % (a, w))
            a += 2
            continue
        _, _, handler, mnem = best
        toks = handler.split('_')[1:]
        trailing = []
        for tok in toks:
            if tok in ('imm8', 'imm16', 'imm32', 'addr', 'dsp16'):
                trailing.append(tok)
        # One word is printed for each such token. A 32-bit value or a long
        # address has two, so its second word appears as an instruction of
        # its own.
        words = [w]
        for t in trailing:
            if a + 2 * len(words) + 1 < len(img):
                words.append((img[a + 2 * len(words)] << 8)
                             | img[a + 2 * len(words) + 1])
        extra = ' '.join('%04x' % x for x in words[1:])
        out.append('%04x: %s  %-28s %s' % (a, ' '.join('%04x' % x for x in words),
                                           mnem, extra))
        a += 2 * len(words)
    return out


def main():  # arguments: image, start, end
    path = sys.argv[1]
    start = int(sys.argv[2], 0)
    end = int(sys.argv[3], 0)
    with open(path, 'rb') as f:
        img = f.read()
    kit = z8asm._load_kit()
    pats = build_patterns(kit)
    for line in disasm(img, start, end, pats):
        print(line)


if __name__ == '__main__':
    main()
