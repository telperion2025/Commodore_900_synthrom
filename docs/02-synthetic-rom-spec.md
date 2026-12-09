# 02 — Design spec: the synthetic C900 boot ROM

**Mission:** a clean-room Z8001 boot ROM, assembled by `z8asm`
([01-assembler-spec.md](01-assembler-spec.md)), that is **functionally
equivalent to the official Commodore 900 boot ROM v1.0**: Coherent 0.7.3 and
any other software runs in precisely the same way as with the official
EPROMs. "Precisely the same" is defined operationally below (§6) as
byte-identical observable behaviour in the emulator gates — **not**
byte-identical ROM contents. No official ROM bytes are used or committed
anywhere in this repo (see README policy).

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
   [C: doorbell trace in test_storage_pdmac] and jump to it. Floppy boot
   path exists in the real ROM (boot PC 0x232 [C]) — **lower priority
   [TBD]**, hard-disk boot is the gate.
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

## 4. Build milestones (each gated, spec-before-code)

| Stage | Content | Gate |
|---|---|---|
| S1 | PSA + reset path + SCC init + banner | boot-block gate: synthetic ROM resets, executes, prints banner on SCC — transcript byte-identical to the real ROM's boot-block output |
| S2 | RAM sizing + MMU + CIO/CRTC init | screen decode + memory-census checks match the real ROM run; mmu-wiring/board suites pass with `rom_image=` synthetic image |
| S3 | PDMAC disk boot + kernel chain-load | kernel-boot gate: Coherent starts booting; PDMAC `command_log` tuples identical to the real-ROM run [C: command-block logs are a pinned gate] |
| S4 | Manual-boot path, floppy path [TBD], hires/lores configs | login gate, aux-login gate, and the 7b full-machine gate: server boot → serial login → mount → `ls /hd`, transcript byte-identical to Python reference @ `0c58b81` |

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
