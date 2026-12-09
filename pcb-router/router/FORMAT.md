# pcbr file formats, version 1 (frozen 2026-11-13, M1 hour 1)

Two files cross the python/Rust boundary: `board.pcbr` (S0 ingest writes it, every Rust stage reads it) and `*.routes` (Rust stages and S1 pre-routes write it; `py\pcbr_io.py` turns it into `harness\kexport.py apply` JSON). Both are line-oriented text. Owner of this file and of the readers/writers in Rust: agent B. Section "Decisions" at the end lists what this file fixes that ARCH.md left open.

## 0. Lexical rules (both files)

- ASCII text. Writers write `\n`; readers accept `\n` and `\r\n`. One record per line. Lines that are empty or start with `#` are ignored.
- Tokens are separated by one or more spaces or tabs. The first token is the record keyword (upper case).
- Integers: decimal `i64`, optional leading `-`. **All lengths and coordinates are nm** (KiCad internal units). Every coordinate satisfies `|x|, |y| <= 2^30` (1073 mm); the reader rejects larger values (this bound keeps every exact test inside `i128`).
- Frame: KiCad board frame, x to the right, **y downward**, origin wherever KiCad has it. Angles (only informational fields) in millidegrees, KiCad's sign.
- Strings (names, refs, pad numbers): percent-encoded. Bytes `0x21..0x7E` except `%` are written as is; every other byte (space, `%`, control, every byte of a non-ASCII UTF-8 character) is written `%XX` with upper-case hex. The empty string is the single token `%`.
- Layer index: copper layers only, `0` = F.Cu, `n-1` = B.Cu, in physical stack order. A **layer set** token is `*` (all copper layers) or a comma list without spaces, e.g. `0,3,11`.
- Ids: every record kind that has an id numbers its records `0, 1, 2, ...` in file order with no gaps; the id is written explicitly and the reader checks it. A record may only reference ids defined on earlier lines. `-1` means "none" where a field allows it.
- Versioning: the header carries the major version. Within major `1`, (a) new record keywords may be added and readers skip unknown keywords (counting them in a warning), (b) new fields may be appended at the end of an existing record and readers ignore extra trailing tokens. Any other change (meaning or order of an existing field) bumps the major; readers reject a major they do not know.
- The last line is `END`. A file without it is truncated and rejected.

### Shapes `<shape>`

Every primitive is a **core** grown by a radius `r >= 0` (Minkowski sum with a disc). Distance tests are `dist(coreA, coreB) >= clr + rA + rB - eps`, decided exactly in integers (§1.2 of ARCH).

| token sequence | core | used for |
|---|---|---|
| `C x y r` | point | round pads, via lands, round drills |
| `K ax ay bx by r` | segment | tracks, oval pads, slots (drill), graphic lines, arc chords |
| `P r n x1 y1 ... xn yn` | convex polygon, `n >= 3`, any orientation (reader normalises to CCW and verifies convexity; collinear vertices allowed) | rect, rotated rect, trapezoid, chamfered rect (`r = 0`); **roundrect = inner rect `(W-2r)x(H-2r)` with radius `r`**, exactly KiCad's shape |
| `G r <poly>` | polygon with holes, need not be convex | custom-pad polygon primitives, copper graphic polygons, copper text outlines |

`<poly>` = `nrings n1 x y ... x y n2 x y ...`: ring 1 is the outer boundary, rings 2.. are holes; no repeated closing vertex; orientation free (reader normalises).

Exactness obligations on the writer (S0):
- Odd diameters/widths of obstacles: `r = ceil(d/2)`.
- Vertices that KiCad does not hold as integers (rotated pads, polygonised arcs) are rounded to the nearest nm and the shape's `r` is increased by 1 nm.
- Curves (outline arcs, custom-pad arcs, polygonised outlines): `ERROR_OUTSIDE`, max error 1 µm, so our shape contains KiCad's. An arc stroke becomes a chain of `K` chords whose `r` is the half width plus the chord's sagitta (rounded up).
- Non-convex copper is **not decomposed**: a custom pad is written primitive by primitive (anchor shape, then each primitive as its own record: lines `K`, circles `C`, convex polygons `P`, other polygons `G`); a copper graphic polygon with stroke width `w` is `G` with `r = ceil(w/2)`. The kernel tests `G` exactly (containment + edge distances).

## 1. `board.pcbr`

Record order: the sections below in this order (header, rules, stack-up, classes and rules, regions, nets, footprints and pads, copper, holes, outline and edges, keepouts, zones, END). Within a section any order that respects "ids before use".

### 1.1 Header

```
PCBR 1
BOARD <name>                      board name (file stem)
SOURCE <path>                     the .kicad_pcb this was made from (informational)
```

### 1.2 Board-wide rules: `RULE <key> <value>`

Missing keys default to 0. Unknown keys are ignored.

