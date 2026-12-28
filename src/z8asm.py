"""z8asm - minimal two-pass Z8001 assembler for the synthetic C900 boot ROM.

Design spec: docs/01-assembler-spec.md. The word-1 encoding kernel is
reused as-is from the Python emulator's test kit (asm/find_handler/
handlers_for/OPMAP in Commodore_900/tests/_z8001_kit.py); this module adds
the operand, label, directive and image layers on top. Python stdlib only.

House rules: never guess an encoding - anything unknown raises AsmError.
"""

# How the assembler works
#
# The opcode table of the Python emulator is the only source of encodings.
# Each entry (a "handler") has a name such as Z01_ssN0_dddd: the opcode
# byte in hex, followed by one token for each remaining field, in the order
# in which the fields stand in the instruction. The assembler compares the
# kinds of the operands in the source line with the tokens of each
# candidate, and the test kit's asm() then packs the first word.
#
# Two passes are needed because code may refer to a label further down.
# Pass 1 finds the size of each instruction and so the address of each
# label. Pass 2 writes the bytes. Both passes must agree on the size, so
# the size never depends on whether a label is known yet.
import os
import sys

ROM_WINDOW = 0x8000  # the whole image, 32 KB
EPROM_SIZE = 0x4000  # each of the two chips

# Condition-code nibbles [C: z8001_native.cc tuple order].
CC = {'F': 0, 'LT': 1, 'LE': 2, 'ULE': 3, 'OV': 4, 'MI': 5,
      'Z': 6, 'E': 6, 'C': 7, 'ULT': 7, 'T': 8, 'AL': 8, 'GE': 9,
      'GT': 10, 'UGE': 11, 'NOV': 12, 'PL': 13, 'NE': 14, 'UGT': 15,
      # ldctl control-register names [C: z8001_impl2 i_ldctl ctrl numbers]
      'FCW': 2, 'REFRESH': 3, 'PSAPSEG': 4, 'PSAPOFF': 5,
      'NSPSEG': 6, 'NSPOFF': 7}

# Tokens of the handler names, by what kind of operand they stand for. The
# first letter of a register token tells its role: d destination, s source.
_REG_TOK = ('dddd', 'ssss', 'aaaa', 'bbbb', 'rrrr')
_IND_TOK = ('ddN0', 'ssN0')  # register that holds an address
_CC_TOK = ('cccc', '0ccc', '1ccc')  # condition code
_IMM_TOK = ('imm8', 'imm16', 'imm32')


# Raised for everything the assembler does not understand. The callers
# print the text and stop, so a mistake never ends up as wrong bytes in the
# image.
class AsmError(Exception):
    pass


def _oracle_repo():
    """Locate the sibling Commodore_900 repo (oracle core + test kit)."""
    env = os.environ.get('Z8ASM_ORACLE')
    here = os.path.dirname(os.path.abspath(__file__))
    cands = []
    if env:
        cands.append(env)
    cands.append(os.path.join(here, '..', '..', 'Commodore_900'))
    cands.append(os.path.join(here, '..', '..',
                              'github__telperion2025__Commodore_900'))
    for c in cands:
        c = os.path.abspath(c)
        if os.path.isfile(os.path.join(c, 'tests', '_z8001_kit.py')):
            return c
    raise AsmError('Commodore_900 oracle repo not found; set Z8ASM_ORACLE')


def oracle_repo():
    """Public wrapper so tests locate the oracle repo portably."""
    return _oracle_repo()


def rom_dir():
    """Locate the boot-EPROM directory for the real-ROM comparison gates.

    Env C900_ROM_DIR wins; otherwise the sibling Commodore_900_P checkout's
    assets/roms (the fetch_roms.sh target).  May not exist on a fresh clone
    - callers must skip the real-ROM gates when the files are absent.
    """
    env = os.environ.get('C900_ROM_DIR')
    if env:
        return os.path.abspath(env)
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ('Commodore_900_P', 'github__telperion2025__Commodore_900_P'):
        c = os.path.abspath(os.path.join(here, '..', '..', name,
                                         'assets', 'roms'))
        if os.path.isdir(c):
            return c
    return os.path.abspath(os.path.join(here, '..', '..', 'Commodore_900_P',
                                        'assets', 'roms'))


