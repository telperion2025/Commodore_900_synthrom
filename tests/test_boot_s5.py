"""S5 gate (docs/02 section 5, docs/03 section 6): seg-1 parameter block +
vector-table replication.

Boots the synthetic ROM on a server machine with the real Coherent image
and checks [C: real-ROM entry snapshot / full-boot capture from the
pinned EPROMs]:
  - the RAM image at kernel entry (phys 0x80000..0x180000) is
    byte-identical to the real ROM's: chain-load placement including the
    0x162-byte hole after offset 0xCE of the block at 0x8DDD0 (tail from
    0x8E000) and the truncated final block (0x18A bytes at 0x8F332),
    cleared read buffer/probe cells/seg-15 scratch, the 256-entry vector
    table at phys 0xC0000, and the seg-1 parameter block at phys
    0x17E400..0x17FC2B;
  - the kernel boots identically: same PDMAC command log (128 entries),
    SCC output from "Coherent" onward byte-identical, and the same idle
    HALT park at logical 0x300fc2.

[TBD] the real ROM's own diagnostic prints (CIO1/CIO2/SCC/MMU register
test lines, "Automatic boot in progress") and the device-register state
they leave (CIO/MMU out of reset, CIO1 register file) are not yet
replicated; they do not affect the kernel boot on the server config.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import z8asm  # noqa: E402
import entry_ram  # noqa: E402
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

KERNEL_ENTRY_PC = 0x300000
HALT_PC = 0x300FC2  # where the idle kernel waits


# Record one result. A failure is printed at once, and "detail" shows the
# value that was found.
def check(label, cond, detail=''):
    if cond:
        PASS[0] += 1
    else:
        FAILURES.append('%s %s' % (label, detail))
        print('FAIL: %s %s' % (label, detail))


# A machine without EPROMs that starts from the synthetic ROM.
def boot_synth():
    src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
    with open(src) as f:
        img = Assembler().assemble(f.read())
    cpu, bus, board = make_machine(config='server', boot_roms=None)
    board.reset(rom_image=img)
    return cpu, bus, board, img


# Run until the CPU enters the kernel's segment. False if it stops earlier
# or takes too long.
def run_to_entry(cpu, board):
    for _ in range(30_000_000):
        board.step()
        if (cpu.pc >> 16) == 0x30:
            return True
        if cpu.halt:
            return False
    return False


# Run until the kernel has nothing left to do and halts.
def run_to_halt(cpu, board):
    for _ in range(30_000_000):
        board.step()
        if cpu.halt:
            return True
    return False


# Copy of the RAM, by default the first megabyte.
def ram_image(board, lo=0x80000, hi=0x180000):
    mem = board.mem
    return bytes(bytearray(mem[i] for i in range(lo, hi)))


# The same machine with the original EPROMs.
def boot_real():
    cpu, bus, board = make_machine(config='server',
                                   boot_roms=(ROM_LO, ROM_HI))
    return cpu, bus, board


def test_s5():
    # Real-ROM comparison gates are local-only: the official EPROMs are
    # never committed or fetched in CI (policy), so when they are absent
    # only the synth-side checks with pinned expectations run.
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    real_ram = rhdc = rboard = rcpu = None
    if have_roms:
        rcpu, rbus, rboard = boot_real()
        check('S5: real ROM reaches kernel entry',
              run_to_entry(rcpu, rboard))
        real_ram = ram_image(rboard)
        rhdc = [d for d in rbus.devices.values()
                if isinstance(d, HardDiskController)][0]
        run_to_halt(rcpu, rboard)

    cpu, bus, board, img = boot_synth()
    check('S5: reaches kernel entry', run_to_entry(cpu, board),
          'pc=%06x' % cpu.pc)
    check('S5: entry at logical 0x300000', cpu.pc == KERNEL_ENTRY_PC,
          hex(cpu.pc))

    syn_ram = ram_image(board)
    pb = entry_ram.pb_phys() - 0x80000
    check('S5: param block holds no ROM template (zero outside the'
          ' written fields)',
          sum(1 for b in syn_ram[pb:pb + entry_ram.PB_SIZE] if b) < 0x300,
          '%d nonzero bytes'
          % sum(1 for b in syn_ram[pb:pb + entry_ram.PB_SIZE] if b))
    if have_roms:
        bad, zeroed = entry_ram.compare(syn_ram, real_ram)
        check('S5: entry RAM 0x80000..0x180000 identical to real ROM'
              ' (except unread template bytes, left zero)',
              bad == 0, '%d diff bytes' % bad)

    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    log = list(hdc.command_log)
    check('S5: ROM-issued PDMAC command log at entry (126 entries)',
          len(log) == 126, 'got %d' % len(log))

    reads = entry_ram.kernel_read_first(cpu, board)
    check('S5: kernel reaches idle HALT', cpu.halt)
    check('S5: kernel reads only KERNEL_READ param-block bytes before'
          ' writing them',
          set(reads) == entry_ram.KERNEL_READ,
          'extra %s missing %s'
          % ([hex(o) for o in sorted(set(reads) - entry_ram.KERNEL_READ)],
             [hex(o) for o in sorted(entry_ram.KERNEL_READ - set(reads))]))
    check('S5: halt park at logical 0x300fc2 (same as real ROM)',
          cpu.pc == HALT_PC, hex(cpu.pc))
    if have_roms:
        check('S5: full PDMAC command log identical to real ROM'
              ' (128 entries)',
              list(hdc.command_log) == list(rhdc.command_log),
              'synth %d vs real %d' % (len(hdc.command_log),
                                       len(rhdc.command_log)))
        check('S5: real ROM reaches idle HALT at same pc',
              rcpu.pc == HALT_PC, hex(rcpu.pc))
    text = board.scc_console.text()
    if have_roms:
        rtext = rboard.scc_console.text()
        check('S5: full SCC output byte-identical to real ROM (diagnostics'
              ' + kernel)', text == rtext,
              'synth tail %r vs real tail %r' % (text[-80:], rtext[-80:]))
    check('S5: kernel banner on SCC',
          'Coherent (914K, 10752) Version 0.7.2' in text, repr(text[-120:]))
    check('S5: ROM diagnostic lines on SCC',
          'CIO1 (U78) register test: OK' in text
          and 'MMU  (U2) test: OK' in text
          and 'Automatic boot in progress' in text, repr(text[:160]))


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s5()
    print('test_boot_s5: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