| key | meaning |
|---|---|
| `min_clearance` `min_track_width` `min_via_diameter` `min_through_drill` `min_uvia_diameter` `min_uvia_drill` `min_annular` | KiCad board minima (informational; the per-class rows below already respect them) |
| `copper_edge_clearance` `hole_clearance` `hole_to_hole` | board defaults (informational; rows carry the values the checker uses) |
| `mask_to_copper` | `solder_mask_to_copper_clearance`, used by relation 7 |
| `via_mask_margin` | `-1` = vias tented (no aperture); else the via mask expansion (relation 7 for our vias, M0b) |
| `eps` | accepted deficit of A7 in nm (0 until M0b measures KiCad's epsilon) |
| `human_vias` `human_wl` | V_h and WL_h (informational; budgets live in `budget.json`) |

### 1.3 Stack-up and via spans

```
LAYER <idx> <kicad_id> <name> <type> <role>
SPAN  <sid> <top> <bot> <kind>
```
- `type` = KiCad layer type `signal|power|mixed|jumper`. `role` = `S` routable signal layer, `P` plane layer (no signal routing until S2 opens it, §4.3), `N` never route. S0 writes the roles by the rule of §4.3 (`PCBR_ROLES=interim`, the default) or by the merged rule of `design\unified\LAYERS_MERGED.md` §1 (`PCBR_ROLES=merged`, with the records of Change 2026-11-14i).
- `SPAN`: an allowed via span, `top < bot` layer indices, `kind` = `through|blind|buried|micro`. **SPAN 0 is always the through span `0 .. n-1`.** Allowed spans = the spans the human board uses, plus through (§1.3). Nothing else may be placed.

### 1.4 Rule classes, profiles, rule rows

```
CLASS     <cid> <name>
PROFILE   <pid> <cid> <width> <clr>
TRACKRULE <cid> <layerset> <rid> <w_min> <w_max> <clr> <hclr> <eclr> <pid_opt> <pid_neck>
VIARULE   <cid> <sid> <rid> <dia> <drill> <clr> <hclr> <h2h> <eclr>
PAIRCLR   <cidA> <cidB> <layerset> <clr>
```
- `CLASS`: a **rule class** = a KiCad net class, refined by S0 where a custom rule singles out a subset of its nets (name `Class:subset`); S0 may merge classes whose rows are identical (names joined with `|`). **CLASS 0 is the KiCad Default class**; no-net items (net 0) use class 0.
- `PROFILE`: a track profile = (class, width, own copper clearance). Widths are even (S0 rounds an odd opt width up, staying inside the window). A net uses only profiles of its own class. The legal-move cache is keyed by `(pid, layer)`.
- `TRACKRULE`: rules for a track of class `cid` on the layers of `layerset` inside region `rid`. Window `[w_min, w_max]` is the window the **router** may use (outside courtyards `w_min` = the opt width; inside the courtyard region `w_min` = the neck-down width of §1.3), always inside KiCad's DRC window. `clr` own copper clearance, `hclr` copper-to-hole clearance, `eclr` copper-to-edge clearance, all from the rule oracle. `pid_opt` = the profile to route with there, `pid_neck` = the neck-down profile or `-1`. Every class has a region-0 row covering every routable layer. No two rows share `(cid, rid)` and a layer.
- `VIARULE`: padstack and clearances for a via of class `cid` on span `sid` located in region `rid`. Dia and drill even. A `(cid, sid)` without a region-0 row = that span is not allowed for that class.
- `PAIRCLR`: explicit pair table from custom rules that test B (§1.3); symmetric; only raises clearance.

**Row lookup** (one function in `board.rs`): for an item of class c on layer L (via: on span s), take the rows of c that cover L (or s); among them the row whose region has the **highest rid among the regions that match the item**; region 0 always matches.

**Clearances the checker uses** (relations of ARCH §1.2):
- copper–copper on layer L between items a, b of different nets (or either net 0): `max(own(a), own(b), PAIRCLR(cls a, cls b, L))`; own(track) = `max(profile.clr, row.clr)`, own(via) = VIARULE `clr`, own(pad/graphic) = the `clr` on its `CU` record;
- copper–hole (any layer the hole passes, other net or net 0): `max(hclr(copper item), hclr(hole))`; same net (non-zero) is exempt;
- hole–hole (spans overlap, **any net, same net included**): `max(h2h(a), h2h(b))`; exempt only for two vias at the same centre on adjacent spans (stacked µvias);
- copper–edge: `eclr(item)` to every `EDGE`;
- mask (outer layers): foreign-net copper to every `MASK` aperture: `RULE mask_to_copper`;
- keepout: a track on a layer of a `T` keepout, a via whose land on a span layer touches a `V` keepout: distance must be `>= 0` beyond the item's radius (touching the boundary is legal);
- width: the item's width inside the applicable row's window;
- containment: every core point of our copper inside an `OUTLINE` polygon.

### 1.5 Regions

```
REGION <rid> <mode> <layerset> <name>
RPOLY  <rid> <poly>
```
- **REGION 0 is the whole board** (`REGION 0 I * board`, no RPOLY). Regions are written in increasing priority: KiCad custom rules later in the .kicad_dru have higher priority, so the rule oracle numbers their areas in that order; the courtyard neck-down region comes right after region 0.
- `mode`: `I` = the item matches if its shape intersects (touching counts) one of the region's polygons on a layer of `layerset` (KiCad `intersectsArea`, `intersectsCourtyard`, `insideCourtyard`); `E` = the item matches if its shape lies inside **one** polygon (KiCad `enclosedByArea`; also the neck-down courtyard region, so a narrow segment must lie wholly inside a courtyard). For `E` regions S0 unions overlapping polygons first.
- A conditional rule the oracle cannot decide for every item takes the stricter value (larger clearance, narrower window) in its row.

### 1.6 Nets

```
NET <nid> <name> <cid> <vcap> <kind>
```
- **NET 0 is the no-net** (`NET 0 % 0 0 X`). Two items are the same net iff their nids are equal and non-zero.
- `vcap`: maximum via objects on this net; `-1` unlimited. **Vias forbidden (§4.3) are written here**: on a board whose human routing has 0 vias every net gets `vcap 0`; DRU `via_count` caps go here too. The pipeline rewrites `vcap` of nets left open by strict-mode S3 and re-runs (§4.3). `legal_via` on a `vcap 0` net returns a rule conflict.
- `kind`: `S` signal net, `Z` net with a zone (plane net), `X` the no-net.

### 1.7 Footprints, pads, copper, mask apertures

```
FP   <fid> <ref> <x> <y> <rot_mdeg> <side> <vip>
PAD  <pid> <fid> <num> <net> <x> <y> <attr> <layerset>
CU   <owner> <oid> <layer> <net> <clr> <hclr> <shape>
MASK <pid> <layer> <shape>
```
- `FP`: `side` = `F|B`; `vip` = 1 iff via-in-pad is allowed on this footprint's pads (the human board has via-in-pad on it, §1.3). `ref` is informational (duplicates such as `REF**` occur; `fid` is the key).
- `PAD`: `x y` = KiCad pad position (hole centre for PTH); `attr` = `smd|pth|npth|conn`; `layerset` = copper layers where the pad is flashed (an unflashed THT layer has only the hole). The pad's copper is the union of its `CU` records.
- `CU`: one exact copper primitive on one layer. `owner` = `P` (oid = pid) or `G` (copper graphic or copper text; oid = fid or `-1` for board level). `clr` = own copper clearance on that layer (`GetOwnClearance(layer)`), `hclr` = its copper-to-hole clearance. Several records may describe one pad layer.
- `MASK`: the pad's solder-mask aperture on outer layer `layer` (0 or n-1), i.e. the pad copper grown by its effective mask margin; several records allowed.
- **Via in pad**: a via whose land touches same-net `P` copper on an outer layer is via-in-pad; allowed only if that pad's footprint has `vip 1`, or (Change 2026-11-22, `VIPIN`) the via is centred on that pad and has its footprint's `VIPIN` padstack.

### 1.8 Holes

```
HOLE <hid> <pid> <net> <plated> <ltop> <lbot> <hclr> <h2h> <shape>
```
- Every drill of the board: PTH and NPTH pad holes (`pid` = owner pad, `-1` if none), plated `1|0`, copper span `ltop..lbot` (pad holes: `0 .. n-1`), own hole clearance and hole-to-hole value, shape `C` (round) or `K` (oval slot, centreline + radius). NPTH holes have net 0.

### 1.9 Outline and edges

```
OUTLINE <poly>
EDGE    <eid> <shape>
```
- `OUTLINE`: board polygons from `GetBoardPolygonOutlines` (`ERROR_OUTSIDE`, 1 µm); used only for containment.
- `EDGE`: the obstacles of relation 4: every Edge.Cuts item and every board-level slot, one primitive each (lines `K` with `r = ceil(width/2)`, arcs as chord chains, circles as `K` chord chains). Copper must keep its `eclr` from them.

### 1.10 Keepouts (rule areas, board and footprint level)

```
KEEPOUT <kid> <flags> <layerset> <poly>
```
`flags` = any of `T` (no tracks) `V` (no vias) `P` (no pads) `Z` (no zone fill) `F` (no footprints), or `-`. Only `T` and `V` concern the router. KEEPOUT records come from rule areas only: DRU `disallow` rules, area-restricted or not, are **not** written as keepouts (corrected 11-14, LAYERS_MERGED.md P1). They are `CRULE` records (Change 2026-11-14b item 10); S0 reads `disallow via` for the via spans, and under `PCBR_ROLES=merged` `disallow track` for step 1a and the class bans (`LBAN`, Change 2026-11-14i); every other `disallow track` rule is left uninterpreted and listed in the ingest report.

### 1.11 Zones (read by M3 code; S3 ignores them)

```
ZONE  <zid> <net> <layerset> <prio> <clr> <min_width> <connect> <th_gap> <th_spoke> <min_spokes>
ZPOLY <zid> <poly>
FILL  <zid> <layer> <poly>
```
`connect` = `solid|thermal|tht|none` (pad connection mode). `ZPOLY` = zone outline, `FILL` = bare-board fill polygons per layer from S0's `ZONE_FILLER` run (§4.2). A zone is never an obstacle (§1.6); relation 8 (thermal corridors) is derived from these in M3.

### 1.12 Reserved keywords (later milestones; readers skip them now)

`DIFFPAIR <dpid> <netP> <netN>` (M5), `GROUP`, `CHAIN`, `ARRAY` (S1 planning outputs; may instead live in their own files).

### 1.13 END

`END` is the last line.

## 2. `*.routes`

```
PCBR-ROUTES 1
SOURCE <hash>                                        FNV-1a 64 of the board.pcbr bytes, 16 lower-case hex digits
STAGE  <name>                                        detail | opt | escape | planes | check | ...
T <net> <layer> <pid> <width> <flags> <x1> <y1> <x2> <y2>
V <net> <sid> <x> <y> <dia> <drill> <flags>
OPEN <net> <reason>
STAT <key> <value>
END
```
- `T`: one straight track segment. **Octilinear only**: `x1 = x2`, or `y1 = y2`, or `|x2-x1| = |y2-y1|`; zero length forbidden. Sole exception: human copper imported for calibration (flag `H`) may have any angle; human arcs are written as chords with sagitta <= 1 µm, flag `H`. `pid` = the profile it was routed with, or `-1` for foreign copper (human routing imported for calibration): the checker then takes own clearance from the row alone. `width` is always written and must equal the profile width when `pid >= 0`.
- `V`: one via object on span `sid` (a stacked µvia pair is two `V` records at the same centre). `dia`, `drill` = the VIARULE padstack; the same land on every layer of the span (normal padstack, no unused-layer removal).
- `flags`: `-`, or letters: `F` fixed pre-route (S1 escape or plane connection: S2/S3 never rip it, only S5 pass 5 and the S6 repair loop may change it), `N` neck-down segment, `H` human copper (calibration input).
- Connectivity convention (what our stages write and what `opt` reads back): segments connect only at exactly equal endpoints (a T-junction is written as a split trunk); a track end connects to a via only at its exact centre; a track end connects to a pad when the end point lies inside the pad's copper on that layer (A5). Topology is rebuilt from these rules, never stored.
- `OPEN`: a net the stage could not complete (`reason` one token, e.g. `strict-fail`, `no-access`). `STAT`: free key/value pairs (`wl_nm`, `vias`, `seconds`, `iterations`, ...).
- Record order is free; `END` last. Readers ignore unknown keywords and trailing tokens as in §0.

### 2.1 Mapping to `harness\kexport.py apply` JSON (`py\pcbr_io.py`)

| routes | apply JSON |
|---|---|
| `T net layer pid width flags x1 y1 x2 y2` | `{"net": NET name, "layer": LAYER name, "width": width, "pts": [[x1,y1],[x2,y2]]}` (consecutive collinear segments may be merged into one `pts` list) |
| `V net sid x y dia drill flags` | `{"net": name, "x": x, "y": y, "dia": dia, "drill": drill, "type": T, "top": LAYER[top].name, "bot": LAYER[bot].name}` with `T` = `through` for kind through, `micro` for micro, `blind` for blind and buried (KiCad `VIATYPE_BLIND_BURIED`) |

Net 0 never appears in a routes file.

## 3. Worked example (`examples\tiny\board.pcbr`)

A 10 x 8 mm two-layer board, one net `N1` between two 1.0 x 0.6 mm SMD pads on F.Cu, rules 0.2 mm track / 0.2 mm clearance, through vias 0.6/0.3.

```
PCBR 1
BOARD tiny
SOURCE hand-written
RULE min_clearance 200000
RULE min_track_width 200000
RULE hole_clearance 250000
RULE hole_to_hole 250000
RULE copper_edge_clearance 300000
RULE mask_to_copper 0
RULE via_mask_margin -1
RULE eps 0
LAYER 0 0 F.Cu signal S
LAYER 1 2 B.Cu signal S
SPAN 0 0 1 through
CLASS 0 Default
PROFILE 0 0 200000 200000
TRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1
VIARULE 0 0 0 600000 300000 200000 250000 250000 300000
REGION 0 I * board
NET 0 % 0 0 X
NET 1 N1 0 -1 S
FP 0 R1 2000000 4000000 0 F 0
FP 1 R2 8000000 4000000 0 F 0
PAD 0 0 1 1 2000000 4000000 smd 0
PAD 1 1 1 1 8000000 4000000 smd 0
CU P 0 0 1 200000 250000 P 0 4 1500000 3700000 2500000 3700000 2500000 4300000 1500000 4300000
CU P 1 0 1 200000 250000 P 0 4 7500000 3700000 8500000 3700000 8500000 4300000 7500000 4300000
MASK 0 0 P 50000 4 1500000 3700000 2500000 3700000 2500000 4300000 1500000 4300000
MASK 1 0 P 50000 4 7500000 3700000 8500000 3700000 8500000 4300000 7500000 4300000
OUTLINE 1 4 0 0 10000000 0 10000000 8000000 0 8000000
EDGE 0 K 0 0 10000000 0 50000
EDGE 1 K 10000000 0 10000000 8000000 50000
EDGE 2 K 10000000 8000000 0 8000000 50000
EDGE 3 K 0 8000000 0 0 50000
END
```

`pcbr detail examples\tiny\board.pcbr examples\tiny\detail.routes` writes:

```
PCBR-ROUTES 1
SOURCE <16 hex digits>
STAGE detail
T 1 0 0 200000 - 2000000 4000000 8000000 4000000
STAT nets_routed 1
STAT nets_open 0
STAT wl_nm 6000000
STAT vias 0
END
```

## 4. Decisions this file adds to ARCH.md

1. `ConvexPoly` carries a rounding radius, so a roundrect is one primitive (inner rect + radius), equal to ARCH's "rect core + 4 capsules"; `Circle` and `Capsule` stay. A fourth primitive `G` (polygon with holes, radius) holds non-convex copper; S0 does not decompose it, the kernel tests it exactly by containment plus edge distances.
2. A profile is `(rule class, width, clearance)`, not `(width, clearance)`, so that the per-(profile, layer) cache also fixes the class's region rows and pair rows. Identical classes may be merged by S0.
3. Region-dependent rules: regions are ordered by priority (= rid; KiCad's later-rule-wins), each region is `I` (intersects) or `E` (enclosed); the item takes the row of its highest matching region. This replaces "an item spanning two cells takes the stricter value" of §1.3 for rules whose area condition is decidable; undecidable conditions still take the stricter value. Neck-down is a region-`E` row with a narrower `w_min`, so the checker enforces "neck only inside a courtyard".
4. Pair clearance = `max(own(a), own(b), PAIRCLR)`: the pair table only raises clearance (K0 decides whether `max(own, own)` holds).
5. Same-net copper is exempt from copper-to-hole clearance; hole-to-hole applies to all nets, stacked µvias at one centre excepted. To be confirmed by the M0a mutation test.
6. Vias forbidden (§4.3, `V_h = 0`) and DRU `via_count` caps are one field, `NET vcap`.
7. Via-in-pad = via land touching same-net pad copper on an outer layer; allowed per footprint (`FP vip`).
8. Odd obstacle diameters round the radius up; our profile widths and via padstacks are even, so every radius we create is exact.
9. Coordinates bounded by `2^30` nm (exact tests in `i128`).
10. Connectivity in routes files is by exact endpoint equality, via centre, or end point inside pad copper; T-junctions are split trunks.

## Changes

### Change 2026-11-14 (B, from the M0a calibration, `..\results\M0a.md`)
All additions are backward compatible within major 1 (new RULE keys, appended fields, one new token).
1. **Same net = equal net ids, net 0 included** (replaces §1.6 "equal and non-zero"). KiCad does not test clearance between two no-net items (PCBWorld 0032: chained net-0 tracks, KiCad 0 errors). Our routes never use net 0; human copper (flag `H`) may, so §2's "net 0 never appears" now holds for non-`H` records only.
2. **Empty layer set** token `-` (a PAD without copper, e.g. an NPTH hole).
3. **TRACKRULE appended fields** `<dw_min> <dw_max>` = KiCad's DRC width window (default `RULE min_track_width` / unbounded). Human copper (`H`) is judged by this window, our copper by `[w_min, w_max]`.
4. **`RULE kicad_eps`** = KiCad's DRC epsilon (`BOARD_DESIGN_SETTINGS::GetDRCEpsilon()`, 500 nm in KiCad 9.0.8). The checker accepts deficits up to `max(eps, kicad_eps)` for `H` copper (KiCad's own acceptance; humans have 280 nm deficits on 45° tracks) and up to `eps` (A7: `min(kicad_eps/5, 100)`) for ours.
5. **`RULE sev_<type> <2|1|0>`** (error / warning / ignore) from the project's `rule_severities`, for `clearance`, `hole_clearance`, `hole_to_hole`, `copper_edge_clearance`, `solder_mask_bridge`, `track_width`, `via_diameter`, `drill_out_of_range`, `annular_width`, `items_not_allowed`; a missing key means error. A relation is enforced at its rule value only at severity error. Otherwise copper, hole, hole-to-hole and edge relations keep the physical minimum 0 (no overlap, no crossing the edge), and mask, keepout, width and via-size checks are skipped. Every PCBWorld board ignores `hole_clearance`, `copper_edge_clearance`, `solder_mask_bridge`, `annular_width`, `drill_out_of_range` and has `hole_to_hole` at warning.
6. **Router-policy rules are not applied to human copper**: via-in-pad and `vcap`. **Co-located drills** (equal centres) are exempt from hole-to-hole; KiCad reports them as its separate `holes_co_located` check.
7. `MASK` records only on an outer layer where the pad has copper. Whether KiCad's `solder_mask_bridge` really tests tracks against pad apertures (relation 7) is not established: every PCBWorld board ignores that type. M0b decides it on the hard boards.
8. New checker rule kind `ViaSize` (via diameter, drill, annular ring below the board minimum at error severity).

### Change 2026-11-14b (B, M0b: ARCH A8 per-pair rule resolution; calibration-only zone copper)
Backward compatible within major 1 (new records, one appended field, one relaxed order rule). Readers that predate it skip the new records and keep the old pair model.
9. **`CLASS <cid> <name> [<nc_clr>]`**: appended field = clearance of the KiCad net class the rule class refines (`GetEffectiveNetClass().GetClearance()`); missing = `RULE min_clearance`.
10. **Custom DRU rules, one record per (rule, constraint), in .kicad_dru file order:**
```
CRULE <k> <type> <layerset> <min> <opt> <max> <name>
CTERM <k> <a_cls> <a_lits> <b_cls> <b_lits>
```
   - `k` = 0, 1, 2, ... in file order (a later `k` wins). `type` = KiCad's constraint keyword. The checker uses `clearance`, `hole_clearance`, `edge_clearance`, `hole_to_hole`, `track_width`, `via_diameter`, `hole_size`, `annular_width`; every other type (`length`, `skew`, `diff_pair_gap`, `diff_pair_uncoupled`, `via_count`, `disallow`, ...) is carried for length.rs / S1 and ignored by the checker. `layerset` = the layers where the rule's `(layer ..)` clause holds (`*` = no clause). `min opt max` in nm, `-` = absent. `name` = the rule name.
   - `CTERM`: the condition in disjunctive normal form, one record per conjunctive term; a `CRULE` without `CTERM` has no condition. A term holds for the ordered pair (A = x, B = y) iff x satisfies its A part and y its B part; KiCad tries both orders, so a rule **matches the pair {a, b}** iff one of its terms holds for (a, b) or for (b, a). Single-item constraints (`track_width`, `via_diameter`, `hole_size`, `annular_width`) use only terms whose B part is `* *`.
   - A part, B part = `<cls> <lits>`. `cls` = `*` or a comma list of the class ids for which the term's **net-level** predicates hold (`NetClass` with wildcards over every member of a composite class, `hasNetclass`, `NetName`, `inDiffPair`); S0 refines classes so that these are constant per class. Items without a net class (Edge.Cuts) satisfy only `*`; net-0 copper is class 0. `lits` = `*` or a comma list of literals that must all hold: `R<rid>` = the item touches region `rid` (the item's layer set shares a layer with the region's layerset and its shape touches a region polygon; mode `E` = lies inside one), `K<kind>` = item kind `track|via|pad|zone|smd|pth|npth` (KiCad `Type`, `Pad_Type`), each also as `!R<rid>`, `!K<kind>`. Zone copper is tested with the zone's whole fill on the pair's layer (KiCad's DRC sees the fill, K0 sub-class b). An unknown literal is a read error. Writers merge terms of one rule that differ only in `cls`.
   - Conditions S0 cannot compile into this form (e.g. `fromTo`, `isCoupledDiffPair`, `memberOfFootprint`) are reported by S0 and not written for checker types; they need a decision before the board is routed.
   - **Resolution (ARCH A8, replaces the pair formula of §1.4 on boards with `CRULE` records)**: for a pair (a, b) on layer L and type X (`clearance` copper–copper, `hole_clearance` copper–hole, `edge_clearance` copper–edge, `hole_to_hole`), let M = the `CRULE`s of type X whose layerset holds L and that match {a, b}. If M is not empty, the value is the `min` of the member of M with the highest `k` that has a `min`; if no member has a `min`, it is `max(nc_clr(a), nc_clr(b), RULE min_clearance)` for clearance (the floor is conservative; K0 could not test it) and the `RULE` board value for the other types. Local pad / footprint / zone clearances and the board-minimum floor then do not apply. If M is empty, the §1.4 formula applies, and the `clr`/`hclr`/`h2h`/`eclr` fields of `TRACKRULE`, `VIARULE`, `PROFILE`, `CU`, `HOLE` must hold KiCad's **implicit** values (board minimum, net class, local overrides; no custom rule), e.g. `GetOwnClearance` on a copy of the board loaded without its .kicad_dru.
   - Single-item constraints: the highest-`k` matching rule of the type that has a `min` (a `max`) sets the DRC minimum (maximum) of the item: `track_width` on the track's layer instead of the TRACKRULE DRC window, `via_diameter` / `hole_size` / `annular_width` instead of the board minimums (via constraints ignore the layer clause: KiCad evaluates them without a layer).
