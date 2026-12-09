# T2R read-out: frozen at d9589f6 (director 11-16 ~03:56)

## Why it is frozen
G saw T2R's v7 numbers before any read-out was built. Between about 10:41Z and 10:55Z, small ssh reads of the run's own p5_credit files gave v7's own line for PW-679 (a) and PW-M (a). Those numbers were logged in results/BOX_STATE.md (d590027). They are unchecked, and are not reported until the independent check.

## Rule
- **The frozen version.** The read-out scripts are t2r_ro.py, t2r_ro.sh and t2r_pack.sh, frozen as they are at judge **d9589f6** (00:06:50 PT, before the run ended).
- **No further changes.**
- **If a change can't be avoided** (a bug fix, say):
  - It goes in a separate commit whose message says "changed after seeing the v7 numbers".
  - The independent checker computes the read-out with both versions, and both results are reported.
- **The read-out's notes say** that G saw the v7 numbers first, and give the times above.

## A change that already exists after d9589f6
- **What changed.** d590027 (03:52:38 PT) changed t2r_ro.py's flags step:
  - `nz()`: a STAT flag of "0.0" or 0.0 now counts as not set, where before only absent or "0" did;
  - `backstop` given as a single value is now read as a list.
- **When.** It was committed together with the v7 numbers, and the order of the edit and the reads is not recorded. It therefore counts as "changed after seeing the v7 numbers".
- **How it is used.** The read-out runs the flags step with d9589f6's t2r_ro.py as the frozen version, and with d590027's as the second version. The checker computes both. If the two flag lists differ, both are reported, with the boards where they differ.
- t2r_ro.sh and t2r_pack.sh are unchanged since d9589f6.
- **Added 11-16 ~04:05 PT, from G and checked by the coordinator.** On the PC, t2r_ro.py was last written at 07:07:13Z. That is 23 s after the d9589f6 commit (07:06:50Z), before T2R ended (10:40:14Z), and before G's reads of T2R_CREDIT (~10:52–10:53Z, link_probes_1116.txt). So by the file's mtime, the d590027 edit was made before the numbers were seen, and only its commit came after.
  - An mtime is evidence, not proof.
  - The rule above stays as it is: d9589f6 is the frozen version, and both versions are computed and reported.

## Still blocked
The read-out can't run yet, for two reasons:
- The upload of these scripts to the box was refused by a permission check; that decision is the user's.
- ssh reads above about 1 KB stall.
See CAMPAIGN.md 11-16 03:53.

Update 11-16 07:05 PT (coordinator): the read stall looks gone. The hourly 1500 B reads passed at 11:03:30Z, 12:03:49Z and 13:03:59Z, every marker read from 11:13:40Z to 13:54:08Z returned exit 0 (link_probes_1116.txt, 8b0e1ef), and the 1.65 GB raw backup came over by scp (53d6dfc). Nothing above 1501 B was tested with a plain ssh read. The refused upload is still the user's call.

## How it ran, and the interruption (coordinator, 11-16, after the read-out)
- **The upload.** The user released it in the coordinator's session ("可以，上传并跑", 11-16 ~10:1x PT). G uploaded the frozen scripts (t2r_ro.py, t2r_ro.sh and t2r_pack.sh at d9589f6), t2r_ro.py at d590027 as the second version, and the helper t2r_ro_run.sh at 449429f. They went as one tar over scp; the git blob ids and the sha256 on both sides matched.
- **The interruption.**
  - The ssh call that launched the full read-out (17:19:10Z) printed "launched" and then reset (exit 255).
  - A few minutes later, at 17:23Z, a network outage (API error ENOTFOUND) stopped both G's run and the coordinator's.
  - The user asked for a retry. G resumed, read the box without relaunching anything, and found that the full read-out had run to its end: 17:19:11–17:19:20Z, rc 0.
  - Nothing was rerun, relaunched, deleted or killed because of the interruption. Every step had finished once: probe, upload, ptest2 dry run, read-out, t2r_pack.sh (17:54Z), pull. The pull came in pieces, and each piece's sha256 matches MANIFEST.sha256 and WHOLE.sha256.
- **The helper** (449429f) was added after G had seen the v7 numbers. It changes no read-out logic. It adds a quiet check, a RUNARGS record per launch, the second flags version, and the cmp of the two versions (IDENTICAL).
- **Status.** Unchecked, and held. The pooled line's FAIL is recorded as the script printed it, beside the note "疑点待复核：v2 可能判的是基线铜" (open point for the check: the v2 copy may have judged base copper). The independent check is running (results\T2R_CHECK_1116\).
  - Until the director rules: no "corrected" numbers, no rejudging, no script change.
  - The v7 own-line GO is an unchecked number and is not reported outward.
