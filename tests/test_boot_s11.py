"""S11 gate (docs/02 section 3.11): RAM-size independence.

The real ROM sizes RAM by probing segments 8..31 (0x5555/0xAAAA at
offset 0), prints "<n*64>K OK", and places the seg-1 parameter block at
phys top-0x1C00 (0xFE400 at 512K, 0x17E400 at 1MB).  Its param block also
carries RAM-size-dependent fields [C: real-ROM entry RAM at
512/768/1024/1536K]:
  pb+0x11E2 = seg-1 base hi byte = segcount + 7
  pb+0x1212 = pb+0x121A = pb+0x17F2 = segcount/4 + 2
The real ROM does not boot below 512K (parks in the failure path);
2MB hangs in its own memory test.  Synth pins: entry RAM
0x80000..top byte-identical to the real ROM at 512/768/1024/1536K,
SCC transcript and PDMAC command log identical, entry pc 0x300000.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
import entry_ram  # noqa: E402
from z8asm import Assembler  # noqa: E402

z8asm._load_kit()
from c900.machine import make_machine  # noqa: E402
from c900.storage.hdc import HardDiskController  # noqa: E402

ORACLE = z8asm.oracle_repo()
ROM_DIR = z8asm.rom_dir()
ROM_LO = os.path.join(ROM_DIR, 'EPROM_C_900_boot-L_V_1.0.bin')
ROM_HI = os.path.join(ROM_DIR, 'EPROM_C_900_boot-H_V_1.0.bin')
IMAGE = os.path.join(ORACLE, 'assets', 'Coherent.0.7.3.Vol1.Hi.Res.bin')

# Results of this file. The count is in a list so that check can change it
# without a global statement.
PASS = [0]
FAILURES = []
SIZES = (512, 768, 1024, 1536)


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Boot one of the two ROMs with kb KB of memory. The last result is the
# whole RAM at the moment the kernel starts.
def boot_once(real, kb, maxsteps=12_000_000):
    kw = dict(config='server', ram_kb=kb, hd_image=IMAGE)
    if real:
        cpu, bus, board = make_machine(boot_roms=(ROM_LO, ROM_HI), **kw)
    else:
        src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
        with open(src) as f:
            img = Assembler().assemble(f.read())
        cpu, bus, board = make_machine(boot_roms=None, **kw)
        board.reset(rom_image=img, ram_kb=kb)
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    for _ in range(maxsteps):
        board.step()
        if (cpu.pc >> 16) == 0x30:
            break
    top = 0x80000 + kb * 1024
    return (cpu.pc, list(hdc.command_log), board.scc_console.text(),
            bytes(bus.mem[0x80000:top]))


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    for kb in SIZES:
        spc, slog, stext, sram = boot_once(False, kb)
        check('S11 %dK: synth boots to 0x300000' % kb, spc == 0x300000,
              'pc=%06x' % spc)
        check('S11 %dK: synth prints %dK OK' % (kb, kb),
              ('Memory test: %dK OK' % kb) in stext, repr(stext[:80]))
        check('S11 %dK: synth command log 126 hd commands' % kb,
              len(slog) == 126 and all(c[0] == 'hd' for c in slog[1:]),
              'cmds=%d' % len(slog))
        if have_roms:
            rpc, rlog, rtext, rram = boot_once(True, kb)
            check('S11 %dK: entry pc identical' % kb, spc == rpc, hex(rpc))
            check('S11 %dK: SCC transcript identical' % kb, stext == rtext)
            check('S11 %dK: command log identical' % kb, slog == rlog)
            ndiff, _ = entry_ram.compare(sram, rram,
                                         top=0x80000 + kb * 1024)
            check('S11 %dK: entry RAM identical (except unread template'
                  ' bytes, left zero)' % kb, ndiff == 0,
                  '%d diff bytes' % ndiff)
    print('test_boot_s11: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
