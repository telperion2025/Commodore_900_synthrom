"""Assembler unit suites (docs/01 section 6).

Three layers: encode vectors (cross-checked against the conformance
suite's asm() calls and hardcoded hex), execute-in-core behaviour via the
oracle's native core, and a full image smoke test (PSA boot + lo/hi
split round-trip).
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler, AsmError  # noqa: E402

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


# Assemble a few lines and return the result as a list of words.
def asm_words(source):
    a = Assembler()
    img = a.assemble(source)
    words = [(img[i] << 8) | img[i + 1] for i in range(0, a.size, 2)]
    return words, a


# ------------------------------------------------------- encode vectors

def test_encode_vectors():
    # ld r0,#0x1234 (the synthetic-ROM smoke pair from the emulator tests)
    words, _ = asm_words('ld r0, #0x1234\nld r1, #0xBEEF\njr AL, .\n')
    check('ld r0,#0x1234 words', words[0:2] == [0x2100, 0x1234],
          ' '.join('%04X' % w for w in words))
    check('ld r1,#0xBEEF words', words[2:4] == [0x2101, 0xBEEF])
    # jr is next-PC-relative [C: _ops.py ZE_cccc_dsp8]: self-loop = dsp -1
    check('jr AL,. self-loop', words[4:5] == [0xE8FF], '%04X' % words[4])

    # the longest jumps that fit into the field, both ways
    words, _ = asm_words('jr AL, far\n' + 'nop\n' * 127 + 'far: nop\n')
    check('jr 127 words forward', words[0] == 0xE87F, '%04X' % words[0])
    words, _ = asm_words('back: nop\n' + 'nop\n' * 126 + 'jr AL, back\n')
    check('jr 128 words back', words[127] == 0xE880, '%04X' % words[127])
    # the calr field is subtracted from the pc [C: i_calr]
    words, _ = asm_words('calr far\nnop\nfar: calr far\n')
    check('calr one word forward', words[0] == 0xDFFF, '%04X' % words[0])
    check('calr to itself', words[2] == 0xD001, '%04X' % words[2])

    # cross-check against the kit kernel itself [C: conformance suite]
    words, _ = asm_words('add r4, @r2\n')
    check('add rd,@rs matches kit asm()',
          words == [kit.asm('Z01_ssN0_dddd', s=2, d=4)])
    words, _ = asm_words('ld r5, @r2\n')
    check('ld rd,@rs matches kit asm()',
          words == [kit.asm('Z21_ssN0_dddd', s=2, d=5)])
    words, _ = asm_words('ldb r10b, #0x5A\n')
    check('ldb rbd,imm8 packed form',
          words == [kit.asm('ZC_dddd_imm8', d=10, imm=0x5A)])
    words, _ = asm_words('sub r4, #0x0021\n')
    check('sub rd,imm16', words[0:2] == [kit.asm('Z03_0000_dddd_imm16', d=4),
                                         0x0021])
    words, _ = asm_words('jp T, 0x0020\n')
    # 0x20 fits the short DA form: one word (seg 0 << 8) | 0x20
    check('jp T,addr short DA', words == [kit.asm('Z5E_0000_cccc_addr', c=8),
                                          0x0020],
          ' '.join('%04X' % w for w in words))
    words, _ = asm_words('out 0x0500, r3\n')
    check('out imm16,rs', words[0:2] == [kit.asm('Z3B_ssss_0110_imm16', s=3),
                                         0x0500])
    # directives
    words, _ = asm_words('dw 0xE81B, 0xC000\ndb 1, 2\nascii "AB"\n')
    check('dw/db/ascii bytes', words == [0xE81B, 0xC000, 0x0102, 0x4142],
          ' '.join('%04X' % w for w in words))


# ------------------------------------------------------ execute-in-core

# Run a small program on the emulator's CPU. This finds errors that the
# comparison with asm() cannot find, such as swapped operands.
def test_execute_in_core():
    src = ('ld r0, #0x1234\n'
           'ld r1, #0xBEEF\n'
           'add r0, r1\n'
           'ld r2, #0x0040\n'
           'ld @r2, r0\n'
           'ld r3, @r2\n'
           'jr AL, done\n'
           'ld r4, #0xDEAD\n'  # must be jumped over
           'done:\n'
           'jr AL, done\n')
    words, _ = asm_words(src)
    c = kit.fresh()
    kit.load(c, words, 0)
    c.pc = 0
    for _ in range(8):
        c.step()
    check('exec: r0 = 0x1234+0xBEEF', c.rw(0) == 0xD123, hex(c.rw(0)))
    check('exec: store/load via @r2', c.rw(3) == 0xD123, hex(c.rw(3)))
    check('exec: jr skipped the DEAD load', c.rw(4) == 0, hex(c.rw(4)))
    check('exec: parked at done (0x18)', c.pc == 0x18, hex(c.pc))


# ---------------------------------------------------------- image smoke

# Build the smallest possible ROM, check its bytes, and let the CPU start
# from it.
def test_image_smoke():
    src = ('org 0\n'
           'dw 0xE81B, 0xC000\n'          # PSA: reserved, FCW
           'dw 0x0000, 0x0020\n'          # reset PC long: seg 0, off 0x20
           'org 0x20\n'
           'ld r0, #0x1234\n'
           'ld r1, #0xBEEF\n'
           'self:\n'
           'jr AL, self\n')
    a = Assembler()
    img = a.assemble(src)
    check('image is 0x8000', len(img) == 0x8000, hex(len(img)))
    check('PSA word0', img[0] == 0xE8 and img[1] == 0x1B)
    check('PSA FCW', img[2] == 0xC0 and img[3] == 0x00)
    check('reset PC longword', img[4:8] == bytes([0, 0, 0, 0x20]))
    check('code at 0x20', img[0x20:0x24] == bytes([0x21, 0x00, 0x12, 0x34]))
    lo, hi = Assembler.split(img)
    check('split sizes', len(lo) == 0x4000 and len(hi) == 0x4000)
    check('split round-trips to image',
          bytes(b for pair in zip(hi, lo) for b in pair) == img)
    # boot it in the oracle core: FCW/PC from PSA, then execute
    c = kit.fresh()
    c.mem[0:len(img)] = img
    c.fcw = (img[2] << 8) | img[3]
    c.pc = (img[6] << 8) | img[7]
    check('reset FCW from PSA', c.fcw == 0xC000, hex(c.fcw))
    check('reset PC from PSA', c.pc == 0x20, hex(c.pc))
    for _ in range(2):
        c.step()
    check('boot: R0 loaded', c.rw(0) == 0x1234, hex(c.rw(0)))
    check('boot: R1 loaded', c.rw(1) == 0xBEEF, hex(c.rw(1)))


# ------------------------------------------------------------ error laws

# Wrong input must raise AsmError. Silence would mean wrong bytes in the
# ROM.
def test_error_laws():
    def expect_error(label, src):
        try:
            Assembler().assemble(src)
            check(label, False, 'no error raised')
        except AsmError:
            check(label, True)
    expect_error('unknown mnemonic raises', 'frobnicate r0\n')
    expect_error('bad form raises', 'ld r0\n')
    expect_error('jr too far forward raises',
                 'jr AL, far\n' + 'nop\n' * 128 + 'far: nop\n')
    expect_error('jr too far back raises',
                 'back: nop\n' + 'nop\n' * 127 + 'jr AL, back\n')
    expect_error('overflow raises', 'org 0x7FF0\ndw 0,0,0,0,0,0,0,0,0\n')
    # an org that lands inside earlier output must not silently
    # overwrite it (the ROM's fixed-address data blocks once clobbered
    # the tail of the message strings this way)
    expect_error('overlapping org raises',
                 'org 0x100\ndw 1,2,3\norg 0x102\ndw 4\n')


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_encode_vectors()
    test_execute_in_core()
    test_image_smoke()
    test_error_laws()
    print('test_assembler: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
