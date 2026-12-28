"""S12 gate (docs/02 section 3.12): sub-512K RAM rejection.

The real ROM's memory test walks segments 8..0x0F (the first 512K bank)
and requires all of them; on the first missing segment it prints
"\r\nRAM ERROR   BANK:CHIP= XX\r\n" (XX = 2*(8+count) as two uppercase
hex digits) followed by "Manual boot required - hit any key twice when
ready.\r\n", issues no disk commands and parks in its key-wait loop
[C: real-ROM SCC transcripts at 64/128/256/384K].  Synth pins: identical
SCC transcript, zero PDMAC commands, not halted, at every sub-512K size;
with the EPROMs present the real ROM's run is compared directly.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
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
LOW_SIZES = (64, 128, 256, 384)
# The two digits that the message shows for each memory size.
BANK_HEX = {64: '12', 128: '14', 256: '18', 384: '1C'}


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


def expected_text(kb):
    return ('\r\nCommodore C900 diagnostics V1.0 (6/14/85)\r\n'
            'Memory test: \r\nRAM ERROR   BANK:CHIP= %s\r\n'
            'Manual boot required - hit any key twice when ready.\r\n'
            % BANK_HEX[kb])


# Run one of the two ROMs. With so little memory it never reaches a kernel,
# so the run normally ends at maxsteps.
def boot_once(real, kb, maxsteps=20_000_000):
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
    return cpu.pc, cpu.halt, len(hdc.command_log), board.scc_console.text()


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    for kb in LOW_SIZES:
        spc, sh, sn, stext = boot_once(False, kb)
        check('S12 %dK: synth SCC = RAM ERROR transcript' % kb,
              stext == expected_text(kb), repr(stext))
        check('S12 %dK: synth issues no disk commands, not halted' % kb,
              sn == 0 and not sh, 'cmds=%d halt=%s' % (sn, sh))
        if have_roms:
            rpc, rh, rn, rtext = boot_once(True, kb)
            check('S12 %dK: SCC identical to real ROM' % kb, stext == rtext,
                  repr((stext[-60:], rtext[-60:])))
            check('S12 %dK: real ROM also issues no commands' % kb,
                  rn == 0 and sn == rn)
    print('test_boot_s12: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
