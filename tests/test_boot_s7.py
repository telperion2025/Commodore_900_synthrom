"""S7 gate (docs/02 section 3.7): manual-boot failure path.

Boots the synthetic ROM on a server machine whose HD image has the root
dir sector zeroed ("coherent" not found) and checks [C: real-ROM command
log + SCC transcript on the same failing image]:
  - PDMAC command log: initial probe (fd READ lba 2, hd SetDriveParams,
    hd READ lba 2, hd READ lba 25), then after a ~15M-step delay one
    retry (hd SetDriveParams, hd READ lba 2, hd READ lba 25);
  - SCC transcript ends with "file not found\r\n\r\ncannot boot!\r\n
    Insert bootable floppy - hit any key twice when ready.\r\n" after a
    second ~15M-step delay, then the ROM parks (no halt).
Real-ROM comparison is local-only (EPROMs never committed); without them
only the synth-side pinned expectations run.
"""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402

kit = z8asm._load_kit()
from c900.machine import make_machine  # noqa: E402
from c900.storage.hdc import HardDiskController  # noqa: E402

ORACLE = z8asm.oracle_repo()
ROM_DIR = z8asm.rom_dir()
ROM_LO = os.path.join(ROM_DIR, 'EPROM_C_900_boot-L_V_1.0.bin')
ROM_HI = os.path.join(ROM_DIR, 'EPROM_C_900_boot-H_V_1.0.bin')

# Results of this file. The count is in a list so that check can change it
# without a global statement.
PASS = [0]
FAILURES = []

# Device, opcode (8 read, 12 set the drive parameters), block, count and
# the buffer address 0x080400.
EXPECTED_LOG = [
    ('fd', 8, 2, 1, 525312), ('hd', 12, 0, 1, 525312),
    ('hd', 8, 2, 1, 525312), ('hd', 8, 25, 1, 525312),
    ('hd', 12, 0, 1, 525312), ('hd', 8, 2, 1, 525312),
    ('hd', 8, 25, 1, 525312),
]
EXPECTED_TAIL = ('file not found\r\n\r\ncannot boot!\r\n'
                 'Insert bootable floppy - hit any key twice when ready.\r\n')


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Copy of the Coherent disk without a root directory. The caller deletes
# it.
def make_nodir_image():
    src = os.path.join(ORACLE, 'assets', 'Coherent.0.7.3.Vol1.Hi.Res.bin')
    with open(src, 'rb') as f:
        img = bytearray(f.read())
    img[25 * 0x200:26 * 0x200] = bytes(0x200)      # zero the root dir
    fd, path = tempfile.mkstemp(suffix='.bin')
    with os.fdopen(fd, 'wb') as f:
        f.write(img)
    return path


# Run one of the two ROMs for a fixed number of instructions. The number
# has to cover two waits of 15 million instructions each. Returns the disk
# log, the text on the serial line, and whether the CPU halted.
def boot_run(image, real, maxsteps):
    if real:
        cpu, bus, board = make_machine(config='server', hd_image=image,
                                       boot_roms=(ROM_LO, ROM_HI))
    else:
        src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
        with open(src) as f:
            img = Assembler().assemble(f.read())
        cpu, bus, board = make_machine(config='server', hd_image=image,
                                       boot_roms=None)
        board.reset(rom_image=img)
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    for _ in range(maxsteps):
        board.step()
        if cpu.halt:
            break
    return list(hdc.command_log), board.scc_console.text(), cpu.halt


def test_s7():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    image = make_nodir_image()
    try:
        slog, stext, shalt = boot_run(image, False, 33_000_000)
        check('S7: synth failure command log (7 entries)', slog == EXPECTED_LOG,
              'got %d: %s' % (len(slog), slog))
        check('S7: synth failure SCC tail', stext.endswith(EXPECTED_TAIL),
              repr(stext[-90:]))
        check('S7: synth parks without halt', not shalt)
        if have_roms:
            rlog, rtext, _ = boot_run(image, True, 40_000_000)
            check('S7: command log identical to real ROM', slog == rlog,
                  'real %d vs synth %d' % (len(rlog), len(slog)))
            check('S7: SCC transcript byte-identical to real ROM',
                  stext == rtext,
                  'synth tail %r vs real tail %r' % (stext[-60:], rtext[-60:]))
    finally:
        os.unlink(image)


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s7()
    print('test_boot_s7: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
