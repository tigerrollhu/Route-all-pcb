"""KiCad Python API differences from the judge 9.0.8, patched back to 9.0.8's call forms (user 12-08: new releases without
per-release hand work). Loaded only in a non-judge KiCad's Python: harness/kicad_env.kicad_env() puts this folder on
PYTHONPATH when PCB_KICAD_VER is not the judge, and sitecustomize.py here patches pcbnew right after it is imported. The
judge's processes never load it, so scored numbers are untouched.

One entry per API change, each checked against both versions' sources (tools/kicad_bump/bump.py finds new ones:
every board fails the same way on the new version only):
  10.0  BOARD.GetBoardPolygonOutlines(outlines, aInferOutlineIfNecessary, ...): new 2nd parameter. 9.0.8's
        BuildBoardPolygonOutlines always fell back to the edges' / items' bounding box when the edges did not close
        (convert_shape_list_to_polygon.cpp 899-922), = aInferOutlineIfNecessary=True. A 9.0-style call gets True.
  10.0  EDA_SHAPE.IsFilled() removed; 9.0.8's body `GetFillMode() != NO_FILL` is 10.0's IsAnyFill(). (ZONE.IsFilled,
        the zone's fill state, is unchanged in 10.0 and not touched.)
  10.0  VIATYPE_BLIND_BURIED (= 2) split into VIATYPE_BLIND (= 2) and VIATYPE_BURIED; 10.0's own reader turns 9.0's
        file token `blind` (= BLIND_BURIED) into VIATYPE::BLIND (pcb_io_kicad_sexpr_parser.cpp 7563), and 10.0 tells
        blind from buried by the drill's layers (PCB_VIA::IsBlindVia / IsBuriedVia). So BLIND_BURIED -> BLIND.
"""
PATCHED = []


def _major(p):
    try:
        return int(str(p.GetMajorMinorVersion()).split(".")[0])
    except Exception:  # noqa: BLE001
        return int(str(p.Version()).split(".")[0])


def patch(p):
    if PATCHED or _major(p) < 10:
        return PATCHED
    for cls in (getattr(p, "EDA_SHAPE", None), getattr(p, "PCB_SHAPE", None)):
        if cls is not None and not hasattr(cls, "IsFilled") and hasattr(cls, "IsAnyFill"):
            cls.IsFilled = cls.IsAnyFill
            PATCHED.append("%s.IsFilled = IsAnyFill" % cls.__name__)
    if not hasattr(p, "VIATYPE_BLIND_BURIED") and hasattr(p, "VIATYPE_BLIND"):
        p.VIATYPE_BLIND_BURIED = p.VIATYPE_BLIND
        PATCHED.append("VIATYPE_BLIND_BURIED = VIATYPE_BLIND")
    orig = p.BOARD.GetBoardPolygonOutlines

    def GetBoardPolygonOutlines(self, outlines, *args, **kw):
        if args and isinstance(args[0], bool) or "aInferOutlineIfNecessary" in kw:
            return orig(self, outlines, *args, **kw)
        return orig(self, outlines, True, *args, **kw)   # 9.0.8 form: infer, as 9.0.8 always did

    p.BOARD.GetBoardPolygonOutlines = GetBoardPolygonOutlines
    PATCHED.append("BOARD.GetBoardPolygonOutlines 9.0 form -> aInferOutlineIfNecessary=True")
    return PATCHED
