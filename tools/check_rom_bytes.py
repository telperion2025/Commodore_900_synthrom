#!/usr/bin/env python3
"""check_rom_bytes.py - gate: no Commodore boot-EPROM bytes in this repo.

The synthetic ROM must be clean-room.  This gate compares, against the
real EPROM pair (fetched at run time, never committed):
  - the assembled synthetic ROM image (src/rom/boot.asm), default and
    PETSCII builds (tools/assemble.py --petscii);
  - every tracked file, both as raw bytes and as the byte sequence of its
    0xNN hex literals (how data is written in .asm and test sources);
  - with --history, every blob reachable from any ref (for checking a
    history purge).

A finding is any run of >= MIN_RUN bytes shared with the EPROM image that
holds at least MIN_NONZERO nonzero bytes, unless it is
  - printable ASCII (with CR/LF/TAB and NUL terminators): console text
    the ROM prints, which the synthetic ROM reproduces so transcripts
    match byte for byte; or
  - inside an allowlisted image label (ALLOW below), each with a reason.

Output names only files, offsets, lengths and counts.  It never prints
the bytes themselves (the EPROMs are third-party copyright).

Usage:
  python3 tools/check_rom_bytes.py --rom-dir DIR [--history] [--self-test]
Exit 0 = clean, 1 = findings (or a failed self-test), 2 = setup error.
"""

import argparse
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

LO_NAME = 'EPROM_C_900_boot-L_V_1.0.bin'
HI_NAME = 'EPROM_C_900_boot-H_V_1.0.bin'
LO_MD5 = '3b012295da0f72be7b6eb4c2a28c80e4'
HI_MD5 = '372820dbc2e5dca437599febae482807'

MIN_RUN = 16        # shortest shared run reported
MIN_NONZERO = 8     # fewer: zero runs around a glyph tag word or a
                    # repeated scanline word (font record layout and
                    # simple strokes such as a vertical bar), not data

# image label -> (max bytes allowed from that label, reason)
ALLOW = {
    'crtc_tab': (40, '6845 CRTC register values for the lo-res card: '
                     'hardware timing facts, also visible in the real-ROM '
                     'I/O trace'),
}

HEX2 = re.compile(rb'0x([0-9a-fA-F]{1,2})(?![0-9a-fA-F])')


# Read the two EPROM files and join them to the image the CPU sees. A file
# with another checksum is refused, because the pins name one exact
# version.
def load_real(rom_dir):
    lo = open(os.path.join(rom_dir, LO_NAME), 'rb').read()
    hi = open(os.path.join(rom_dir, HI_NAME), 'rb').read()
    if (hashlib.md5(lo).hexdigest() != LO_MD5
            or hashlib.md5(hi).hexdigest() != HI_MD5):
        raise SystemExit('check_rom_bytes: EPROM pin mismatch')
    img = bytearray(len(lo) * 2)
    img[0::2] = hi                      # even bytes -> boot-H
    img[1::2] = lo
    return bytes(img)


# Finds runs of bytes that also occur in the EPROM image. Every piece of
# MIN_RUN bytes of the image goes into a dictionary once, so a lookup for
# each position of the tested data is enough.
class Index:
    def __init__(self, real):
        self.real = real
        self.k = {}
        for i in range(len(real) - MIN_RUN + 1):
            self.k.setdefault(real[i:i + MIN_RUN], []).append(i)

    def runs(self, data):
        """Yield (offset, length, real_offset) of maximal shared runs."""
        real, i, n = self.real, 0, len(data)
        # At each position take the longest match, then go on behind it.
        while i <= n - MIN_RUN:
            hits = self.k.get(bytes(data[i:i + MIN_RUN]))
            if not hits:
                i += 1
                continue
            best = (0, 0)
            for j in hits:
                m = MIN_RUN
                while i + m < n and j + m < len(real) \
                        and data[i + m] == real[j + m]:
                    m += 1
                if m > best[0]:
                    best = (m, j)
            yield i, best[0], best[1]
            i += best[0]


# True if a shared run is worth reporting. Long rows of zeros and plain
# text are left out, for the reasons in the text at the top.
def significant(chunk):
    if sum(1 for b in chunk if b) < MIN_NONZERO:
        return False
    if all(32 <= b < 127 or b in (0, 9, 10, 13) for b in chunk):
        return False
    return True


# Check the assembled ROM. A run inside an allowed table is skipped only if
# it lies in the table completely.
def scan_image(idx, img, labels, name='<assembled image>'):
    allow = []
    for label, (size, _) in ALLOW.items():
        if label in labels:
            allow.append((labels[label], labels[label] + size))
    out = []
    for i, n, j in idx.runs(img):
        if not significant(img[i:i + n]):
            continue
        if any(a <= i and i + n <= b for a, b in allow):
            continue
        out.append((name, 'image', i, n, j))
    return out


