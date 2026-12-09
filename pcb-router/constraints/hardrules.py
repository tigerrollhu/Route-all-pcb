"""Constraint reconstruction library (plain Python, no KiCad): .kicad_dru parsing, a tri-state
condition evaluator, the interface classifier, rule writing and DRC-report parsing.

Rule-file layout produced (KiCad: for one constraint type the LAST matching rule wins):
  section 0  the board's own .kicad_dru, verbatim
  section 1  promoted copies of the board's own length/skew/diff-pair rules: same condition and
             layer, `(severity error)`; plus `__htw` overrides that widen an own rule to the human
             routing's achieved value for the nets/pairs that violate it
  section 2  added rules (`HT_*`, severity error): memory byte-lane / CA skew groups, diff-pair
             gap + uncoupled groups, intra-pair skew (`within_diff_pairs`), tuning-pattern lengths.
             Nets/pairs that an own rule of the same constraint type may match are left out, so
             the own rules keep governing them.
"""
import fnmatch
import math
import re

# ----------------------------------------------------------------------------- spec table
PS_PER_MM = 6.7  # stripline, Er ~4.0-4.3 (170 ps/in); used only to convert ps specs to mm

# group-skew spec (mm, KiCad skew = spread against the longest net of the group)
MEM_SPEC = {
    # family: (lane DQ/DM/DQS skew, CA/CMD/CTL+CK skew, source, confirmed?)
    "DDR2": (10 / PS_PER_MM, 20 / PS_PER_MM, "Intel EMIF Handbook v2 (UniPHY) length-matching rules: DQ/DM/DQS +/-10 ps, addr/cmd to CK +/-20 ps", "vendor guide; not the board's controller guide"),
    "DDR3": (10 / PS_PER_MM, 20 / PS_PER_MM, "Intel EMIF Handbook v2 (UniPHY) length-matching rules: DQ/DM/DQS +/-10 ps, addr/cmd to CK +/-20 ps", "vendor guide; not the board's controller guide"),
    "DDR4": (10 / PS_PER_MM, 20 / PS_PER_MM, "Intel EMIF Handbook rule reused for DDR4", "typical/unconfirmed for DDR4"),
    "DDR5": (10 / PS_PER_MM, 20 / PS_PER_MM, "Intel EMIF Handbook rule reused for DDR5 DIMM", "typical/unconfirmed"),
    "LPDDR4": (25 / PS_PER_MM, 30 / PS_PER_MM, "Microchip PolarFire SoC LPDDR4 guide: DQ/DM/DQS +/-25 ps, CK/CA/CS +/-30 ps", "vendor guide; not the board's controller guide"),
    "LPDDR5": (25 / PS_PER_MM, 30 / PS_PER_MM, "Microchip LPDDR4 numbers reused for LPDDR5", "typical/unconfirmed"),
    "HyperRAM": (2.5, 2.5, "typical HyperBus practice (DQ/RWDS/CK matched within ~2.5 mm)", "typical/unconfirmed"),
    "SDRAM": (12.7, 12.7, "typical SDR SDRAM practice (<=500 mil to CLK at <=166 MHz)", "typical/unconfirmed"),
}
# diff-pair interfaces: (intra-pair skew mm, source, confirmed?)
DP_SPEC = {
    "usb2": (3.81, "USB 2.0 HS: 150 mil intra-pair (TI USB training, PCBSync; Cadence quotes 100 ps)", "vendor app notes"),
    "usb3": (0.127, "USB 3.x SuperSpeed: 5 mil intra-pair (TI)", "vendor app note"),
    "pcie": (0.127, "PCIe: 5 mil intra-pair (Philips/NXP PCIe PHY routing guide, TI SNLA426)", "vendor app notes"),
    "sata": (0.127, "SATA: 5 mil intra-pair, same SerDes practice as PCIe", "typical/unconfirmed"),
    "serdes": (0.127, "MGT/SFP/10G-KR/SFI: 5 mil intra-pair, same SerDes practice as PCIe", "typical/unconfirmed"),
    "sgmii": (0.127, "SGMII: 5 mil intra-pair, SerDes practice", "typical/unconfirmed"),
    "hdmi": (0.127, "HDMI/TMDS: 5 mil intra-pair (TI redriver layout guides)", "typical/unconfirmed"),
    "mipi": (0.127, "MIPI D-PHY: 5 mil intra-pair", "typical/unconfirmed"),
    "lvds": (0.254, "LVDS: 10 mil intra-pair", "typical/unconfirmed"),
    "eth_mdi": (1.27, "Ethernet MDI: 50 mil intra-pair", "typical/unconfirmed"),
    "clock": (0.254, "differential clock: 10 mil intra-pair", "typical/unconfirmed"),
    "mem_strobe": (None, "DDR DQS/RDQS/WCK pair: skew carried by its byte-lane group", "-"),
    "mem_clock": (None, "DDR CK pair: skew carried by its CA group", "-"),
    "other": (0.254, "unclassified diff pair in a designer-assigned net class or with a diff-pair tuning pattern: 10 mil intra-pair", "typical/unconfirmed"),
    "nonhs": (None, "sense / audio / LED / CAN / RS485 / VRP-VRN pairs: not high-speed, no rule", "-"),
}
UNCOUPLED_SPEC = (5.0, "5 mm max uncoupled (the KiCad 9 vme-wren demo's own zdiff rules)", "typical/unconfirmed")
GAP_SPEC_TOL = 0.10  # spec coupled-gap window = nominal gaps -/+10 % (typical/unconfirmed)

