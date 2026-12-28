"""S2 gate (docs/02 section 4): on a full lores machine the synthetic ROM
detects the console video card (VRAM probe at 0x370000 succeeds), so the
ROM console is the video screen and the SCC stays silent [C: real-ROM
lores/hires early-boot trace: SCC empty, banner on the video screen;
the banner text itself is pinned by S1 on the server config]. It still
programs the CRTC register file with HD6845_PARAMS and enables the
Z8010 MMU with the expected descriptors. All observable state is
checked against the pins in Commodore_900/docs/07 sections 2, 4, 5."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402

kit = z8asm._load_kit()
from c900.machine import make_machine  # noqa: E402  (oracle repo on path)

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


# Run up to the disk boot, then look at the registers of the video chip and
# of the memory management unit.
def test_s2():
    src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
    with open(src) as f:
        a = Assembler()
        img = a.assemble(f.read())
    check('S2: image is 0x8000', len(img) == 0x8000, hex(len(img)))
    cpu, bus, board = make_machine(config='lores', boot_roms=None)
    board.reset(rom_image=img)
    stop = a.labels['disk_boot']
    err = None
    for _ in range(300000):
        try:
            board.step()
        except Exception as e:              # visible error, not a guess
            err = e
            break
        if cpu.pc == stop:
            break
    check('S2: no core error', err is None, repr(err))
    check('S2: reached disk boot after init', cpu.pc == stop, hex(cpu.pc))
    text = board.scc_console.text()
    check('S2: SCC silent on video configs (console is the screen)',
          text == '', repr(text))
    crtc = board.video.crtc
    check('S2: CRTC R0/R1/R6/R9 programmed',
          crtc.regs[0] == 0x61 and crtc.regs[1] == 0x50
          and crtc.regs[6] == 0x19 and crtc.regs[9] == 0x0D,
          ' '.join('%02X' % crtc.regs[i] for i in range(16)))
    mmu = board.mmus[0][0]
    check('S2: MMU mode MSEN|TRNS', mmu.mode & 0xC0 == 0xC0, hex(mmu.mode))
    check('S2: seg 1 descriptor base 0x68 limit 0x17',
          mmu.desc[1][0] == 0x68 and mmu.desc[1][1] == 0x17,
          repr(mmu.desc[1]))
    check('S2: seg 8 identity descriptor (base 8<<8)',
          mmu.desc[8][0] == 0x0800 and mmu.desc[8][1] == 0xFF,
          repr(mmu.desc[8]))


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s2()
    print('test_boot_s2: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
