# Licensing and third-party notices

The synthetic (clean-room) Commodore 900 boot ROM, its source
(`src/rom/`), the `z8asm` assembler, tools and tests are Copyright (c)
2026 Andrew Christison and Copyright (c) 2026 Dead Silicon, released
under the MIT licence in `LICENSE`, except for the components below.

## Spleen font (BSD-2-Clause)

`third_party/spleen/spleen-5x8.bdf` and the ROM's console glyphs built
from it. Copyright (c) 2018-2026 Frederic Cambus. Licence in
`third_party/spleen/LICENSE`.

## MAME Z8000 opcode table (BSD-3-Clause)

`z8asm` and `tools/disasm.py` load the Z8000 opcode encodings from the
Python reference emulator (telperion2025/Commodore_900, `opmap.json`),
which derive from the MAME Z8000 core, Copyright (c) The MAME
Development Team. The table is read at build time and is not copied
into this repository; its BSD-3-Clause notice is in that repository's
`THIRD_PARTY_NOTICES.md`.

## Reference material

The ROM's behaviour was matched against Poul-Henning Kamp's PyReveng3
analysis (BSD-2-Clause). No PyReveng3 code is included. The full
credit ledger is `docs/08-source-licensing.md` in
telperion2025/Commodore_900.

## Not covered by any licence here

The real Commodore 900 boot EPROMs are Commodore/MOS copyright and are
not committed or distributed anywhere in this project. This ROM is a
clean-room replacement for them.