# memory family per shortlisted board number (CANDIDATES.md table, "Memory" column)
MEMTYPE_BY_N = {1: "DDR4", 2: "DDR3", 3: "DDR4", 4: "DDR5", 5: "DDR5", 6: "LPDDR4", 7: "LPDDR4", 8: "DDR3",
                9: "DDR3", 10: "LPDDR4", 11: "LPDDR4", 12: "SDRAM", 13: "DDR3", 14: "DDR3", 15: "LPDDR4",
                16: "DDR3", 17: "DDR3", 18: "DDR3", 19: "DDR3", 20: "DDR3", 21: "DDR3", 22: "DDR3",
                23: "SDRAM", 24: "HyperRAM", 25: "HyperRAM", 26: "HyperRAM", 27: "LPDDR5", 28: "LPDDR4",
                29: "DDR5", 30: "DDR3", 31: "DDR3", 32: "DDR3", 33: "LPDDR4", 34: "SDRAM", 35: "DDR2"}


def ceil01(x):
    return math.ceil((x + 0.0005) * 100.0) / 100.0


def floor01(x):
    return max(0.0, math.floor((x - 0.0005) * 100.0) / 100.0)


def floor01s(x):
    """Signed floor to 0.01 mm: KiCad 9 reports a negative coupled 'gap' for some arc pairs (-0.14 mm on the
    SO-DIMM DDR5 tester's GTX_TX arcs) and flags it against any min; the human's value must stay legal."""
    v = math.floor((x - 0.0005) * 100.0) / 100.0
    return v if x < 0 else max(0.0, v)


def fmt(x):
    return ("%.4f" % x).rstrip("0").rstrip(".") + "mm"


# ----------------------------------------------------------------------------- s-expressions
def _tokens(text):
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    s = "\n".join(lines)
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c in "()":
            yield c
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n and s[j] != '"':
                if s[j] == "\\" and j + 1 < n:
                    buf.append(s[j + 1])
                    j += 2
                else:
                    buf.append(s[j])
                    j += 1
            yield ("STR", "".join(buf))
            i = j + 1
        else:
            j = i
            while j < n and not s[j].isspace() and s[j] not in '()"':
                j += 1
            yield s[i:j]
            i = j


def parse_sexp(text):
    stack = [[]]
    for t in _tokens(text):
        if t == "(":
            stack.append([])
        elif t == ")":
            if len(stack) > 1:
                x = stack.pop()
                stack[-1].append(x)
        else:
            stack[-1].append(t)
    while len(stack) > 1:
        x = stack.pop()
        stack[-1].append(x)
    return stack[0]


def atom(x):
    return x[1] if isinstance(x, tuple) else x


UNIT = {"mm": 1.0, "mil": 0.0254, "mils": 0.0254, "in": 25.4, "um": 0.001, "nm": 1e-6}


def to_mm(s):
    m = re.match(r"^\s*(-?[\d.]+)\s*([a-z]*)", s or "")
    if not m:
        return None
    return float(m.group(1)) * UNIT.get(m.group(2) or "mm", 1.0)


def parse_dru(text):
    rules = []
    for e in parse_sexp(text):
        if not isinstance(e, list) or not e or atom(e[0]) != "rule":
            continue
        r = {"name": atom(e[1]) if len(e) > 1 else "?", "layer": None, "severity": None,
             "condition": None, "constraints": []}
        for cl in e[2:]:
            if not isinstance(cl, list) or not cl:
                continue
            h = atom(cl[0])
            if h == "condition":
                r["condition"] = atom(cl[1]) if len(cl) > 1 else ""
            elif h == "layer":
                r["layer"] = cl[1] if len(cl) > 1 else None
            elif h == "severity":
                r["severity"] = atom(cl[1]) if len(cl) > 1 else None
            elif h == "constraint":
                c = {"type": atom(cl[1]) if len(cl) > 1 else "?", "flags": []}
                for v in cl[2:]:
                    if isinstance(v, list) and v:
                        k = atom(v[0])
                        if k in ("min", "max", "opt") and len(v) > 1:
                            c[k] = atom(v[1])
                        else:
                            c["flags"].append(k)
                    else:
                        c["flags"].append(atom(v))
                r["constraints"].append(c)
        rules.append(r)
    return rules


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def layer_txt(layer):
    if layer is None:
        return None
    if isinstance(layer, tuple):
        return q(layer[1])
    return layer


def emit_rule(name, constraints, condition, layer=None, severity="error"):
    out = ["(rule " + q(name)]
    if severity:
        out.append("\t(severity %s)" % severity)
    if layer is not None:
        out.append("\t(layer %s)" % layer_txt(layer))
    for c in constraints:
        parts = ["(constraint " + c["type"]]
        for k in ("min", "opt", "max"):
            if c.get(k) is not None:
                v = c[k]
                parts.append("(%s %s)" % (k, fmt(v) if isinstance(v, float) else v))
        for fl in c.get("flags", []):
            parts.append("(%s)" % fl)
        out.append("\t" + " ".join(parts) + ")")
    if condition:
        out.append("\t(condition " + q(condition) + ")")
    out[-1] += ")"
    return "\n".join(out)


# ----------------------------------------------------------------------------- KiCad diff pairs
def match_dp_suffix(name):
    """Port of KiCad DRC_ENGINE::MatchDpSuffix -> (sign, base, complement) or None."""
    rv, count, comp = 0, 0, ""
    for ch in reversed(name):
        count += 1
        if ch.isdigit() or ch == "_":
            continue
        if ch == "+":
            comp, rv = "-", 1
        elif ch == "-":
            comp, rv = "+", -1
        elif ch == "N":
            comp, rv = "P", -1
        elif ch == "P":
            comp, rv = "N", 1
        break
    if rv == 0:
        return None
    base = name[: len(name) - count]
    return rv, base, base + comp + name[len(name) - count + 1:]


# ----------------------------------------------------------------------------- condition evaluator
MAYBE = None


def _t_and(a, b):
    if a is False or b is False:
        return False
    if a is True and b is True:
        return True
    return MAYBE


def _t_or(a, b):
    if a is True or b is True:
        return True
    if a is False and b is False:
        return False
    return MAYBE


def _t_not(a):
    return MAYBE if a is MAYBE else (not a)


_COND_TOK = re.compile(r"\s*(\|\||&&|==|!=|!|\(|\)|,|'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|[A-Za-z_][\w.]*|-?[\d.]+\w*)")


