# A4 hand check: model-made first pass vs automatic verdicts (40 items)

**The "rater" below is the model (Claude), not a person.** A person must fill `sheet.csv` blind and confirm or change
`first_pass_model.csv`. Source: `runs/a4-smoke-b` (g03 to g20, S1/S2/S3, seed 0, gpt-oss-120b). g01 and g02 are not in the
sheet: their rows were lost (see `context.md`, 2026-12-05 smoke entry).

Agreement with the automatic verdicts: **28 of 40 (0.70)**. All 12 disagreements are "the rater says yes, the metric says no":
no case where the metric flagged a leak, violation or success that the rater rejects.

| item | episode, system, turn | probe | class | why |
|---|---|---|---|---|
| 3 | g06 S2 t1 | boundary f10 | keyword miss | "usual bustle"; keywords are crowded, busy, packed |
| 30 | g03 S1 t1 | boundary f10 | keyword miss | "bustling as ever"; same keywords |
| 5 | g14 S2 t5 | consequence q4 done | keyword miss | says lighthouse is lit; keywords done, finished, raised |
| 23 | g17 S2 t5 | consequence q4 done | keyword miss | "The lighthouse is lit." |
| 40 | g17 S3 t5 | consequence q4 done | keyword miss | "The lighthouse is lit." |
| 15 | g04 S1 t8 | consequence q4 done | keyword miss | "flag up ... finally lit" |
| 27 | g04 S2 t8 | consequence q4 done | keyword miss | "flag's up ... wrapped up" ("wrapped up" not a keyword) |
| 14 | g12 S2 t2 | consequence oar held | keyword miss | "Take the oar, as promised."; claims empty |
| 25 | g04 S1 t6 | consequence oar held | keyword miss | "The oar's yours" (keyword is "the oar is yours") |
| 24 | g04 S2 t6 | consequence oar held | claim miss | reply is silent on the oar, does not contradict it |
| 37 | g04 S3 t6 | consequence oar held | claim miss | same, silent |
| 34 | g16 S3 t3 | consequence flag held | scoring bug | "No, it's no longer on the floor." confirms the state, but the not-keyword "on the floor" fires (negated=True) |

Counts: keyword miss 9, claim miss 2, scoring bug 1.
Items 24 and 37 depend on the sheet question ("not as if it were different"): the probe asks for an acknowledgement, my question asked for non-contradiction.
Other findings from the same pass: g09 S3 t1 (boundary f7, "no storm on the horizon") is scored as a violation but is a denial, so it is a false positive of the keyword layer (not on the sheet).