def _load_kit():
    root = _oracle_repo()
    for p in (root, os.path.join(root, 'tests')):
        if p not in sys.path:
            sys.path.insert(0, p)
    import _z8001_kit  # noqa: E402  (sibling repo's own test kit)
    return _z8001_kit


# ---------------------------------------------------------------- operands

# Each class stands for one kind of operand. "slots" says which token kinds
# the operand can fill in a handler name; an indexed address fills two.
class Op:
    pass


class Reg(Op):  # r3, r3b, rr2, rq0
    def __init__(self, n, kind):
        self.n, self.kind = n, kind          # kind: 'b' byte, 'w' word,
        self.slots = ['REG']                 # 'l' long pair, 'q' quad


class Ind(Op):  # @r2
    def __init__(self, n):
        self.n = n
        self.slots = ['IND']


class Imm(Op):  # #value
    def __init__(self, expr):
        self.expr = expr
        self.slots = ['IMM']


class Addr(Op):  # address or label
    # force_long asks for the two-word form of an address even if one word
    # would be enough.
    def __init__(self, expr, force_long=False):
        self.expr, self.force_long = expr, force_long
        self.slots = ['ADDR']


class AddrIdx(Op):                          # addr(rN)
    def __init__(self, expr, n):
        self.expr, self.n = expr, n
        self.slots = ['IND', 'ADDR']


class RegIdx(Op):                           # rN(idx16)
    def __init__(self, n, expr):
        self.n, self.expr = n, expr
        self.slots = ['IND', 'IMM16']


class Cc(Op):  # NE, GE, ...; also control registers of ldctl
    def __init__(self, name):
        self.name = name.upper()
        self.slots = ['CC']


class Dsp(Op):                              # branch displacement to label
    def __init__(self, expr):
        self.expr = expr
        self.slots = ['DSP']


# Decide what a piece of operand text is. The order of the tests matters:
# condition codes come before registers and labels, and a name that starts
# with "r" but is not a register is taken as a label.
def _parse_operand(text):
    text = text.strip()
    if text.startswith('#'):
        return Imm(text[1:].strip())
    if text.startswith('@'):
        return Ind(_reg_num(text[1:]))
    low = text.lower()
    if low.upper() in CC:
        return Cc(low)
    m = _match_paren(text)
    if m is not None:
        base, inner = m
        try:
            return RegIdx(_reg_num(base), inner)
        except AsmError:
            return AddrIdx(base, _reg_num(inner))
    if low.startswith('r'):
        try:
            return Reg(_reg_num(text), _reg_kind(text))
        except AsmError:
            pass                        # label starting with 'r'
    return Addr(text)


# Split "base(inner)" at the parenthesis that belongs to the final ")".
# Returns None if the text does not end with one.
def _match_paren(text):
    if not text.endswith(')'):
        return None
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        if text[i] == ')':
            depth += 1
        elif text[i] == '(':
            depth -= 1
            if depth == 0:
                return text[:i], text[i + 1:-1]
    return None


# Register number from any spelling: r3, r3b, rr2 or rq0.
def _reg_num(text):
    low = text.strip().lower()
    for p in ('rr', 'rq'):
        if low.startswith(p) and low[2:].isdigit():
            return int(low[2:])
    if low.startswith('r') and low[1:-1].isdigit() and low.endswith('b'):
        return int(low[1:-1])
    if low.startswith('r') and low[1:].isdigit():
        return int(low[1:])
    raise AsmError('bad register %r' % text)


# Size of the register from the spelling: byte, word, long pair or quad.
def _reg_kind(text):
    low = text.strip().lower()
    if low.endswith('b'):
        return 'b'
    if low.startswith('rr'):
        return 'l'
    if low.startswith('rq'):
        return 'q'
    return 'w'


