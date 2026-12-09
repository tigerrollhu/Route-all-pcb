"""The key F between whole-board candidates of one board, and the per-board ledger (design\\unified\\MERGED.md 2.2,
P4). Owner: D.

F, smaller is better, compared left to right (MERGED 2.2):
  1. open connections (the sign-off's KiCad unconnected items);
  2. errors on our copper of the checks the project enforces (KiCad error items holding a track / arc / via of ours);
  3. errors of the three ignored checks, with credit for being cleaner than the anchor only within STEP3_VIAS vias (or
     STEP3_VIAS_REL of the anchor's vias) and STEP3_WL of its WL, else max(own, anchor's). Defined, off (STEP3 = False;
     A16, MERGED 2.12): 0 for every candidate;
  4. band: 0 inside, 1 outside. Inside: WL <= (1 + TAU) x the anchor's WL; a complete candidate (0 open) with 0 vias is
     inside up to (1 + TAU0) x. Switch PCBR_F_BAND2=1 (design\\LEAKWL_FABLE_A.md 2 P1, design\\LEAKWL_DECISION.md;
     default off, key() byte-identical): a third value, -1 = below the band, when (a) the anchor is outside the band
     anchored at the candidate (this step with the roles swapped, zero-via cap included) and (b) if the candidate has
     more vias than the anchor, each extra via saves more than p mm of WL against the anchor. p from PCBR_F_BAND2_P:
     "25" (default; the lowest declared price on lists without the relative rung, LEAKWL_DECISION.md call 2) or "low"
     (clamp(0.06 x the anchor's WL, 5, 25) mm, the lowest declared price once the relative rung is in the list);
  5. vias;
  6. WL (the sign-off's trimmed-in-pad WL, row wl_exact_mm).
The anchor of a candidate is the first candidate, in generator order, with the same values at steps 1 and 2 (for most
boards the baseline candidate). It is fixed when that candidate is added, so a candidate's key never changes after it
is added. Ties go to the earlier generator. The kept candidate is therefore the minimum of (key, generator index), and
adding a candidate replaces the kept one only by the new candidate, never by an older one.

F reads only our own sign-off numbers (OWN_FIELDS); nothing from the human board, the judge's verdict or a count
against the human enters. Inside S3, S5 and the repair loop the searches keep their own cost (WL + price x vias,
pipeline._score); that is a search rule, not F.
"""
import os

# ---- MERGED 2.8 constants (design\unified\CONSTANTS.md): source class and sensitivity there
TAU = 0.05          # band, prior (our own p90 WL change fewest-via vs most-via result 7.4 %); replay 2.5 % / 10 %
TAU0 = 0.15         # zero-via cap, interim, then the p90 of 2.4 (P7 per-attempt log); replay half / double
STEP3 = False       # A16 (MERGED 2.12): defined now, switched on later
STEP3_VIAS, STEP3_VIAS_REL, STEP3_WL = 3, 0.15, 0.08   # bounds of step 3, prior

# ---- PCBR_F_TAU0: tau0 as a logged run switch (design\LEAKWL_DECISION.md call 3; T2 runs both arms at 0.10). Unset:
# TAU0 above, byte-identical. Set: a float in (0, 1), used as tau0 wherever no tau0 is passed, and written into
# record()["f"] as PCBR_F_TAU0. The default above changes only with the user's OK.
TAU0_SWITCH = None
if os.environ.get("PCBR_F_TAU0") is not None:
    _s = os.environ["PCBR_F_TAU0"]
    try:
        TAU0_SWITCH = float(_s)
    except ValueError:
        raise ValueError("PCBR_F_TAU0 must be a number in (0, 1), not %r" % _s) from None
    if not (0.0 < TAU0_SWITCH < 1.0):   # also refuses nan and inf
        raise ValueError("PCBR_F_TAU0 must be a number in (0, 1), not %r" % _s)
    TAU0 = TAU0_SWITCH

# ---- PCBR_F_BAND2 (design\LEAKWL_FABLE_A.md 2 P1; design\LEAKWL_DECISION.md calls 1-2). Default off: key() unchanged
BAND2 = os.environ.get("PCBR_F_BAND2") == "1"
BAND2_P = os.environ.get("PCBR_F_BAND2_P", "25")   # price of clause (b): "25" (flat 25 mm) or "low" (relative, clamped)
BAND2_P_VALUES = ("25", "low")
GRID_LOW_MM = 25.0                                  # lowest fixed rung of the declared grid (MERGED 2.5 / 2.6)
REL_RHO, REL_MIN_MM, REL_MAX_MM = 0.06, 5.0, 50.0   # the declared relative price (MERGED 2.5)
if BAND2 and BAND2_P not in BAND2_P_VALUES:
    raise ValueError("PCBR_F_BAND2_P must be one of %s, not %r" % (BAND2_P_VALUES, BAND2_P))

OWN_FIELDS = ("unconnected", "drc_route_errors", "drc_route_by_type", "vias", "wl_exact_mm", "wl_mm")


