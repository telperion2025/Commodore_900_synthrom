# 01 — Design spec: the Z8000 assembler (`z8asm`)

**Mission:** a small, two-pass Zilog Z8001 assembler, sufficient to write the
synthetic C900 boot ROM (see [02-synthetic-rom-spec.md](02-synthetic-rom-spec.md)),
reusing the encoding kernel already proven in the Python emulator's test kit.
Python stdlib only. House conventions: spec before code, `[C]`/`[S]`/`[TBD]`
marks, visible errors — never guess an encoding.

## 1. What already exists (and must be reused, not rewritten)

`Commodore_900/tests/_z8001_kit.py` (duplicated in
`test_z8001_conformance.py`) provides:

- `OPMAP` — loaded from `c900/cpu/opmap.json`, whose top level is
  `{"handlers": [[handler, mnemonic], ...]}` [C], e.g.
  `["Z21_0000_dddd_imm16", "ld      rd,imm16"]` — 2000+ entries covering the
  full Z8001 decode, generated from the MAME-derived tables
  (`tools/gen_tables.py`).
- `asm(handler, **fields)` — assembles **word 1 only** of an instruction from
  its handler name: the hex prefix fills nibbles from the MSB down, then one
  token per nibble (`dddd`/`ssss`/`aaaa`/`bbbb`/`rrrr`/`cccc` take
  `fields['d'/'s'/...]`; `imm4`/`imm4m1`/`nmin1` take `fields['i']`;
  `0ccc`/`1ccc` take `fields['c']`; fixed binary tokens are literal).
  Trailing operand tokens (`imm8`/`imm16`/`imm32`/`addr`, `dsp8`/`dsp12`)
  are **not** part of word 1 — the caller appends those words. Special case:
  `ZC_dddd_imm8` packs the immediate into the low byte of word 1.
  Unhandled tokens raise `AssertionError` [C].
- `find_handler(base_mnem)` / `handlers_for(base_mnem)` — mnemonic → handler
  lookup over `OPMAP`.

The conformance suite (129 checks) pins `asm()`'s exact behaviour, so **the
kit is imported as-is, never modified** [C]. The new code is a front-end
around it.

## 2. Architecture

```
boot.asm ──► lexer/parser ──► two-pass assembler ──► word list ──► image
                │                    │                    │
                │            pass 1: sizes + labels      │ big-endian
                │            pass 2: encode via asm()    │ bytes
                │            + operand words             ▼
                │                              32 KB ROM window image
                ▼                              (optionally split lo/hi)
           visible error on anything unknown
```

Module layout in this repo:

- `src/z8asm.py` — the library: `Assembler` class, operand model,
  encode/encode-operand, image emitters.
- `tools/assemble.py` — CLI front-end:
  `python3 tools/assemble.py SRC.asm [-o OUT.bin] [--split PREFIX]`
  emitting either one 0x8000-byte image or the interleaved lo/hi EPROM pair
  (even bytes → `-H`, odd bytes → `-L`, per the loader law
  `c900.loader.interleave_boot_roms` / `C900P.Loader.pas` [C]).

## 3. Source language (minimal, boot-ROM-shaped)

- **Labels:** `name:` on their own line; referenced as `&name` / `#name`
  depending on operand context (see §4).
- **Instructions:** `mnemonic operands` with Zilog-style operands:
  registers `r0`–`r15` (word), `r0b`–`r15b`-style byte forms expressed as
  `rNb` (byte) and `rN`/`rN+1` pairs written as `rrN` (long, N even) and
  `rqN` (quad, N multiple of 4); memory operands `@rN`, `dsp16(rN)`,
  absolute `addr` (32-bit segmented long), immediates `#imm`; condition
  codes for `jp`/`jr`/`ret`/`tcc` as the standard names
  (`F,LT,GT,ULE,GE,ULT,UGE,OV,NOV,PL,MI,NE,E,AL, ...` → cccc nibble 0–F).
