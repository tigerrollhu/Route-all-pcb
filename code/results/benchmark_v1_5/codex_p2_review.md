**Verdict** `NEEDS_FIX`

All 9 tests passed against the code reconstructed from the patch. Additional in-memory cases reproduced the failures below.

**Findings**

1. **HIGH** `v21_policy.py:gate_set`, `v21_policy.py:metric_continuous` — An absent hard-rule row disappears from both denominators. With one passing rule and a second declared hard rule missing, `Strict-HS-Pass`, `HS-Quality`, and `CP-Gated-HS-Score` all return 100. A `not_applicable` row has the same effect. **Fix** Match results to frozen hard-rule IDs, count absent rows as unverified with zero credit, and permit `not_applicable` only when the rule’s applicability check proves it.

2. **HIGH** `micro_gaps.py:Antipads.certify` — The isolated-drill boundary check can never reject a hole once the outer `covers` check succeeds. A 0.95 mm gap with an unexplained lobe inside the maximum-clearance envelope returned `SPC=0` and `Ref-Max=0`. The merged-hole closing radius can also exceed the zone’s `min_thickness/2`. **Fix** Require a two-sided boundary match to the antipad reconstructed from the contributing zone’s effective clearance. Bound closing by that zone’s `min_thickness/2`.

3. **HIGH** `metrics.py:Measurements.measure` — `Pwr-W` exempts a submitted throat when any sampled cut is within 0.05 mm of a baseline cut. Extending a 0.30 mm-wide throat from 2 mm to 4 mm by removing copper returned zero violations, including on a multi-polygon layer. Removing an entire baseline island also returned zero. **Fix** Match full throat spans one-to-one, reject new span or local width loss, and check that each baseline island retains its required connections.

4. **HIGH** `power_v21.py:measure_caps` — A via with a dangling track on another layer qualifies as a landing. A same-layer pour can also report a 0.8 mm connection across a U-shaped void even when the copper path exceeds the 1.5 mm limit. Both cases earned `Dec-Via=100` and passed `Dec-L`. **Fix** Require the via exit to reach a verified rail target. For pour connections, require a copper-covered chord or measure a verified in-island path.

5. **HIGH** `pair_geometry.py:measure` — Per-layer gap and tolerance checks inspect only the first pair member. A 17 mm segment on the second member’s unconfigured layer returned `UCL-Max=0`. An empty first member also returns zero before validation. **Fix** Require measurable geometry for both members and validate every used layer against finite, nonnegative gap and tolerance values before scoring.

6. **HIGH** `group_coupling.py:measure_group`, `v21_policy.py:metric_continuous` — Making one path unverified raised `CP-Gated-HS-Score` from 2.05 to 35.12 at `CP=100`. Its former coupling partner gained pass credit, and the worst-case penalty shrank. A group with all empty paths also earned a strict pass. **Fix** Mark empty paths unverified, award group pass credit only when the required partner comparisons are verified, and score `Dec-L` severity per frozen capacitor so hiding a bad capacitor cannot improve the aggregate.

7. **MED** `metrics.py:Measurements.topology` — An unused track passed even though its copper fit only inside the **union** of an allowed pad and via. Neither copper shape covered the whole track. The additional 0.0001 mm buffer also accepts a measurable protrusion. **Fix** Require each exempt tail’s full copper to be covered by one actual allowed pad or flashed via polygon on that layer.

8. **MED** `score.py:measure_rule`, `metrics.py:Measurements.delay` — A nonfinite measurement can survive into JSON, where `allow_nan=False` aborts the report. `-Inf` also passes an upper-limit rule before serialization. An empty composite timing path returns zero delay, and `segments=None` raises `TypeError`. **Fix** Convert nonfinite measurements to `unverified` with `value=None` before threshold comparison, and require two valid segment IDs for a composite path.

9. **MED** `score.py:evaluate_run`, `compare_human.py:paired_human_deltas` — Missing and unreadable submissions omit the new score fields. Paired deltas then discard those attempts, so skipping a run can improve the reported mean. **Fix** Initialize the new fields before either early return and include every expected attempt in the paired calculation with the defined zero score for missing runs.

10. **MED** `tests/test_v15_fixes.py:V15Pillar2Tests` — The suite has meaningful controls, but it never calls `tiers`. The merged-antipad positive fixture uses the same closing operation as the implementation, and the negative fixtures do not isolate an unexplained lobe inside both the clearance envelope and the 1 mm cap. **Fix** Add an independently defined or KiCad-refilled antipad fixture, then exercise the reproduced cases through `measure_rule` and `tiers`, asserting rule status, strict pass, and gated score.

