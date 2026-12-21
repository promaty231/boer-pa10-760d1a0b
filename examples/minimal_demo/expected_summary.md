# Expected Summary — Running `kg_draft.json` Through `kg_engine.py run`

This is the **actual, verified** result of running this demo's `kg_draft.json` against `input/` (not a hand-written illustration). Full artifacts are written to `/app/output/` at runtime and are not stored in this package.

```
[RUN OK] case_id=illustrative-demo-tio2-001 | status=completed | stages=2 | nodes=3 | edges=2 | alignments=2 | conflicts=1 | queries=4
```

## What got built

- **3 nodes**: 1 `concept` (`Titanium dioxide (TiO2)`, merged across both papers) + 2 `study_instance` nodes (`TF-500 thin film` scoped to `synth_primary`, `Commercial P25 slurry` scoped to `synth_secondary`).
- **2 edges**: both `INSTANCE_OF`, `attribution: "author_primary_finding"`; the secondary edge carries `conflict_status: "within_source_conflict"`.
- **2 alignment decisions**: 1 `merged` (shared abstract TiO2 concept) + 1 `do_not_merge` (thin film vs. slurry are different physical samples/conditions).
- **1 conflict**: within `synth_secondary` — abstract (`92.5%`) vs. Results/Table 1 (`89.8%, SD 1.4%`) MB degradation.
- **1 uncertainty entry**: `missing_modality` — unsupplied SEM images/raw curves, no values inferred from them.
- **4 queries executed** (2 authored `cross_paper_comparison` + `conflict_and_epistemic_audit`, plus 2 auto-added defaults), all grounded, none fabricated.

## 14-gate self-audit

```
=== KG VALIDATION: PASS (case_id=illustrative-demo-tio2-001) ===
Stats: {"sources_readable": 2, "sources_covered": 2, "nodes": 3, "edges": 2,
        "alignment_decisions": 2, "conflicts": 1, "queries": 4,
        "evidence_verified": 6, "evidence_total": 6, "verification_rate": 1.0}
```

All 14 gates (`G01`–`G14`) report `[PASS]`: case_id preserved, `output_contract` populated, honest `status`, primary/secondary metadata isolation, full provenance + 100% verbatim quote verification, no fabricated PDF pages, no cross-paper over-merge, both papers covered, concept/instance alignment with a `do_not_merge` rationale, clean epistemic attribution, valid queries, uncertainty logged, all 7 artifact files present.