11. **`CU Z <zid> <layer> <net> <clr> <hclr> <shape>`** = one piece of zone `zid`'s fill copper as saved on the board the file was made from (pieces may be clipped to cells; their union is the fill), `clr` = the zone's implicit own clearance on that layer. Written only by calibration exporters (py\calib.py, M0b), after the `ZONE` records. Routing boards do not contain them (zones are not obstacles, §1.11).
12. **Order**: `REGION`/`RPOLY` may come anywhere before `END` (agent A writes them right after `SPAN`); region ids used by `TRACKRULE`, `VIARULE` and `CTERM` are checked at `END`.
13. **Routes `VFLASH <vi> <layerset>`** (`*.routes`): via `vi` (0-based index among the file's `V` records) has copper only on these layers of its span (KiCad "remove unused layers"; human vias on OSM-L and WREN). On the other span layers it is only a hole: hole clearance applies there, copper clearance and mask do not. Vias without a `VFLASH` record are flashed on every span layer. Our router writes none.
14. **`FP <fid> <ref> <x> <y> <rot_mdeg> <side> <vip> [<nettie>]`**: appended field, 1 = net-tie footprint. Its copper graphics (`CU G` with this `fid`) need no copper clearance to items of the nets of its pads (KiCad's net-tie exclusion; measured on K410T, 112 human items); hole clearance to them still applies (KiCad reports it: K410T's 5 human `hole_clearance` errors).
15. **Routes `ARC <t0> <n> <xm> <ym>`** (`*.routes`): the `T` records `t0 .. t0+n-1` (0-based among the file's `T` records, consecutive, same net / layer / width, end to end) are the chords of one arc track from the first chord's start through the mid point (`xm`, `ym`) to the last chord's end. The checker tests the chords (py\calib_hard.py writes chords with sagitta ≤ 100 nm, inside A7's ε); length.rs counts the arc's true length once (KiCad `PCB_ARC::GetLength`, centre rounded to nm). Written by calibration exporters for human arcs; our router writes none.
16. **Length rules (KiCad 9 matched-length via term)**: `RULE len_use_height <0|1>` (board setting "use stack-up height for length"), `RULE len_d_<i>_<j> <nm>` for every pair of copper layers i < j (our indices) = KiCad `BOARD_STACKUP::GetLayerDistance` (half of each end copper plus everything between), `RULE len_tail_<i> <nm>` = the same from layer i to the end of the stack (KiCad's result when the far layer is not copper), `RULE len_pad_to_die_pads <n>` = pads with a pad-to-die length (not modelled while 0). Readers that do not know them skip them (§1.2: unknown RULE keys are kept in `Rules::all`). Missing = no via term. Used by length.rs only.

### Change 2026-11-14c (B, M0b: pad shapes as KiCad's DRC sees them; A's proposals of 11-14 accepted)
Backward compatible (values and appended fields only).
17. **Pad copper of chamfered-rect and custom pads** (`CU P`, `MASK`) = KiCad's own DRC shape: the pad polygon with `ERROR_INSIDE` at the board's `m_MaxError` (`PAD::BuildEffectiveShapes`, `MergePrimitivesAsPolygon`), not an outside approximation; mask apertures = that shape grown by the mask expansion (the bridge test collides the pad's effective shape with clearance = mask expansion). Measured on OSM-L: `ERROR_OUTSIDE` at 1 µm was up to 6 µm too big at rounded corners (maxError 5 µm). Circles, ovals, rects and round rects stay exact (KiCad: rect + 4 segments of width 2r).
18. **NPTH pad copper `clr`** = KiCad's CLEARANCE value (net class / local override), not `PAD::GetOwnClearance` (agent A's finding of 11-14, H02 J18; settles M0b §1's open case).
19. Agent A's proposals (API.md, 11-14) accepted as written: (a) `CRULE` trailing tokens after the name = the constraint's arguments, percent-encoded (`disallow` item tokens, `within_diff_pairs`); (b) `PAD` appended `<zconn> <th_gap> <th_spoke>` (pad, else footprint, zone-connection override `solid|thermal|tht|none` or `-`; thermal gap / spoke width overrides in nm or `-1`); (c) `DIFFPAIR <dpid> <netP> <netN>` records right after the `NET` records, every KiCad name-detected pair, P first; (d) side file `constraints.json` for length.rs / S1. Readers that predate them ignore the extra tokens; board.rs reads (b) for relation 8 (thermals).

### Change 2026-11-14d (B, M0b: length rules with fromTo)
Backward compatible (new record; old readers count it as unknown).
20. **`LRULE <k> <type> <layers> <min|-> <max|-> <opt|-> <name> <from|-> <to|-> <n> <net>...`** (after the `NET` records; calibration exporters write them at the end of the file before `CU Z`): one condition term of a length-type DRU rule (`type` = `length`; skew later), `k` = the rule's index in the `.kicad_dru` (later wins, as KiCad's `EvalRules`), `layers` the rule's layer clause, `name` percent-encoded, `from` / `to` = the `A.fromTo(from, to)` patterns (KiCad `WildCompareString`, case-insensitive; `-` = no fromTo), then the `n` nets for which the term's net-level literals hold (net class, net name, `inDiffPair`). A rule with several DNF terms has several `LRULE` lines with the same `k`. length.rs `rule_lengths` gives every track, arc, via and pad of those nets its winning rule (a fromTo term holds iff the item is on KiCad's cached from-to path, `FROM_TO_CACHE`) and sums per (rule, net) as KiCad's matched-length test; WREN: 81 / 81 `length_out_of_range` errors identical. Agent A: the same data is in `constraints.json` (`fromto`, net matches); writing `LRULE` in S0's `board.pcbr` would let `pcbr` check length rules directly.
21. **`VFLASH` and connectivity** (semantics, no syntax change): a via with a `VFLASH` record is *conditionally* flashed on its inner span layers (on every span layer if an end layer is missing from the set); KiCad's connectivity (`CN_VISITOR`, hence net lengths, via heights and from-to paths) tests only its hole on those layers even where it keeps copper. Measured on WREN: a DDR track ending 213 µm from a 400 µm via on a kept inner layer is not connected to it.

### Change 2026-11-14e (B, M0b: thermal spokes, slotted NPTH edges, custom pads)
Backward compatible.
22. **`THERMAL <pid> <zid> <layer> <gap> <spoke_w> <min_spokes> <n> (<cx> <cy> <mx> <my> <tx> <ty> <avail>)×n`** (after the `PAD` and `ZONE` records): pad `pid` connects to zone `zid` on `layer` with KiCad 9 thermal spokes (`ZONE_FILLER::buildThermalSpokes`: spoke box = the pad's unrotated bounding box grown by gap + maxError + zone min width / 2, four spokes at the pad's spoke angle, rotated by the pad orientation; circles and round ovals built at 0° then rotated by the spoke angle). Per spoke: centre `c` (pad shape position), `m` = crossing of the spoke axis with the pad outline grown by gap/2 (where KiCad's DRC counts spokes), `t` = test point at the box edge, `avail` = 1 if the bare fill (no tracks, no vias) holds the spoke at `m`. `gap` and `spoke_w` are the resolved values (pad override, else zone; spoke width capped at the pad's smaller size); pads whose spoke width is below the zone's minimum width get no record (KiCad gives them none). Relation 8 (check.rs `thermal_status`): a spoke dies when a foreign track's or via's fill knockout reaches the corridor `m`–`t` (width `spoke_w`); `check` reports `starved_thermal` when 1 ≤ alive spokes (+ same-net tracks leaving the pad through the gap) < `min_spokes`, as KiCad 9 does. Written by `py\calib_thermal.py` (calibration); S0 can write them from the same code (needs the bare fill).
23. **Slotted NPTH holes are edges** (values only): KiCad 9's edge-clearance test adds every NPTH pad hole with drill x ≠ y as an Edge.Cuts item (round NPTH holes are left to hole clearance). Exporters write them as `EDGE` records (the hole capsule, radius = half the slot width) besides their `HOLE`. Measured on TinyFPGA J3: 5 tracks and vias 0.199–0.378 mm from the slots, edge clearance 0.5 mm. Agent A: S0 needs the same.
24. **Custom pads** (amends item 17): KiCad's DRC shape of a custom pad is its anchor and primitives as exact shapes (`PAD::buildEffectiveShape`, `MakeEffectiveShapes`), not the merged polygon; exporters write the merged polygon with `ERROR_OUTSIDE` at 50 nm (board maxError lowered for `MergePrimitivesAsPolygon`), at most 0.1 µm outside the exact shape. Item 17's `ERROR_INSIDE` at the board maxError stays for chamfered rects only (OrangeCrab U9-19, rect + circle: 0.7 µm too small with it). Agent A: S0 needs the same.

### Change 2026-11-14f (B, M0b: free pads, graphic mask apertures, relation 8 as KiCad 9 counts it)
Backward compatible (new records; old readers count them as unknown).
25. **`FREEPAD <pid>`** (agent A's proposal (e), accepted; right after the pad's `PAD` record): pad `pid` is a KiCad free pad (`PAD::IsFreePad`: pin type `free`, net `unconnected-(...)`, e.g. BGA NC balls). Checker semantics: the net of the lowest-id routed item whose copper touches the pad's copper owns the pad; copper that touches it and is the owner's (or anyone's while it is unowned) needs no copper clearance and no mask clearance to it; copper that only comes near is checked as against a foreign pad; a via's hole keeps the hole clearance to it. Measured on H06's human copper: KiCad's 1 clearance (track 1 µm short of U2-E1) and 3 hole_clearance (vias in U2-C1 / C3 / D4) exactly, none of the 38 + 37 old false hits.
26. **`GMASK <fid> <layer> <shape>`** (after the `MASK` records): a solder-mask aperture drawn as a graphic on F.Mask / B.Mask (footprint `fid`, `-1` = board level), `layer` = the outer copper layer it faces (0 for F.Mask, n-1 for B.Mask), `shape` = the graphic's shape on the mask layer as KiCad's DRC sees it (filled shapes: the polygon; strokes: capsules of the stroke width; one record per primitive, any `shape` form of §1.3). Not written for footprints that allow solder-mask bridges (`FOOTPRINT::AllowSolderMaskBridges`), which KiCad's mask test skips. Checker semantics (KiCad's `checkMaskAperture`: the first net to reach an aperture owns it): the aperture belongs to the lowest net of the static copper within `mask_to_copper` of it, else to the lowest-id routed item that reaches it, else to whoever reaches it first; copper of another net within `mask_to_copper` is a `solder_mask_bridge`. Agent A: S0 can write it (H23: 24, H14: 13 KiCad bridges on the human copper).
27. **Relation 8 as KiCad 9 counts it** (semantics, amends item 22; check.rs `thermal_status`): a spoke is *added* when its test point `t` lies in the fill minus reliefs and knockouts opened by (zone min width / 2 − 1 µm), or when it and another spoke of the zone and layer hold each other's test points (`Spoke::mutual`, derived at load); it is *alive* when also no cross-section between `m` and `t` is narrowed below the zone's min width. KiCad's DRC count (`ThermalStat::fill`) = the runs of the pad outline grown by gap/2 inside the added strips of every pad of the zone and layer, minus knockouts (incl. `KEEPOUT` flag Z), after the min-width opening; runs on strips cut off from the zone are `island` ("ignored" spokes). Manual spokes = same-net tracks touching the pad on any layer with one end inside the outline (gap/2, this layer's pad shape) and the other end in this layer's fill. `starved_thermal` iff fill + island ≥ 1, fill < min, and (fill + manual, or island when both are 0) < min. Measured against KiCad 9's refilled DRC: Logicbone 9 / 10, iMX8MP 22 / 23, TinyFPGA 1 / 1, 0 ours-only (M0b.md §5.1).

### Change 2026-11-14g (F, ARCH A14: pad-to-die lengths)
Backward compatible (new record; old readers count it as unknown).
28. **`DIE <pid> <len>`** (right after the pad's `PAD` record, after its `FREEPAD`): pad `pid` has the KiCad pad-to-die length `len` nm (`PAD::GetPadToDieLength`, the pad's `(die_length ..)`). Written only when nonzero. Semantics (ARCH A14, measured by M6 on H13): KiCad 9.0.8's matched-length DRC adds it to every length and skew total that holds the pad. A whole-net rule adds every pad of the net; a fromTo rule adds the pads matching its from / to patterns. With it, `tune.rs eval` matches KiCad's H13 lengths to 0.1 µm and its 22 skew hits (API.md, M6's change request). Hard tier: H02 601 pads, H03 459, H04 370, H05 459, H06 315, H13 352 (equal to the `(die_length` counts of the S0 source boards); the other 29 boards have none.

### Change 2026-11-14h (F: item 16 written by S0; ARCH A15: the human's pair geometry)
Backward compatible (item 16's RULE keys already existed; the new record is counted as unknown by old readers).
- Item 16 (`RULE len_use_height`, `len_d_<i>_<j>`, `len_tail_<i>`, `len_pad_to_die_pads`) is now written by S0 (ingest.py pass 1, `calib_hard.length_rules`) after the `sev_*` lines, for every board. A file without `(stackup ...)` gets KiCad 9's default stack-up (`BOARD_STACKUP::BuildDefaultStackupList`: 35 µm copper per layer, 10 µm per mask layer, the rest of the thickness split evenly over the n − 1 dielectrics; `tune_kicad.default_stackup_rules`, M6). Before 11-14h, S0 boards had no item-16 lines (no via term in length.rs).

29. **`PAIRGEO <dpid> <layer> <wP> <wN> <gap>`** (right after the `DIFFPAIR` records, before `LRULE`; syntax agreed with B): the human's own geometry of diff pair `dpid` on copper layer `layer`, one record per pair and layer on which the human copper has a track of either net. `wP` / `wN` = that net's track width there with the most track length (ties: the narrower), as drawn (arc chords count by chord length). `gap` = the human's coupled gap there, raw (no rule window): the 1 µm bin trunc((gap + 500) / 1000) with the most coupled length (ties: the smaller), then the exact nm value with the most length inside that bin (ties: the smaller). The coupled pieces are length.rs `diff_pair` on the human copper (`pcbr length` DPGAP rows: KiCad 9's coupling and obstacle test). `-1` = none (that net has no track there, or no coupled piece). Semantics (ARCH A15): the net-class diff-pair width and gap are preferred values, not minimums. pair.rs uses the human's values where the net-class values give no port, raised to the board's DRC minimum and clamped into the `diff_pair_gap` window. Written by ingest.py pass 3 (`pair_geo`, venv, after `fill`; needs the `pcbr` binary, `$PCBR_EXE`). It also goes into board_cal.pcbr; the new hashes go into the routes `SOURCE` lines. Re-running `fill` alone drops it.

### Change 2026-11-14i (R, LAYERS_MERGED.md P1 and the writer half of P2: merged copper-layer roles)
Backward compatible (new records; old readers count them as unknown). Written only under `PCBR_ROLES=merged` (S0's environment; default `interim`) and only on a board with an inner copper layer; otherwise `board.pcbr` is byte-identical to the interim S0's. The rule is `design\unified\LAYERS_MERGED.md` §1 with `SIGNOFF_LB.md` round 6 (S0: `py\layer_roles.py`). Inputs are the stripped board only: layer types, copper zones (no teardrop zones, no rule areas: net, layers, priority, outline), the board outline, the compiled `CRULE` rows (a dropped row is never an input), the stack-up's dielectric thicknesses, pad counts. No track, via, fill, layer name or keep-out shape is read. The `LAYER` role token keeps its two values (`S` routing layer, `P` plane). The records come right after the `LRULE` records, in this order:
```
LBOARD  <G> <order>
LCLASS  <layer> <class> <step> <keep> <cov> <gshare> <nzones> <nnets2> <adj> <flags> <marks>
LSHARE  <layer> <net> <share> <home>
LBAN    <k> <layerset> <classes>
PROTECT <n> <net>...
```
30. **`LBOARD`**, one per board: `G` = the ground net (the zone net with the largest outline share summed over the copper layers; ties more pads, then the lower id; `0` = none), `order` = the reserve's opening order (R1, then R2, then R3; inside a rung fewer nets with a share of 0.02 or more first, then the upper layer), a comma list of layers or `-`.
31. **`LCLASS`**, one per copper layer, layers 0, 1, ... in order. `class` = `S` routing layer, `K` kept plane, `R1` `R2` `R3` reserve plane on that rung, `E` empty plane (typed `power`, no zone: it behaves as a role-`P` zone-less layer does today). `step` = what decided the role: `outer`, `1a` (a `disallow track` rule on every net), `1b` (a width / gap rule names the layer), `2` (layer type), `3` (zone coverage), `4` (reference closure), `human` (`PCBR_HUMAN_REF=1` override, measurement only). `keep` = the keep tests the plane meets (`K1`..`K5`, comma list, `-`). `cov` = c(l), the outline coverage after priority, and `gshare` = s(l, G), both in parts per million of the board area. `nzones` = copper zones on the layer; `nnets2` = nets with a share of 0.02 or more. `adj` = the adjacent planes with copper (c(l) >= 0.75, class `K`/`R1`..`R3`): comma list of `<layer>:<thickness nm, -1 if the file has no stack-up>:<1 if a ground plane (G holds its largest share)>`, or `-`. `flags` = comma list of `power_empty`, `power_partial`, `window`, `hatch`, `no_plane_neighbour`, or `-`. `marks` = the per-layer facts the keep tests need, letters or `-`: `C` c(l) >= 0.75, `G` G holds the largest share, `S` s(l, G) >= 0.85, `H` the layer holds home copper of a net other than G. With `LAYER` roles these give `py\pcbr_io.py` `reserve_order(board, opened)`: K1..K5, rungs and order recomputed with the opened planes counted as routing layers.
32. **`LSHARE`**, one per zone net (id > 0) and copper layer with a share of 0.005 or more: `share` in parts per million of the board, `home` = 1 if it is home copper (net other than G, at least 0.02 of the board and at least 0.60 of the net's total share).
33. **`LBAN`**, one per class ban (§1.5 of LAYERS_MERGED.md): `CRULE` `k` is a `disallow track` row with a layer clause and a condition of net-level atoms only; the rule classes for which it matches (`classes`, comma list) may not have copper on `layerset`. Hard for S1, S2, S3 and the checker (readers: P2 of LAYERS_MERGED.md). A `disallow track` row on every net is step 1a (its inner layers are planes, class `K`); every other `disallow track` row, and the outer-layer part of a step-1a row, is not interpreted and is listed in `ingest_report.json` (`disallow_track_not_interpreted`).
34. **`PROTECT`**: the nets that are never necked (S0's `impedance_nets()`: differential pairs, nets under a length or skew rule, nets with an impedance field), count then ids ascending. Read by the reserve openings (P5, P6).
35. Readers: `py\pcbr_io.py` (`read_board` key `layer_roles`, `reserve_order`, `layer_classes`) and `rs\src\board.rs` (`Board::layer_roles`, `roles_g`, `reserve_order` (the static order), `layer_shares`, `class_bans`, `protected_nets`). Stages that act on them (corrected 11-15: this line said "No stage reads them yet", which stopped being true with C's 4503516 and B's checker relations; judge repo `results\ROLES\ROLES_CHECK.md` §5, a1f95c7):
    - S3's empty-plane list (`rs\src\detail.rs` `empty_plane`): with LCLASS records, a layer of class `E`; without them, a role-`P` layer with no zone.
    - The checker (`rs\src\check.rs` `Checker::new`; used by S3, S5, S6 repair and S0h's `pcbr opt`): an LCLASS of `K` or `R1`..`R3` makes the layer a closed plane, so a track of a net with no zone on that layer is a `closed_plane` conflict unless it lies in a logged `LOPEN` opening (the human copper is exempt); each LBAN gives `class_ban` conflicts, the human copper included, which reaches the judge-side S0h trim (criterion 3's reference).
    - `py\plan_escape.py` (S1, not in M1) reads LBAN as escape bans.
    - No stage reads LBOARD, LSHARE or PROTECT; `pcbr_io.reserve_order` and `layer_classes` have no caller yet.
    - Under `PCBR_ROLES=merged`, S0 also writes every `LAYER` role token by the merged rule, and the judge-side S0j follows the same switch.
    - The records change the file's hash, so routes files of the two arms always differ in their `SOURCE` line (SIGNOFF_LB.md D5): two arms' routes can be equal only after route_gate's timing/SOURCE filter, never byte for byte.
36. **Default, 11-15.** `interim`. 83de108 made `merged` the default; router 9c73490 reverts it, by the director's call, until an HT-35 gate exists (judge repo `design\ROLES_HT35_GATE.md`). The ROLES gate (tag 4d75aec against L1's 05a3269, checked in a1f95c7) passed on PW-679 and PW-M, which have no ZONE record, so the merged rule's zone path is untested. Wording correction to 83de108's message: on the 639 PW-679 boards without an inner copper layer board.pcbr is byte-identical, but the routes are not; on PW-679 and PW-M the routes are equal after route_gate's timing/SOURCE filter (raw-equal: 75 of 1597 PW-679 file pairs, 0 of 107 PW-M), and the rows are equal apart from timing and code-identity fields. Every row is labelled "interim layer roles" until the HT-35 gate passes and the default is decided again.

### Change 2026-11-15a (A, director 11-14: BGA escape vias at the class minimum; record syntax from E)
Backward compatible (new record; old readers count it as unknown). Written only under `PCBR_BGA_MINVIA=1` (S0's environment; default off, and never under `PCBR_HUMAN_REF=1`); with the switch off `board.pcbr` is byte-identical to the S0 without it.
36. **`VIAMIN <cid> <sid> <rid> <dia> <drill>`** (right after the `VIARULE` records): inside BGA package region `rid` (the array REGION of a BGA package, CONSTANTS.md row 23), class `cid`'s escape vias on span `sid` (the through span) may use the padstack `dia` / `drill` nm instead of the class's `VIARULE` padstack. One record per BGA region and class that has a through `VIARULE` row and a usable minimum. The minimum is the board's own: drill = the minimum through drill (board setup, or a class-specific DRU `hole_size` min); dia = max(minimum via diameter, drill + 2 x minimum annular ring) (board setup, or the class's DRU `via_diameter` / `annular_width` min), even nm. Gate (CONSTANTS.md row 34, provisional): a drill under 0.05 mm is unset and gets 0.15 mm; a drill in [0.05, 0.15) mm is HDI-only and gives no record; an annular ring under 0.05 mm gets 0.05 mm; no record when the minimum is not smaller than the `VIARULE` padstack. Under the switch the BGA package regions are written even on a board without neck rows. Readers: `py\plan_escape.py` (reads the lines from the file; `pcbr_io` gives them as `read_board` key `viamin`) and `escape.rs` through the plan's `AVIAPAD`. Report: `ingest_report.json` `fab_via` (per class: VIARULE padstack, minimum, inputs, gate verdict, usable, rule_padstacks) and `bga_minvia` (regions, per class). Judge: the router contract's `via_below_class`, never a C2 type (`tools\fab_floor.py` `router_contract`; `py\bench.py` `router_contract_violations`, which fails the row on its own count; a through via under every through padstack of its class counts unless it lies wholly inside a BGA region and is at least the minimum). From fab_floor v6 (1115f) the contract also holds `via_in_pad`. From fab_floor v7 (1115g) `via_in_pad` counts type (ii) pads only (`tools\vip_kind.py`); a via whose pads are all exposed / thermal pads of its own net (type (i)) is the column `via_in_pad_exposed`, never a failure until the user rules. A row judged before v7 is stale and is rejudged.

### Change 2026-11-15b (A, coordinator 11-15: S0 on one KiCad thread; machine fonts)
- No record changes.
- S0's KiCad steps (`one`, `ref`, `fill`) run KiCad from a private configuration directory.
  - The directory holds only `9.0\kicad_advanced` = `MaximumThreads=1`. KiCad takes its defaults for every other user setting.
  - This removes the thread jitter of the zone fill (H40). A residual within 2 nm remains (H09, one FILL record in 3 of 10 runs).
  - The fill census is in the commit message. `PCBR_KICAD_THREADS=0` keeps KiCad's own configuration, for measurement only.
  - Report: `kicad_threads`, `kicad_threads_fill`.
- A GMASK record (item 26) rendered from a text in an outline font that the board does not embed follows the machine's fonts.
  - The PC's KiCad has no fontconfig fonts.conf. Which file renders such a face there is not established. The result is deterministic per machine.
  - `ingest_report.json` lists these records:
    - `gmask_outline_fonts`: face -> count.
    - `gmask_outline_font_records`: index among the GMASK records, owner, order among the owner's GMASK records, face.
    - `copper_outline_fonts` and `outline_fonts_embedded`.
  - A PC / box byte comparison of board.pcbr skips exactly these records, as a separate relaxed row.
  - A reported row of such a board (H12, H37) is routed, judged and human-calibrated on one machine.

### Change 2026-11-15c (A, coordinator 11-15: the one-thread fill goes behind a switch)
- No record changes. This amends the first part of Change 2026-11-15b; the font report stays as it is.
- The private one-thread KiCad configuration is used only under `PCBR_S0_FILL1=1`. Default off: S0 runs KiCad with the user's configuration and threads, as before e8afcb3, and board.pcbr is byte-identical to that S0's.
- Why: the independent jitter check (judge 5ce177b, `results\JITTER_CHECK\JITTER_CHECK.md`) failed on its purpose. On the box, H02's one-thread fill gave the 3 nm FILL variant (zone 77, layer 2) in 1 of 8 runs; on the PC, H09 gave two variants in 10 runs. So the one-thread fill does not remove the variant.
- The HT FILL rule stays: equal record and vertex counts, every coordinate within 2 nm. A row over 2 nm is excused only by a route-identity test (S3 routes equal across the variants).
  - Rows within 2 nm are listed where they were measured (for example `results\ROLES_E0_CHECK.md`, "Relaxed FILL rows").
  - Rows over 2 nm (the FILL rule's relaxed list; coordinator 11-15):
    - H02, zone 77, layer 2, 4 coordinates, max 3 nm (board.pcbr e911d8a3 against eade3746). **Excused** by the route-identity test (judge ce27c01 `run_s3fill.ps1`, `lk_routes_cmp.py`): pcbr 4cebf9f `detail`, the same threads (4) and time limit, OPENBLAS / OMP 1, runs A1 = eade, B1 = e911, A2 = eade. All three give identical routes (9306 lines, 8226 tracks, 640 vias, 437 open), seconds_work 397.530 each; only SOURCE and timing STAT lines differ.
    - H43, zones 144 and 151, layer 6, up to 4 and 6 nm (router side, M4a E1). **Excused** by the route-identity test (judge 6ea95ce `results\S0_LAND\readouts\s3fill_h43_1115.txt`; `run_s3fill.ps1`, `lk_routes_cmp.py`).
      - Label (coordinator 11-15): found on int vs mrg (role records dropped per e1_table.py); the variant is reproduced between two interim S0 runs (roles_r run2_rep one_base = B1 byte for byte); excused on matched interim inputs.
      - mrg's board.pcbr also has the merged-only LBOARD / LCLASS / LSHARE / PROTECT records (PCBR_ROLES=merged; int has none). So B is a FILL-only variant (`lk_fill_swap.py`): int (b332a706) with its 3 FILL records replaced by mrg's (f2eb9b4b).
      - Runs: pcbr 4cebf9f `detail`, 4 threads, time limit 247.5, OPENBLAS / OMP 1; A1 = int, B1 = the variant, A2 = int.
      - All three give identical routes (7476 lines, 7062 tracks, 229 vias, 182 open), seconds_work 236.602 each; only SOURCE and timing STAT lines differ.
    - H40, 1 FILL record (zone 109, layer 2), 5 nm (ROLES E0 check). **Excused** by the route-identity test on matched inputs (judge 6f6e4ec `results\S0_LAND\readouts\s3fill_h40_1115.txt`; `run_s3fill.ps1`, `run_s3fill_bn.ps1`, `lk_routes_cmp.py`).
      - On the row's own boards (the checker's scope gap, judge 405974e `S3FILL_CHECK.md`): A1 = A2 = G's e0check g_view one_merged (f943b187), B1 = R's roles_r run3 one_merged (a9b443ed); they differ only in that FILL record. `run_s3fill_bn.ps1`: pcbr 4cebf9f `detail`, 4 threads, time limit 247.5, OPENBLAS / OMP 1, BelowNormal, idle PC, rc in out\rc.txt. All three give identical routes (5619 lines, 5119 tracks, 223 vias, 274 open), seconds_work 242.874 each, backstop 0.
      - First test, interim boards with the same two FILL records: A = pair\classgap_boards_off (16446194), B = pair\classgap_boards (bf24b671). Identical routes (5621 lines), seconds_work 242.892. These are not the row's boards: 8 rule lines differ (PROFILE / TRACKRULE of Default:2..5, 0.15 against 0.2 mm), from router 05a3269 (S0 landing, CONSTANTS row 32, KiCad-default DP values do not bind; its report dp_defaults_applied). The first runs were launched from a scratchpad copy of `run_s3fill.ps1` whose sha256 is the repo's 5edbe5d5.
      - S3's limit is on the work clock (detail.rs at 4cebf9f, lines 99-102, 1596-1613); wall time only ends a run through the backstop (STAT backstop 1), which is 0 in every run.
- Report: `kicad_threads` / `kicad_threads_fill` now read "KiCad's own configuration (PCBR_S0_FILL1 unset, the default)" when the switch is off. `PCBR_KICAD_THREADS=0` still forces KiCad's own configuration.

### Change 2026-11-15d (A, coordinator 11-15: a failed zone fill leaves no board.pcbr)
- No record changes. A board that fills normally gets a byte-identical board.pcbr.
- A KiCad zone fill that raises a Python exception now fails like a crash.
  - This covers ZONE_FILLER, and reading a zone's filled polygons back.
  - `ingest.py fill` (pass 2) and `ingest.py one` (pass 1 on a board without custom rules) exit with `FILL_FAILED_RC` = 75 and write no board.pcbr.
  - `ingest._crash_rc` counts 75, so `_fill_pass` and pipeline.py retry pass 2 within `FILL_TRIES` = 3. After that S0 fails with "fill pass failed rc=75".
  - Before, the exception was recorded and S0 wrote a board.pcbr without that fill, with rc 0.
- Pass 2 moves pass 1's board.pcbr (no FILL / THERMAL records) to `board.pcbr.before_fill` before KiCad fills, and removes it after writing the final file.
  - A fill that dies or fails therefore leaves no board.pcbr, also when the subcommands are run by hand.
  - Pass 1's failure path moves an earlier run's board.pcbr / board_neck.pcbr aside the same way.
- `ingest_report.json` `old_arm_no_fill: true` marks a board with custom rules and zones whose router-side S0 ran under `PCBR_HUMAN_REF=1`.
  - The pipeline's OLD arm runs `one` and no pass 2, so such a board.pcbr has no FILL / THERMAL records. That is the old pipeline, kept on purpose.
  - Pass 2 removes the label when it does run.

### Change 2026-11-17 (K, coordinator 11-17: PCBR_S0_FILL1's directory is a copy of the job's configuration; JUDGE_MERGED A2 (a))
- No record changes. With the switch off (the default) nothing changes.
- Under `PCBR_S0_FILL1=1` the private directory is a copy of the job's KiCad configuration (`KICAD_CONFIG_HOME`), with every MaximumThreads line of its `9.0\kicad_advanced` replaced by `MaximumThreads=1`. Every other setting, the language included, is the job's; the job's copy is not changed.
  - Before, the directory held only `9.0\kicad_advanced`, and KiCad ran S0 with its defaults (language "Default"), outside the job's copy (JM 3.4).
  - Without `KICAD_CONFIG_HOME` nothing is copied and KiCad's own configuration stays.
- Report: `kicad_threads` / `kicad_threads_fill` read "private copy of the job's KiCad configuration, MaximumThreads=1 (KiCad reads kicad_advanced only in a process with a wxApp)" (design\KICAD_THREADS_FABLE.md 2.2).
- A scored run may set it only as its look's declared switch, recorded in set.json; the pin and confirmation jobs never set it (judge side).

### Change 2026-11-21 (rung H, PCBR_DRCFIX=1: the KiCad DRC rows the BALL ladder found)
- Off (the default): no record or semantics changes; every file and checker result as before.
- **`GMASK <fid> <layer> <shape> [<item>]`** (item 26, appended field): S0's router side (`ingest.py one`, never `ref`) writes, under the switch, the index of the record's KiCad mask item: one copper-less pad on one mask side, or one mask graphic / text with all its primitives (glyphs, outline pieces). Readers that predate it ignore the trailing token.
- Checker semantics under the switch (check.rs; `Checker::drcfix`, read from the environment):
  - *Graphic mask apertures per item* (amends item 26): KiCad's `checkMaskAperture` keys the first-net owner by the mask item, and visits tracks and vias before pads. An item = the records with one `item` value on one layer; without the field, the records of one `fid` on one layer (board level `-1`: all of them, conservative). An item whose static copper (pads, net graphics and the `FILL` copper of zones, which KiCad counts as exposed copper; no free pad) within `mask_to_copper` of any record is netless or of two nets exempts no copper; of one net, that net; else, inside `check_routes`, the net of the lowest-id routed item reaching any record, and in the routers' legality tests no one. One `solder_mask_bridge` per (copper item, mask item).
  - *`holes_co_located`* (new relation): two drills whose centres are equal or closer than `kicad_eps`, via against via (routed or fixed) when they share at least two copper layers (stacked µvias that share fewer stay legal), and via against a round static hole, any nets; only on a board whose `RULE sev_holes_co_located` is set (KiCad's default severity is warning; S0's `one` writes the key under the switch). The routers never drill one: S3 and S5 use a via of the net already at the point that joins the two layers instead of placing a second one; any other co-located via is forbidden.
  - *`too_many_vias`* (new check in `check_routes`): each via takes the highest-`k` `via_count` `CRULE` whose layer clause holds its top layer and one of whose terms (B part `* *`) holds for it; per (rule, net), a via count above the rule's `max` is one violation (a = the first via over the max, b = `NET<n>`), every via of the file counted; only on a board whose `RULE sev_too_many_vias` is set.
- `pcbr opt` under the switch ends with a dead-end trim (opt/deadend.rs; KiCad 9 `track_dangling` / `via_dangling`, CN anchor connectivity): routed items that end in nothing go in rounds, never one whose removal splits the items joined to it; static copper, human copper (flag H) and zone-net copper joined to a fill of its net stay; a net whose pad groups would grow keeps its items, and the trim is dropped if it adds a violation. `STAT deadend_tracks|deadend_vias|deadend_nets|deadend_reverted_nets|deadend_guard_nets|deadend_dropped`. `pcbr deadend <board> <in> <out>` runs the trim alone.
- The pipeline's vcap rerun keeps a net closed whose vcap 0 is a board `via_count` rule with max 0 (pipeline.py `_rule_vcap0_nets`); the stages the switch can change carry `|drcfix` in their signatures (S0, S1p, S1d, S1e, S3 / S3r, S5, S5t, S6); the judge's S0j / S0h never see it.

### Change 2026-11-21 (rung H, PCBR_S3_SFSWEEP=1: the strict retry sweep of `pcbr detail`; design\H_S3RUNTIL_DESIGN_20261121.md part C, H_STRICTFAIL_DESIGN_20261121.md B2 level 1)
- Off (unset, or anything but `1` after trimming): no record or semantics changes; every file as before.
- On: after the first strict mode of every attempt, the open nets of reason `strict-fail` (no dead pin group, not plane-mode, not ZPARTIAL, board kind not Z; by HPWL, then net index) are routed strictly again, with at most 200 000 pops per search, until half of the time left to the repair deadline is used; up to 3 passes while a pass completed a net. A retry is kept when the net completes or has fewer open connections, else its copper and reason come back. Repair follows as before.
- STAT lines (only when on; summed over the attempts of the process), just before `seconds_setup`: `sfsweep_calls` (sweeps started), `sfsweep_no_time` (of them with no time), `sfsweep_list` (nets in the first pass's list), `sfsweep_nets_tried` (distinct nets retried), `sfsweep_tried` (retries), `sfsweep_completed`, `sfsweep_improved` (kept open with fewer open connections), `sfsweep_conn` (open connections removed), `sfsweep_oc_before` / `sfsweep_oc_after` (open connections of the first pass's list at the sweep's start / end), `sfsweep_skipped_time` (list nets not reached in the first pass), `sfsweep_work_s` (work seconds in sweeps).
- The pipeline sets it on every S3 call (round 1, the S3R rounds, GIVEBACK) under `PCBR_S3R_UNTIL=1` (unless `PCBR_S3R_UNTIL_SFS=0`); S3 / S3r signatures then carry `|until`.

### Change 2026-11-22 (rung H VIPNOFIT, PCBR_VIP=nofit: via-in-pad where the array has no via that fits; the director's ruling 11-22)
- Off (`PCBR_VIP` unset, `1` or any other value): no record or semantics changes; every file and checker result as before. On a board whose no-fit list is empty, `board.pcbr` is byte-identical to the switch off; only the report's `via_in_pad` block and S0's signature token `|vip=nofit` differ.
- The definition is `design\VIP_NOFIT_RULE_20261120.md` sections 1-5 with A1-A7, and section 6 as the director's ruling 11-22 rewrote it (`design\H_VIPNOFIT_ROUTER_FABLE.md` section 10; the rule file itself is not edited):
  - `PCBR_VIP=nofit` computes the router's own no-fit list (S0 `ingest.py one`, `py\nofit_list.py`, from the stripped board and the rules S0 compiled; never routed or human copper). It needs `PCBR_S0_OWNRULES=1` (A1); without it the pipeline ends the board at S0 (`fail` step `vip_nofit`, cause `config`).
  - For each listed package and each class of its ball nets whose minimum padstack passes the judge's floor (`judge_ok`: a through padstack of the class, or at least `fab_via.<class>.min`), S0 writes a `VIPIN` record with that padstack. It sets no FP `vip`.
  - A via may then stand in a pad only when it is centred on a same-net ball of a listed footprint (within 2 um) and has that footprint's `VIPIN` padstack for its class. Every other same-net pad contact stays a `ViaInPad` error.
  - The S0 report's `via_in_pad` block: `mode` "nofit", `bga_packages` = the listed packages only (label POFV), `nofit` (the records of the listed packages: pitch, cells, c and h with their sources, candidates, margin floored to nm, side, the best via and site), `nofit_fits` (the same for the others), `nofit_not_computed` (null, or why: A6), `in_pad_via` (per listed package and class: via, src, judge_ok, why, record).
  - Every other array is planned exactly as before.
- **`VIPIN <fid> <cid> <sid> <dia> <drill>`** (new record, right after the `VIAMIN` records; `fid` checked at `END`): footprint `fid` is on the no-fit list; a via of class `cid` on span `sid` (the through span) centred on a same-net pad of `fid` uses this padstack. Old readers count it as unknown. `pcbr_io.read_board` key `vipin`.
- Checker (`check.rs` via-in-pad test, `Board::vip_grant`): no `ViaInPad` for a same-net pad of a footprint with `vip 1` (as before) or when the pad's footprint has a `VIPIN` record for (the via's class, its span) whose padstack equals the via's and the via centre lies within 2 um (`VIPIN_CENTRE_NM`) of the centre of that pad copper's bounding box. Every other check (sizes against the minimums, clearances, hole clearance, mask, hole-to-hole, keep-outs, the edge) applies unchanged. A `V` record's padstack may be a `VIPIN` padstack.
- Planner (`plan_escape.py`; every new branch behind "the array's footprint has `VIPIN` records and no `vip`"): a listed ball's own pad is its last candidate site (cost 9.0, after every dogbone, pulled, nudged, depopulated and reused site; the pulled sites are kept), only for a chain of the `VIPIN` record's through span alone, with the `VIPIN` padstack; the site test exempts that pad only. Plan record **`VIAIN <aid> <vid> <dia> <drill>`** after the via's `VIA` line (escape.rs plan grammar): the via stands on its ball; its through-span object takes this padstack (`0 0`: class padstacks); such a via is written at the ball's centre, never snapped to the lattice. The realiser (`escape.rs run_array`) places that object with `legal_via_pad` / `add_via_pad`; its `ARRAY` report line ends in `vip_vias=<n> vip_vias_ok=<n>` and the routes get `STAT vip_nofit_vias_planned` / `vip_nofit_vias`, only when the plan has `VIAIN` records.
- Read-outs (only on a board with `VIPIN` records): the planner's rows `vip_nofit {signal, plane, padstack, realised, planned_viain, centred}` and summary `vip_nofit`; the S1e record `vip_nofit {arrays, planned, realised, kept, vias_kept, records}` and per array `vip_nofit {planned, realised, kept, padstack}`; the row's `vip_nofit {s1e, s3, s5}` (vias centred on a listed ball by geometry, with their padstacks); GIVEBACK's record `vip_nofit_vias_removed`.
- Not changed: `pt.rs` (S3 places class vias; it may place one at a ball centre only where the class padstack is the `VIPIN` padstack), `plan_planes.py`, `pair_esc.rs`.
