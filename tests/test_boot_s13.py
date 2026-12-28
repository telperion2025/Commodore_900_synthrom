"""S13 gate (docs/02 section 3.13): lores multi-user boot from the Vol1
Low.Res disk.

The Low.Res disk is the only Coherent 0.7.3 disk that reaches
multi-user (gettys on tty50 = the main SCC and tty80 = the video
console).  Its kernel file has no holes in the direct inode slots,
while the Hi.Res kernel (the disk every earlier gate boots) has holes
at slots 1-2, so a ROM that only reproduces the Hi.Res load misplaces
the whole Low.Res kernel by 0x400 bytes, reads two blocks short and
leaves the Hi.Res block map in the param block; the kernel then never
arms the serial line [C: real-ROM entry RAM + command log on both
disks].

Synth-only pins (always run; the expected values are derived from the
disk image by a model of the load-table walk, not from any ROM):
  - kernel entry at pc 0x300000;
  - PDMAC command log = the modelled walk (fd 2, 25, inode sector,
    indirect block, nonzero direct slots, indirect entries while the
    file offset f = block*0x200 - 0x30 < SIZE), all fd;
  - the kernel file lands at 0x80000 + f (f < B) / 0x8E000 + (f - B);
  - param-block block map pb+0x15C8 (10 direct slots + 128 indirect
    entries, BE longs) and the header-derived words pb+0x1162 (last
    lba), pb+0x11B4 (R = SIZE - B), pb+0x1174 (0xE000 + R), pb+0x11BC
    (0xE000 + R + u16le(hdr+0x1E));
  - the multi-user session: getty prompt on the SCC after the kernel
    banner, Rx interrupts armed (WR1=0x13, WR9=0x09), tty80 shows its
    own getty prompt, 'root' typed on the serial line is consumed via
    the Rx interrupt and reaches the shell prompt '#'.
With the EPROMs present (local only, never committed), additionally:
command log, SCC transcript at entry and entry RAM 0x80000..0x180000
byte-identical to the real ROM's.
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
LOW = os.path.join(ORACLE, 'assets', 'Coherent.0.7.3.Vol1.Low.Res.bin')
HIGH = os.path.join(ORACLE, 'assets', 'Coherent.0.7.3.Vol1.Hi.Res.bin')

PB = 0x17E400                 # seg-1 param block at 1 MB
SEG31 = 0x8E000               # seg-0x31 load base
CH_B = 0  # index of the serial channel with the terminal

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


def u16le(b, o):  # 16-bit number, low byte first
    return b[o] | (b[o + 1] << 8)


def model(path):
    """Model of the load-table walk from the disk image alone."""
    with open(path, 'rb') as f:
        d = f.read()

    def sec(lba):
        return d[lba * 512:(lba + 1) * 512]
    # Find the kernel's inode in the root directory, as the ROM does.
    root = sec(25)
    ino = 0
    for o in range(0, 512, 16):
        if root[o + 2:o + 16].rstrip(b'\0') == b'coherent':
            ino = u16le(root, o)
            break
    isec = 2 + (ino - 1) // 8
    inode = sec(isec)[((ino - 1) % 8) * 64:][:64]
    # Ten direct blocks and one indirect block, three bytes each.
    slots = [(inode[12 + 3 * i] << 16) | u16le(inode, 13 + 3 * i)
             for i in range(11)]
    ind = sec(slots[10])
    ient = [(u16le(ind, 4 * j) << 16) | u16le(ind, 4 * j + 2)
            for j in range(128)]
    # The first block starts with the header of the kernel file. B is where
    # the second part begins, and R is the length of that part.
    hdr = sec(slots[0])
    b = u16le(hdr, 0x0A)
    r = (u16le(hdr, 0x16) + u16le(hdr, 0x1A)) & 0xFFFF
    size = (b + r) & 0xFFFF
    reads = [2, 25, isec, slots[10]]
    blocks = []                         # (f, lba) per file block read
    for k in range(10):
        if slots[k]:
            reads.append(slots[k])
            blocks.append((k * 0x200 - 0x30, slots[k]))
    for j in range(128):
        f = (10 + j) * 0x200 - 0x30
        if f >= size:
            break
        if ient[j]:
            reads.append(ient[j] & 0xFFFF)
            blocks.append((f, ient[j]))
    return dict(disk=d, sec=sec, reads=reads, blocks=blocks, b=b, r=r,
                size=size, table=slots[:10] + ient,
                hdr1e=u16le(hdr, 0x1E))


# Run one of the two ROMs up to the entry of the kernel, with the image in
# the floppy drive and on the hard disk.
def boot(image, real, maxsteps=30_000_000):
    if real:
        cpu, bus, board = make_machine(config='lores', hd_image=image,
                                       floppy_image=image,
                                       boot_roms=(ROM_LO, ROM_HI))
    else:
        src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
        with open(src) as f:
            img = Assembler().assemble(f.read())
        cpu, bus, board = make_machine(config='lores', hd_image=image,
                                       floppy_image=image, boot_roms=None)
        board.reset(rom_image=img)
    for _ in range(maxsteps):
        board.step()
        if (cpu.pc >> 16) == 0x30:
            break
    return cpu, bus, board


# What the later checks need: address, disk log, serial text and RAM.
def snapshot(cpu, bus, board):
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    mem = board.mem
    ram = bytes(bytearray(mem[i] for i in range(0x80000, 0x180000)))
    return cpu.pc, list(hdc.command_log), board.scc_console.text(), ram


# Compare the state at the kernel entry with the model.
def check_entry(tag, m, spc, slog, ram):
    def at(phys, n=1):  # n bytes of RAM at a physical address
        o = phys - 0x80000
        return ram[o:o + n]
    check('S13 %s: synth kernel entry at 0x300000' % tag, spc == 0x300000,
          hex(spc))
    want = [['fd', 8, lba, 1, 0x080400] for lba in m['reads']]
    got = [list(e) for e in slog]
    check('S13 %s: command log = modelled walk (%d reads, all fd)'
          % (tag, len(want)), got == want,
          'synth %d entries, last %r' % (len(got), got[-1:]))
    # kernel file placement: f < B -> 0x80000+f, f >= B -> 0x8E000+f-B,
    # truncated at SIZE; 0x801D0..0x805FF is the cleared read buffer
    disk, b, size = m['disk'], m['b'], m['size']
    bad = 0
    first = None
    for f, lba in m['blocks']:
        blk = disk[lba * 512:(lba + 1) * 512]
        for i in range(0x200):
            ff = f + i
            # Not loaded: the file header, what lies past the end, and the
            # part that the ROM's read buffer covered.
            if ff < 0 or ff >= size or 0x1D0 <= ff < 0x600:
                continue
            dest = 0x80000 + ff if ff < b else SEG31 + (ff - b)
            if at(dest)[0] != blk[i]:
                bad += 1
                if first is None:
                    first = (hex(ff), hex(dest))
    check('S13 %s: kernel file placed at 0x80000+f / 0x8E000+(f-B)' % tag,
          bad == 0, '%d bytes differ, first %r' % (bad, first))
    tab = at(PB + 0x15C8, 4 * 138)
    tvals = [int.from_bytes(tab[4 * i:4 * i + 4], 'big') for i in range(138)]
    check('S13 %s: pb+0x15C8 block map = inode slots + indirect list' % tag,
          tvals == m['table'],
          'first diff at %r' % next((i for i in range(138)
                                     if tvals[i] != m['table'][i]), None))

    def w(off):  # word at an offset in the parameter block
        return int.from_bytes(at(PB + off, 2), 'big')
    last = m['reads'][-1]
    check('S13 %s: pb+0x1162 = last lba read' % tag, w(0x1162) == last,
          '%#x vs %#x' % (w(0x1162), last))
    check('S13 %s: pb+0x11B4 = SIZE - B' % tag, w(0x11B4) == m['r'],
          '%#x vs %#x' % (w(0x11B4), m['r']))
    check('S13 %s: pb+0x1174 = 0xE000 + R' % tag,
          w(0x1174) == (0xE000 + m['r']) & 0xFFFF, hex(w(0x1174)))
    check('S13 %s: pb+0x11BC = 0xE000 + R + hdr[0x1E]' % tag,
          w(0x11BC) == (0xE000 + m['r'] + m['hdr1e']) & 0xFFFF,
          hex(w(0x11BC)))
    check('S13 %s: lores console-mode word pb+0x17FF/0x1800 = 00 01' % tag,
          at(PB + 0x17FF, 2) == b'\x00\x01', at(PB + 0x17FF, 2).hex())


def test_s13():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    # entry-state pins on BOTH Vol1 disks (Hi.Res has direct-slot holes,
    # Low.Res has none): the same structural walk must fit both
    for tag, image in (('low', LOW), ('hi', HIGH)):
        m = model(image)
        cpu, bus, board = boot(image, False)
        spc, slog, stext, sram = snapshot(cpu, bus, board)
        check_entry(tag, m, spc, slog, sram)
        if have_roms:
            rpc, rlog, rtext, rram = snapshot(*boot(image, True))
            check('S13 %s: command log identical to real ROM' % tag,
                  slog == rlog, 'synth %d vs real %d'
                  % (len(slog), len(rlog)))
            check('S13 %s: SCC at entry identical to real ROM' % tag,
                  stext == rtext, repr((stext[:40], rtext[:40])))
            ndiff, _ = entry_ram.compare(sram, rram)
            check('S13 %s: entry RAM identical to real ROM (except unread'
                  ' template bytes, left zero)' % tag,
                  ndiff == 0, '%d diff bytes' % ndiff)
        if tag != 'low':
            continue
        # ---- multi-user session on the Low.Res kernel (synth ROM) ----
        scc = board.scc_console
        prompt = False
        for i in range(13_000_000):
            board.step()
            if i % 20000 == 0 and b'Coherent login: ' in bytes(scc.output):
                prompt = True
                break
        tx = bytes(scc.output)
        check('S13 low: getty prompt on the serial line', prompt,
              repr(tx[-60:]))
        check('S13 low: kernel banner precedes the prompt',
              tx.startswith(b'\rCoherent (914K, 10754) Version 0.7.3'),
              repr(tx[:60]))
        for _ in range(300_000):        # let getty finish its setup
            board.step()
        w = scc.ch[CH_B].wr
        check('S13 low: getty line Rx interrupts armed (WR1=0x13)',
              w[1] == 0x13, 'wr1=%02x' % w[1])
        check('S13 low: getty line WR9 MIE set (0x09)', w[9] == 0x09,
              'wr9=%02x' % w[9])
        screen = board.video.console_text_joined()
        check('S13 low: tty80 shows its own getty prompt',
              'Coherent login: ' in screen, repr(screen[:120]))
        consumed = True
        for ch in 'root\n':
            scc.send(ch)
            for _ in range(2_000_000):
                board.step()
                if not scc.ch[CH_B].rx_avail:
                    break
            else:
                consumed = False
        check('S13 low: serial chars consumed via the Rx interrupt',
              consumed)
        logged = False
        for i in range(10_000_000):
            board.step()
            if i % 5000 == 0 and bytes(scc.output).rstrip().endswith(b'#'):
                logged = True
                break
        tx = bytes(scc.output)
        check("S13 low: 'Coherent login: root' -> shell prompt '#'",
              logged and b'Coherent login: root' in tx, repr(tx[-60:]))


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s13()
    print('test_boot_s13: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
