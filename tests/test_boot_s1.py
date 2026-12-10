"""S1 gate (docs/02 section 4): on the bare server config (no video
card, so the VRAM probe fails open-bus and the ROM console is the SCC)
the synthetic ROM resets from its PSA, inits the SCC console and prints
the diagnostics banner; the SCC transcript must equal the real ROM's
boot-block prefix byte-for-byte [C: test_boot_coherent.py banner pins].

Runs on the full oracle machine (config='server') so the video-probe
open bus behaves exactly as on the real bare hardware.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402
from c900.machine import make_machine  # noqa: E402  (oracle repo on path)

PASS = [0]
FAILURES = []


def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


BANNER = b'\r\nCommodore C900 diagnostics V1.0 (6/14/85)\r\n'  # leading CRLF [C: real-ROM SCC transcript]


def boot_s1_image():
    src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
    with open(src) as f:
        source = f.read()
    a = Assembler()
    img = a.assemble(source)
    return img, a.labels.get('disk_boot', 0)


def test_s1_banner():
    img, park = boot_s1_image()
    check('S1: image is 0x8000', len(img) == 0x8000, hex(len(img)))
    cpu, bus, board = make_machine(config='server', boot_roms=None)
    board.reset(rom_image=img)
    check('S1: reset FCW from PSA', cpu.fcw == 0xC000, hex(cpu.fcw))
    check('S1: reset PC from PSA', cpu.pc == 0x20, hex(cpu.pc))
    for _ in range(300000):
        board.step()
        if cpu.pc == park:                   # reached disk_boot (S3)
            break
    check('S1: reached disk boot after banner', cpu.pc == park, hex(cpu.pc))
    tx = board.scc_console.text().encode('latin-1')
    check('S1: SCC transcript starts with the boot-block banner',
          tx.startswith(BANNER), repr(tx[:60]))


def run():
    test_s1_banner()
    print('test_boot_s1: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
