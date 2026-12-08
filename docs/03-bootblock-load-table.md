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
  first 112 nonzero [C: pinned by the command log; the exact size-field
  decode in the inode remains [TBD]].

## 3. Empirical block→destination map [C: exact 512-byte matches in the
real boot's RAM at kernel entry]

- slot[0] (lba 1234) is copied so its bytes 0x30.. land at 0x80000
  (the entry stub `34 02 08 58 1e 28` lives at sector offset 0x30);
  i.e. copy base 0x7FFD0 — only 0x80000+ is populated RAM.
- the indirect block (1242) is read but **not** copied into the load area.
- chain reads i≥2 (1235, 1236, …, 1353) land at `0x805D0 + (i-2)*0x200`
  (exact 512/512 for i=2..109; the real ROM's overlapping forward copy
  from the 0x080400 buffer leaves partial tails at i=110+).
- at the end the ROM leaves 0x80000..0x805CF as: entry stub at 0x80000,
  zeros elsewhere (the 0x080400 read buffer is cleared).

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

## 6. What S4 does / remaining [TBD]

`boot.asm` `load_kernel` implements the structural walk: dir scan →
inode → slots → indirect (read order exactly as section 1), copies per
section 3, then installs the section-5 state and enters at 0x300000.
The synthetic ROM's PDMAC command log is byte-identical to the real
ROM's ROM-issued entries and the kernel starts booting along the
identical pc path (verified equal for the first 545 seg-0x30 pcs).

[TBD] full kernel banner + idle park additionally requires the real
ROM's RAM-resident data and device-test side effects, observed at
entry: a ~4 KB parameter block in seg 1 (phys 0x17E400+, first words
`01 00 17 f0 00 00 01 00 ...`, written by ROM code at 0x10a), a 256-entry
u16 vector table at phys 0xC0000, zeroed RAM-probe cells at each segment
base, and CIO/SCC register state left by the ROM's diagnostics. The
kernel's first divergent read is `ldl rr0,@r4` at logical 0x3022d8
(seg 1:0). Replicating these is the next milestone.
