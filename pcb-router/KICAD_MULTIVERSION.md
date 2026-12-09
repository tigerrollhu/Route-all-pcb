Support KiCad 10.x boards; auto-onboard new KiCad releases

The judge stays on KiCad 9.0.8: every scored number (HT-35 U, DRC counts) is measured
there, so a new KiCad release never forces a re-measure. A board saved by a newer
KiCad (its `(version N)` is newer than 9.0's 20241229) is read and written by the
oldest SUPPORTED install that can open it.

- harness/kicad_versions.py: version registry (<data root>/kicad_versions.json),
  pick by board header, apply() sets the existing PCB_KICAD_ROOT/_CLI/_PY overrides
  plus PCB_KICAD_VER/CFGDIR/TEMPLATE(_SHA); refused under PCB_JENV.
- harness/kicad_env.py: non-judge version uses its own pinned config template and
  puts harness/kcompat_site on KiCad's PYTHONPATH. Unchanged when PCB_KICAD_VER is unset.
- harness/kcompat_site: patches pcbnew right after import, non-judge only. KiCad 10.0
  API changes, each checked against both sources:
    BOARD.GetBoardPolygonOutlines needs aInferOutlineIfNecessary (9.0.8 always inferred -> True)
    EDA_SHAPE.IsFilled removed (= IsAnyFill)
    VIATYPE_BLIND_BURIED split (10's own reader maps 9's `blind` to VIATYPE_BLIND)
- router/py/ingest.py net_code_order + pipeline.py: KiCad 10 renumbers nets on load
  (its file format has no net numbers) and routing follows net ids. On a non-judge
  KiCad the original file's `(net N "name")` order is passed in (PCBR_NET_ORDER), so a
  9-format board routes exactly as on 9.0.8.
- tools/kicad_bump: watch.py (new release tags), bump.py (template, probe, board
  format, every board on new vs 9.0.8, verdict, --register), kv_box_check.sh (one-shot
  run on a fresh Ubuntu 24.04 box); box/kicad_build_version.sh builds a release into
  /opt/kicad/<ver> beside 9.0.8 (KiCad 10 also needs libspnav-dev and Poppler).

Checked 2026-12-09 on a fresh box with KiCad 10.0.8 built from the tag: 55 of 55
boards (45 F1 fixtures + 10 KiCad demos saved by 9.0.8) give identical completion,
unconnected, excess DRC, vias and wirelength on 10.0.8 and 9.0.8; 10 demos saved by
10.0.8 itself route without error, and a 10-format file run with no version set picks
10.0.8 by itself and is written back in 10 format. harness/test_kicad_versions.py: 11 pass.

Known: KiCad 11 drops the SWIG pcbnew module; bump.py's probe reports that, and
ingest/write-back will then need a file-level path.
