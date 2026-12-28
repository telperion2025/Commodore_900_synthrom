"""S4 gate (docs/02 section 4, docs/03): structural boot-block load-table
walk in the synthetic ROM.

Boots the synthetic ROM on a server machine with the real Coherent
image attached and checks [C: real-ROM command log + entry snapshot,
captured from the pinned EPROMs]:
  - the full PDMAC command log is identical to the real ROM's ROM-issued
    entries: fd READ lba 2 (0x92, no floppy), hd 0x0C, hd READ lba 2,
    hd READ lba 25 (root dir), hd READ lba 16 (inode sector), then 121
    single-sector reads in load-table order
    1242, 1234..1241, 1243, 1232, 1244..1353, all n=1 DMA 0x080400;
  - the kernel is entered at logical 0x300000 (segment 0x30 mapped to
    physical 0x80000) and starts booting along the real ROM's path
    (first seg-0x30 pcs 0x300000, 0x300004, 0x30085c);
  - the ROM banner + memory line on the SCC.

[TBD] full kernel banner + idle park at 0x300fc2 additionally needs the
real ROM's RAM parameter blocks (seg-1 block at phys 0x17E400, vector
table at phys 0xC0000) and device-register-test side effects; see
docs/03 section 6.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402

kit = z8asm._load_kit()
from c900.machine import make_machine  # noqa: E402
from c900.storage.hdc import HardDiskController  # noqa: E402

# Results of this file. The count is in a list so that check can change it
# without a global statement.
PASS = [0]
FAILURES = []

KERNEL_ENTRY_PC = 0x300000
# first seg-0x30 pcs of the real-ROM kernel run [C: pc trace]
KERNEL_PATH_HEAD = [0x300000, 0x300004, 0x30085C]

# The blocks of the kernel file, in the order in which the ROM reads them.
# Block 1242 is the list of indirect blocks and therefore comes first.
CHAIN = ([1242] + list(range(1234, 1242)) + [1243, 1232]
         + list(range(1244, 1354)))
EXPECTED_LOG = ([('fd', 0x08, 2, 1, 0x080400),
                 ('hd', 0x0C, 0, 1, 0x080400),
                 ('hd', 0x08, 2, 1, 0x080400),
                 ('hd', 0x08, 25, 1, 0x080400),
                 ('hd', 0x08, 16, 1, 0x080400)]
                + [('hd', 0x08, lba, 1, 0x080400) for lba in CHAIN])


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Collect the first three addresses that the CPU visits in the kernel. If
# they are right, the entry point is in the right place in memory.
def test_s4():
    src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
    with open(src) as f:
        a = Assembler()
        img = a.assemble(f.read())
    cpu, bus, board = make_machine(config='server', boot_roms=None)
    board.reset(rom_image=img)
    err = None
    seg30_pcs = []
    for _ in range(30_000_000):
        try:
            board.step()
        except Exception as e:
            err = e
            break
        if cpu.pc >> 16 == 0x30:
            seg30_pcs.append(cpu.pc)
            if len(seg30_pcs) >= 3:
                break
        if cpu.halt:
            break
    check('S4: no core error', err is None, repr(err))
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    log = hdc.command_log
    check('S4: command log == real-ROM ROM-issued entries (%d)'
          % len(EXPECTED_LOG), log == EXPECTED_LOG,
          'got %d: %s' % (len(log), log[:6]))
    text = board.scc_console.text()
    check('S4: ROM banner on SCC',
          'Commodore C900 diagnostics V1.0 (6/14/85)' in text, repr(text[:80]))
    check('S4: memory test line on SCC', 'Memory test: 1024K OK' in text,
          repr(text))
    check('S4: kernel entered at logical 0x300000',
          seg30_pcs and seg30_pcs[0] == KERNEL_ENTRY_PC,
          str([hex(p) for p in seg30_pcs]))
    check('S4: kernel follows real-ROM path head',
          seg30_pcs[:len(KERNEL_PATH_HEAD)] == KERNEL_PATH_HEAD,
          str([hex(p) for p in seg30_pcs]))


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s4()
    print('test_boot_s4: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
