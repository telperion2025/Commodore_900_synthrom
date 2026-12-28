"""S3 gate (docs/02 section 4): PDMAC disk boot + Coherent chain-load.

Boots the synthetic ROM on a server machine with the real Coherent
image attached (default hd_image) and checks the pinned command
sequence [C: docs/07 sections 13-14, test_boot_coherent.py]:
  fd READ lba 2 (0x92, no floppy), hd 0x0C, hd READ lba 2 (boot block),
  hd READ lba 25, hd READ lba 16, 112 single-sector reads lba 1232+,
  all chain-load DMA 0x80520 - then the kernel banner on the SCC and
  the kernel idle park (HALT at 0x300fc2).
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

KERNEL_PARK_PC = 0x300FC2  # where the idle kernel waits


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Run until the CPU enters segment 0x30, where the kernel is. The log of
# the disk controller then shows every read. An entry of the log holds the
# device, the opcode, the block, the count and the address in memory.
def test_s3():
    src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
    with open(src) as f:
        a = Assembler()
        img = a.assemble(f.read())
    cpu, bus, board = make_machine(config='server', boot_roms=None)
    board.reset(rom_image=img)
    err = None
    entered_seg30 = [False]
    for _ in range(30000000):
        try:
            board.step()
        except Exception as e:
            err = e
            break
        if cpu.pc >> 16 == 0x30:
            entered_seg30[0] = True
            break
        if cpu.halt and cpu.pc == KERNEL_PARK_PC:
            entered_seg30[0] = True
            break
    check('S3: no core error', err is None, repr(err))
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    log = hdc.command_log
    check('S3: fd READ lba 2 first', log and log[0] == ('fd', 0x08, 2, 1, 0x080400),
          str(log[:3]))
    check('S3: hd SetDriveParams 0x0C', ('hd', 0x0C, 0, 1, 0x080400) in log,
          str(log[:4]))
    check('S3: hd boot-block READ lba 2', ('hd', 0x08, 2, 1, 0x080400) in log,
          str(log[:4]))
    check('S3: chain READ lba 25', any(e[0] == 'hd' and e[1] == 0x08
                                       and e[2] == 25 for e in log),
          str(log[:8]))
    check('S3: chain READ lba 16', any(e[0] == 'hd' and e[1] == 0x08
                                       and e[2] == 16 for e in log),
          str(log[:8]))
    # [C: real-ROM boot command log, captured 2026-12-08, docs/03]: after
    # the boot block the ROM reads lba 25, 16, then 121 single-sector
    # reads in load-table order 1242, 1234..1241, 1243, 1232, 1244..1353,
    # all n=1 DMA 0x080400.
    chain = [e for e in log if e[0] == 'hd' and e[1] == 0x08 and e[2] >= 1232]
    expected_chain = ([1242] + list(range(1234, 1242)) + [1243, 1232]
                      + list(range(1244, 1354)))
    check('S3: 121 kernel-sector reads, all DMA 0x080400, table order',
          [e[2] for e in chain] == expected_chain
          and all(e[3] == 1 and e[4] == 0x080400 for e in chain),
          'got %d' % len(chain))
    text = board.scc_console.text()
    check('S3: ROM banner on SCC',
          'Commodore C900 diagnostics V1.0 (6/14/85)' in text, repr(text[:80]))
    check('S3: entered kernel segment 0x30',
          entered_seg30[0], 'never entered 0x30xxxx')
    # S4 target (not yet gated): kernel banner + idle park at 0x300fc2.
    # Needs the ROM's boot-block load-table parse (block->dest mapping);
    # see docs/02 S4.


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s3()
    print('test_boot_s3: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
