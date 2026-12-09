# Item 11 step 4: the H07 addendum read-out (plan, written before the read)

Coordinator, 11-16 ~08:2x PT, on the director's ruling (~08:2x). Times in this file are estimates: no clock was read, since no program may start before the PC is handed back. The commit time records when it was frozen. The read runs only after the director hands the PC back (after pcb-place's (b) and (c)). Until then no program is started for it, not even git: this plan and the two scripts were written with file tools only, and are committed together, before the read runs.

## What is read
- **Runs.** The 12 H07 runs of step 4, `runs\m6\s4\H07_s<k>_<arm>` (seeds 0–3 × off / group / claim), plus the two reruns `H07_s1_off_r2` and `H07_s1_group_r2`.
  - s0 (3 runs) and s1 off / group ran on 11-15. s1 claim, s2, s3 and the two reruns ran on 11-16, 07:50:31–08:16:51, all rc 0 and alone (CAMPAIGN.md 11-16 08:18; runs\h07_s4_1116\h1).
- **Together with** step 4's H20, H21 and H22 runs, which are already read: judge 1305052, `runs\m6\s4\room_band_h20_h22.txt` / `.json`, results\M6\ITEM11_READOUT.md "Step 4".

## The lines (v1, as written for step 4; not acceptance rules v2 §7)
Quoted from design\ITEM11_DECISION.md step 4:
- **Go:** "one more complete group clean on 2 boards, none lost, and nets under the hard minimum up on no board."
- **Kill:** "no group gained. The claim arm stays only if it beats `group`."

How they are read, fixed in 79ff223 before the runs (ITEM11_READOUT.md, step 4):
- "Clean on 2 boards" means summed over the 4 seeds, at least off + 1.
- "Lost" and "gained" are counted per (board, seed, group).
- Every line is read on the best round, for each of the three counts (clean by eval, by KiCad, by KiCad on members).
- The code is m6_room_band.py's `lines()`.
- This read gives a verdict on two of the three counts only: eval and KiCad on members. The full-KiCad count is computed and listed as a number, not read (see "The conclusion's form").

## What H07 could change, written before the H07 runs (ITEM11_READOUT.md, "What H07 can still change in step 4")
- GO: nothing. H20's rise breaks "nets under the hard minimum up on no board", whatever H07 shows.
- KILL by eval and by KiCad on members: nothing. A group is already gained (H21 s2 mem00_lane), and gains only add.
- (Its third bullet, on the full-KiCad count, is not used: the full-KiCad count is not read; see "The conclusion's form", point 2, and ITEM11_NEXT_FABLE.md:152.)
- The claim arm: open. It stays only if its total clean groups exceed group's.

## The reruns
Rule of 11-15 (ITEM11_READOUT.md, addendum): both copies are reported; if they differ, the r2 copy counts. So the read is done twice:
- **Read A:** the runs as they stand.
- **Read B:** with H07_s1_off and H07_s1_group replaced by their _r2 copies.

The script also compares the two pairs' read-out states directly.

## Code, frozen
- **M6's read-out scripts,** from the frozen step-4 tree `runs\m6\s4\code\tools\m6_item11`, unchanged: m6_room_band.py, m6_h07_limits.py, m6_fail_reasons.py. Their router\py imports (groups_first, pcbr_io) come from that same tree, the code the runs used.
  - The run record gives each one's sha256, and the judge repo copy's.
- **tools\m6_h07\h07_readout.py** (this commit). It imports m6_room_band from the frozen tree and does four things:
  1. recomputes the stored H20–H22 read and checks it is equal;
  2. compares the reruns with their originals;
  3. runs reads A and B over the 4 boards;
  4. gives the verdict (GO / KILL / BETWEEN) on the eval and KiCad-on-members counts, for H20–H22 alone and with H07. For the full-KiCad count it lists the clean totals only, with no verdict.
