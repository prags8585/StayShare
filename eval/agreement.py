"""Human agreement ceiling + adjudication sheet (PDF 7.3.1 step 2).

    python eval/agreement.py labeler_B labeler_C

Prints, per request and overall: overlap of the two top-10s (precision@10 of one labeler against the other) and
whether the top picks agree. Writes eval/labels/disagreements.json listing every request where they differ, for the
adjudicator (D) to resolve into eval/labels/adjudicated.json. The mean overlap is the "human label agreement ceiling"
row of the benchmark table: no system should be expected to agree with the labels more than two people do.
"""

from __future__ import annotations

import json
import statistics
import sys

from _common import LABELS, load_labels


def main(a_name: str, b_name: str) -> None:
    a, b = load_labels(a_name), load_labels(b_name)
    common = sorted(set(a) & set(b))
    if not common:
        sys.exit("no request labeled by both")
    rows, sheet = [], {}
    for rid in common:
        overlap = len(set(a[rid][:10]) & set(b[rid][:10])) / 10
        top = a[rid][0] == b[rid][0]
        rows.append((rid, overlap, top))
        if overlap < 1 or not top:
            sheet[rid] = {"only_" + a_name: sorted(set(a[rid]) - set(b[rid])),
                          "only_" + b_name: sorted(set(b[rid]) - set(a[rid])),
                          "both": [x for x in a[rid] if x in b[rid]], "top_picks": [a[rid][0], b[rid][0]]}
    for rid, ov, top in rows:
        print(f"{rid}  overlap@10 {ov:.1f}  top pick {'same' if top else 'DIFFERENT'}")
    ceiling = statistics.fmean(r[1] for r in rows)
    top_agree = sum(r[2] for r in rows) / len(rows)
    print(f"\n{len(rows)} requests: human agreement ceiling (mean overlap@10) = {ceiling:.3f}; "
          f"top-pick agreement = {top_agree:.0%}; {len(sheet)} need adjudication")
    (LABELS / "disagreements.json").write_text(json.dumps(sheet, indent=1))
    (LABELS / "agreement.json").write_text(json.dumps({"labelers": [a_name, b_name], "requests": len(rows),
                                                       "ceiling_precision_at_10": round(ceiling, 4),
                                                       "top_pick_agreement": round(top_agree, 4)}, indent=1))


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) >= 3 else ("labeler_B", "labeler_C")))