- **Directives:** `org addr`, `dw w...`, `db b...`, `ascii "..."`,
  `equ name value`, `rom_window` (assert final image ≤ 0x8000).
- **Comments:** `;` to end of line.

Only the instruction subset the boot ROM uses is implemented. Anything
unrecognized — unknown mnemonic, ambiguous form, out-of-range immediate —
raises `AsmError` with the source line; no silent defaults [house rule].

## 4. Encoding layer (the new code on top of `asm()`)

For each source instruction:

1. **Handler selection.** Split the mnemonic into base + operand signature;
   get candidates from `handlers_for(base_mnem)`; select the unique handler
   whose token tail matches the operand kinds present
   (`imm16` vs `imm32` vs `addr` vs `@rs` vs `rs(idx16)` vs …). If zero or
   more than one candidate matches, raise `AsmError` listing the candidates
   [C: the disassembly shows which forms the ROM actually uses — restrict to
   those first, extend on demand].
2. **Word 1.** Call `asm(handler, **fields)` with register nibbles,
   condition codes, etc. [C].
3. **Operand words** (big-endian, appended after word 1), per tail token:
   - `imm16`/`dsp16` → one word; `imm32` → two words; `addr` → 32-bit
     segmented long address = segment word + offset word (labels resolve to
     segment 0 + offset unless qualified `seg:off`).
   - `dsp8` → packed in word 1 by `asm()` already; `dsp12` → low 12 bits.
   - Label references in `dsp`/`addr`/`imm` positions are fixups resolved in
     pass 2.
4. **Two passes.** Pass 1 assigns addresses (instruction sizes are known
   from handler tails without encoding); pass 2 encodes and applies fixups.

### Register/condition nibble mapping [S: Zilog Z8000 CPU Technical Manual,
arbiter per Python repo docs/08 §2]

- `rd`/`rbd` nibble = register number 0–15; byte registers use the low-byte
  encoding `rbd` = register pair nibble per the Z8001 byte-register rule
  (r0b–r7b = r0–r7 high byte, r8b–r15b = r0–r7 low byte) — the handler
  tokens already fix the slot, `asm()` just needs the number [C: pinned by
  execution — `ldb r8b, @r2` observably loads r0's low byte, so
  r8b–r15b = lo(r0)–lo(r7); confirmed on the native core during the
  S8/S9 boot gates].
- Condition codes: the `cccc` nibble values for `F,LT,GT,ULE,GE,ULT,UGE,OV,
  NOV,PL,MI,NE,E,AL` are resolved exactly from the `jp cc,...` /
  `tcc cc,...` entries in `opmap.json` at assembler-build time — the decode
  table is the arbiter, not memory [C].

## 5. Image emitters

- `image()` → `bytes` of exactly 0x8000, zero-filled, code/data placed by
  `org`. The PSA header (reserved word, FCW, reset PC longword — see
  [02 §2](02-synthetic-rom-spec.md)) is emitted by a small `psa()` helper in
  the ROM source, not hard-coded in the assembler.
- `split()` → `(lo_bytes, hi_bytes)`, 16 KB each: even offsets → hi
  (`boot-H`), odd → lo (`boot-L`) [C: interleave law].

## 6. Testing (assembler unit level)

- **Encode vectors:** for each implemented mnemonic, assert the emitted
  words equal hand-checked vectors cross-referenced with
  `test_z8001_conformance.py`'s `asm(...)` calls [C] — same expectations, so
  the wrapper can't drift from the kernel.
- **Execute-in-core:** load the emitted words into the Python emulator's
  native core via `_z8001_kit.fresh()/load()/step()` and assert register /
  memory effects — the same idiom as the conformance suite [C].
- **Differential:** assemble, disassemble with the emulator's decoder
  (round-trip through `opmap.json`), assert mnemonic equality.
- Gate: all green before the ROM source is written (spec-before-code).
