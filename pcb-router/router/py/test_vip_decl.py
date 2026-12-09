"""M44 (AUDIT_MERGED M44, D part): ingest's two functions for the board file's own via-in-pad declaration, against
test_fixtures/vip_decl/expected.json (written before the code).

  fp_field_vip(fp_list, warn)               the footprints whose own field declares via-in-pad (the rule run_one
                                            applies; director 11-14 (a))
  via_in_pad_declaration(fp_list, pcb_text) {"fp_field": refs, "board_setup": board_via_protection(pcb_text)}: what
                                            the pin job pins and the router report's via_in_pad block carries

No KiCad and no pcbr: stand-in footprints. Runs in the router tree alone or in a combined tree.
  venv python -B -I router/py/test_vip_decl.py
"""
import inspect
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "test_fixtures", "vip_decl", "expected.json"), encoding="utf-8"))
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


class Field:
    def __init__(self, name, text):
        self.name, self.text = name, text

    def GetName(self):
        return self.name

    def GetText(self):
        return self.text


class Fp:
    def __init__(self, ref, fields, bad=False):
        self.ref, self.fields, self.bad = ref, fields, bad

    def GetReference(self):
        return self.ref

    def GetFields(self):
        if self.bad:
            raise RuntimeError("fields unreadable (stand-in)")
        return list(self.fields)


FPS = [Fp("U1", [Field("Reference", "U1"), Field("VIA_IN_PAD", "yes")]),
       Fp("U2", [Field("VIP", "0")]),
       Fp("U3", [Field("Via-In-Pad", " TRUE ")]),
       Fp("U4", [Field("VIP", "1"), Field("VIA_IN_PAD", "allowed")]),
       Fp("U5", [Field("Value", "10k")]),
       Fp("U6", [Field("vip_note", "1")])]
SETUP_FC = "(kicad_pcb (version 20241229)\n\t(setup\n\t\t(filling yes)\n\t\t(capping yes)\n\t\t(pcbplotparams\n\t\t)\n\t)\n)\n"
SETUP_F = "(kicad_pcb (version 20241229)\n\t(setup\n\t\t(filling yes)\n\t\t(pcbplotparams\n\t\t\t(capping yes)\n\t\t)\n\t)\n)\n"

k = list(EXP)
fv = getattr(ingest, "fp_field_vip", None)
vd = getattr(ingest, "via_in_pad_declaration", None)
case("fp_field_vip", fv(FPS, None) if fv else None, EXP[k[1]])
warns = []
got = fv([FPS[0], Fp("X1", [], bad=True), FPS[2]], warns.append) if fv else None
case("fp_field_vip stops at an unreadable footprint",
     {"ids": got, "warnings": len(warns), "warning_prefix": (warns[0][:len(EXP[k[2]]["warning_prefix"])] if warns else None)},
     EXP[k[2]])
case("via_in_pad_declaration", vd(FPS, SETUP_FC) if vd else None, EXP[k[3]])
case("setup with filling only (capping inside pcbplotparams is not the setup's)",
     (vd(FPS, SETUP_F) or {}).get("board_setup") if vd else None, EXP[k[4]])
dup = [Fp("REF**", [Field("VIP", "yes")]), Fp("REF**", [Field("VIP", "yes")])]
case("two declaring footprints with one ref", (vd(dup, "") or {}).get("fp_field") if vd else None, EXP[k[5]])
src = inspect.getsource(ingest.run_one)
case("run_one calls fp_field_vip", "fp_field_vip(fp_list, warn)" in src, EXP[k[6]])
case("run_one has no vip field rule of its own", '"viainpad", "vip"' not in src, EXP[k[7]])

bad = [r for r in RES if not r[1]]
for name, ok, g, w in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (g, w)))
print("TEST_VIP_DECL %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RES), len(bad)))
sys.exit(1 if bad else 0)
