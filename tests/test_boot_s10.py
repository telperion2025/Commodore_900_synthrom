"""S10 gate (docs/02 section 3.10): floppy-boot fallback + failure variants.

Real-ROM captures on mutated images [C: local runs, EPROMs never
committed]:
  - fd boot-block signature valid but "coherent" absent from the FD
    root dir, hd valid: the ROM falls back to hd IMMEDIATELY (no delay,
    no message): fd READ 2, fd READ 25, hd SetDriveParams, hd READ 2,
    hd READ 25, ... boots from hd (127 commands total).
  - fd sig valid, BOTH root dirs empty: fd 2, fd 25, hd 12/2/25, then
    ~15M-step delay, hd retry 12/2/25, ~15M again, "file not found"
    message, park (8 commands; the retry is hd even though fd was
    probed first).
  - fd sig invalid: fd 2 then straight to hd (126 commands when hd is
    fine; 7 + failure message when the hd root dir is empty).

Synth-only pins always run; with the EPROMs present the command log,
final pc (or park-loop behaviour) and SCC transcript are compared
against the real ROM's run on the same image.
"""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
from z8asm import Assembler  # noqa: E402

z8asm._load_kit()  # puts the oracle repo on sys.path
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

# fd_nodir + hd_nodir: the real ROM's 8-command failure log
FD_FAIL_LOG = [
    ('fd', 8, 2, 1, 525312), ('fd', 8, 25, 1, 525312),
    ('hd', 12, 0, 1, 525312), ('hd', 8, 2, 1, 525312),
    ('hd', 8, 25, 1, 525312), ('hd', 12, 0, 1, 525312),
    ('hd', 8, 2, 1, 525312), ('hd', 8, 25, 1, 525312),
]
NOFILE_TAIL = ('file not found\r\n\r\ncannot boot!\r\n'
               'Insert bootable floppy - hit any key twice when ready.\r\n')
BOOT_MSG = 'Automatic boot in progress\r\n'


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Copy of the Coherent disk, changed by the function given. The caller
# deletes the file.
def make_image(mutate):
    with open(IMAGE, 'rb') as f:
        img = bytearray(f.read())
    mutate(img)
    fd, path = tempfile.mkstemp(suffix='.bin')
    with os.fdopen(fd, 'wb') as f:
        f.write(img)
    return path


def zero_root(img):  # block 25 holds the root directory
    img[25 * 0x200:26 * 0x200] = bytes(0x200)


# Boot one of the two ROMs with the given disks. It ends at the entry of
# the kernel or after maxsteps. floppy None means an empty drive.
def boot_once(floppy, hd, real, maxsteps):
    kw = dict(config='server', hd_image=hd)
    if floppy is not None:
        kw['floppy_image'] = floppy
    if real:
        cpu, bus, board = make_machine(boot_roms=(ROM_LO, ROM_HI), **kw)
    else:
        src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
        with open(src) as f:
            img = Assembler().assemble(f.read())
        cpu, bus, board = make_machine(boot_roms=None, **kw)
        board.reset(rom_image=img)
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    for _ in range(maxsteps):
        board.step()
        if (cpu.pc >> 16) == 0x30:
            break
    return cpu.pc, cpu.halt, list(hdc.command_log), board.scc_console.text()


def test_s10():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    fd_nodir = make_image(zero_root)
    hd_nodir = make_image(zero_root)
    try:
        # --- fd sig ok, kernel missing from fd root, hd valid: silent
        #     immediate hd fallback, boots from hd ---
        spc, sh, slog, stext = boot_once(fd_nodir, IMAGE, False, 12_000_000)
        check('S10: fd_nodir/hd_ok synth boots to 0x300000 via hd fallback',
              spc == 0x300000 and len(slog) == 127, 'pc=%06x cmds=%d' % (spc, len(slog)))
        check('S10: fd_nodir/hd_ok synth log: fd 2,25 then hd chain',
              slog[0][0] == 'fd' and slog[1][0] == 'fd'
              and slog[2] == ('hd', 12, 0, 1, 525312) and slog[3][0] == 'hd',
              repr(slog[:4]))
        check('S10: fd_nodir/hd_ok synth SCC has boot msg, no error',
              stext.endswith(BOOT_MSG), repr(stext[-60:]))
        if have_roms:
            rpc, _, rlog, rtext = boot_once(fd_nodir, IMAGE, True, 12_000_000)
            check('S10: fd_nodir/hd_ok command log identical to real ROM',
                  slog == rlog, 'synth %d vs real %d' % (len(slog), len(rlog)))
            check('S10: fd_nodir/hd_ok SCC identical to real ROM',
                  stext == rtext, repr((stext[-50:], rtext[-50:])))
            check('S10: fd_nodir/hd_ok entry pc identical', spc == rpc,
                  hex(rpc))
        # --- fd sig ok, both root dirs empty: hd fallback then S7-style
        #     hd retry + file-not-found message + park ---
        spc, sh, slog, stext = boot_once(fd_nodir, hd_nodir, False, 50_000_000)
        check('S10: fd_nodir/hd_nodir synth failure log (8 cmds)',
              slog == FD_FAIL_LOG, 'got %d: %s' % (len(slog), slog))
        check('S10: fd_nodir/hd_nodir synth SCC tail', stext.endswith(NOFILE_TAIL),
              repr(stext[-90:]))
        check('S10: fd_nodir/hd_nodir synth parks without halt', not sh)
        if have_roms:
            rpc, _, rlog, rtext = boot_once(fd_nodir, hd_nodir, True, 50_000_000)
            check('S10: fd_nodir/hd_nodir command log identical to real ROM',
                  slog == rlog)
            check('S10: fd_nodir/hd_nodir SCC identical to real ROM',
                  stext == rtext)
    finally:
        os.unlink(fd_nodir)
        os.unlink(hd_nodir)


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s10()
    print('test_boot_s10: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