- **tools\m6_h07\run_readout.ps1** (this commit). It runs the four steps one at a time, after a quiet-PC and memory check, and writes RUNARGS.txt. Output goes to runs\h07_s4_1116\ro1\; M6's full read goes to `runs\m6\s4\room_band.json`, a new file.
- **Any change after the first run** goes in its own commit marked "changed after seeing the results". Both versions are then reported.
- **Overlap (director 11-16 ~10:05, at the PC hand-back).** pcb-place's review may read JSON for a few seconds in one Python at the same time; neither side has a time limit. run_readout.ps1 therefore logs a python process outside the read as an overlap and goes on. Any other heavy process (pcbr, KiCad, cargo, rustc, java) stops it. The memory gate is unchanged: start at free >= 4 GB and headroom >= 6 GB; no new step under 2 / 3 GB.

## The conclusion's form (director, second ruling of 11-16 ~08:3x; it replaces the first)
Rev 3 (design\ITEM11_NEXT_FABLE.md, 11-15 17:30 PT) was approved by the user, and its "What not to do" table comes first. The read-out follows it, not the director's first wording.

1. **The sentence:** 「H07 让第 4 步的结论从 X 移到 Y / 不移动」.
   - X and Y are set by the eval and KiCad-on-members counts only.
   - X is step 4 as read on H20–H22: BETWEEN on both counts (go false, kill false: ITEM11_READOUT.md step 4; room_band_h20_h22.txt LINE group_best_eval, group_best_kicad_members). Y is the same reading with H07.
   - If the two counts, or reads A and B, disagree, each is given.
2. **The full-KiCad count** is computed and listed as a number beside the sentence. Right beside it, quoted as written, comes line 152 of ITEM11_NEXT_FABLE.md and its reason:
   - the line: "Reading the full-KiCad count in this test, or step 4 as 'KILL by KiCad'";
   - its reason: "48 of 60 groups cannot pass it. The count is H22's empty group in every arm: 4 → 4".
   - So this count is not read. The read-out does not write "KILL by KiCad", and does not say which band it moved to.
3. **What this addendum decides: nothing.**
   - Line 140 of ITEM11_NEXT_FABLE.md: "**H07's step-4 addendum** gates nothing here. Step 1's runs go ahead of it in the queue."
   - So the addendum is a record only. It sets no follow-up, and needs no 「原文未定」 hand-over.
   - Item 11 is closed under rev 3's (b) (ITEM11_DECISION.md, director's ruling of 11-16 ~00:25). The addendum does not change that.
4. **The claim arm,** as step 4's text has it: "The claim arm stays only if it beats `group`." It stays only if its clean total beats group's, on each count.
   - Line 149 of ITEM11_NEXT_FABLE.md, quoted beside it: it lists "Room by group, the claim rule, more band rounds" under "What not to do", for the reason "Step 4: one group gained of 36, already at round 0; …; claim equals group (6 / 4 / 2)".

Step 4's lines themselves (ITEM11_DECISION.md:48-55, quoted above) say nothing about what follows GO, KILL or between. With point 3, nothing follows from this read.

## After the read
1. The coordinator writes the addendum under "Addendum: step 4 on H07" in results\M6\ITEM11_READOUT.md, in its own commit.
2. A fresh Opus xhigh independent check follows, using only file-reading tools. It starts no program at all, not even echo (director 11-16 ~08:01).
3. Then the director.

## What the coordinator saw of the H07 results before this plan (disclosed; goes into the addendum as written, director 11-16 ~08:3x)
While checking the runs on 11-16, 07:58–08:18:
- every job's rc (0), wall time, and overlap (ALONE);
- that every routes file has backstop 0, and the largest seconds_work per run;
- best_round in rounds.json for H07_s1_claim (1) and H07_s2_off / group / claim (0);
- rounds.json's round0 / rounds fields for H07_s2_group and H07_s2_claim (41 bands against 1; round 0 under 1, short 1.395 mm on MEM_B.CS0, open 16);
- the first 4 GROUPSTAGE lines of groupstage.txt in H07_s2_group and H07_s2_claim (mem00–mem03_lane, clean=0 at the groups-first stage, before S4);
- that the reruns' routes equal the originals' apart from timing STAT lines.

No eval or KiCad clean count of any H07 run was read.
