"""S1 gate (docs/02 section 4): the synthetic ROM resets from its PSA,
inits the SCC console and prints the diagnostics banner; the SCC
transcript must equal the real ROM's boot-block prefix byte-for-byte
[C: test_boot_coherent.py banner pins].

Runs on the oracle native core with minimal SCC I/O hooks:
0x0101 read -> RR0 0x04 (TX ready), 0x0111 write -> transcript byte.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402

kit = z8asm._load_kit()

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
    c = kit.fresh()
    c.mem[0:len(img)] = img
    tx = bytearray()

    def io_read_b(mode, addr):
        if addr == 0x0101:
            return 0x04                    # RR0: TX buffer empty
        return 0xFF                        # open bus [C]

    def io_read_w(mode, addr):
        return 0xFFFF

    def io_write_b(mode, addr, val):
        if addr == 0x0111:
            tx.append(val & 0xFF)

    def io_write_w(mode, addr, val):
        pass                               # WR0/WRn selects are byte writes

    c.io_read_b = io_read_b
    c.io_read_w = io_read_w
    c.io_write_b = io_write_b
    c.io_write_w = io_write_w
    c.fcw = (img[2] << 8) | img[3]
    c.pc = (img[6] << 8) | img[7]
    check('S1: reset FCW from PSA', c.fcw == 0xC000, hex(c.fcw))
    check('S1: reset PC from PSA', c.pc == 0x20, hex(c.pc))
    for _ in range(20000):
        c.step()
        if c.pc == park:                   # reached disk_boot (S3)
            break
    check('S1: reached disk boot after banner', c.pc == park, hex(c.pc))
    check('S1: SCC transcript starts with the boot-block banner',
          bytes(tx).startswith(BANNER), repr(bytes(tx)))


def run():
    test_s1_banner()
    print('test_boot_s1: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