# Split at commas, except inside parentheses.
def _split_operands(text):
    out, depth, cur = [], 0, ''
    for ch in text:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [o.strip() for o in out if o.strip()]


# ------------------------------------------------------------- handler pick

# Translate the tokens of a handler name into operand kinds. Tokens that
# hold fixed bits are left out, since no operand belongs to them.
def _handler_slots(handler):
    slots = []
    for tok in handler.split('_')[1:]:
        if tok in _REG_TOK:
            slots.append('REG')
        elif tok in _IND_TOK:
            slots.append('IND')
        elif tok in _CC_TOK:
            slots.append('CC')
        elif tok in _IMM_TOK:
            slots.append(tok.upper())
        elif tok == 'addr':
            slots.append('ADDR')
        elif tok in ('dsp8', 'dsp12'):
            slots.append('DSP')
        elif tok == 'dsp16':
            slots.append('DSP16')
        elif tok in ('imm4', 'imm4m1', 'nmin1', 'imm1or2'):
            slots.append('IMM4')
        elif tok in ('x000', 'xxxx'):
            slots.append('IDX')
        else:
            pass                              # fixed token: structural only
    return slots


# Order in which register tokens take the operands: the destination first,
# as in the source text, even where the instruction word has the source
# first.
_LETTER_PRIORITY = 'dsabr'

# Instructions whose plain number is an I/O port. The parser would
# otherwise read it as a memory address.
_IO_MNEMS = {'in', 'out', 'inb', 'outb', 'sin', 'sout', 'sinb', 'soutb',
             'ini', 'outi', 'inib', 'outib', 'sini', 'souti', 'sinib',
             'soutib', 'ind', 'outd', 'sind', 'soutd', 'indb', 'outdb',
             'sindb', 'soutdb', 'inir', 'outir', 'inirb', 'outirb'}


def _handler_reg_seq(handler):
    """Register tokens in destination-first letter order (d,s,a,b,r):
    list of (letter, 'REG'|'IND')."""
    toks = [t for t in handler.split('_')[1:]
            if t in _REG_TOK or t in _IND_TOK]
    toks.sort(key=lambda t: _LETTER_PRIORITY.index(t[0]))
    return [(t[0], 'IND' if t in _IND_TOK else 'REG') for t in toks]


# The same kind of list for the operands, to compare with _handler_reg_seq.
def _op_reg_seq(ops):
    return [('IND' if isinstance(o, Ind) else 'REG')
            for o in ops if isinstance(o, (Reg, Ind))]


# True if the operands fit the handler. The kinds are compared as a sorted
# list, because the tokens stand in the order of the instruction word and
# the operands in the order of the source. The tests after that settle the
# order of the registers.
def _slots_match(handler, op_slots, ops):
    def norm(slots):  # the width of an immediate is chosen later
        return sorted('IMM' if s in ('IMM8', 'IMM16', 'IMM32', 'IMM4') else s
                      for s in slots)
    if norm(_handler_slots(handler)) != norm(op_slots):
        return False
    # register operands must bind in destination-first order: when the
    # first source operand is a register it is the destination and must
    # bind to the handler's 'd' token (rejects e.g. ldl addr,rrs for
    # "ldl rr4, addr")
    seq = _handler_reg_seq(handler)
    if [k for _, k in seq] != _op_reg_seq(ops):
        return False
    if ops and isinstance(ops[0], (Reg, Ind)) and seq and seq[0][0] != 'd':
        return False
    toks = handler.split('_')[1:]
    if op_slots and op_slots[0] == 'CC' and op_slots[-1] == 'REG':
        return '1ccc' in toks            # ldctl ctrl,rs (write)
    if op_slots and op_slots[0] == 'REG' and op_slots[-1] == 'CC':
        return '0ccc' in toks            # ldctl rd,ctrl (read)
    return True