class CondEval:
    """Tri-state evaluation of a KiCad rule condition for one net (True / False / None=maybe)."""

    def __init__(self, cond):
        self.toks = []
        pos = 0
        cond = cond or ""
        while pos < len(cond):
            m = _COND_TOK.match(cond, pos)
            if not m:
                self.toks = None
                break
            if m.group(1):
                self.toks.append(m.group(1))
            pos = m.end()
            if cond[pos:].strip() == "":
                break

    def eval(self, net):
        if self.toks is None or not self.toks:
            return MAYBE if self.toks is None else True
        self.i = 0
        self.net = net
        try:
            v = self._or()
            if self.i != len(self.toks):
                return MAYBE
            return v
        except Exception:
            return MAYBE

    def _peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def _next(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def _or(self):
        v = self._and()
        while self._peek() == "||":
            self._next()
            v = _t_or(v, self._and())
        return v

    def _and(self):
        v = self._unary()
        while self._peek() == "&&":
            self._next()
            v = _t_and(v, self._unary())
        return v

    def _unary(self):
        if self._peek() == "!":
            self._next()
            return _t_not(self._unary())
        return self._cmp()

    def _cmp(self):
        a = self._term()
        op = self._peek()
        if op in ("==", "!="):
            self._next()
            b = self._term()
            r = self._compare(a, b)
            return r if op == "==" else _t_not(r)
        if isinstance(a, tuple) and a[0] == "BOOL":
            return a[1]
        return MAYBE

    def _compare(self, a, b):
        if not (isinstance(a, tuple) and isinstance(b, tuple)):
            return MAYBE
        if a[0] == "STR" and b[0] in ("VAL", "VALS"):
            a, b = b, a
        if a[0] == "VAL" and b[0] == "STR":
            return fnmatch.fnmatchcase(a[1].lower(), b[1].lower())
        if a[0] == "VALS" and b[0] == "STR":  # composite net class
            return True if any(fnmatch.fnmatchcase(x.lower(), b[1].lower()) for x in a[1]) else False
        return MAYBE

    def _term(self):
        t = self._next()
        if t == "(":
            v = self._or()
            if self._peek() == ")":
                self._next()
            return ("BOOL", v)
        if t[0] in "'\"":
            return ("STR", t[1:-1])
        if re.match(r"^-?[\d.]", t):
            return ("NUM", t)
        # identifier or call
        args = None
        if self._peek() == "(":
            self._next()
            args = []
            while self._peek() not in (")", None):
                x = self._next()
                if x == ",":
                    continue
                args.append(x[1:-1] if x[0] in "'\"" else x)
            if self._peek() == ")":
                self._next()
        return self._ident(t, args)

    def _ident(self, name, args):
        net = self.net
        obj, _, prop = name.partition(".")
        if obj != "A":
            return ("UNK", None)
        if args is None:
            if prop == "NetName":
                return ("VAL", net["name"])
            if prop == "NetClass":
                ncs = [x for x in re.split(r",", net.get("netclass") or "Default") if x]
                return ("VALS", ncs or ["Default"])
            return ("UNK", None)
        if prop == "inDiffPair":
            m = match_dp_suffix(net["name"])
            if not m or not net.get("dp_partner"):
                return ("BOOL", False)
            pat = (args[0] if args else "*").lower()
            base = m[1].lower()
            ok = fnmatch.fnmatchcase(base, pat) or fnmatch.fnmatchcase(base.rstrip("_"), pat)
            return ("BOOL", True if ok else False)
        if prop in ("hasNetclass", "memberOfNetclass"):
            ncs = [x.lower() for x in re.split(r",", net.get("netclass") or "Default") if x]
            return ("BOOL", bool(args) and any(fnmatch.fnmatchcase(x, args[0].lower()) for x in ncs))
        if prop == "fromTo" and args and len(args) >= 2:
            pads = net.get("pads", [])
            a = any(fnmatch.fnmatchcase(p.lower(), args[0].lower()) for p in pads)
            b = any(fnmatch.fnmatchcase(p.lower(), args[1].lower()) for p in pads)
            return ("BOOL", MAYBE if (a and b) else False)
        return ("BOOL", MAYBE)


# ----------------------------------------------------------------------------- memory classifier
def leaf_of(name):
    s = name.replace("~{", "").replace("}", "")
    s = re.split(r"[/.\\]", s)[-1]
    return s.upper()


DQ_PF = re.compile(r"^(DQ[LU]?\d+(_[AB])?|DQ\d+[LU]?)$")
STROBE_RE = re.compile(r"(DQS|RDQS|RWDS|WCK)")
DM_RE = re.compile(r"^(L|U)?(DMI|DQM|DM|DBI)(L|U)?\d*([_/].*)?$")
DQ_RE = re.compile(r"^(DQ[LU]?\d+|CB\d+|D\d+)([_].*)?$")
CK_RE = re.compile(r"^C(K|LK)\d*(_?T|_?C|_?P|_?N|#|\+|-|_[AB]|\d)*$")
CA_RE = re.compile(r"^N?(A\d+|BA\d|BG\d|CA\d+|CS\d*|CKE\d*|ODT\d*|RAS|CAS|WE|ACT|PAR|PARITY|C\d|NE\d|SDNE\d|SDNRAS|SDNCAS|SDNWE|SDCKE\d)((/|_|\\).*)?$")
EXCL_RE = re.compile(r"(RESET|RST|ZQ|VREF|ALERT|TEN\b|VDD|VSS|GND|VTT|VPP|^NC$|DLB|TEST|PLL)")
DRAM_VAL_RE = re.compile(r"(MT4[017][A-Z]|MT5[23]|MT6[02]|MT48|MT47|K4[ABFEJU]\w|AS4C\d+M\d+D|IS4[236]|IS6[67]|NT5|NT6|H5[ATQ]|W63|W9[4-8]|W956|S27K|S70K|S80K|APS\d|DDR\d?_?SDRAM|\bDDR[2-5]L?\b|LPDDR|HYPERRAM|SDRAM|SO-?DIMM|RDIMM|DIMM)", re.I)
# serial / octal NOR and other flash parts carry DQ/DQS-like pin names but are not DRAM
FLASH_VAL_RE = re.compile(r"(MT25|MT35|S25F|S26K|S28|W25|IS25|MX25|MX66|GD25|AT25|N25Q|FLASH|\bNOR\b|EEPROM)", re.I)
PASSIVE_REF = re.compile(r"^(R|C|L|FB|TP|RN|RP|D|JP|SW|NT)\d")
MEM_PREFIX_RE = re.compile(r"^(DDR\d?L?_|DRAM_|RAM_|MEM_|LPDDR\d_|SDRAM_|HR_|S\d?_|S\d+S(?=[A-Z]))")


def norm_mem_leaf(lf):
    """Net leaf with memory prefixes off and vendor spellings normalised:
    DRAM_DATA0_A -> DQ0_A (NXP), S0SDQ0 -> DQ0 (Olimex/Allwinner), DQ_S0_P -> DQS0_P,
    CA_0A -> CA0_A, DMI_0A -> DMI0_A (Antmicro LPDDR4 SO-DIMM)."""
    s = MEM_PREFIX_RE.sub("", lf)
    s = re.sub(r"^DATA(\d+)", r"DQ\1", s)
    s = s.replace("DQ_S", "DQS")
    s = re.sub(r"^(CA|DMI|DM|DQ)_(\d+)([AB])$", r"\1\2_\3", s)
    return s


def mem_token(name, pf):
    """Role tokens to test: memory-device pin function first, then the net leaf (with prefixes off)."""
    toks = []
    if pf:
        p = pf.upper().replace("~{", "").replace("}", "").replace(" ", "").replace("~", "")
        for alt in p.split("/"):  # alternate pin names, e.g. NF/LDM/LDBI, DM/TDQS, A12/BC
            if alt and not re.match(r"^(NF|NC|TDQS.*|N\.C\.)$", alt):
                toks.append(alt)
    lf = leaf_of(name)
    lf2 = norm_mem_leaf(lf)
    toks.append(lf2)
    if lf2.startswith("S") and len(lf2) > 2:
        toks.append(lf2[1:])  # Allwinner/STM32MP style SDQ0, SA0, SBA0, SCKE, SDQS0P
    return toks


def mem_role(name, pf):
    if name.lower().startswith("unconnected") or "TDQS" in name.upper():
        return None
    for t in mem_token(name, pf):
        if not t or EXCL_RE.search(t):
            continue
        if STROBE_RE.search(t):
            if "WCK" in t:
                return "wck"
            if "RWDS" in t:
                return "rwds"
            return "strobe"
        if DM_RE.match(t):
            return "dm"
        if DQ_RE.match(t):
            return "dq"
        if CK_RE.match(t) and not t.startswith("CKE"):
            return "ck"
        if CA_RE.match(t):
            return "ca"
    return None


def chan_token(name):
    """Channel letter A/B of a memory net ('' if none). DDR3_A0 is address bit 0, not channel A."""
    m = re.search(r"(?:^|[/._])([AB])[._]", name)
    if m:
        return m.group(1)
    core = norm_mem_leaf(leaf_of(name))
    if re.match(r"^N?(A|BA|BG)\d+$", core):
        return ""
    for pat in (r"_([AB])[+\-]?$", r"_([AB])_[PN]$", r"_([AB])\d*$"):
        m = re.search(pat, core)
        if m:
            return m.group(1)
    return ""


_LU = {"L": 0, "U": 1}


def lane_key(tok, role, ch_default=""):
    """(channel, kind, value): kind 'b' = byte index (DQ n//8, L/U), 'k' = strobe/DM/WCK index."""
    t = (tok or "").upper().replace("~{", "").replace("}", "").replace(" ", "")
    full = t
    t = t.split("/")[0]
    t = norm_mem_leaf(t)
    ch = ch_default
    if role in ("strobe", "wck"):
        for _ in range(3):
            t = re.sub(r"(\+|-|#|_[PNTC]|(?<=\d)[PN])$", "", t)
        m = re.search(r"_([AB])$", t)
        if m:
            ch, t = m.group(1), t[:-2]
            t = re.sub(r"(_[PNTC])$", "", t)
    else:
        m = re.search(r"_([AB])$", t)
        if m:
            ch, t = m.group(1), t[:-2]
    t = re.sub(r"^(DDR\d?L?_|DRAM_|RAM_|MEM_|LPDDR\d_|SDRAM_|S\d?_)", "", t)
    if t.startswith("S") and re.match(r"^S(DQ|DM|DQS|DQM)", t):
        t = t[1:]
    if role == "dq":
        m = re.match(r"^DQ([LU])(\d+)$", t)
        if m:
            return (ch, "b", _LU[m.group(1)])
        m = re.match(r"^DQ(\d+)([LU])?$", t)
        if m:
            return (ch, "b", int(m.group(1)) // 8)
        m = re.match(r"^CB(\d+)$", t)
        if m:
            return (ch, "b", 8 + int(m.group(1)) // 8)
        return None
    if role == "strobe":
        if "TDQS" in t:
            return None
        m = re.match(r"^R?([LU])DQS", t) or re.search(r"DQS([LU])", t)
        if m:
            return (ch, "b", _LU[m.group(1)])
        m = re.search(r"DQS\D{0,3}?(\d+)", t)
        if m:
            return (ch, "k", int(m.group(1)))
        return (ch, "k", 0) if "DQS" in t else None
    if role == "dm":
        m = re.search(r"([LU])(?:DM|DQM|DBI)", full) or re.search(r"(?:DMI|DM|DQM|DBI)([LU])", full)
        if m:
            return (ch, "b", _LU[m.group(1)])
        m = re.search(r"(?:DMI|DM|DQM|DBI)_?(\d+)", t)
        if m:
            return (ch, "k", int(m.group(1)))
        return (ch, "k", 0)
    if role == "wck":
        m = re.search(r"WCK_?(\d+)", t)
        return (ch, "k", int(m.group(1)) if m else 0)
    return None


def data_ok(v, dev, grp):
    """DQ/DM net belongs to dev's data bus: point-to-point, or shared by exactly the devices that
    share dev's strobes (dual-rank / clamshell)."""
    return dev in v["ends"] and (len(v["ends"]) == 1 or tuple(v["ends"]) == grp)


def lanes_by_keys(dev, mem_nets, notes, grp=None):
    grp = grp or (dev,)
    nets_dev = [nm for nm, v in mem_nets.items() if dev in v["ends"] and v["role"] in ("dq", "dm", "strobe", "wck")
                and (v["role"] not in ("dq", "dm") or data_ok(v, dev, grp))]
    if not any(mem_nets[n]["role"] == "strobe" for n in nets_dev):
        return None, None
    for how in ("pinfunction", "netname"):
        keys = {}
        for nm in nets_dev:
            v = mem_nets[nm]
            if how == "pinfunction":
                k = lane_key(v["pfs"].get(dev, ""), v["role"])
            else:
                k = lane_key(leaf_of(nm), v["role"], chan_token(nm))
            keys[nm] = k
        if any(k is None for nm, k in keys.items() if mem_nets[nm]["role"] in ("dq", "strobe")):
            continue
        # one data channel on this device: channel letters on strobe/DM names are not channels
        dqch = set(k[0] for nm, k in keys.items() if k and mem_nets[nm]["role"] == "dq")
        if len(dqch) == 1:
            c0 = next(iter(dqch))
            keys = {nm: ((c0,) + tuple(k[1:]) if k else k) for nm, k in keys.items()}
        bytes_ = {}
        for nm, k in keys.items():
            if k and mem_nets[nm]["role"] == "dq":
                bytes_.setdefault(k[0], set()).add(k[2])
        units = {}
        for nm, k in keys.items():
            if k and mem_nets[nm]["role"] == "strobe" and k[1] == "k":
                units.setdefault(k[0], set()).add(k[2])
        lanes = {}
        ok = True
        for nm, k in keys.items():
            if k is None:
                continue
            ch, kind, val = k
            if kind == "k":
                nb = len(bytes_.get(ch, ()))
                if mem_nets[nm]["role"] == "strobe" and nb and len(units.get(ch, ())) == 2 * nb:
                    val = val % nb
                byt = sorted(bytes_.get(ch, ()), key=str)
                if mem_nets[nm]["role"] in ("dm", "wck") and isinstance(val, int) and val >= len(byt) and byt \
                        and val not in bytes_.get(ch, ()):
                    ok = False
                b = val
                if byt and isinstance(val, int) and val < len(byt) and val not in bytes_.get(ch, ()):
                    b = byt[val]  # per-device strobe/DM index against global DQ byte numbers
            else:
                b = val
            lanes.setdefault((ch, b), []).append(nm)
        # every lane needs a strobe and DQs
        for key, lst in lanes.items():
            if not any(mem_nets[n]["role"] == "strobe" for n in lst) or not any(mem_nets[n]["role"] == "dq" for n in lst):
                ok = False
        if ok and lanes:
            return lanes, how
    return None, None


def classify(data, orig_rules, board_n, notes):
    nets = data["nets"]
    fps = data["footprints"]
    for nm, r in nets.items():
        r["name"] = nm
    # --- memory devices
    pf_by_fp = {}
    for nm, r in nets.items():
        for ref, num, x, y, pf in r.get("padinfo", []):
            pf_by_fp.setdefault(ref, []).append((pf or "", nm, x, y))
    memdev, sockets = [], []
    for ref, lst in pf_by_fp.items():
        fp = fps.get(ref, {})
        if PASSIVE_REF.match(ref):
            continue
        ndq_pf = sum(1 for pf, nm, x, y in lst if DQ_PF.match(pf.upper().replace("~{", "").replace("}", "")))
        ndq_nm = sum(1 for pf, nm, x, y in lst if mem_role(nm, "") == "dq")
        # value + footprint name (not the library nickname: 'data-center-rdimm-ddr4-tester-footprints:BGA-676')
        txt = fp.get("value", "") + " " + fp.get("fpid", "").split(":")[-1]
        if FLASH_VAL_RE.search(txt) and not re.search(r"S27K|S70K|S80K|HYPERRAM|PSRAM|APS\d", txt, re.I):
            if ndq_pf >= 4 or ndq_nm >= 4:
                notes.append("non-DRAM part %s (%s) with DQ/DQS-like pins skipped (flash; xSPI not a listed interface)"
                             % (ref, fp.get("value", "")))
            continue
        is_sock = bool(re.search(r"DIMM|SO-?DIMM|EDGE|CARD.?EDGE", txt, re.I)) and (ndq_pf >= 8 or ndq_nm >= 8)
        if is_sock:
            sockets.append(ref)
        elif ndq_pf >= 8 and fp.get("npads", 0) <= 400:
            memdev.append(ref)
        elif ndq_nm >= 8 and DRAM_VAL_RE.search(txt) and fp.get("npads", 0) <= 600:
            memdev.append(ref)  # value names a DRAM part (Olimex LPDDR4 footprint has 403 pads)
    # memory sockets count as end devices unless their data nets also reach an on-board DRAM
    mset = set(memdev)
    socks = []
    for s in sockets:
        shared = any(mem_role(nm, "") == "dq" and any(p[0] in mset for p in nets[nm].get("padinfo", []))
                     for pf, nm, x, y in pf_by_fp[s])
        if not shared:
            socks.append(s)
    ends = memdev + socks
    if not ends:
        return {"memory": [], "mem_nets": {}, "ends": [], "ctrl": None}
    endset = set(ends)
    family = MEMTYPE_BY_N.get(board_n, "DDR3")
    # roles for nets touching an end device
    mem_nets = {}
    for nm, r in nets.items():
        pis = [p for p in r.get("padinfo", []) if p[0] in endset]
        if not pis:
            continue
        pf = pis[0][4]
        role = mem_role(nm, pf)
        if role is None:
            continue
        mem_nets[nm] = {"role": role, "ends": sorted(set(p[0] for p in pis)), "pf": pf,
                        "pos": {p[0]: (p[2], p[3]) for p in pis}, "pfs": {p[0]: p[4] for p in pis}}
    # controller = non-end, non-passive footprint touching most memory nets
    cnt = {}
    for nm in mem_nets:
        for p in nets[nm].get("padinfo", []):
            if p[0] not in endset and not PASSIVE_REF.match(p[0]):
                cnt[p[0]] = cnt.get(p[0], 0) + 1
    ctrl = max(cnt, key=cnt.get) if cnt else None
    # per-device family: RWDS -> HyperRAM; strobes -> board's DDR family; CK only -> SDR SDRAM; else async (skipped)
    dev_fam = {}
    for dev in ends:
        roles = set(v["role"] for v in mem_nets.values() if dev in v["ends"])
        if "rwds" in roles:
            dev_fam[dev] = "HyperRAM"
        elif "strobe" in roles:
            dev_fam[dev] = family if family not in ("HyperRAM", "SDRAM") else "DDR3"
        elif "ck" in roles:
            dev_fam[dev] = "SDRAM"
        else:
            notes.append("memory device %s has no strobe and no clock (async SRAM/flash?): no length group" % dev)
    groups = []

    def fromto_for(nm, dev):
        r = nets[nm]
        refs = set(p.split("-")[0] for p in r["pads"])
        if len(r["pads"]) > 2 and ctrl in refs and dev in refs:
            return (ctrl, dev)
        return None

    for dev in ends:
        fam = dev_fam.get(dev)
        if fam not in ("HyperRAM", "SDRAM"):
            continue
        lst = [nm for nm, v in mem_nets.items() if v["ends"] == [dev] or (dev in v["ends"] and fam == "SDRAM")]
        if fam == "HyperRAM":
            lst = [nm for nm in lst if mem_nets[nm]["role"] in ("dq", "rwds", "ck", "strobe")]
        if len(lst) >= 2:
            groups.append({"kind": "hyperram" if fam == "HyperRAM" else "sdram", "family": fam,
                           "dev": dev, "nets": sorted(lst),
                           "fromto": {nm: fromto_for(nm, dev) for nm in lst if fromto_for(nm, dev)}})
    ddr = [d for d in ends if dev_fam.get(d) not in (None, "HyperRAM", "SDRAM")]
    fams = sorted(set(dev_fam.values()))
    notes.append("memory: %s; end devices %s (%s), controller %s, %d signal nets"
                 % ("/".join("%s:%s" % (d, dev_fam.get(d, "async")) for d in ends), ",".join(ends),
                    ", ".join(x for x in ("DRAM " + ",".join(memdev) if memdev else "",
                                          "socket " + ",".join(socks) if socks else "") if x), ctrl, len(mem_nets)))
    family = "/".join(fams) if fams else family
    ddr_family = dev_fam[ddr[0]] if ddr else None
    # --- byte lanes: from memory-device pin functions, else net names, else nearest strobe ball
    done_grp = set()
    for dev in ddr:
        sends = [tuple(v["ends"]) for v in mem_nets.values() if v["role"] == "strobe" and dev in v["ends"]]
        grp = max(set(sends), key=sends.count) if sends else (dev,)
        if len(grp) > 1:
            if grp in done_grp:
                continue
            done_grp.add(grp)
            notes.append("data bus shared by %s (multi-rank/clamshell): byte lanes built once, on %s" % ("+".join(grp), dev))
        lanes, how = lanes_by_keys(dev, mem_nets, notes, grp)
        if lanes:
            for (ch, b), lst in sorted(lanes.items(), key=lambda kv: str(kv[0])):
                stro = sorted(n for n in lst if mem_nets[n]["role"] == "strobe")
                ndq = sum(1 for n in lst if mem_nets[n]["role"] == "dq")
                if ndq not in (4, 8):
                    notes.append("AMBIGUOUS: lane %s/%s%s on %s has %d DQ nets (expected 4/8)" % (how, ch, b, dev, ndq))
                lst = stro + sorted(n for n in lst if n not in stro)
                groups.append({"kind": "lane", "family": ddr_family, "dev": dev, "strobe": stro, "nets": lst, "how": how,
                               "fromto": {nm: fromto_for(nm, dev) for nm in lst if fromto_for(nm, dev)}})
            continue
        strobes = [nm for nm, v in mem_nets.items() if v["role"] == "strobe" and dev in v["ends"]]
        units = {}
        for nm in strobes:
            m = match_dp_suffix(nm)
            key = m[1] + "|" + (nm[len(m[1]) + 1:] if m else "") if (m and nets[nm].get("dp_partner")) else \
                re.sub(r"(_?[TC]$|_?[PN]$|#$|[+\-]$|_[tc]$)", "", nm, flags=re.I)
            units.setdefault(key, []).append(nm)
        anchors = []
        for key, lst in units.items():
            xs = [mem_nets[n]["pos"][dev] for n in lst]
            anchors.append({"key": key, "nets": sorted(lst), "x": sum(p[0] for p in xs) / len(xs),
                            "y": sum(p[1] for p in xs) / len(xs), "members": []})
        if not anchors:
            if any(dev in v["ends"] and v["role"] == "dq" for v in mem_nets.values()):
                notes.append("AMBIGUOUS: %s has DQ nets but no strobe nets found; no byte lanes built" % dev)
            continue
        for nm, v in mem_nets.items():
            if dev not in v["ends"] or v["role"] not in ("dq", "dm", "wck"):
                continue
            if v["role"] in ("dq", "dm") and not data_ok(v, dev, grp):
                continue  # data net shared with a device outside dev's rank group
            x, y = v["pos"][dev]
            best = min(anchors, key=lambda a: (a["x"] - x) ** 2 + (a["y"] - y) ** 2)
            best["members"].append(nm)
        for a in anchors:
            lst = a["nets"] + sorted(a["members"])
            ndq = sum(1 for n in a["members"] if mem_nets[n]["role"] == "dq")
            if ndq == 0:
                notes.append("AMBIGUOUS: strobe %s on %s got no DQ nets (lane skipped)" % (",".join(a["nets"]), dev))
                continue
            if ndq not in (4, 8, 16):
                notes.append("AMBIGUOUS: lane of %s on %s has %d DQ nets (expected 4/8)" % (a["nets"][0], dev, ndq))
            # name cross-check: DQ indices of the lane should share index//8 (or //4)
            idx = []
            for n in a["members"]:
                mm = re.search(r"DQ(\d+)", leaf_of(n))
                if mm and mem_nets[n]["role"] == "dq":
                    idx.append(int(mm.group(1)))
            if idx and len(set(i // 8 for i in idx)) > 1 and len(set(i // 4 for i in idx)) > 1:
                notes.append("AMBIGUOUS: lane of %s mixes DQ name indices %s (assigned by ball proximity)"
                             % (a["nets"][0], sorted(idx)))
            groups.append({"kind": "lane", "family": ddr_family, "dev": dev, "strobe": a["nets"], "nets": lst,
                           "how": "ball-proximity",
                           "fromto": {nm: fromto_for(nm, dev) for nm in lst if fromto_for(nm, dev)}})
    # --- CA / CMD / CTL + CK groups by (end-device set, channel). A channel letter on a CA name
    # counts only if the data nets of those devices carry two channels (else `_B` = active low, etc.)
    dqch = {}
    for nm, v in mem_nets.items():
        if v["role"] == "dq":
            for d in v["ends"]:
                dqch.setdefault(d, set()).add(chan_token(nm))
    cag = {}
    for nm, v in mem_nets.items():
        if v["role"] not in ("ca", "ck") or not set(v["ends"]) <= set(ddr):
            continue
        chs = set().union(*[dqch.get(d, set()) for d in v["ends"]])
        ch = chan_token(nm)
        key = (tuple(v["ends"]), ch if (len(chs) > 1 and ch in chs) else "")
        cag.setdefault(key, []).append(nm)

    def has_ck(lst):
        return any(mem_nets[n]["role"] == "ck" for n in lst)
    # a group without CK takes the CK groups of the same channel on a subset of its devices
    # (multi-rank: shared address bus + one CK per rank) or, on the same devices, the channel-less CK group
    def donor_of(k, key):
        devs, ch = key
        return k != key and has_ck(cag[k]) and ((set(k[0]) < set(devs) and k[1] == ch) or (k[0] == devs and k[1] == ""))
    needy = [k for k in cag if not has_ck(cag[k])]
    plan = {}
    for key in needy:
        for k in cag:
            if donor_of(k, key):
                plan.setdefault(k, []).append(key)
    for k, recips in sorted(plan.items()):
        if len(recips) != 1:
            notes.append("AMBIGUOUS: CK group %s/%s could serve %d CA groups without CK (%s): not merged"
                         % ("+".join(k[0]), k[1], len(recips), "; ".join("+".join(r[0]) + "/" + r[1] for r in recips)))
            continue
        key = recips[0]
        notes.append("CA group %s/%s has no CK: merged with %s/%s (%s)" % ("+".join(key[0]), key[1], "+".join(k[0]), k[1],
                                                                         ", ".join(sorted(cag[k]))))
        cag[key] += cag.pop(k)
    for (devs, ch), lst in sorted(cag.items()):
        if len(lst) < 2:
            notes.append("CA net %s alone in its group %s/%s (skipped)" % (lst[0], devs, ch))
            continue
        if ctrl and fps.get(ctrl):
            cx, cy = fps[ctrl]["x"], fps[ctrl]["y"]
            first = min(devs, key=lambda d: (fps.get(d, {}).get("x", 0) - cx) ** 2 + (fps.get(d, {}).get("y", 0) - cy) ** 2)
        else:
            first = devs[0]
        if not any(mem_nets[n]["role"] == "ck" for n in lst):
            notes.append("AMBIGUOUS: CA group %s/%s has no CK net" % ("+".join(devs), ch))
        groups.append({"kind": "ca", "family": ddr_family, "dev": first, "devs": list(devs), "chan": ch,
                       "nets": sorted(lst), "fromto": {nm: fromto_for(nm, first) for nm in lst if fromto_for(nm, first)}})
    return {"memory": groups, "mem_nets": mem_nets, "ends": ends, "ctrl": ctrl, "family": family}


# ----------------------------------------------------------------------------- diff-pair classifier
# pairs that KiCad detects by name but that are not high-speed links: no HT_ rule, listed in the report
NONHS_RE = re.compile(r"(SENSE|SENS\b|_SEN\b|_SEN_|\bSEN_|(^|[_.])VR[PN]$|LED|(^|[_.])MIC(IN)?\d*([_+\-PN]|$)|"
                      r"SPK|SPEAKER|HP_?(R|L)?COM|HPOUT|\bLOUT|\bROUT|LINE_?(IN|OUT)|JACK|ADC\d*_IN|_IN[PN]\d|"
                      r"\bCAN(_|\b)|RS485|RS422|THERM|TEMP|VBAT|XTAL|OSC32)", re.I)


def nonhs_pair(name):
    """Net leaf (sheet path ignored, e.g. '/USB, CAN and Extensions/USB1_D+') or an Audio sheet."""
    return bool(NONHS_RE.search(name.split("/")[-1]) or re.search(r"(^|/)AUDIO/", name, re.I))


def dp_iface(base, nc):
    """Interface of a diff pair: from the net leaf, then the net-class name, then the full path."""
    leaf = base.split("/")[-1]
    for cand in (leaf, nc or "", base):
        r = _dp_iface(cand)
        if r != "other":
            return r
    return "other"


def _dp_iface(s):
    s = s.upper()
    tok = re.split(r"[^A-Z0-9]+", s)
    if "USB" in s and (re.search(r"USB3|USBSS|SSTX|SSRX|USB_?SS|\bSS", s) or re.search(r"USB\w*\W*(TX|RX)", s)):
        return "usb3"
    if re.search(r"SSTX|SSRX", s):
        return "usb3"
    if re.search(r"HDMI|TMDS|GPDI|DVI|^HTX|^HRX|\bHTX[0-2C]", s):
        return "hdmi"
    if re.search(r"DDR\d", s) and re.search(r"WCK|DQS|(^|[._/])CK(\d|_|$)", s):
        return "clock"  # DDR strobe/clock pair not on a memory device (e.g. connector side of series parts)
    if "USB" in s:
        return "usb2"
    if re.search(r"CSI|DSI|MIPI|DPHY|D-PHY|(^|[^A-Z])CAM\d*[._]?(C|CK|CLK|D\d)", s):
        return "mipi"
    if re.search(r"LVDS|FPDI|FPD_?LINK|OLDI", s):
        return "lvds"
    if "SATA" in s:
        return "sata"
    if re.search(r"PCIE|PCI_E|PCI-E", s) and not re.search(r"CLK|REFCLK", s):
        return "pcie"
    if {"PER", "PET", "PERP", "PETP"} & set(tok):
        return "pcie"
    if re.search(r"CLK|REFCLK|\bXO\b|OSC|CLOCK", s):
        return "clock"
    if "SGMII" in s:
        return "sgmii"
    if re.search(r"SFP|10G|\bKR\b|SFI|XFI|XAUI|GT[XYHPR]|MGT|SERDES|LTPI|SYZYGY", s):
        return "serdes"
    if re.search(r"ETH|GBE|MDI|TRD|TXRX|POE|RJ45|MAG|EPHY", s):
        return "eth_mdi"
    return "other"


def classify_pairs(nets, mem):
    seen = set()
    groups = {}
    mem_nets = mem.get("mem_nets", {})
    for nm, r in nets.items():
        if "dp_partner" not in r or nm in seen:
            continue
        pn = r["dp_partner"]
        seen.add(nm)
        seen.add(pn)
        P, N = (nm, pn) if r["dp_sign"] > 0 else (pn, nm)
        if P in mem_nets or N in mem_nets:
            role = (mem_nets.get(P) or mem_nets.get(N))["role"]
            iface = "mem_clock" if role == "ck" else "mem_strobe"
        elif nonhs_pair(P) or nonhs_pair(N):
            iface = "nonhs"
        else:
            iface = dp_iface(r["dp_base"], r.get("netclass"))
            if iface == "other" and re.search(r"(^|[_.\- ])D\+$", P.split("/")[-1]):
                iface = "usb2"  # D+/D- pair without 'USB' in the name (Cynthion PHY_D+, TARGET_C_D+)
        key = iface + "|" + re.sub(r"\d+", "#", r["dp_base"]).rstrip("_")
        groups.setdefault(key, {"iface": iface, "key": key, "pairs": []})["pairs"].append([P, N])
    out = sorted(groups.values(), key=lambda g: g["key"])
    for i, g in enumerate(out):
        g["pairs"].sort()
        g["id"] = "dp%02d_%s" % (i, g["iface"])
    return out


def undetected_pair_like(nets):
    """Net pairs that look differential but that KiCad's name rule does not detect."""
    names = set(nets)
    out = []
    for nm in names:
        if "dp_partner" in nets[nm]:
            continue
        for a, b in (("_p", "_n"), ("_t", "_c"), ("_T", "_C"), ("p", "n")):
            if nm.endswith(a) and nm[: -len(a)] + b in names and "dp_partner" not in nets[nm[: -len(a)] + b]:
                if a == "p" and not re.search(r"(CK|CLK|DQS|TX|RX|D)p$", nm):
                    continue
                out.append((nm, nm[: -len(a)] + b))
    return sorted(out)


# ----------------------------------------------------------------------------- conditions
def name_cond(names):
    return " || ".join("A.NetName == '%s'" % n for n in names)


def group_cond(nets_, fromto):
    plain = [n for n in nets_ if n not in fromto]
    parts = []
    if plain:
        parts.append(name_cond(plain))
    by = {}
    for n, ft in fromto.items():
        if n in nets_:
            by.setdefault(tuple(ft), []).append(n)
    for (a, b), lst in sorted(by.items()):
        parts.append("((%s) && A.fromTo('%s-*','%s-*'))" % (name_cond(sorted(lst)), a, b))
    return " || ".join(parts)


# ----------------------------------------------------------------------------- DRC report parsing
NUM_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*mm")
NET_RE = re.compile(r"\[([^\]]+)\]")


def parse_violations(rep, known_rule_names):
    names = sorted(known_rule_names, key=len, reverse=True)
    out = []
    for v in rep.get("violations", []):
        d = v.get("description", "")
        rule = None
        m = re.search(r"(HT_[A-Za-z0-9_]+)", d)
        if m:
            rule = m.group(1)
        else:
            for n in names:
                if n in d:
                    rule = n
                    break
        nets_ = []
        for it in v.get("items", []):
            for x in NET_RE.findall(it.get("description", "")):
                if x not in nets_:
                    nets_.append(x)
        out.append({"type": v.get("type"), "severity": v.get("severity"), "rule": rule,
                    "nums": [float(x) for x in NUM_RE.findall(d)], "nets": nets_, "desc": d})
    return out


CONSTRAINT_TYPES = ("length_out_of_range", "skew_out_of_range", "diff_pair_gap_out_of_range",
                    "diff_pair_uncoupled_length_too_long")


def by_type_nosev(rep_or_bytype):
    if isinstance(rep_or_bytype, dict) and "violations" in rep_or_bytype:
        d = {}
        for v in rep_or_bytype["violations"]:
            d[v["type"]] = d.get(v["type"], 0) + 1
        return d
    d = {}
    for k, n in rep_or_bytype.items():
        t = k.split(":", 1)[-1]
        d[t] = d.get(t, 0) + n
    return d
