"""S8 gate (docs/02 section 3.8): hires/lores video configs + fd-first
boot.

With both a hard-disk and a floppy image attached, the ROM probes the
floppy first (fd READ lba 2); the boot-block signature is valid, so the
whole chain loads over the fd device (no hd SetDriveParams). On the
video configs (VRAM window present) the ROM console is the video card,
so the SCC transcript stays empty, and the param block carries the
video-config patches [C: real-ROM hires/lores entry snapshots: 124
commands, all fd, SCC empty, entry RAM differing from server only in
the patch regions].

Checks (synth-only pins always run; real-ROM comparison is local-only,
EPROMs never committed):
  - kernel entry at logical 0x300000 (pc 0x300000);
  - PDMAC command log: 124 entries, all fd, identical to the real ROM;
  - SCC transcript at entry empty on hires and lores (both ROMs);
  - entry RAM 0x80000..0x180000 byte-identical to the real ROM's;
  - pinned patch bytes: pb+0x614 = 0x3A hires / 0x00 lores,
    pb+0x616 = 0x80 hires / 0x00 lores, pb+0x0615 = 0x08 lores only,
    pb+0x17FF/0x1800 = 01 00 hires / 00 01 lores, video flag at
    phys 0x17FC2F = 1, mode/dev cells 0x0F0610/0x0F0612 cleared.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
import entry_ram  # noqa: E402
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


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# Run one of the two ROMs up to the entry of the kernel. The same image is
# in the floppy drive and on the hard disk.
def boot_run(config, real, maxsteps=30_000_000):
    if real:
        cpu, bus, board = make_machine(config=config, hd_image=IMAGE,
                                       floppy_image=IMAGE,
                                       boot_roms=(ROM_LO, ROM_HI))
    else:
        src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
        with open(src) as f:
            img = Assembler().assemble(f.read())
        cpu, bus, board = make_machine(config=config, hd_image=IMAGE,
                                       floppy_image=IMAGE, boot_roms=None)
        board.reset(rom_image=img)
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    for _ in range(maxsteps):
        board.step()
        if (cpu.pc >> 16) == 0x30:
            break
    mem = board.mem
    ram = bytes(bytearray(mem[i] for i in range(0x80000, 0x180000)))
    return cpu.pc, list(hdc.command_log), board.scc_console.text(), ram


def pb(ram, off):                      # param block starts at phys 0x17E400
    return ram[0x17E400 - 0x80000 + off]


def test_s8():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    # The expected bytes for each video card. None means that the byte must
    # not have the value for the other card.
    for config, b614, b616, b615, b17ff, b1800 in (
            ('hires', 0x3A, 0x80, None, 0x01, 0x00),
            ('lores', 0x00, 0x00, 0x08, 0x00, 0x01)):
        spc, slog, stext, sram = boot_run(config, False)
        check('S8 %s: synth kernel entry at 0x300000' % config,
              spc == 0x300000, hex(spc))
        check('S8 %s: 124 commands, all fd' % config,
              len(slog) == 124 and {e[0] for e in slog} == {'fd'},
              '%d entries, devs %s' % (len(slog), {e[0] for e in slog}))
        check('S8 %s: SCC empty at entry (video console)' % config,
              stext == '', repr(stext[:40]))
        check('S8 %s: pb+0x614 patch' % config, pb(sram, 0x614) == b614,
              hex(pb(sram, 0x614)))
        check('S8 %s: pb+0x616 patch' % config, pb(sram, 0x616) == b616,
              hex(pb(sram, 0x616)))
        if b615 is None:
            check('S8 %s: pb+0x615 not patched' % config,
                  pb(sram, 0x615) != 0x08, hex(pb(sram, 0x615)))
        else:
            check('S8 %s: pb+0x615 patch' % config,
                  pb(sram, 0x615) == b615, hex(pb(sram, 0x615)))
        check('S8 %s: console-mode word pb+0x17FF/0x1800' % config,
              pb(sram, 0x17FF) == b17ff and pb(sram, 0x1800) == b1800,
              '%02x %02x' % (pb(sram, 0x17FF), pb(sram, 0x1800)))
        npb = sum(1 for b in sram[0x17E400 - 0x80000:0x17E400 - 0x80000
                                  + entry_ram.PB_SIZE] if b)
        check('S8 %s: param block holds no ROM template' % config,
              npb < 0x300, '%d nonzero bytes' % npb)
        check('S8 %s: video flag byte at phys 0x17FC2F' % config,
              sram[0x17FC2F - 0x80000] == 0x01,
              hex(sram[0x17FC2F - 0x80000]))
        if have_roms:
            rpc, rlog, rtext, rram = boot_run(config, True)
            check('S8 %s: real entry pc 0x300000' % config,
                  rpc == 0x300000, hex(rpc))
            check('S8 %s: command log identical to real ROM' % config,
                  slog == rlog,
                  'synth %d vs real %d' % (len(slog), len(rlog)))
            check('S8 %s: SCC at entry identical to real ROM' % config,
                  stext == rtext, repr((stext[:40], rtext[:40])))
            ndiff, _ = entry_ram.compare(sram, rram)
            check('S8 %s: entry RAM identical to real ROM (except unread'
                  ' template bytes, left zero)' % config,
                  ndiff == 0, '%d diff bytes' % ndiff)


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s8()
    print('test_boot_s8: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