def own(row, ignored=None):
    """A candidate's own numbers from its sign-off row: {opens, errors, ignored, vias, wl}. `ignored`: our errors of
    the three ignored checks (step 3; None while STEP3 is off). A row without a via count gives vias None (not 0), so
    valid() refuses it (design\\LEAKWL_DECISION.md, small items: 0 such rows in T1's lists)."""
    errs = row.get("drc_route_errors")
    if errs is None:
        errs = sum((row.get("drc_route_by_type") or {}).values())
    wl = row.get("wl_exact_mm")
    if wl is None:
        wl = row.get("wl_mm")
    opens = row.get("unconnected")
    vias = row.get("vias")
    return {"opens": None if opens is None else int(opens), "errors": int(errs or 0),
            "ignored": None if ignored is None else int(ignored), "vias": None if vias is None else int(vias),
            "wl": None if wl is None else float(wl)}


def valid(o):
    """A candidate F can rank: a sign-off that produced its numbers (no crash / missing row), via count included."""
    return o is not None and o.get("opens") is not None and o.get("wl") is not None and o.get("vias") is not None


def _step3(o, a):
    if not STEP3 or o.get("ignored") is None or a.get("ignored") is None:
        return 0
    near = (abs(o["vias"] - a["vias"]) <= max(STEP3_VIAS, STEP3_VIAS_REL * a["vias"])
            and abs(o["wl"] - a["wl"]) <= STEP3_WL * a["wl"])
    return o["ignored"] if near else max(o["ignored"], a["ignored"])


def band(o, a, tau=None, tau0=None):
    """Step 4: 0 inside the band anchored at `a`, else 1."""
    tau = TAU if tau is None else tau
    tau0 = TAU0 if tau0 is None else tau0
    lim = (1.0 + (tau0 if (o["opens"] == 0 and o["vias"] == 0) else tau)) * a["wl"]
    return 0 if o["wl"] <= lim + 1e-9 else 1


def p_low(a):
    """The price of clause (b), mm per via: PCBR_F_BAND2_P "25" -> 25 mm flat; "low" -> min(25, clamp(0.06 x anchor
    WL, 5, 50)), the lowest price of the declared grid on this board."""
    if BAND2_P == "25":
        return GRID_LOW_MM
    if BAND2_P == "low":
        return min(GRID_LOW_MM, min(REL_MAX_MM, max(REL_MIN_MM, REL_RHO * a["wl"])))
    raise ValueError("PCBR_F_BAND2_P must be one of %s, not %r" % (BAND2_P_VALUES, BAND2_P))


def below(o, a, tau=None, tau0=None):
    """1 when the anchor is outside the band anchored at `o` (step 4 with the roles swapped) and, if `o` has more
    vias than the anchor, the lowest declared price prefers `o` to the anchor."""
    if not band(a, o, tau, tau0):
        return 0
    dv = o["vias"] - a["vias"]
    if dv > 0 and not (a["wl"] - o["wl"] > p_low(a) * dv + 1e-9):
        return 0
    return 1


def key(o, a, tau=None, tau0=None):
    """F of candidate `o` with anchor `a` (same steps 1 and 2)."""
    b = band(o, a, tau, tau0)
    if BAND2:
        b -= below(o, a, tau, tau0)
    return (o["opens"], o["errors"], _step3(o, a), b, o["vias"], o["wl"])


class Ledger:
    """The candidates of one board in generator order. add() appends one and returns True when it becomes the kept
    candidate. Invalid candidates (crash, no sign-off) are recorded and never kept."""

    def __init__(self, tau=None, tau0=None):
        self.tau, self.tau0 = tau, tau0
        self.cands = []          # {"gen", "own", "anchor", "key", ...info}
        self.anchors = {}        # (opens, errors) -> index of the first candidate with those values
        self.kept = None

    def add(self, gen, o, **info):
        i = len(self.cands)
        c = dict(info, gen=gen, own=o)
        self.cands.append(c)
        if not valid(o):
            c["key"] = None
            c["anchor"] = None
            return False
        cls = (o["opens"], o["errors"])
        a = self.anchors.setdefault(cls, i)
        c["anchor"] = a
        c["key"] = key(o, self.cands[a]["own"], self.tau, self.tau0)
        if self.kept is None or c["key"] < self.cands[self.kept]["key"]:
            self.kept = i
            return True
        return False

    def record(self):
        """Row fields: cands (each with its own numbers, key, anchor index), kept (index), anchor (the baseline
        candidate's record: generator 0's own numbers)."""
        cands = []
        for i, c in enumerate(self.cands):
            d = {k: v for k, v in c.items() if k not in ("key",)}
            d["i"] = i
            d["key"] = list(c["key"]) if c["key"] is not None else None
            cands.append(d)
        base = self.cands[0] if self.cands else None
        f = {"tau": TAU if self.tau is None else self.tau, "tau0": TAU0 if self.tau0 is None else self.tau0,
             "step3": STEP3}
        if BAND2:   # written only when on, so the record is byte-identical with the switch off
            f["band2"] = True
            f["band2_p"] = BAND2_P
        if TAU0_SWITCH is not None:   # written only when set, the same way
            f["PCBR_F_TAU0"] = TAU0_SWITCH
        return {"cands": cands, "kept": self.kept,
                "kept_gen": self.cands[self.kept]["gen"] if self.kept is not None else None,
                "anchor": {"gen": base["gen"], **base["own"]} if base and base["own"] else None,
                "f": f}


def kept_of(cands, tau=None, tau0=None):
    """Index of the kept candidate of a list of own-number dicts in generator order (replay helper)."""
    L = Ledger(tau, tau0)
    for j, o in enumerate(cands):
        L.add(j, o)
    return L.kept
