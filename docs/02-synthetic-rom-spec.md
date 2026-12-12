# 02 — Design spec: the synthetic C900 boot ROM

**Mission:** a clean-room Z8001 boot ROM, assembled by `z8asm`
([01-assembler-spec.md](01-assembler-spec.md)), that is **functionally
equivalent to the official Commodore 900 boot ROM v1.0**: Coherent 0.7.3 and
any other software runs in precisely the same way as with the official
EPROMs. "Precisely the same" is defined operationally below (§6) as
byte-identical observable behaviour in the emulator gates — **not**
byte-identical ROM contents. No official ROM bytes are used or committed
anywhere in this repo (see README policy); `tools/check_rom_bytes.py`
gates that in CI against the pinned EPROM dumps, fetched at run time.

**Entry-RAM comparisons.** Where a gate below says "entry RAM
byte-identical", the seg-1 parameter block is the one exception: the real
ROM fills it from a template in its own EPROM, which this ROM must not
copy. The synthetic ROM zero-fills the block and writes only the fields
Coherent reads plus the fields derived from disk, RAM size and config
(docs/03 section 6). Gates compare every byte outside the block exactly,
and inside it allow a byte to be zero where the real ROM has template
data, but only at offsets the kernel never reads before writing
(`tests/entry_ram.py`; the kernel's read set is itself gated in S5).
Until 2026-12-11 the block was embedded verbatim (`param_data`), which
put about 4 KB of EPROM data in the repo; that was removed.

All hardware facts below are marked `[C]` (observed in the official ROM's
code, per `Commodore_900/docs/07-memory-map.md`) or `[S]` (documented
source: PHK's PyReveng3 annotations, Hughes C900 System Hardware Spec
Rev 1.5, Zilog manuals — arbiter ledger in `Commodore_900/docs/08`).

## 1. Target machine contract

- CPU: Zilog Z8001, segmented system mode; reset reads FCW from PSA word 1
  and PC from the PSA longword at offset 4 [C].
- Boot ROM window: 32 KB (0x8000) read-only, mapped at segment 0 offset 0
  (physical 0x00000–0x07FFF) at reset [C]; the loader requires exactly 0x8000
  bytes interleaved from the 16 KB lo/hi EPROM pair — even bytes from
  boot-H, odd from boot-L [C: `c900.loader.interleave_boot_roms`,
  `C900P.Loader.pas`].
- RAM: 512 KB–2 MB, sized by the ROM [C]. MMU: Z8010, control registers in
  special I/O space, A8/A9 passed untranslated (1024-byte granularity pin)
  [S].
- Devices the ROM must drive: CIO (keyboard, zero-read contract + reset
  latch [C]), SCC channel A (serial console — boot messages go here [C]),
  HD6845 CRTC (register table shipped in the ROM [C]), PDMAC disk DMA card
  (command block at physical 0x080000, doorbell = any nonzero write to I/O
  port 0x0500–0x05FF [C]).

## 2. Image format and PSA

The assembler emits one 0x8000-byte image; `tools/assemble.py --split`
produces the lo/hi pair for `boot_roms=(lo, hi)`.

| Offset | Content | Value |
|---|---|---|
| 0x0000 | reserved word | `0xE81B` [C: real ROM's PSA word 0] |
| 0x0002 | FCW | `0xC000` = segmented + system mode [C] |
| 0x0004 | reset PC longword | segment `0x0000`, offset = `reset` label (real ROM uses 0x38 [C]; ours may choose its own, e.g. 0x0020) |
| 0x0008–0x0030 | segmented vectors EPU/NVI/VI (VEC0–VEC5) | set by reset code [S] |

The vector copy loop and all init live in the image like any other code.

## 3. Functional stages (what the ROM must do, in order)

Derived from `Commodore_900/docs/07` §2, §5, §6, §11–12 [C/S as marked there]:

1. **Reset path** (real ROM starts at PC 0x38): copy the vector table
   (real ROM loop at 0x6E–0x7E [C]), set FCW, clear/initialise the
   system area.
2. **RAM sizing**: probe segment addresses from 8 up, one 64 KB segment
   each [C: disassembly 0x0CCC–0x0D16], store the census where Coherent
   expects it (boot flag/console-mode byte at segment 1 offset 0x17FF [C]).
3. **MMU setup**: program the Z8010 segment map for ROM/RAM/video windows
   [C: disassembly 0x0DB8–0x0F70].
4. **Console init**: CIO keyboard enable + reset-latch sequence [C],
   SCC channel A register writes (exact WR/RR sequence pinned in docs/07 §5,
   incl. RR0=0x04 Tx-empty polling and reading WR2 back at 0x0105 [C]),
   CRTC init from the register table (R0=0x61, R1=0x50 … [C]).
5. **Banner**: print the boot banner on the SCC console [C: milestone 3e
   of the Python repo reproduced it exactly].
6. **Disk boot**: build the PDMAC command block at physical 0x080000, ring
   the doorbell (nonzero write to port 0x0500–0x05FF [C]), wait for
   completion, then chain-load the Coherent kernel into RAM verbatim
   [C: doorbell trace in test_storage_pdmac] and jump to it. Floppy-first
   boot and the fallback/failure variants are DONE (S8, S10).
7. **Manual-boot path — DONE (S7)**: on disk-boot failure the real ROM
   delays ~15.0M steps (measured 15,001,563..15,002,294), retries the hd
   probe once (SetDriveParams lba 0 + READ lba 2, plus READ lba 25 if the
   boot-block signature was valid), delays ~15.0M steps again, prints
   "bad file type\r\n\r\ncannot boot!\r\nInsert bootable floppy - hit any
   key twice when ready.\r\n" (bad signature) or "file not found\r\n…"
   (kernel missing from the root dir), then parks waiting for keys [C:
   command log + SCC transcript timing on failing images;
   tests/test_boot_s7.py — command log and SCC transcript byte-identical
   to the real ROM].
8. **Video configs + fd-first boot \u2014 DONE (S8)**: the ROM first probes the
   console video card by write/read-back on the VRAM windows (0x3E0000
   hires, then 0x370000 lores; write 0xFF/read, write 0x00/read; present
   iff both read-backs match \u2014 open bus reads 0xFF, so a missing card
   fails the second read) [C: real-ROM probe at pc 0x0CD6]. The mode is
   kept in scratch word 0x0F0610 (0 none / 1 hires / 2 lores): on video
   configs the banner/diagnostics go to the video console and the SCC
   transcript stays empty [C: real-ROM hires/lores early-boot trace], and
   `install_parms` applies the video-config param-block patches (below)
   \u2014 the mode is saved in a register BEFORE the entry-clear of
   0x0F0610/0x0F0612. With a floppy image attached the ROM boots from the
   floppy: fd READ lba 2 validates the boot-block signature and the whole
   chain loads over fd (124 commands, all fd, no hd SetDriveParams);
   without a floppy it falls back to hd [C: real-ROM command logs].
   Param-block patch bytes (real ROM: server template \u2192 hires/lores;
   the synthetic ROM writes the ones that are nonzero over its zero-filled
   block), verified in entry RAM: pb+0x041E=00, 0x0614=3A/00, 0x0615=
   template/08, 0x0616=80/00, 0x0617=00, 0x1135=1C, 0x1139=10, 0x115F=01,
   0x11A5=84, 0x11A7=31, 0x11CB=7B, 0x11CF=AE, 0x11D3=7C, 0x11D5=31,
   0x11E1=7C, 0x11EA=00, 0x11EC=01, 0x11ED=C0, 0x11EE=02, 0x11F5=00,
   0x11F9=76, 0x120C=11, 0x120D=EE, 0x123B=03, 0x1440=66, 0x1559=00,
   0x17FF/0x1800=01 00 hires / 00 01 lores, 0x182F=01 (video flag, phys
   0x17FC2F) [C: real-ROM hires/lores entry-RAM diffs vs server;
   tests/test_boot_s8.py \u2014 entry RAM 0x80000..0x180000 byte-identical to
   the real ROM on both configs, command logs equal, SCC empty].
9. **Deep login gate \u2014 DONE (S9)**: on a hires machine with hd AND floppy
   both = the Coherent Vol 1 image, after the kernel parks in its idle
   HALT (pc 0x300fc2) the session '/etc/getty' + Enter, 'root' + Enter,
   'ls /hd' + Enter is driven with raw keyboard scan codes [C: oracle
   tests/test_login_shell.py driver]; the user-mode write(4) syscall
   stream (tapped via cpu._deliver_trap, char in regs[12]) is
   byte-identical to the real ROM's session, including init's
   'load: kv: device busy', the single-user '# ' prompt and the
   identical '/hd: no such file or directory' for `ls /hd`; the PDMAC
   command log over the whole session is identical too
10. **Floppy fallback + failure variants — DONE (S10)**: fd boot-block
   signature valid but "coherent" absent from the FD root dir → the ROM
   falls back to hd IMMEDIATELY (no delay, no message): fd READ 2,
   fd READ 25, hd SetDriveParams, hd READ 2/25, ... [C: fd_nodir image
   + valid hd].  If both root dirs lack the kernel, the S7 failure path
   runs with an hd retry even though fd was probed first (8 commands:
   fd 2, fd 25, hd 12/2/25, ~15M delay, hd 12/2/25, ~15M, "file not
   found", park) [C: fd_nodir+hd_nodir capture].  fd sig invalid →
   straight to hd [C: fd_badsig capture].  tests/test_boot_s10.py —
   command logs and SCC transcripts byte-identical to the real ROM on
   all variants.
11. **RAM-size independence — DONE (S11)**: the ROM probes segments
   8..31 at offset 0 (0x5555/0xAAAA, restoring 0) and prints
   "<count*64>K OK"; the seg-1 parameter block goes to phys
   top-0x1C00 (0xFE400 at 512K, 0x17E400 at 1MB), and the MMU seg-1 /
   seg-0x3F base is computed as (top>>8)-0x1C [C: real-ROM entry RAM at
   512/768/1024/1536K].  Param-block fields pb+0x11E2 = segcount+7,
   pb+0x1212 = pb+0x121A = pb+0x17F2 = segcount/4+2 are patched at
   runtime.  Entry RAM byte-identical at all four sizes
   (tests/test_boot_s11.py).  Below 512K the real ROM's memory test
   rejects the machine — replicated (S12); 2MB hangs inside the real
   ROM itself, not replicated.
12. **Sub-512K RAM rejection — DONE (S12)**: the memory test requires
   all of segments 8..0x0F; on the first missing segment the ROM prints
   "
RAM ERROR   BANK:CHIP= XX
" (XX = 2*(8+count), two uppercase
   hex digits: 12/14/18/1C at 64/128/256/384K) then "Manual boot
   required - hit any key twice when ready.
", issues no disk
   commands and parks in its key-wait loop [C: real-ROM transcripts].
   The initial stack also drops from seg 15 to min(0x0F, top-1) when
   RAM is small (seg 15 is not populated below 512K), and the video
   mode cell is mirrored to seg 8 for the same reason.
   tests/test_boot_s12.py — SCC byte-identical to the real ROM at all
   four failing sizes.  2MB hangs inside the real ROM itself (not
   replicated).
   [C: local real-ROM run; tests/test_boot_s9.py].
13. **Lores multi-user boot (Vol1 Low.Res) — DONE (S13)**: the kernel
   file's block map is walked structurally.  File block k sits at
   chain offset f = k*0x200 - 0x30 (the 0x30-byte header is dropped):
   direct slots 0..9, then indirect entry j = block 10+j.  Zero slots
   and entries are holes: not read, but they still advance f (Vol1
   Hi.Res has holes at slots 1-2, Low.Res none, so Low.Res slot 1
   lands at 0x801D0 and its slot-3 entry stub at 0x80600).  Indirect
   entries are canonical longs (high word first, each word LE; lba =
   low word); reads stop when f >= SIZE (126 commands on Low.Res, 124
   on Hi.Res).  The seg-1 param block carries the file's block map at
   pb+0x15C8 (10 direct slots incl. holes, then all 128 indirect
   entries, BE longs) and header-derived words pb+0x1162 = last lba
   read, pb+0x11B4 = R = SIZE - B, pb+0x1174 = 0xE000 + R, pb+0x11BC
   = 0xE000 + R + u16le(hdr+0x1E) [C: real-ROM entry RAM on both Vol1
   disks; the 0xE000 term is the seg-0x31 load base, its dependence on
   B is [TBD] since both disks have B = 0xDE9E].  Before S13 the ROM
   reproduced only the Hi.Res layout, so on Low.Res it misplaced the
   kernel by 0x400 bytes, read two blocks short and left the Hi.Res
   block map in the param block: the kernel booted but never armed the
   serial line (no getty on tty50, WR1=0).  tests/test_boot_s13.py —
   synth-only pins derived from the disk image by a model of the walk
   (command log, file placement, block map, header words) on both
   disks, plus the lores multi-user session: getty on the SCC with
   WR1=0x13/WR9=0x09, tty80 getty on video, 'root' on the serial line
   reaches '#'; with the EPROMs present, command log, SCC and entry
   RAM 0x80000..0x180000 byte-identical to the real ROM on both disks.

14. **Video-console diagnostics + own hi-res font — DONE (S14)**: on the
   video configs the banner, memory-test line and the five register-test /
   automatic-boot lines are drawn on the console card, not the SCC
   [C: real-ROM lores/hires screens at "Automatic boot in progress"].
   Output goes through `cputs`/`cputc` (SCC `putchar` when no video
   console is active, so the server transcript is unchanged); state lives
   in seg-8 scratch cells 0x080620 row / 0x080622 col / 0x080624 active,
   cleared by `vcon_done` before the disk boot.
   - Lores [C: real-ROM VRAM + CRTC port trace]: CRTC table loaded before
     any text; 2000 cells filled with (0x07, 0x20); text cells
     (char, 0x20) from row 1 (the banner's leading CR LF); R14/R15 =
     row*80+col written after every printable and LF, not after CR;
     final cursor 0x280.  `vcon_done` rewrites R14/R15 after the later
     `crtc_init` reload.  VRAM cells 0..3999 and the cursor are
     byte-identical to the real ROM's.
   - Hires [C: real-ROM screen]: bitmap cleared (0x19000 bytes); glyph
     cells 16 px x 22 scanlines at 0x3E0000 + 0x1200 + row*0x1000 +
     col*2 (rows 15..23 sit in segment 0x3F), 64x24; banner on row 0 (no
     leading CR LF on hires), '_' cursor glyph after printables and LF.
     Decoded text identical to the real ROM's.
   - The glyphs are this ROM's own: Spleen 5x8 2.3.0 (Frederic Cambus,
     BSD-2-Clause, `third_party/spleen/`), pixels doubled 2x2 and centred
     (3 px / 3 rows margin), generated into boot.asm by
     `tools/mkfont.py`.  Records use the layout the emulators' glyph
     decoders read: 66 bytes per code at 0x5000 + code*66, word 4 =
     (code<<8)|0x0010, words 9..30 = scanlines; the decoders find them
     by those tags (the Commodore chargen sits at 0x45FE, which this
     image uses for the param-block data).  No Commodore glyph data is
     used.
   - [TBD] not replicated: scrolling past the last row (the cursor wraps
     to row 0; boot output is 8 lines), and video output after
     `mmu_setup` (failure-path messages still go to the SCC on video
     configs).
   tests/test_boot_s14.py.

15. **PETSCII-style character set — DONE (PETSCII)**: a character set in
   the PETSCII style, drawn for this project as 8x8 text art in
   `src/petscii/glyphs.txt` and generated into boot.asm by
   `tools/mkpetscii.py`.  Only the character list and screen-code order
   follow the Commodore reference manuals; no bitmap is copied from a
   Commodore character ROM or a screen capture of one, and
   `tools/check_chargen.py` (CI job `chargen`, pinned C64 chargen fetched
   at run time, never committed) fails on any letter, digit or symbol
   glyph equal to the C64's.  Purely geometric glyphs (lines, blocks,
   quadrants, checkerboards) may coincide, since their shape is what
   they are.
   - Table at 0x2E00 (`petscii_tab`), always assembled: set 0
     upper-case/graphics, set 1 lower/upper-case, 128 glyphs x 8 bytes
     each, bit 7 = leftmost pixel; screen codes 0x80..0xFF are the
     reverse of 0x00..0x7F and are not stored.  Then `petscii_flag`,
     `ps_rowmap` (scanline s shows source row s*8//22) and `ps_dbl`
     (byte -> pixels doubled to a word).  The plain 8-byte format keeps
     the emulators' tag-searching glyph decoders away from it.
   - `tools/assemble.py --petscii` builds the variant: `petscii_flag` = 1
     and the hi-res console records (section 14 layout, 0x5000 +
     code*66) drawn from the PETSCII glyphs instead of Spleen (ASCII on
     the lower/upper-case set; backslash ^ _ ` { | } ~, which PETSCII
     lacks, from the file's [ascii] section).  Each glyph fills the 16x22
     cell: pixels doubled across, rows stretched, so graphics join up;
     console records are also moved 1 px right, centring the text
     glyphs (column 7 is blank in all of them).  check_rom_bytes.py scans
     this variant's image too.
   - `petscii_show` (called after `vcon_init`): in the variant on hires,
     draws all 256 screen codes of each set as 16x16 grids on rows
     8..23, set 0 at cols 8..23, set 1 at cols 40..55, below the boot
     text (rows 0..7).  In the default build it returns at once without
     touching the stack, so the default ROM's behaviour is unchanged
     (S1..S14 gates).  Lores is unaffected: the card draws its own
     characters.
   tests/test_petscii.py.

16. **Root directory through inode 2 — DONE (S15)**: the ROM takes the
   root directory's block from root inode 2's first slot (u16 LE at
   byte 13 of inode 2, i.e. offset 0x4D of the lba-2 sector already in
   the 0x080400 buffer), on the fd path, the hd path and the
   file-not-found retry.  The stock install disks keep it at lba 25, so
   their command logs are unchanged; a disk made by Coherent's own
   build/mkfs has a bigger inode list (the 80 MB disk of
   Commodore_900_V3 bigdisk: isize 187, root dir at lba 187), and the
   real ROM boots it.  Before S15 the ROM read a fixed lba 25, so every
   hard disk installed by `build` failed with "file not found"
   [C: Commodore_900_V3 bigdisk/wumpdisk runs on the synthetic ROM].
   tests/test_boot_s15.py moves Vol1's root dir to lba 2313 and boots it
   over hd and fd: command log + SCC identical to the real ROM's.

## 4. Build milestones (each gated, spec-before-code)

| Stage | Content | Gate |
|---|---|---|
| S1 | PSA + reset path + SCC init + banner | boot-block gate: synthetic ROM resets, executes, prints banner on SCC — transcript byte-identical to the real ROM's boot-block output |
| S2 | RAM sizing + MMU + CIO/CRTC init | screen decode + memory-census checks match the real ROM run; mmu-wiring/board suites pass with `rom_image=` synthetic image |
| S3 | PDMAC disk boot + kernel chain-load | kernel-boot gate: Coherent starts booting; PDMAC `command_log` tuples identical to the real-ROM run [C: command-block logs are a pinned gate] |
| S4 | Manual-boot path, floppy path (DONE: S7/S10) | login gate, aux-login gate, and the 7b full-machine gate: server boot → serial login → mount → `ls /hd`, transcript byte-identical to Python reference @ `0c58b81` |
| S7 | Manual-boot FAILURE path (retry + message + park) | command log + SCC transcript byte-identical to the real ROM on failing images (tests/test_boot_s7.py) |
| S8 | Video configs (hires/lores) + fd-first boot | entry RAM 0x80000..0x180000 byte-identical to the real ROM on both configs; 124 commands all fd; SCC empty (tests/test_boot_s8.py) |
| S9 | Deep login gate (hires, hd+floppy, getty/root/`ls /hd` session) | write(4) console stream + PDMAC command log byte-identical to the real ROM's session (tests/test_boot_s9.py) |
| S10 | Floppy fallback + failure variants (fd_nodir, fd_badsig, both-empty) | command log + SCC transcript byte-identical to the real ROM on every variant (tests/test_boot_s10.py) |
| S11 | RAM-size independence (512/768/1024/1536K) | entry RAM + SCC + command log byte-identical to the real ROM at every size (tests/test_boot_s11.py) |
| S12 | Sub-512K RAM rejection (RAM ERROR + manual-boot wait) | SCC transcript + zero disk commands byte-identical to the real ROM at 64/128/256/384K (tests/test_boot_s12.py) |
| S13 | Lores multi-user boot from Vol1 Low.Res (hole-aware block walk, block map + header words in the param block) | command log, file placement, block map pinned against a model of the disk; getty on tty50/tty80 and serial root login; entry RAM + command log byte-identical to the real ROM on both Vol1 disks (tests/test_boot_s13.py) |
| S14 | Video-console diagnostics (lores text cells + CRTC cursor, hires bitmap glyphs) with the ROM's own Spleen 5x8 font | lores VRAM cells + cursor byte-identical to the real ROM; hires decoded text identical; font block = generator output; scratch cells cleared (tests/test_boot_s14.py) |
| S15 | Root directory from inode 2 (disks made by Coherent's build/mkfs) | Vol1 with the root dir moved to lba 2313 boots over hd and fd; command log + SCC transcript byte-identical to the real ROM (tests/test_boot_s15.py) |
| PETSCII | PETSCII-style character set (table always assembled; `--petscii` variant: console font + full-set showcase on hires) | table = generator output; variant hires screen = diagnostics + both sets cell-exact; variant lores = default; no letter/symbol glyph equal to the C64 chargen (tests/test_petscii.py, tools/check_chargen.py) |

## 5. Source layout

- `src/rom/boot.asm` — the whole ROM in one source (PSA via `psa()`
  helper, stages as labelled sections); `src/rom/tables.asm` — data
  (banner strings, CRTC register table). Sizes stay well under 32 KB.
- Build: `python3 tools/assemble.py src/rom/boot.asm -o out/rom.bin
  --split out/EPROM_synth` → `rom.bin` (single image) plus
  `EPROM_synth-L.bin` / `EPROM_synth-H.bin` (16 KB each).

## 6. Verification — "precisely the same way", operationally

Run the **existing** emulator suites with the synthetic image substituted
for the official EPROMs (`board.reset(rom_image=...)` / `boot_roms=(lo,hi)`;
Pascal `B.Reset(Img, 0)`), and require [C: gate definitions in
`Commodore_900_P/docs/01-pascal-port-spec.md` §8–9]:

- identical SCC serial transcript, byte-for-byte;
- identical screen decodes (lores/hires);
- identical PDMAC command-block logs;
- identical pass/fail on boot-coherent, login-shell, aux-scc,
  storage-pdmac suites; full-machine 7b gate green (`ls /hd` in-session);
- differential: same synthetic image stepped in the Python native core and
  the Pascal `TCore`, per-step traces compared (Phase B harness) — zero
  divergence.

Any divergence is a spec/test bug first, an emulator bug second — never
"close enough" [house rule: visible error, never guess].

## 7. Out of scope

- Byte-identical ROM image; cycle-exact timing; the keyboard-controller,
  chargen, floppy-controller and WDC MCU EPROMs (separate chips, not the
  boot ROM); any redistribution of official firmware (README policy).