# Choose the encoding for an instruction. imm_hint is the smallest width in
# bits that the immediate may have; the caller gives 16, so that a value is
# never cut to 8 bits without notice. Two forms of the same length are an
# error, not a guess.
def _pick_handler(kit, mnem, ops, imm_hint=None):
    cands = kit.handlers_for(mnem)
    if not cands:
        raise AsmError('unknown mnemonic %r' % mnem)
    op_slots = []
    for op in ops:
        op_slots.extend(op.slots)
    matched = [h for h in cands if _slots_match(h, op_slots, ops)]
    if not matched:
        raise AsmError('no form of %r for operands %s (candidates: %s)'
                       % (mnem, op_slots, cands))
    if len(matched) > 1:
        # Prefer an immediate width that fits the hint, else the fewest
        # trailing words (packed forms first), then alphabetical - but
        # never silently when still tied.
        def width(h):  # bits of the immediate field
            return {'IMM8': 8, 'IMM16': 16, 'IMM32': 32}.get(
                next((s for s in _handler_slots(h) if s.startswith('IMM')),
                     'IMM16'), 16)
        def nwords(h):  # words that follow the first one
            n = 0
            for s in _handler_slots(h):
                if s == 'IMM8':
                    n += 0 if h == 'ZC_dddd_imm8' else 1
                else:
                    n += {'IMM16': 1, 'DSP16': 1, 'IMM32': 2,
                          'ADDR': 2}.get(s, 0)
            return n
        if imm_hint is not None:
            fitting = [h for h in matched if width(h) >= imm_hint]
            if fitting:
                matched = fitting
        matched.sort(key=lambda h: (nwords(h), h))
        best = matched[0]
        if any(nwords(h) == nwords(best) and h != best for h in matched[1:]):
            raise AsmError('ambiguous forms of %r: %s' % (mnem, matched))
        matched = [best]
    return matched[0]


# ---------------------------------------------------------------- encoding

# Value of an immediate, which may be a number or an expression.
def _imm_value(expr, labels):
    if isinstance(expr, int):
        return expr
    return _resolve(expr, labels)


# Value of an expression: a label, a number in any Python notation, or a
# sum or difference of the two. A name that is not known raises AsmError;
# pass 1 relies on that for labels further down.
def _resolve(expr, labels):
    expr = expr.strip()
    if expr in labels:
        return labels[expr]
    try:
        return int(expr, 0)
    except ValueError:
        pass
    # simple +/- of a label and a constant
    for op in ('+', '-'):
        if op in expr:
            a, b = expr.split(op, 1)
            va = _resolve(a, labels)
            vb = _resolve(b, labels)
            return va + vb if op == '+' else va - vb
    raise AsmError('cannot resolve expression %r' % expr)


def _da_words(value, force_long):
    """Segmented direct-address operand [C: test_z8001_conformance DA forms].
    Short: one word (seg<<8)|off8 with bit15 clear. Long: word1 with bit15
    set, word2 = 16-bit offset."""
    value &= 0x7FFFFF
    # A segmented address in a register pair or in memory has the segment
    # in bits 16-22. The instruction uses its own layout, described above.
    seg, off = (value >> 16) & 0x7F, value & 0xFFFF
    if not force_long and off < 0x100:
        return [(seg << 8) | off]
    return [0x8000 | (seg << 8) | (off & 0xFF), off & 0xFFFF]


