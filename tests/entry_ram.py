"""entry_ram.py - shared entry-RAM comparison for the real-ROM gates.

The synthetic ROM does not copy the real ROM's seg-1 parameter-block
template (that template is Commodore EPROM data, which this repo must not
contain; docs/03 section 6).  It zero-fills the 0x182C-byte block at
phys top-0x1C00 and writes only the fields Coherent reads plus the fields
derived from the disk, RAM size and config.

So "entry RAM identical to the real ROM" means:
  - every byte outside the parameter block is identical;
  - inside the block, every byte is identical OR is zero in the synthetic
    image at an offset the kernel never reads before writing it.

KERNEL_READ is the set of block offsets Coherent 0.7.3 reads before it
writes them, measured on server, hires and lores [C: kernel_read_first()
below; gated in test_boot_s5 / test_boot_s8].  If a future kernel, disk or
config reads anything else, those gates fail.
"""

PB_SIZE = 0x182C  # bytes in the parameter block
# The two groups at the ends are the pointer at the start of the block and
# the boot-info record that it points to.
KERNEL_READ = frozenset(list(range(0x0000, 0x0004))
                        + list(range(0x1400, 0x1402))
                        + list(range(0x17F0, 0x1802)))


def pb_phys(top=0x180000):
    """Phys address of the seg-1 parameter block for RAM ending at top."""
    return top - 0x1C00


def compare(syn, real, lo=0x80000, top=0x180000):
    """Return (n_mismatch, n_zeroed) for two entry-RAM images starting at
    phys lo.  n_zeroed counts template bytes the synth ROM leaves zero."""
    pb = pb_phys(top) - lo
    bad = zeroed = 0
    # s is the byte of this ROM and r the byte of the original.
    for i, (s, r) in enumerate(zip(syn, real)):
        if s == r:
            continue
        off = i - pb
        if 0 <= off < PB_SIZE and s == 0 and off not in KERNEL_READ:
            zeroed += 1
            continue
        bad += 1
    if len(syn) != len(real):
        bad += abs(len(syn) - len(real))
    return bad, zeroed


def kernel_read_first(cpu, board, top=0x180000, max_steps=30_000_000):
    """From kernel entry, run to the idle HALT and return the sorted list
    of parameter-block offsets whose first access is a read."""
    from c900 import board as boardmod
    cls = boardmod.PhysicalMemory
    lo = pb_phys(top)
    hi = lo + PB_SIZE
    first = {}
    # Replace the two access methods of the memory class for a while. The
    # first access to each offset is noted, and only its direction counts.
    # The original methods come back at the end, also after an error.
    get0, set0 = cls.__getitem__, cls.__setitem__

    def get(self, k):
        if isinstance(k, int) and lo <= (k & 0x7FFFFF) < hi:
            first.setdefault((k & 0x7FFFFF) - lo, 'R')
        return get0(self, k)

    def put(self, k, v):
        if isinstance(k, int) and lo <= (k & 0x7FFFFF) < hi:
            first.setdefault((k & 0x7FFFFF) - lo, 'W')
        return set0(self, k, v)

    cls.__getitem__, cls.__setitem__ = get, put
    try:
        for _ in range(max_steps):
            board.step()
            if cpu.halt:
                break
    finally:
        cls.__getitem__, cls.__setitem__ = get0, set0
    return sorted(o for o, a in first.items() if a == 'R')
