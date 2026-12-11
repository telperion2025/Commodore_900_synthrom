# 03 — Boot-block load table: disassembly + dynamic findings (S4)

Goal: decode how the official boot ROM turns the Coherent boot block
(LBA 2, signature `00 80 00 00`) into the kernel load. Method: a new
Z8001 disassembler (`tools/disasm.py`, pattern-matched against
`opmap.json` handler names; binary 4-char tokens are base-2, hex tokens
base-16 — same law as the kit's `asm()`), plus dynamic tracing of a
real-ROM boot in the oracle emulator with the pinned EPROMs (fetched
locally per policy, never committed). All findings below re-verified
against a fresh real-ROM capture at kernel entry (2026-12-08).

## 1. Observed real-ROM boot sequence [C: command log + pc trace]

Full PDMAC log (128 entries), all reads n=1 DMA 0x080400 (525312):

1. `fd` READ lba 2 (completes 0x92, no floppy)
2. `hd` 0x0C SetDriveParams
3. `hd` READ lba 2 (boot block), validated `00 80 00 00`
4. `hd` READ lba 25 (root dir sector), `hd` READ lba 16 (inode table sector)
5. 121 × `hd` single-sector READ in **load-table order**:
   `1242, 1234..1241, 1243, 1232, 1244..1353`
6. kernel's own: `hd` 0x0C (DMA 0x080400), `fd` READ lba 1 (DMA 0x099600)

Kernel entry: logical **0x300000** (segment 0x30 → physical 0x80000),
FCW **0xc058**, registers r0..r15 =
`0030 0800 3000 0000 0900 ffff 0100 1258 029e 00e0 0100 1240 00ce 119a 3f00 1190`,
MMU mode 0xc0 with the full 64-segment table of section 5.
Kernel parks in HALT at 0x300fc2.

## 2. Load-table structures [C: image dump]

- Root dir sector (lba 25): 16-byte entries, u16 **LE** inode + 14-byte
  NUL-padded name. `coherent` = inode 116 at dir offset 0xB0.
- Inode N: sector lba `2 + (N-1)/8`, offset `((N-1)%8)*64` (inode 116 →
  lba 16, offset 0xC0). Block slots: 11 × u16 **LE** at byte `13+3i`
  (3-byte stride): `[1234, 0, 0, 1235..1241, 1242]`.
- Indirect block (slot 10 = 1242): 256 × u16 **LE** entries
  `[0, 1243, 0, 1232, 0, 1244, ...]` (the earlier BE reading was wrong).
  128 nonzero entries exist (up to 1369) but the ROM reads only the
  first 112 nonzero, and truncates the last chain block to 0x18A bytes
  [C: pinned by the command log + entry-RAM diff].
- **Size derivation — traced (real-ROM read/write + register trace,
  pcs 0x1ef0/0x1b96/0x1c20–0x1c60, counter cell phys 0x17F596)**:
  the load is bounded by a byte countdown, NOT by an inode size field
  (mutating inode bytes 8/10/11/0x2E/0x2F leaves the real ROM's command
  log unchanged).  The countdown starts at **B** (= u16 LE at
  entry-block offset 0x0A = 0xDE9E) and decrements 0x200 per sector
  read: `de9e dcce … 02ce 00ce 0000`, then reloads **0x14BC** at
  the B boundary and continues `14bc 138a 118a … 38a 18a`.  The
  reload value is computed at pc 0x1c34–0x1c36 as
  **u16le(entry+0x16) + u16le(entry+0x1A)** = 0x034C + 0x1170 = 0x14BC
  (kernel-header words in the entry block lba 1234; offsets 0x14/0x18
  are zero — an earlier hex-dump misread).  Hence file size
  SIZE = B + 0x14BC = 0xF35A; chain blocks are read while their file
  offset f (= 0x5D0 + (i-2)*0x200) < SIZE — giving exactly the 112
  indirect reads — and the last block (f = 0xF1D0) is truncated to
  SIZE - f = 0x18A.  Implemented structurally in `load_kernel` /
  `copy_block` (scratch cell 0x0F0604 = SIZE; indirect loop stops when
  f >= SIZE unsigned; last-block copy length = SIZE - f).

## 3. Empirical block→destination map [C: exact 512-byte matches in the
real boot's RAM at kernel entry, re-verified byte-exact at S5]

- slot[0] (lba 1234) is copied so its bytes 0x30.. land at 0x80000
  (the entry stub `34 02 08 58 1e 28` lives at sector offset 0x30);
  i.e. copy base 0x7FFD0 — only 0x80000+ is populated RAM.
- the indirect block (1242) is read but **not** copied into the load area.
- chain reads i≥2 (1235, 1236, …, 1353) land at `0x805D0 + (i-2)*0x200`
  for i=2..109 (exact 512/512 each, including i=2 at 0x805D0 — the real
  ROM copies that one cleanly despite the 0x080400 buffer overlap).
- **chain-tail hole — structurally decoded**: the kernel header (slot[0]
  sector, lba 1234) carries a u16 LE field at sector offset 0x0A =
  **B = 0xDE9E**, the file offset where the seg-0x31 part of the kernel
  begins [C: disk lba 1234 bytes 0x0A..0x0B = `9e de`; verified against
  every observed placement].  The chain stream is staged at 0x90000+ and
  copied down to 0x80000+, and the placement rule is purely a function
  of the running file offset f (chain block i≥2 has f = 0x5D0+(i-2)*0x200):
  - f < B: dest = 0x80000+f (seg 0x30);
  - f ≥ B: dest = 0x8E000+(f-B) (seg 0x31 base 0x08E0);
  - f < B < f+0x200: the block straddles B and is split there.
  This reproduces the empirical map exactly: i=2..109 at 0x805D0.. (f =
  0x5D0..0xDBD0 < B), i=110 (f=0xDDD0) split at B-f = 0xCE (head to
  0x8DDD0..0x8DE9D, tail 0x132 bytes to 0x8E000..0x8E131), i=111..119 at
  0x8E132+0x200k (f = 0xDFD0..0xF1D0-0x200 ≥ B), last block i=120
  (f=0xF1D0) at 0x8F332.  The first kernel read that observes the hole is
  phys 0x8E000 (seg 0x31:0) at kernel pc 0x3022da — real 0x30 vs 0x00
  without the hole [C: lockstep read-stream diff].  Implemented
  structurally in `copy_block` (scratch cells 0x0F0600 = B, 0x0F0602 = f;
  comparisons must be **unsigned** — B=0xDE9E reads as negative signed).
- the last chain block (i=120, lba 1353) is **truncated**: only its
  first 0x18A bytes land (at 0x8F332); the tail stays zero [C: file size
  from the inode].
- at the end the ROM leaves 0x80000..0x805FF as: entry stub at 0x80000,
  zeros elsewhere (the whole 0x080400 read buffer incl. the 0x805D0
  tail is cleared), the seg-15 scratch (0x0F0000..0x0F05FF) cleared,
  the RAM-probe cells at segment bases 0x90000..0x170000 zeroed, and the
  ROM stack remnants at top of seg 15 (0xFFF00..0xFFFFF) plus the seg
  0x10 base cell zeroed.

## 4. ROM code map [C: pc histogram between boot-block read and entry]

- `0x0232` — disk-boot ring/doorbell routine (SASI CB; note: the real
  CB is NOT left at 0x080000 — that area ends up zeroed/entry stub)
- `0x023a–0x0272` — SetMMU(seg, base1, base2) helper (SAR 0x01FC + six
  descriptor bytes via 0x0FFC)
- `0x0280` / `0x0298` — the copy loop (`ldib @rd,@rs,rr` + `add rd,@rs`)
- `0x1206–0x1214` — load-table walk: `inc rd`, `cp rd,#0x10`, `ldl`, `add`
- `0x1fde–0x1fea` — sector-read driver loop
- entry sequence ends `... 0x1da6–0x1db2, 0x234 (jp via register),
  → 0x300000`; the ROM also builds RAM-resident parameter blocks first
  (see section 6).

## 5. Kernel-entry MMU table [C: MMU descriptor dump at entry]

mode 0xc0 (MSEN|TRNS); per segment base/limit/attr:
- seg 0: base 0x0000 limit 0xFF attr 0x80
- seg 1: base 0x17E4 limit 0xFF attr 0xC0
- segs 2..7: identity (base seg<<8) limit 0xFF attr 0
- segs 0x08..0x18: identity limit 0xFF attr 0xC0
- segs 0x19..0x2F: identity limit 0xFF attr 0
- seg 0x30: base 0x0800 (phys 0x80000) limit 0xFF attr 0x03
- seg 0x31: base 0x08E0 (phys 0x8E000) limit 0xFF attr 0x02
- segs 0x32..0x36: identity attr 0; seg 0x37: identity attr 0xC0
- segs 0x38..0x3D: identity attr 0; seg 0x3E: identity attr 0xC0
- seg 0x3F: base 0x17E4 limit 0xFF attr 0xC0

`boot.asm` reproduces this table verbatim (`mmu_tab` at 0x700) plus the
entry register/FCW state above.

## 6. S5: entry-state replication — DONE (kernel boots identically)

`boot.asm` `load_kernel` implements the structural walk: dir scan →
inode → slots → indirect (read order exactly as section 1), copies per
section 3 (incl. the chain-tail hole, the truncated last block, the
clean backward copy of the 0x805D0 block, and the buffer/probe/scratch
zeroing), then `mmu_kernel` installs the section-5 MMU table and
`install_parms` builds the two RAM-resident blocks observed at real-ROM
entry — both now derived, not embedded [C: real-ROM write trace +
disassembly]:

- 256-entry u16 vector table at phys 0xC0000: **computed** —
  vt[i] = 0x577A + 0x3B·i (mod 0x10000) for i=0..255 [C: the real ROM's
  loop at 0x4508..0x4514 does `add rd,#0x3B; ld @rd,rs` per entry;
  verified against all 256 entries];
- seg-1 parameter block at phys 0x17E400..0x17FC2B (0x182C bytes): the
  real ROM `ldir`s a template from its own ROM data (ROM 0x6800..) and
  then patches fields.  **The synthetic ROM does not copy that template**
  (it is Commodore EPROM data; until 2026-12-11 it was embedded here as
  `param_data`, about 4 KB of it verbatim, and has been removed).
  `install_parms` zero-fills the block and writes:
  - pb+0..3 = segmented long 0x010017F0, a pointer to the boot-info
    record at seg 1 off 0x17F0;
  - boot-info bytes pb+0x17F0 = 0x02 and pb+0x17FE = 0x01 (meaning
    [TBD]; same on server/hires/lores and at 512..1536K [C]);
  - every derived field listed below.
  Coherent 0.7.3 reads exactly 24 bytes of the block before writing
  them, on server, hires and lores: pb+0..3, pb+0x1400..0x1401 and
  pb+0x17F0..0x1801 [C: read-before-write trace from kernel entry to the
  idle HALT and over 60M steps; gated in tests/test_boot_s5.py].  The
  other ~5.9 KB of template is never read before the kernel overwrites
  it, so zero is equivalent.  Of the patches,
  bytes 0x1240..0x143F are a **copy of the last chain sector (lba 1353)**
  — `copy_block` saves that sector to seg-15 scratch 0x0F0800 when it
  processes the final block, and `install_parms` copies it to seg-1
  offset 0x1240 (so this region is correct for any disk image);
- the u32 table at param-block offset 0x15C8..0x17EF (138 BE-long
  entries: 0x4D2, 0, 0, 0x4D3..0x4D9, 0x4DB, 0x4D0, 0x4DC..0x559) is
  **generated** by `install_parms` (`ut_st`) [C: the real ROM's loops at
  0x45f2/0x1f7e increment a counter per entry].  The remaining ~340 patch
  bytes (pointer table 0x112C..0x123F etc.) are link-time constants:
  the real ROM's straight-line builder (store sites at pcs 0x1124..0x20b6)
  loads them as register constants — the values appear nowhere as data
  in ROM or on disk [C: byte-searched].  The kernel does not read them
  before overwriting them, so the synthetic ROM leaves them zero.  (Block placement itself is RAM-size
  dependent — the seg-1 base 0x17E4 sits just under the top of 1 MB —
  covered by the non-server-configs item below.)

Verified [C: S5 gate, tests/test_boot_s5.py]: entry RAM phys
0x80000..0x180000 is identical to the real ROM's except for unread
param-block template bytes, which are zero (tests/entry_ram.py); the lockstep
read-stream diff from kernel entry shows zero divergent reads; the full
PDMAC command log (128 entries) is identical; the SCC output from
"Coherent (914K, 10752) Version 0.7.2" onward is byte-identical; both
park in HALT at logical 0x300fc2.

## 7. S6: diagnostics phase — DONE (full SCC-output parity)

`boot.asm` `diagnostics` (called after the memory-test line) replays the
real ROM's device-register test/init I/O write sequence verbatim [C:
real-ROM I/O write trace from the pinned EPROMs; MMU SIO port writes
excluded — `mmu_kernel` sets the final MMU state] and prints the same
lines in the same order: `CIO1 (U78) register test: OK`,
`CIO2 (U66) register test: OK`, `SCC  (U74) register test: OK`,
`MMU  (U2) test: OK`, `Automatic boot in progress` (plus the leading
CRLF before the banner). Verified [C: S5 gate]: the **entire SCC
transcript is byte-identical** to the real ROM's from reset through the
kernel's HALT at 0x300fc2, the full PDMAC command log (128 entries) is
identical, entry RAM is byte-identical, and the CIO/SCC device register
state at entry matches (CIOs out of reset via the MICR write, CIO1
register file programmed, CIO2 odd ports zeroed, console SCC register
block as at pc 0xbf2).

Remaining [TBD]: none for the server-config boot gate. The load-size
question is closed (section 2): SIZE = B + u16le(entry+0x16) +
u16le(entry+0x1A) from the kernel header, not the inode; the 112 indirect
reads and the 0x18A truncation derive from it structurally. Hires/lores
video configs and fd-first boot are done (S8), the interactive login
session is byte-identical (S9). Open items for broader coverage:
RAM sizes above 1MB (2MB hangs inside the real ROM's own memory
test).