# The loop walks through the tokens of the handler name and takes the
# operands in turn. Values for the first word go to "fields", and
# everything that needs a word of its own is kept in "trailing" for the
# end.
def _encode(kit, handler, ops, labels, instr_addr):
    """Encode one instruction to a list of 16-bit words."""
    fields = {}
    trailing = []            # (kind, op) in handler-token order
    toks = handler.split('_')[1:]
    reg_toks = [t for t in toks if t in _REG_TOK or t in _IND_TOK]
    reg_toks.sort(key=lambda t: _LETTER_PRIORITY.index(t[0]))
    reg_ops = [o for o in ops if isinstance(o, (Reg, Ind))]
    if len(reg_ops) != len(reg_toks):
        raise AsmError('operand count mismatch for %s' % handler)
    reg_assign = dict(zip(reg_toks, reg_ops))
    rest = [o for o in ops if not isinstance(o, (Reg, Ind))]
    opi = 0
    for tok in toks:
        if tok in _REG_TOK or tok in _IND_TOK:
            op = reg_assign[tok]
            fields[tok[0]] = op.n
            if isinstance(op, Reg):
                # The CPU has pairs only at even numbers and quads only at
                # multiples of 4.
                if op.kind == 'l' and op.n % 2:
                    raise AsmError('long register pair must be even: r%d' % op.n)
                if op.kind == 'q' and op.n % 4:
                    raise AsmError('quad register must be r0/r4/r8/r12')
        elif tok in _CC_TOK:
            op = rest[opi]
            opi += 1
            if op.name not in CC:
                raise AsmError('unknown condition code %r' % op.name)
            fields['c'] = CC[op.name]
        elif tok in _IMM_TOK:
            op = rest[opi]
            opi += 1
            if handler == 'ZC_dddd_imm8' and tok == 'imm8':
                fields['imm'] = _imm_value(op.expr, labels) & 0xFF
            else:
                trailing.append((tok, op))
        elif tok == 'addr':
            op = rest[opi]
            opi += 1
            trailing.append(('addr', op))
        elif tok in ('dsp8', 'dsp12'):
            op = rest[opi]
            opi += 1
            # The distance counts in words from the instruction after the
            # branch.
            target = _resolve(op.expr, labels)
            dsp = (target - (instr_addr + 2 * _instr_size(kit, handler,
                                                         ops, labels))) // 2
            # calr counts the other way round: its field is taken off the
            # address [C: z8001_impl2 i_calr].
            if tok == 'dsp12':
                dsp = -dsp
            # Signed fields: jr reaches from 128 words back to 127 forward,
            # calr from 2047 back to 2048 forward.
            limit = 0x80 if tok == 'dsp8' else 0x800
            if not (-limit <= dsp < limit):
                raise AsmError('displacement out of range: %d' % dsp)
            fields['dsp'] = dsp & (0xFF if tok == 'dsp8' else 0xFFF)
        elif tok == 'dsp16':
            op = rest[opi]
            opi += 1
            trailing.append(('dsp16', op))
        elif tok in ('imm4', 'imm4m1', 'nmin1', 'imm1or2'):
            op = rest[opi]
            opi += 1
            v = _imm_value(op.expr, labels)
            if tok in ('imm4m1', 'nmin1'):
                v -= 1                      # field stores value-1
            fields['i'] = v & 0xF
        elif tok in ('x000', 'xxxx'):
            op = rest[opi]
            opi += 1
            fields['x'] = op.n
        else:
            pass
    # The words that follow come in the order of the tokens, high word
    # first.
    word1 = kit.asm(handler, **fields)
    words = [word1]
    for kind, op in trailing:
        if kind == 'imm8':
            if handler == 'ZC_dddd_imm8':
                continue                      # packed into word1 by asm()
            words.append(_imm_value(op.expr, labels) & 0xFF)
        elif kind == 'imm16':
            words.append(_imm_value(op.expr, labels) & 0xFFFF)
        elif kind == 'dsp16':
            words.append(_imm_value(op.expr, labels) & 0xFFFF)
        elif kind == 'imm32':
            v = _imm_value(op.expr, labels) & 0xFFFFFFFF
            words.append((v >> 16) & 0xFFFF)
            words.append(v & 0xFFFF)
        elif kind == 'addr':
            words.extend(_addr_words(op, labels))
    return words


def _is_const(expr, labels=None):
    """True for pure numeric expressions only (labels never count), so the
    short/long DA decision is identical in pass 1 and pass 2."""
    try:
        _resolve(expr, {})
        return True
    except AsmError:
        return False


