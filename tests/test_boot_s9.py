"""S9 gate (docs/02 section 3.9): the deep login gate.

Boots on a hires machine with hd AND floppy both = the Coherent Vol 1
image (the configuration the real ROM boots from the floppy), parks in
the kernel's idle HALT, then drives an interactive session with raw
keyboard scan codes exactly like the oracle's login-shell suite
(tests/test_login_shell.py): '/etc/getty' + Enter, 'root' + Enter,
'ls /hd' + Enter. The user-mode write(4) syscall stream (tapped via
cpu._deliver_trap, char in regs[12]) must be byte-identical to the real
ROM's session [C: real-ROM run captured locally, EPROMs never
committed].

Synth-only pins (always run): kernel parks at pc 0x300fc2 and the
console stream equals the pinned literal, including init's
'load: kv: device busy', the single-user '# ' prompt and the identical
'/hd: no such file or directory' failure for `ls /hd`. With the EPROMs
present, additionally: park pc, console stream and the full PDMAC
command log are all identical to the real ROM's run.
"""

import os
import sys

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

KERNEL_PARK_PC = 0x300fc2  # where the idle kernel waits
PARK_STABLE = 300_000  # steps at one address that count as idle
BOOT_STEPS = 20_000_000  # limit for the boot
SETTLE_STEPS = 100_000  # pause after each key
CONSUME_STEPS = 600_000  # limit for the kernel to take a key
PHASE_STEPS = 6_000_000  # time for a command to finish

# The keys as codes of the C900 keyboard, one for each key press.
GETTY_LINE = [0x35, 0x12, 0x14, 0x2e, 0x35, 0x22, 0x12, 0x14,
              0x14, 0x15, 0x1c]           # "/etc/getty" + Enter
ROOT_LINE = [0x13, 0x18, 0x18, 0x14, 0x1c]  # "root" + Enter
LS_LINE = [0x26, 0x1F, 0x39, 0x35, 0x23, 0x20, 0x1c]  # "ls /hd" + Enter

EXPECTED_CONSOLE = (b'load: kv: device busy\n# \x00\x01\x03'
                    b'# /hd: no such file or directory\n# ')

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


# Run until the program counter stays at one address for a long time.
def boot_to_shell(cpu, board):
    last, same = None, 0
    for _ in range(BOOT_STEPS):
        board.step()
        if cpu.pc == last:
            same += 1
        else:
            last, same = cpu.pc, 0
        if same > PARK_STABLE and cpu.step_count > 3_000_000:
            break


# Press the keys one after the other. The code goes into the emulated
# keyboard, and the "interrupt pending" bit tells the kernel about it. The
# next key follows only when the kernel has taken the code.
def type_codes(cpu, board, codes):
    kb = board.keyboard
    for code in codes:
        kb._latched = code
        kb._ready = True
        kb.regs[8] |= 0x20           # REG_PACS IP
        for _ in range(CONSUME_STEPS):
            board.step()
            if not kb._ready:
                break
        for _ in range(SETTLE_STEPS):
            board.step()


def run_session(real):
    if real:
        cpu, bus, board = make_machine(config='hires', boot_roms=(ROM_LO, ROM_HI),
                                       hd_image=IMAGE, floppy_image=IMAGE)
    else:
        src = os.path.join(HERE, '..', 'src', 'rom', 'boot.asm')
        with open(src) as f:
            img = Assembler().assemble(f.read())
        cpu, bus, board = make_machine(config='hires', boot_roms=None,
                                       hd_image=IMAGE, floppy_image=IMAGE)
        board.reset(rom_image=img)
    hdc = [d for d in bus.devices.values()
           if isinstance(d, HardDiskController)][0]
    console = bytearray()
    orig_dt = type(cpu)._deliver_trap

    # Runs before each trap. System call 4 of a user program is write. The
    # character is in register 12 at that moment, so this collects the
    # output without reading the screen.
    def dt(self, *args, **kwargs):
        try:
            if (self.trap_req == 3 and not self.sys_mode()
                    and ((self.trap_op_word or 0) & 0xFF) == 4):
                console.append(self.regs[12] & 0xFF)
        except Exception:                       # noqa: BLE001
            pass
        return orig_dt(self, *args, **kwargs)
    type(cpu)._deliver_trap = dt
    boot_to_shell(cpu, board)
    parked = cpu.pc
    type_codes(cpu, board, GETTY_LINE)
    for _ in range(PHASE_STEPS):
        board.step()
    type_codes(cpu, board, ROOT_LINE)
    for _ in range(PHASE_STEPS):
        board.step()
    type_codes(cpu, board, LS_LINE)
    for _ in range(PHASE_STEPS):
        board.step()
    return parked, bytes(console), list(hdc.command_log)


def test_s9():
    # The original EPROMs are not in the repository. Without them the
    # comparison is skipped, and only the fixed expectations are checked.
    have_roms = os.path.exists(ROM_LO) and os.path.exists(ROM_HI)
    spc, stext, slog = run_session(False)
    check('S9: synth kernel parks at idle HALT 0x300fc2',
          spc == KERNEL_PARK_PC, hex(spc))
    check('S9: synth console stream equals the pinned session literal',
          stext == EXPECTED_CONSOLE, repr(stext))
    check('S9: synth ROM chain-loaded over fd (first 124 commands, all fd)',
          len(slog) >= 124 and {e[0] for e in slog[:124]} == {'fd'},
          '%d entries, first-124 devs %s' % (len(slog), {e[0] for e in slog[:124]}))
    if have_roms:
        rpc, rtext, rlog = run_session(True)
        check('S9: real kernel parks at the same pc', rpc == spc,
              hex(rpc))
        check('S9: console stream byte-identical to the real ROM',
              stext == rtext,
              'synth %r vs real %r' % (stext[-60:], rtext[-60:]))
        check('S9: PDMAC command log identical to the real ROM',
              slog == rlog,
              'synth %d vs real %d' % (len(slog), len(rlog)))


# Run the tests of this file and print the summary. Returns 1 for a
# failure, which run_all.py turns into its exit code.
def run():
    test_s9()
    print('test_boot_s9: %d pass, %d fail' % (PASS[0], len(FAILURES)))
    for f in FAILURES:
        print('  - %s' % f)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(run())
