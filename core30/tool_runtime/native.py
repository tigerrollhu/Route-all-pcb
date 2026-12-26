"""Fixed tools only. Executed by the KiCad interpreter in a fresh AppContainer."""
import os
from pathlib import Path
import sys
import traceback
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import entry as env


def raw_board(spec):
    # Use only conversion and routing from the pinned v1.7.3 adapter. Its execute()
    # continues into zero-length removal, grid repair and optional length tuning.
    import fr_pipeline as fr
    import pcbnew as k

    work = env.WORK
    try:
        width = fr.convert(work, env.SRC, spec, "base")
        mode = "base"
    except (AssertionError, ValueError, KeyError) as exc:
        # The bundled synthetic board omits the optional minimum annular width.
        if isinstance(exc, KeyError) and exc.args != ("min_via_annular_width",):
            raise
        env.log("native_dsn_fallback", error=str(exc))
        width = fr.native(work, env.SRC, spec, "base")
        mode = "native"
    fr.route(work, width)
    ses = work / "result.ses"
    session_hash = env.sha(ses)
    imported = k.LoadBoard(str(env.SRC))
    if not k.ImportSpecctraSES(imported, str(ses)):
        raise RuntimeError("KiCad SES import failed")
    original = k.LoadBoard(str(env.SRC))
    editable = set(spec["editable"])
    for ix, obj in enumerate(imported.GetTracks()):
        name = obj.GetNetname()
        net = original.FindNet(name) if name else original.FindNet(0)
        if name not in editable or net is None:
            raise ValueError("Unexpected network in imported routing")
        item = obj.Duplicate()
        item.SetParent(original)
        item.SetNet(net)
        item.SetUuidDirect(k.KIID(str(uuid.uuid5(uuid.NAMESPACE_URL, f"B2:{session_hash}:{ix}"))))
        original.Add(item)
    if not len(original.GetTracks()) or len(original.GetTracks()) != len(imported.GetTracks()):
        raise RuntimeError("Missing or incomplete routing geometry")
    original.BuildConnectivity()
    raw = fr.dump_pcb(original, "raw")
    env.save("result.json", {
        "conversion": mode, "dsn_sha256": env.sha(work / "local.dsn"),
        "ses_sha256": session_hash, "pcb_sha256": env.sha(raw),
    })


def main():
    env.fence()
    for sub in ("cfg", "roaming", "local"):
        Path(sub).mkdir()
    if not Path(os.environ["B2_RUNTIME"]).samefile(env.D) or not Path(os.environ["B2_TEMP"]).samefile(env.WORK):
        raise RuntimeError("Unexpected native runtime")
    with env.one_core():
        spec = env.initialize()
        if sys.argv[1] == "drc":
            import boardio
            src = env.WORK / "source.kicad_pcb"
            result = boardio.check(boardio.k.LoadBoard(str(src)), spec, "selfcheck")
            result["pcb_sha256"] = env.sha(src)
            env.save("result.json", result)
        elif sys.argv[1] == "freerouting":
            raw_board(spec)
        else:
            raise ValueError("Unknown managed tool")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        Path("error.txt").write_text(traceback.format_exc(), encoding="utf8")
        raise