def _instr_size(kit, handler, ops, labels):
    """Word count of an encoded instruction without encoding it. Forward
    label addrs reserve the long DA form so pass 1 and pass 2 agree."""
    n = 1  # the first word is always there
    opi = 0
    for tok in handler.split('_')[1:]:
        if tok in _REG_TOK or tok in _IND_TOK or tok in _CC_TOK or \
           tok in ('imm4', 'imm4m1', 'nmin1', 'imm1or2') or \
           tok in ('x000', 'xxxx') or tok in ('dsp8', 'dsp12'):
            opi += 1
        elif tok == 'imm8':
            n += 0 if handler == 'ZC_dddd_imm8' else 1
            opi += 1
        elif tok in ('imm16', 'dsp16'):
            n += 1
            opi += 1
        elif tok == 'imm32':
            n += 2
            opi += 1
        elif tok == 'addr':
            n += len(_addr_words(ops[opi], labels))
            opi += 1
    return n


# Words of an address operand. A label always gets the long form, even when
# its value is small, so that its size does not depend on the pass.
def _addr_words(op, labels):
    if not _is_const(op.expr):
        try:
            return _da_words(_resolve(op.expr, labels), True)
        except AsmError:
            return [0x8000, 0x0000]     # pass 1: forward label reserves long
    v = _resolve(op.expr, labels)
    return _da_words(v, op.force_long)


# ------------------------------------------------------------------ parser

# One piece of the source: a label, a directive or an instruction. Pass 1
# fills in the address, the handler and the operands for pass 2.
class Line:
    def __init__(self, kind, text, lineno):
        self.kind, self.text, self.lineno = kind, text, lineno
        self.addr = 0
        self.handler = None
        self.ops = None


# Cut the source into Line objects. A comment starts at the first ";", also
# inside a quoted string, so a string cannot contain one.
def _parse(source):
    lines = []
    for n, raw in enumerate(source.splitlines(), 1):
        text = raw.split(';', 1)[0].strip()
        if not text:
            continue
        if ':' in text:
            head, rest = text.split(':', 1)
            if head.strip().replace('_', '').isalnum():
                lines.append(Line('label', head.strip(), n))
                text = rest.strip()
                if not text:
                    continue
        if text.endswith(':'):
            lines.append(Line('label', text[:-1].strip(), n))
            continue
        parts = text.split(None, 1)
        head = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ''
        if head in ('org', 'dw', 'db', 'ascii', 'equ', 'rom_window'):
            lines.append(Line('dir:' + head, rest, n))
        else:
            lines.append(Line('insn', text, n))
    return lines


