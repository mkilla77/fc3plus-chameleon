"""Minimal two-pass 6502 assembler for small ROM patches (no ACME on this machine).

Source syntax (one statement per line, ';' comments):
    NAME = $1234          constant
    * = $9E88             set address (starts a new segment)
    label:                label (may share a line with an instruction)
    LDA #$12 / LDA #<lbl / LDA #>lbl / STA $D0FE / LDA buf,y / LDA ($FB),y / JMP (vec) / BNE lbl
    .byte $01, 2, lbl     bytes (labels give the low byte)
    .text "T-RB"          ASCII bytes
Expressions: $hex, %bin, decimal, labels, '<' / '>' prefixes, and + / - between terms.
assemble(text) -> (segments: list of (address, bytes), symbols: dict)
"""
import re

OPS = {
 'ADC':{'imm':0x69,'zp':0x65,'zpx':0x75,'abs':0x6d,'absx':0x7d,'absy':0x79,'indx':0x61,'indy':0x71},
 'AND':{'imm':0x29,'zp':0x25,'zpx':0x35,'abs':0x2d,'absx':0x3d,'absy':0x39,'indx':0x21,'indy':0x31},
 'ASL':{'acc':0x0a,'zp':0x06,'zpx':0x16,'abs':0x0e,'absx':0x1e},'BIT':{'zp':0x24,'abs':0x2c},
 'CMP':{'imm':0xc9,'zp':0xc5,'zpx':0xd5,'abs':0xcd,'absx':0xdd,'absy':0xd9,'indx':0xc1,'indy':0xd1},
 'CPX':{'imm':0xe0,'zp':0xe4,'abs':0xec},'CPY':{'imm':0xc0,'zp':0xc4,'abs':0xcc},
 'DEC':{'zp':0xc6,'zpx':0xd6,'abs':0xce,'absx':0xde},
 'EOR':{'imm':0x49,'zp':0x45,'zpx':0x55,'abs':0x4d,'absx':0x5d,'absy':0x59,'indx':0x41,'indy':0x51},
 'INC':{'zp':0xe6,'zpx':0xf6,'abs':0xee,'absx':0xfe},'JMP':{'abs':0x4c,'ind':0x6c},'JSR':{'abs':0x20},
 'LDA':{'imm':0xa9,'zp':0xa5,'zpx':0xb5,'abs':0xad,'absx':0xbd,'absy':0xb9,'indx':0xa1,'indy':0xb1},
 'LDX':{'imm':0xa2,'zp':0xa6,'zpy':0xb6,'abs':0xae,'absy':0xbe},
 'LDY':{'imm':0xa0,'zp':0xa4,'zpx':0xb4,'abs':0xac,'absx':0xbc},
 'LSR':{'acc':0x4a,'zp':0x46,'zpx':0x56,'abs':0x4e,'absx':0x5e},
 'ORA':{'imm':0x09,'zp':0x05,'zpx':0x15,'abs':0x0d,'absx':0x1d,'absy':0x19,'indx':0x01,'indy':0x11},
 'ROL':{'acc':0x2a,'zp':0x26,'zpx':0x36,'abs':0x2e,'absx':0x3e},
 'ROR':{'acc':0x6a,'zp':0x66,'zpx':0x76,'abs':0x6e,'absx':0x7e},
 'SBC':{'imm':0xe9,'zp':0xe5,'zpx':0xf5,'abs':0xed,'absx':0xfd,'absy':0xf9,'indx':0xe1,'indy':0xf1},
 'STA':{'zp':0x85,'zpx':0x95,'abs':0x8d,'absx':0x9d,'absy':0x99,'indx':0x81,'indy':0x91},
 'STX':{'zp':0x86,'zpy':0x96,'abs':0x8e},'STY':{'zp':0x84,'zpx':0x94,'abs':0x8c},
}
BRANCH = {'BPL':0x10,'BMI':0x30,'BVC':0x50,'BVS':0x70,'BCC':0x90,'BCS':0xb0,'BNE':0xd0,'BEQ':0xf0}
IMPLIED = {'BRK':0,'CLC':0x18,'CLD':0xd8,'CLI':0x58,'CLV':0xb8,'DEX':0xca,'DEY':0x88,'INX':0xe8,'INY':0xc8,
           'NOP':0xea,'PHA':0x48,'PHP':0x08,'PLA':0x68,'PLP':0x28,'RTI':0x40,'RTS':0x60,'SEC':0x38,'SED':0xf8,
           'SEI':0x78,'TAX':0xaa,'TAY':0xa8,'TSX':0xba,'TXA':0x8a,'TXS':0x9a,'TYA':0x98}
SIZE = {'imp':1,'acc':1,'imm':2,'zp':2,'zpx':2,'zpy':2,'indx':2,'indy':2,'rel':2,'abs':3,'absx':3,'absy':3,'ind':3}