# Check one file twice: as it is, and as the bytes that its hex numbers
# would give. The second test finds data that was typed into a source file.
def scan_blob(idx, name, data):
    out = []
    for i, n, j in idx.runs(data):
        if significant(data[i:i + n]):
            out.append((name, 'raw', i, n, j))
    hexed = bytes(int(h, 16) for h in HEX2.findall(data))
    for i, n, j in idx.runs(hexed):
        if significant(hexed[i:i + n]):
            out.append((name, '0xNN literal #', i, n, j))
    return out


# Assemble boot.asm in this process and return the image and the labels.
def assemble(petscii=False):
    import z8asm
    a = z8asm.Assembler()
    with open(os.path.join(ROOT, 'src', 'rom', 'boot.asm')) as f:
        src = f.read()
    if petscii:
        sys.path.insert(0, HERE)
        import mkpetscii
        src = mkpetscii.petscii_source(src)
    img = a.assemble(src)
    return img, dict(a.labels)


def git(*args):  # output of a git command, as bytes
    return subprocess.run(['git', '-C', ROOT] + list(args),
                          capture_output=True, check=True).stdout


# Name and content of every file in the current checkout that git knows.
def tracked():
    for p in git('ls-files', '-z').split(b'\0'):
        if p:
            path = os.path.join(ROOT, p.decode())
            if os.path.isfile(path):
                with open(path, 'rb') as f:
                    yield p.decode(), f.read()


# The same for every version of every file that any branch or tag can
# reach.
def history():
    seen = set()
    for line in git('rev-list', '--all', '--objects').decode().splitlines():
        sha, _, path = line.partition(' ')
        if sha in seen or not path:  # commits have no path
            continue
        seen.add(sha)
        if git('cat-file', '-t', sha).strip() != b'blob':
            continue
        yield '%s@%s' % (path, sha[:10]), git('cat-file', '-p', sha)


def self_test(idx, img, labels):
    """The gate must be able to fail: plant EPROM data and expect hits."""
    ok = True
    real = idx.real
    # pick a 64-byte EPROM window that counts as significant data
    src = next(o for o in range(0, len(real) - 64, 64)
               if significant(real[o:o + 64]))
    planted = bytearray(img)
    planted[0x7000:0x7040] = real[src:src + 64]
    if not scan_image(idx, bytes(planted), labels):
        print('self-test FAIL: 64 planted bytes in the image not found')
        ok = False
    text = b'        db ' + b','.join(b'0x%02x' % b
                                     for b in real[src:src + 32]) + b'\n'
    if not scan_blob(idx, 'planted.asm', text):
        print('self-test FAIL: 32 planted 0xNN literals not found')
        ok = False
    if scan_blob(idx, 'zeros', bytes(4096)):
        print('self-test FAIL: zero page reported')
        ok = False
    print('self-test: %s' % ('pass' if ok else 'FAIL'))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom-dir', default=os.environ.get('C900_ROM_DIR'))
    ap.add_argument('--history', action='store_true',
                    help='also scan every blob reachable from any ref')
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if not args.rom_dir or not os.path.isfile(
            os.path.join(args.rom_dir, LO_NAME)):
        print('check_rom_bytes: EPROMs not found (set --rom-dir or '
              'C900_ROM_DIR)', file=sys.stderr)
        return 2
    idx = Index(load_real(args.rom_dir))
    img, labels = assemble()
    # The self-test runs first when asked for. A checker that cannot find
    # planted data would also report "clean" for a bad tree.
    rc = 0
    if args.self_test and not self_test(idx, img, labels):
        rc = 1
    findings = scan_image(idx, img, labels)
    pimg, plabels = assemble(petscii=True)
    findings += scan_image(idx, pimg, plabels, '<assembled PETSCII image>')
    nfiles = 0
    for name, data in tracked():
        nfiles += 1
        findings += scan_blob(idx, name, data)
    nblobs = 0
    if args.history:
        for name, data in history():
            nblobs += 1
            findings += scan_blob(idx, name, data)
    for name, kind, off, n, roff in findings:
        print('ROM BYTES: %s (%s) offset 0x%X: %d bytes = EPROM image '
              'offset 0x%04X' % (name, kind, off, n, roff))
    print('check_rom_bytes: images + %d tracked files%s scanned, '
          '%d finding(s), %d byte(s)'
          % (nfiles, (' + %d history blobs' % nblobs) if args.history
             else '', len(findings), sum(f[3] for f in findings)))
    return 1 if (findings or rc) else 0


if __name__ == '__main__':
    sys.exit(main())
