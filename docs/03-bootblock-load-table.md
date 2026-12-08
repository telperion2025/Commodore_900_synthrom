# 03 — Boot-block load table: disassembly findings (S4 input)

Goal: decode how the official boot ROM turns the Coherent boot block
(LBA 2, signature `00 80 00 00`) into the kernel load. Method: a new
Z8001 disassembler (`tools/disasm.py`, pattern-matched against
`opmap.json` handler names; binary 4-char tokens are base-2, hex tokens
base-16 — same law as the kit's `asm()`), plus dynamic tracing of a
real-ROM boot in the oracle emulator with the pinned EPROMs (fetched
locally per policy, never committed).

## 1. Observed real-ROM boot sequence [C: command log + pc trace]

1. fd READ lba 2 → DMA 0x080400 (completes 0x92, no floppy)
2. hd 0x0C SetDriveParams, DMA 0x080400
3. hd READ lba 2 → 0x080400 (boot block), validated `00 80 00 00`
4. hd READ lba 25 (root dir sector), hd READ lba 16 (inode table sector)
5. 112 × hd single-sector READ, all n=1 DMA 0x080400 (single buffer),
   LBAs in table order: `1242, 1234..1241, 1243, 1232, 1244..1353`
   (NOT numeric order — the docs/07 "all DMA 0x80520" note is
   imprecise; the real log shows 0x080400 throughout)
6. segment 0x30 mapped to physical 0x80000, entry logical 0x300c8c
   (FCW 0xd000), kernel parks in HALT at 0x300fc2

## 2. ROM code map [C: pc histogram between boot-block read and kernel entry]

- `0x0232` — disk-boot ring/doorbell routine (SASI CB at 0x080000)
- `0x023a–0x0272` — SetMMU(seg, base1, base2) helper (SAR 0x01FC + six
  descriptor bytes via 0x0FFC)
- `0x0280` / `0x0298` — the copy loop (`ldib @rd,@rs,rr` 0x140 bytes per
  step: reads the 0x080400 buffer, writes the load destination)
- `0x1206–0x1214` — load-table walk: `inc rd`, `cp rd,#0x10`, `ldl`,
  `add` — 16 entries per pass [TBD: full decode pending]
- `0x1fde–0x1fea` — sector-read driver loop

## 3. Empirical block→destination map [C: matched sector sigs in RAM]

Each table-ordered sector is copied from the 0x080400 buffer to
`base + i*0x200` in table order; base ≈ **0x801DC** (from entry sig:
kernel entry 0x80c8c lies in lba 1238 at +0xB0, lba 1238 is table index
5 → base = 0x80bdc − 5·0x200). Consecutive table entries land at exact
0x200 strides (1238→0x80bd0, 1239→0x80dd0, …, 1244→0x817d0). [TBD: exact
base expression from the ROM code; 0x801DC is empirical.]

## 4. Boot-block bytes (LBA 2) [C: image dump]

- `0x00`: `00 80 00 00` signature, then zeros to 0x40
- `0x40`: `ed 41 0d 00 00 00 01 00 00 00 f0 00 00 19 00 00 …`
- `0x80`: `ed 41 02 00 00 00 01 00 00 00 c0 02 00 1a 00 00 1b …`
- `0xC0`: `ed 81 01 00 03 00 00 00 00 00 ba 31 00 1d 00 00 1e 00 00
  1f 00 00 20 00 00 21 00 00 22 00 00 23 00 00 24 00 00 25 00 00
  26 00 00 1c 00 …` — a BE16 list 0x1d..0x26, 0x1c (29..38, 28)

[TBD] The `ed41`/`ed81` records are segment/inode descriptors; the
kernel block list is reached via lba 25 (root dir entry → inode) and
lba 16 (inode table), with the 3-byte-stride block-slot layout from
docs/07 §15 (10 direct slots + slot 10 = indirect pointer) — the
observed order 1242, 1234–1241, 1243, 1232, 1244… matches that shape
(10 direct, then the indirect block 1232 read, then its 100 entries).

## 5. What S4 needs

Replicate in `boot.asm`: read boot block → parse dir/inode → walk block
slots in order → per sector: READ to 0x080400, copy 0x200 bytes to
base+i·0x200 → map seg 0x30 → enter at 0x300c8c. Then the kernel banner
and idle park become gate-able.
