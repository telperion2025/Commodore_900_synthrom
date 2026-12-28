"""Disassembler smoke tests (tools/disasm.py): known vectors from the
conformance suite's asm() calls must round-trip to the same handler."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))

import z8asm  # noqa: E402
import disasm  # noqa: E402

kit = z8asm._load_kit()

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


# Build words with the assembler's kernel, take them apart again, and
# compare the names of the instructions.
def test_vectors():
    pats = disasm.build_patterns(kit)
    vectors = [
        (kit.asm('Z21_0000_dddd_imm16', d=7), 0xBEEF, 'ld      rd,imm16'),
        (kit.asm('Z01_ssN0_dddd', s=2, d=4), None, 'add     rd,@rs'),
        (kit.asm('Z9E_0000_cccc', c=8), None, 'ret     cc'),
        (kit.asm('ZE_cccc_dsp8', c=8, dsp=0), None, 'jr      cc,dsp8'),
        (kit.asm('Z3B_ssss_0110_imm16', s=3), 0x0500, 'out     imm16,rs'),
    ]
    for w1, w2, mnem in vectors:
        img = bytearray(16)
        img[0] = (w1 >> 8) & 0xFF
        img[1] = w1 & 0xFF
        if w2 is not None:
            img[2] = (w2 >> 8) & 0xFF
            img[3] = w2 & 0xFF
        lines = disasm.disasm(bytes(img), 0, 8, pats)
        check('disasm %04x -> %s' % (w1, mnem.strip()),
              mnem.split()[0] in lines[0], lines[0])


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_vectors()
    print('test_disasm: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