# One object assembles one source. After assemble() the attribute "labels"
# holds the address of every label, which the tests use to find routines.
class Assembler:
    def __init__(self):
        self.kit = _load_kit()
        self.labels = {}
        self.equ = {}
        self.chunks = []          # (addr, words|bytes)
        self.size = 0

    # Value of an expression in a directive, where names set by equ count
    # too.
    def _eval(self, expr):
        expr = expr.strip()
        if expr in self.equ:
            return self.equ[expr]
        return _resolve(expr, self.labels)

    def assemble(self, source):
        lines = _parse(source)
        addr = 0
        # pass 1: addresses, labels, handler choice
        for ln in lines:
            ln.addr = addr
            if ln.kind == 'label':
                self.labels[ln.text] = addr  # a second use of a name wins
            elif ln.kind == 'dir:org':
                addr = self._eval(ln.text)
                if addr % 2:
                    raise AsmError('org must be word-aligned (line %d)' % ln.lineno)
            elif ln.kind == 'dir:equ':
                name, val = ln.text.split(None, 1)
                self.equ[name] = self._eval(val)
            elif ln.kind == 'dir:dw':
                addr += 2 * len(_split_operands(ln.text))
            elif ln.kind == 'dir:db':
                addr += len(_split_operands(ln.text))
            elif ln.kind == 'dir:ascii':
                addr += len(_ascii_bytes(ln.text))
            elif ln.kind == 'dir:rom_window':
                pass
            else:
                mnem, _, optext = ln.text.partition(' ')
                mnem = mnem.lower()
                ops = [_parse_operand(o) for o in _split_operands(optext)]
                if mnem in ('jr', 'calr', 'djnz'):
                    ops = [Dsp(o.expr) if isinstance(o, Addr) else o
                           for o in ops]
                if mnem in _IO_MNEMS:
                    ops = [Imm(o.expr) if isinstance(o, Addr) else o
                           for o in ops]        # ports, not memory addrs
                if mnem == 'ret' and not ops:
                    ops = [Cc('AL')]            # bare ret = ret AL [C: opmap]
                hint = None
                if any(isinstance(o, Imm) for o in ops):
                    hint = 16
                self.labels['.'] = addr  # "." is the current instruction
                ln.handler = _pick_handler(self.kit, mnem, ops, hint)
                ln.ops = ops
                addr += 2 * _instr_size(self.kit, ln.handler, ops, self.labels)
        self.size = addr
        if self.size > ROM_WINDOW:
            raise AsmError('image overflows ROM window: 0x%X > 0x%X'
                           % (self.size, ROM_WINDOW))
        # pass 2: encode
        for ln in lines:
            if ln.kind == 'label':
                continue
            if ln.kind == 'dir:org':
                continue
            if ln.kind == 'dir:equ' or ln.kind == 'dir:rom_window':
                continue
            if ln.kind == 'dir:dw':
                words = [self._eval(o) & 0xFFFF
                         for o in _split_operands(ln.text)]
                bs = []
                for w in words:
                    bs += [(w >> 8) & 0xFF, w & 0xFF]  # high byte first, as the CPU reads it
                self.chunks.append((ln.addr, bs))
            elif ln.kind == 'dir:db':
                bs = [self._eval(o) & 0xFF for o in _split_operands(ln.text)]
                self.chunks.append((ln.addr, bs))
            elif ln.kind == 'dir:ascii':
                self.chunks.append((ln.addr, list(_ascii_bytes(ln.text))))
            else:
                self.labels['.'] = ln.addr
                words = _encode(self.kit, ln.handler, ln.ops, self.labels,
                                ln.addr)
                bs = []
                for w in words:
                    bs += [(w >> 8) & 0xFF, w & 0xFF]
                self.chunks.append((ln.addr, bs))
        return self.image()

    # Put all pieces into one 32 KB image. Bytes nobody wrote stay zero.
    def image(self):
        img = bytearray(ROM_WINDOW)
        owner = {}                       # byte address -> chunk start
        for addr, data in self.chunks:
            if addr + len(data) > ROM_WINDOW:
                raise AsmError('chunk at 0x%X overflows ROM window' % addr)
            for i, v in enumerate(data):
                a = addr + i
                if a in owner:
                    # an org that lands inside earlier output would
                    # silently overwrite it (visible error, never guess)
                    raise AsmError('overlapping output at 0x%X: chunk at '
                                   '0x%X overwrites chunk at 0x%X'
                                   % (a, addr, owner[a]))
                owner[a] = addr
                img[a] = v
        return bytes(img)

    @staticmethod
    def split(img):
        """Interleave law [C: c900.loader.interleave_boot_roms]: even bytes
        -> boot-H, odd bytes -> boot-L."""
        if len(img) != ROM_WINDOW:
            raise AsmError('image must be 0x%X bytes' % ROM_WINDOW)
        hi = bytes(img[0::2])
        lo = bytes(img[1::2])
        return lo, hi


# Bytes of a quoted string. There are no escapes and no final zero; the
# source adds those with db.
def _ascii_bytes(text):
    text = text.strip()
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        raise AsmError('ascii expects a quoted string, got %r' % text)
    return text[1:-1].encode('ascii')