class AsmError(Exception):
    pass


def _value(expr, sym, final):
    expr = expr.strip()
    if expr[:1] in '<>':
        v = _value(expr[1:], sym, final)
        return (v & 0xff) if expr[0] == '<' else (v >> 8) & 0xff
    total, sign = 0, 1
    for tok in re.findall(r'[+-]|[^+-]+', expr.replace(' ', '')):
        if tok in '+-':
            sign = 1 if tok == '+' else -1
            continue
        if tok.startswith('$'):
            v = int(tok[1:], 16)
        elif tok.startswith('%'):
            v = int(tok[1:], 2)
        elif tok.isdigit():
            v = int(tok)
        elif tok in sym:
            v = sym[tok]
        elif final:
            raise AsmError('unknown symbol ' + tok)
        else:
            v = 0xFFFF          # forward reference: assume 16-bit in pass 1
        total += sign * v
    return total


def _mode(mn, arg, sym, final):
    if arg == '' or arg.upper() == 'A':
        return ('acc' if 'acc' in OPS.get(mn, {}) else 'imp'), None
    if arg.startswith('#'):
        return 'imm', _value(arg[1:], sym, final)
    m = re.fullmatch(r'\((.+),\s*[xX]\)', arg)
    if m:
        return 'indx', _value(m.group(1), sym, final)
    m = re.fullmatch(r'\((.+)\)\s*,\s*[yY]', arg)
    if m:
        return 'indy', _value(m.group(1), sym, final)
    m = re.fullmatch(r'\((.+)\)', arg)
    if m:
        return 'ind', _value(m.group(1), sym, final)
    m = re.fullmatch(r'(.+),\s*([xXyY])', arg)
    if m:
        v = _value(m.group(1), sym, final)
        r = m.group(2).lower()
        if v < 256 and ('zp' + r) in OPS[mn]:
            return 'zp' + r, v
        return 'abs' + r, v
    v = _value(arg, sym, final)
    if v < 256 and 'zp' in OPS[mn]:
        return 'zp', v
    return 'abs', v


def _pass(lines, sym, final):
    segs, cur, pc = [], None, None
    for lineno, raw in enumerate(lines, 1):
        line = raw.split(';', 1)[0].strip()
        if not line:
            continue
        try:
            m = re.fullmatch(r'([A-Za-z_]\w*)\s*=\s*(.+)', line)
            if m:
                sym[m.group(1)] = _value(m.group(2), sym, final)
                continue
            m = re.fullmatch(r'\*\s*=\s*(.+)', line)
            if m:
                pc = _value(m.group(1), sym, True)
                cur = [pc, bytearray()]
                segs.append(cur)
                continue
            m = re.match(r'([A-Za-z_]\w*):\s*(.*)', line)
            if m:
                if final and sym.get(m.group(1)) != pc:
                    raise AsmError('label moved between passes: ' + m.group(1))
                sym[m.group(1)] = pc
                line = m.group(2).strip()
                if not line:
                    continue
            if cur is None:
                raise AsmError('code before "* ="')
            if line.lower().startswith('.byte'):
                out = bytes(_value(x, sym, final) & 0xff for x in line[5:].split(','))
            elif line.lower().startswith('.text'):
                out = re.search(r'"(.*)"', line).group(1).encode('ascii')
            else:
                parts = line.split(None, 1)
                mn = parts[0].upper()
                arg = parts[1].strip() if len(parts) > 1 else ''
                if mn in IMPLIED:
                    out = bytes([IMPLIED[mn]])
                elif mn in BRANCH:
                    t = _value(arg, sym, final)
                    off = t - (pc + 2)
                    if final and not -128 <= off <= 127:
                        raise AsmError('branch out of range')
                    out = bytes([BRANCH[mn], off & 0xff])
                elif mn in OPS:
                    mode, v = _mode(mn, arg, sym, final)
                    if mode not in OPS[mn]:
                        raise AsmError('bad addressing mode %s for %s' % (mode, mn))
                    op = OPS[mn][mode]
                    n = SIZE[mode]
                    out = bytes([op]) if n == 1 else bytes([op, v & 0xff]) if n == 2 else bytes([op, v & 0xff, (v >> 8) & 0xff])
                else:
                    raise AsmError('unknown mnemonic ' + mn)
            cur[1] += out
            pc += len(out)
        except AsmError as e:
            raise AsmError('line %d: %s  [%s]' % (lineno, e, raw.strip()))
    return [(a, bytes(b)) for a, b in segs]


def assemble(text):
    lines = text.splitlines()
    sym = {}
    _pass(lines, sym, False)
    _pass(lines, sym, False)       # settle zero-page vs absolute sizes
    segs = _pass(lines, sym, True)
    return segs, sym
