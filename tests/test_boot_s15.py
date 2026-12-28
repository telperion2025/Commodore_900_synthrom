"""S15 gate (docs/02 section 3.15): root directory found through inode 2.

A disk made by Coherent's own build/mkfs (the 80 MB hard disk of
Commodore_900_V3 bigdisk, isize 187) has its root directory far past
lba 25, where the stock install disks keep it.  The ROM reads the root
dir block from root inode 2's first slot (u16 LE at byte 13 of inode 2,
offset 64 in the boot-block sector lba 2), not a fixed lba 25.

The gate moves Vol1 Hi.Res's root dir sector from lba 25 to lba 2313
(the image's last block, outside the kernel chain), zeroes lba 25 and
points inode 2 at the new block.  Synth-only pins always run: hd and fd
boots reach the kernel at 0x300000 and read lba 2313, never 25.  With
the EPROMs present the command logs and SCC transcripts must be
identical to the real ROM's on the same images (the real ROM follows
inode 2 too) [C: local runs, EPROMs never committed].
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

NEW_ROOT = 2313
ROOT_SLOT = 2 * 0x200 + 64 + 13      # inode 2, slot 0 (u16 LE)  # its place on the disk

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


# Copy of the Coherent disk with the root directory at the new block.
# Returns the old block number and the name of the file, which the caller
# deletes.
def moved_root_image():
    with open(IMAGE, 'rb') as f:
        img = bytearray(f.read())
    assert len(img) >= (NEW_ROOT + 1) * 0x200
    old = img[ROOT_SLOT] | (img[ROOT_SLOT + 1] << 8)
    img[NEW_ROOT * 0x200:(NEW_ROOT + 1) * 0x200] = img[old * 0x200:(old + 1) * 0x200]
    img[old * 0x200:(old + 1) * 0x200] = bytes(0x200)
    img[ROOT_SLOT] = NEW_ROOT & 0xFF
    img[ROOT_SLOT + 1] = NEW_ROOT >> 8
    fd, path = tempfile.mkstemp(suffix='.bin')
    with os.fdopen(fd, 'wb') as f:
        f.write(img)
    return old, path


# Boot one of the two ROMs up to the entry of the kernel.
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
    return cpu.pc, list(hdc.command_log), board.scc_console.text()


def test_s15():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    old, moved = moved_root_image()
    check('S15: stock root dir is at lba 25', old == 25, str(old))
    try:
        for name, floppy, dev in (('hd', None, 'hd'), ('fd', moved, 'fd')):
            spc, slog, stext = boot_once(floppy, moved, False, 12_000_000)
            reads = [e[2] for e in slog if e[0] == dev and e[1] == 8]
            check('S15: %s boot with moved root reaches 0x300000' % name,
                  spc == 0x300000, 'pc=%06x cmds=%d' % (spc, len(slog)))
            check('S15: %s boot reads the root dir at lba %d, not 25'
                  % (name, NEW_ROOT),
                  len(reads) > 1 and reads[0] == 2 and reads[1] == NEW_ROOT
                  and 25 not in reads, repr(reads[:4]))
            if have_roms:
                rpc, rlog, rtext = boot_once(floppy, moved, True, 12_000_000)
                check('S15: %s command log identical to real ROM' % name,
                      slog == rlog, 'synth %d vs real %d; %r vs %r'
                      % (len(slog), len(rlog), slog[:5], rlog[:5]))
                check('S15: %s SCC identical to real ROM' % name,
                      stext == rtext, repr((stext[-50:], rtext[-50:])))
                check('S15: %s entry pc identical' % name, spc == rpc,
                      hex(rpc))
    finally:
        os.unlink(moved)


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s15()
    print('test_boot_s15: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