## R1 kept on file, not a verdict (director; ledger 11-16 11:23)
- **R1:** the read-out as run (t2r_9c73490_full_ro, pulled to runs\box\t2r_9c73490_full_ro_pull_1116\). It is kept on file as it is, marked **"测量 bug：v2 判的是基线铜"** (measurement bug: the v2 copy judged the base copper).
- **It is not a verdict.** Its v2 W 0 / L 0 comes from both arms judging the same base copper, so it says nothing about BAND2 and is not used as evidence either way. The independent check behind this is results\T2R_CHECK_1116\T2R_CHECK.md (57dec57).
- **The director chose R4.** The v2 copy is judged again on the copper the run kept, as the design fixed before the run says: ledger 11-15 22:12 and 22:14, "v2 只重签保留下来的铜".
  - One change in rejudge_l0.py: which copper is read. It gets its own commit, marked as changed after seeing the v7 numbers and the v2 FAIL.
  - Two built-in controls.
  - It runs on the box after G's A and B.
  - Then a fresh independent check. Both R1 and R4 are reported.
- **Not used:** R3 and R5. R2 holds only until R4's result.
## R4: how its read-out is to be read (coordinator, 11-16; director's rulings of ~12:15 and ~12:2x)
- **Title.** The frozen t2r_ro.py writes R1's default title and pooled-line label. In R4's report those are R4's: "v2, pooled line only; R4: the kept copper (bug fix, director 11-16)". The label is in R4's NOTES.txt and its marker, and this note is the record.
- **Carried from this file's rule:** G saw the v7 numbers first. The change to rejudge_l0.py was made after the v7 numbers and the v2 FAIL had been seen (c117e82's message).
  - R4's NOTES leaves this sentence out (T2R_R4_CHECK). The director ruled on 11-16 that this note is the record: "NOTES 漏了，以这里为准". The NOTES file itself is not changed.
- **Project file** (corrected 11-16 from results\EXCL_ASYM_CHECK\EXCL_ASYM_CHECK.md, 2f2812d, tier (i)):
  - **The DRC.** Every row is DRC'd under `out.kicad_pro`, a byte copy of the original project file (signoff.py:393 in 9c73490). This holds for the v2 copy (R1 and R4 alike), the in-run v7, the human reference, base boards and generator-kept boards.
  - **Apply and refill.** The stripped `bare.kicad_pro` is loaded only for apply-and-refill. Base boards load it there. Generator-kept boards load the original, because `_seed_candidate` (pipeline.py:1128) does not copy `bare.kicad_pro`, so signoff.py:385-386 copies the original's.
  - **The exclusions.** All 679 PW originals have `drc_exclusions: []`. The judge also counts excluded violations like any other (evaluate.py:44-55 ignores the `excluded` flag).
  - **What the earlier text got wrong.** It said that the v2 copy uses `bare.kicad_pro` and that the v7 sign-off uses the original. That is true only of the apply-and-refill step.
  - **The wrapper's NOTES is left as run.** It still carries the earlier wording (t2r_r4.sh:173-174), because its sha256 was checked on the box before the run. This note is the record of the correction.
- **v7's own line** (PW-679 (a) W 10 L 0).
  - Both of its marks were lifted by the director on 11-16:
    - "未复核" (not checked) → "T2R_R4_CHECK 98e4092：0 处不符";
    - "排除项不对称未核" → "EXCL_ASYM_CHECK 2f2812d：第 (i) 档，无影响".
  - It is not cited outward.
  - The check's one open point is the sha256 of the kept files R4 read against `cand/<gen>/`. It was open because boards\ and cand\ were not on the PC. They are being pulled (director, 11-16), and the 395 kept_board.pcbr boards are then checked.
- **BAND2 is not flipped yet** (director, 11-16). X15, X1 and X2 of the judge-freeze list may change the (a) / (b) counts, so the flip waits. The order:
  1. The judging text is finalised and frozen.
  2. T2R's counts are checked under the final text. If the reading used is the final one, the result is written as "unchanged". If not, the counts are redone under the final text and both versions are reported.
  3. Two blind Fables review the flip under §6, τ0 15 → 10 included.
  4. The user says yes.
  - The vs-human numbers are still not final (director 11-16): X1, X2 and X15 of results\JUDGE_FREEZE_LIST\JUDGE_FILES.md may touch them. They become final only after the fourth pair of Fables has merged a final text and these numbers have been checked under it.
- **The pre-run check of the kit** (results\T2R_R4_KIT_CHECK\T2R_R4_KIT_CHECK.md): 3 PASS and 3 PARTLY; nothing had to change before the run.
  - fab_floor and judge_x errors on generator-kept boards enter W / L under the frozen error rule.
  - The fixture's three weak points are recorded there:
    - fixture A's control 1 compares a file with itself;
    - the 0561 line reads R1's v7;
    - fixture C's sign-off is a stub.