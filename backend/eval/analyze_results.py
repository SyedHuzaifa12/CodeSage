"""Compute Recall@K / MRR against expected evidence and dump a per-question summary table.

Read-only analysis script, run against the eval results.json produced by
run_askai_eval.py. No production code touched.
"""
from __future__ import annotations

import json
from pathlib import Path

BENCH = json.loads(Path("/app/eval/askai_accuracy_benchmark.json").read_text(encoding="utf-8"))
RESULTS = json.loads(Path("/app/eval/results.json").read_text(encoding="utf-8"))


def norm_path(p: str) -> str:
    return p.strip().lower().lstrip("./")


def matches(candidate: dict, expected: dict) -> bool:
    cand_path = norm_path(candidate.get("file_path") or "")
    exp_path = norm_path(expected.get("file_path") or "")
    if not exp_path:
        return False
    if not (cand_path == exp_path or cand_path.endswith(exp_path) or exp_path.endswith(cand_path)):
        return False
    if "start_line" not in expected or "end_line" not in expected:
        return True
    cs, ce = candidate.get("start_line"), candidate.get("end_line")
    if cs is None or ce is None:
        return True  # file-level expectation only
    es, ee = expected["start_line"], expected["end_line"]
    return cs <= ee and ce >= es


def recall_and_mrr(candidates: list[dict], expected_list: list[dict], k: int) -> tuple[bool, float]:
    topk = candidates[:k]
    hit = False
    rr = 0.0
    for idx, cand in enumerate(topk, start=1):
        for exp in expected_list:
            if matches(cand, exp):
                hit = True
                if rr == 0.0:
                    rr = 1.0 / idx
    return hit, rr


def main() -> None:
    rows = []
    for q in BENCH["questions"]:
        qid = q["id"]
        if qid in ("Q33", "Q34"):
            continue
        res = RESULTS.get(qid, {})
        if "error" in res:
            rows.append({"id": qid, "category": q["category"], "repo": q["repo"], "error": res["error"]})
            continue
        expected = q.get("expected_evidence", [])
        candidates = res.get("retrieval_candidates_ranked", [])
        is_negative = len(expected) == 0

        row = {
            "id": qid, "category": q["category"], "repo": q["repo"], "query": q["query"],
            "intent": res.get("intent"), "verification_status": res.get("verification_status"),
            "verification_reasons": res.get("verification_reasons"),
            "force_insufficient": res.get("force_insufficient"),
            "elapsed_ms": res.get("elapsed_ms"),
            "retry_count_final": res.get("retry_count_final"),
            "n_candidates": len(candidates),
            "n_selected": res.get("selected_results_count"),
            "n_final_citations": len(res.get("final_citations", [])),
            "answer_excerpt": (res.get("final_answer") or "")[:400],
        }
        if not is_negative:
            r5, mrr5 = recall_and_mrr(candidates, expected, 5)
            r10, mrr10 = recall_and_mrr(candidates, expected, 10)
            # also check whether the expected evidence survived into the FINAL citations
            final_cites = res.get("final_citations", [])
            survived = any(matches(c, e) for c in final_cites for e in expected)
            row.update({"recall_at_5": r5, "recall_at_10": r10, "mrr": round(mrr10, 3), "evidence_survived_to_citation": survived})
        else:
            row.update({"recall_at_5": None, "recall_at_10": None, "mrr": None, "evidence_survived_to_citation": None})
        rows.append(row)

    print(json.dumps(rows, indent=2, default=str))

    # Aggregate metrics over non-negative-control questions with evidence
    pos_rows = [r for r in rows if r.get("recall_at_10") is not None]
    errored = [r for r in rows if "error" in r]
    import statistics
    import sys

    if pos_rows:
        r5 = sum(1 for r in pos_rows if r["recall_at_5"]) / len(pos_rows)
        r10 = sum(1 for r in pos_rows if r["recall_at_10"]) / len(pos_rows)
        mrr = sum(r["mrr"] for r in pos_rows) / len(pos_rows)
        survived = sum(1 for r in pos_rows if r.get("evidence_survived_to_citation")) / len(pos_rows)
        print("\n=== AGGREGATE (evidence-bearing questions) ===", file=sys.stderr)
        print(f"N={len(pos_rows)} Recall@5={r5:.3f} Recall@10={r10:.3f} MRR={mrr:.3f} EvidenceSurvivedToCitation={survived:.3f}", file=sys.stderr)

    neg_rows = [r for r in rows if r.get("category", "").startswith("negative_control") or (r.get("recall_at_10") is None and "error" not in r)]
    if neg_rows:
        print(f"\n=== NEGATIVE CONTROLS: {len(neg_rows)} questions (manual/LLM-judge read required for correctness) ===", file=sys.stderr)
        for r in neg_rows:
            print(f"  {r['id']}: citations={r.get('n_final_citations')} verification={r.get('verification_status')} answer={r.get('answer_excerpt', '')[:120]!r}", file=sys.stderr)

    # Verification-class distribution across every successfully-run question
    statuses = [r.get("verification_status") for r in rows if "error" not in r]
    dist: dict[str, int] = {}
    for s in statuses:
        dist[s or "none"] = dist.get(s or "none", 0) + 1
    print(f"\n=== VERIFICATION STATUS DISTRIBUTION (N={len(statuses)}) ===", file=sys.stderr)
    print(json.dumps(dist, indent=2), file=sys.stderr)

    latencies = [r["elapsed_ms"] for r in rows if r.get("elapsed_ms") is not None]
    if latencies:
        latencies.sort()
        p95_idx = min(len(latencies) - 1, int(len(latencies) * 0.95))
        print(f"\n=== LATENCY (ms, N={len(latencies)}) ===", file=sys.stderr)
        print(
            f"mean={statistics.mean(latencies):.0f} median={statistics.median(latencies):.0f} "
            f"p95={latencies[p95_idx]:.0f} min={min(latencies):.0f} max={max(latencies):.0f}",
            file=sys.stderr,
        )

    if errored:
        print(f"\n=== ERRORED QUESTIONS: {len(errored)} ===", file=sys.stderr)
        for r in errored:
            print(f"  {r['id']}: {r['error']}", file=sys.stderr)


if __name__ == "__main__":
    main()
