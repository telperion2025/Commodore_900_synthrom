# Commodore_900_synthrom — synthetic boot ROM for the Commodore 900

A **clean-room, functionally equivalent reimplementation** of the Commodore
900 boot ROM, plus the small Z8000 assembler needed to build it. The goal is
that software (Coherent 0.7.3) runs in precisely the same way as with the
official EPROMs — verified by byte-identical observable behaviour in the
emulator gates, not by matching ROM bytes.

Sibling repos (the emulators this ROM is built and verified against):

- [telperion2025/Commodore_900](https://github.com/telperion2025/Commodore_900) — Python reference emulator (behavioural oracle, test gates).
- [telperion2025/Commodore_900_V3](https://github.com/telperion2025/Commodore_900_V3) — Free Pascal port (canonical; second oracle for differential traces). [Commodore_900_P](https://github.com/telperion2025/Commodore_900_P) is archived (2026-12-10).

**Read [docs/01-assembler-spec.md](docs/01-assembler-spec.md) and
[docs/02-synthetic-rom-spec.md](docs/02-synthetic-rom-spec.md) first** — they
are the design specs: assembler architecture, ROM image format, boot stages,
and the verification gates.

## Policy (carried over from the emulator repos)

- **No official ROM bytes, no EPROM dumps, ever.** The official boot EPROMs
  are Commodore/MOS copyright and are not committed anywhere in this project
  family; they are fetched locally by the emulator repos' pinned-MD5 script
  for running the real-ROM gates only. This repo contains only new,
  clean-room code written from the documented behaviour (docs/07 of the
  Python repo, the Hughes C900 System Hardware Specification, and PHK's
  PyReveng3 annotations as reference — see the Python repo's
  `docs/08-source-licensing.md`; PyReveng3 is BSD-2-Clause and must retain
  its notice if any of its code ever lands here).
  CI enforces this: the `rom-bytes` job fetches the pinned dumps at run time
  and `tools/check_rom_bytes.py` fails if any EPROM data shows up in the
  assembled ROM or in a tracked file (it reports offsets only, never bytes).
- House conventions: spec before code; `[C]`/`[S]`/`[TBD]` evidence marks;
  never guess hardware — unimplemented behaviour raises a visible error;
  Python stdlib only.

## Layout (planned)

- `docs/` — this spec set.
- `src/z8asm.py` — the assembler library (encoding kernel reused from the
  Python emulator's test kit, plus the new operand/label layer).
- `src/rom/` — the boot ROM assembly source.
- `tools/assemble.py` — CLI: source → 32 KB image, or interleaved lo/hi
  EPROM pair.
- `tools/mkfont.py` — generates the hi-res glyph table in `boot.asm` from
  `third_party/spleen/spleen-5x8.bdf` (Spleen 5x8 by Frederic Cambus,
  BSD-2-Clause; licence in `third_party/spleen/LICENSE`, recorded in the
  Python repo's `docs/08-source-licensing.md`). The ROM's hi-res console
  font is this public font, never the Commodore chargen.
- `src/petscii/glyphs.txt` + `tools/mkpetscii.py` — a PETSCII-style
  character set (both sets, 2 KB at 0x2E00), drawn for this project as
  text art: only the character list comes from the Commodore manuals, no
  bitmap is copied, and `tools/check_chargen.py` (CI job `chargen`) fails
  if any letter, digit or symbol glyph equals the C64 chargen's.
  `python3 tools/assemble.py src/rom/boot.asm -o rom.bin --petscii`
  builds the variant whose hi-res console uses it and whose boot screen
  shows both sets in full; the default build behaves exactly as before
  (docs/02 section 3, item 15).
- `tests/` — assembler unit tests (encode + execute-in-core) and the
  synthetic-ROM gate runner (existing emulator suites against the
  synthetic image).

## Licence

Copyright (c) 2026 Andrew Christison. Copyright (c) 2026 Dead Silicon.
Released under the MIT licence (`LICENSE`). The Spleen font is
BSD-2-Clause; see `THIRD_PARTY_NOTICES.md` for it and other credits.
