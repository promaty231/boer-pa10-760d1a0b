---
name: literature-knowledge-graph
description: Build, incrementally update, verify, and query evidence-grounded scientific knowledge graphs from research papers (JATS JSON/XML, PDF, Markdown, TXT). Enforces two-tier concept vs. study_instance alignment, 4-tier verbatim source/paragraph provenance snapping, primary/secondary metadata isolation, epistemic attribution, conflict auditing, XML formula verification, and deterministic graph querying. Use when asked to extract entities/relations from literature, align aliases/homonyms across papers, bind claims to exact citations/paragraphs, incrementally update a KG, or answer grounded graph queries.
---

# Literature Knowledge Graph Construction Skill (v2)

Turn 1+ research papers into a **verifiable, queryable, incrementally staged knowledge graph** under `/app/output/`, binding every substantial node and edge to its real `source_id`, `paragraph_id` (or real PDF page), and verbatim quote.

> **Paths**: Skill = `/skills/weekly-skill` · Inputs = `/input` · Scratch = `/app/work` · Deliverables = `/app/output/` (`result.json` + 6 artifacts).  
> **Runtime**: **Python 3.8+ stdlib only** (`python3 -B`, zero pip installs).

---

## Fast 3-Step Workflow (Typical: 4–7 Turns)

> **Early deliverable rule**: Write a valid `/app/output/result.json` on your first extraction pass, then refine only for real `[FAIL]` items from `validate_submission.py`. Never stall chasing cosmetic warnings.

### Step 1 — Intake, Contract Inspection & Bounded Reading (Turns 1–3)

```bash
SKILL_DIR="/skills/weekly-skill"
python3 -B "$SKILL_DIR/scripts/inspect_case.py" inspect --input-dir /input --work-dir /app/work
```

Parses `case.json` (`output_contract`), `corpus-manifest.json`, `primary-material.json`, `secondary-material.json`, aggregated `material.json` (blocks/tables/nested dicts), JATS `.xml`, `.pdf`, `.md`, `.txt`; isolates primary metadata; deduplicates multi-format copies; writes `/app/work/corpus_index.json`, `/app/work/case_brief.md` (with section TOC), and `/app/work/result_skeleton.json`.

Read `/input/task.md` and each independent paper in bounded chunks:

```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" read --index /app/work/corpus_index.json --source <source_id> --start 0 --limit 60
```

If formulas/subscripts/tables are linearized AND a publisher XML exists (e.g., `secondary-publisher.xml`), verify exact notation first:

```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" xml-check --xml /input/secondary-publisher.xml --search "<term>" --tables
```

### Step 2 — Write ONE `/app/work/kg_draft.json` & Run `kg_engine.py run` (Turns 4–5)

Author **one unified JSON file** covering all independent papers, alignment decisions (`merged` + `do_not_merge`), conflicts, uncertainties, and **>= 4 grounded queries** (including every query requested in `task.md`/`case.json`).

```bash
python3 -B "$SKILL_DIR/scripts/kg_engine.py" run \
  --index /app/work/corpus_index.json \
  --draft /app/work/kg_draft.json \
  --output-dir /app/output
```

`kg_engine.py run` automatically (never crashing on minor formatting drift!):
- **Auto-stages `v1 -> v2`**: Primary paper builds `v1` (`E001`..); secondary paper(s) incrementally integrate into `v2` preserving all `v1` IDs, merging shared `concept` nodes, blocking cross-paper `study_instance` over-merges, and logging `change_log`.
- **Forgives common aliases**: `id`/`node_id`, `name`/`label`/`canonical_name`, `type`/`entity_type`, `source`/`head`/`from`, `target`/`tail`/`to`, `relation`/`predicate`/`relation_type`, `quotes`/`evidence`, `entities`/`nodes`, `relations`/`edges`, symbolic IDs (remapped across edges/alignments/conflicts/queries!), and flattened query params.
- **4-tier quote grounding & snap**: Exact match -> Unicode/dash/micro/ligature/dehyphenation normalized match **snapped to exact verbatim substring & `char_span`** -> unique same-paper `paragraph_id` repair -> ellipsis-split span snap. Truly unmatched quotes warn with `closest_match_hint` **without blocking `result.json`**.
- **Populates `output_contract`**: Preserves exact `case_id`, auto-maps required keys (put unknown custom keys in `"contract_overrides"`), and keeps `status: "completed"` unless a declared paper is actually missing/unreadable (`"partial"`).
- **Exports all 7 files** to `/app/output/`: `result.json`, `knowledge_graph.json`, `knowledge_graph.graphml`, `knowledge_graph.mmd`, `alignment_audit.json`, `query_results.json`, and judge-ready `report.md` (quotes, conditions, alignment tables, embedded Mermaid).

### Step 3 — 14-Gate Self-Audit & Targeted Fix (Turn 6+)

```bash
python3 -B "$SKILL_DIR/scripts/validate_submission.py" \
  --index /app/work/corpus_index.json \
  --output-dir /app/output \
  --report-out /app/work/validation_report.json
```

If any gate (`G01`–`G14`) reports `[FAIL]` (e.g., genuine quote mismatch, missing custom `output_contract` key, uncovered source, or metadata leak), fix `/app/work/kg_draft.json`, re-run `kg_engine.py run`, and re-validate.

---

## Core Revision-2 Rules (Non-Negotiable)

1. **Read real files first**: Never infer metadata, formulas, numbers, or facts from filenames, labels, or memory.
2. **Primary metadata isolation**: Root `doi`/`title`/`authors` in `case.json`/`material.json` belong **only to the primary paper**. Never copy them to `secondary-material.json`. Pull secondary metadata from `corpus-manifest.json`, `secondary-material.json`, or `<article-meta>` in `secondary-publisher.xml`.
3. **Multi-format != cross-paper**: Same paper across `.json`/`.md`/`.xml` (or aggregated `material.json` + individual files) is **ONE `source_id`**. `cross_paper: true` requires >= 2 independent papers.
4. **Two-tier `concept` vs. `study_instance` alignment**:
   - `concept`: Abstract method family, metric, material class, or task. Merge across papers **only** with `decision: "merged"` rationale + dual-source evidence.
   - `study_instance`: Paper-scoped physical sample, model instance, cohort/dataset, setup, or quantitative finding (`scoped_source_id`, `cross_paper: false`). **Never merge across papers** even if terms match! Link via `INSTANCE_OF` and log `decision: "do_not_merge"`. Never blend conditions or numbers across papers.
5. **Locator honesty**: When `has_pdf: false` (JATS JSON/XML without PDF), cite JATS `paragraph_id` with `pdf_page: null`. **Never fabricate PDF page numbers.**
6. **Epistemic & conflict hygiene**: Separate `author_primary_finding`, `cited_prior_work` (`evidence_strength: "cited_secondary"`), and `hypothesis_or_speculation` (`"hedged_or_speculative"`). Never treat co-occurrence or review citations as direct proof. Preserve `within_source_conflict`, `cross_source_conflict`, and `condition_dependent_difference`.
7. **Linearized math & missing modalities**: Verify flattened symbols with `xml-check` and record `xml_verified_formula`. Do **not** infer values from unprovided image pixels, plots, supplements, or raw data; log under `uncertainty` (`missing_modality`).

---

## Inline Ontology

| Field | Canonical Values |
|---|---|
| `entity_type` | `Researcher` · `Material` · `Method` · `Task` · `Metric` · `Conclusion` · `Dataset` · `Condition` · `Instrument` · `Phenomenon` |
| `scope_level` | `concept` (mergeable abstract) · `study_instance` (paper-scoped, NEVER cross-paper merged) |
| `epistemic_role` | `author_primary` · `cited_secondary` · `shared_background` |
| `relation_type` | `USES` · `APPLIES_TO` · `EVALUATED_BY` · `COMPARES_WITH` · `OUTPERFORMS` *(fill `conditions`!)* · `SUPPORTS` · `CONTRADICTS` · `CAUSES_OR_AFFECTS` · `HAS_CONCLUSION` · `AUTHORED_BY` · `INSTANCE_OF` · `CONDITIONAL_ON` · `ASSOCIATED_WITH` · `UNRESOLVED_RELATION` |
| `attribution` | `author_primary_finding` · `cited_prior_work` · `hypothesis_or_speculation` · `methodological_assumption` · `background_definition` |
| `evidence_strength` | `direct_experimental` · `quantitative_comparison` · `direct_methodological` · `cited_secondary` · `hedged_or_speculative` · `insufficient` |
| `conflict_status` | `consistent` · `within_source_conflict` · `cross_source_conflict` · `condition_dependent_difference` · `unreported` |
| `query_type` | `entity_neighborhood` · `path_finding` · `cross_paper_comparison` · `conflict_and_epistemic_audit` · `filter_edges` · `boundary_check` |

---

## Compact Inline `kg_draft.json` Example (Synthetic Template)

Replace placeholders with real entities, `source_id`/`paragraph_id`, and **verbatim substrings copied from `inspect_case.py read`** (~25–220 chars), covering ALL independent readable papers:

```json
{
  "nodes": [
    {"id": "mat_c", "canonical_name": "Titanium dioxide (TiO2)", "type": "Material", "scope_level": "concept",
     "aliases": [{"text": "TiO2", "source_id": "primary", "form_type": "abbreviation"}],
     "evidence": [{"source_id": "primary", "paragraph_id": "p1-abs-1", "quote": "verbatim quote from paper 1"},
                  {"source_id": "secondary", "paragraph_id": "p2-abs-1", "quote": "verbatim quote from paper 2", "xml_verified_formula": "TiO_{2}"}]},
    {"id": "s_p1", "canonical_name": "TF-500 thin film (primary)", "type": "Material", "scope_level": "study_instance", "scoped_source_id": "primary",
     "attributes": {"substrate": "quartz", "value": "84.2%"},
     "evidence": [{"source_id": "primary", "paragraph_id": "p1-res-1", "quote": "verbatim quote"}]},
    {"id": "s_p2", "canonical_name": "Commercial P25 slurry (secondary)", "type": "Material", "scope_level": "study_instance", "scoped_source_id": "secondary",
     "attributes": {"abstract_val": "92.5%", "table1_mean": "89.8%"},
     "evidence": [{"source_id": "secondary", "paragraph_id": "p2-abs-1", "quote": "verbatim quote", "xml_verified_formula": "10^{-4} mol L^{-1}"}]}
  ],
  "edges": [
    {"source": "s_p1", "target": "mat_c", "relation": "INSTANCE_OF", "attribution": "author_primary_finding", "evidence_strength": "direct_methodological",
     "conditions": {"substrate": "quartz", "annealing": "500 C"}, "evidence": [{"source_id": "primary", "paragraph_id": "p1-abs-1", "quote": "verbatim quote"}]},
    {"source": "s_p2", "target": "mat_c", "relation": "INSTANCE_OF", "attribution": "author_primary_finding", "evidence_strength": "direct_methodological",
     "conflict_status": "within_source_conflict", "conditions": {"abstract_val": "92.5%", "table1": "89.8% (SD 1.4%)"},
     "evidence": [{"source_id": "secondary", "paragraph_id": "p2-res-1", "quote": "verbatim quote"}]},
    {"source": "s_p1", "target": "s_p2", "relation": "UNRESOLVED_RELATION", "attribution": "hypothesis_or_speculation", "evidence_strength": "insufficient",
     "conflict_status": "condition_dependent_difference", "conditions": {"note": "Conditions differ; direct superiority not tested"},
     "evidence": [{"source_id": "primary", "paragraph_id": "p1-res-1", "quote": "verbatim quote"}]}
  ],
  "alignment_decisions": [
    {"decision": "merged", "category": "same_abstract_concept", "canonical_node_id": "mat_c",
     "candidate_mentions": [{"surface_form": "titanium dioxide", "source_id": "primary"}, {"surface_form": "TiO2", "source_id": "secondary"}],
     "rationale": "Same abstract compound class; concrete samples stay separate.",
     "evidence": [{"source_id": "primary", "paragraph_id": "p1-abs-1", "quote": "verbatim quote"}]},
    {"decision": "do_not_merge", "category": "different_physical_sample_or_instance", "kept_separate_node_ids": ["s_p1", "s_p2"],
     "candidate_mentions": [{"surface_form": "TF-500 film", "source_id": "primary"}, {"surface_form": "P25 slurry", "source_id": "secondary"}],
     "rationale": "Shared term does not imply same physical sample, dataset, or conditions.",
     "evidence": [{"source_id": "primary", "paragraph_id": "p1-res-1", "quote": "verbatim quote"}]}
  ],
  "conflicts": [
    {"conflict_type": "within_source_conflict", "involved_node_ids": ["s_p2"], "source_ids": ["secondary"],
     "summary": "Abstract 92.5% vs Table 1 89.8% (SD 1.4%).", "disposition": "Preserved both values with exact paragraph IDs.",
     "evidence": [{"source_id": "secondary", "paragraph_id": "p2-res-1", "quote": "verbatim quote"}]}
  ],
  "uncertainty": [{"category": "missing_modality", "source_ids": ["secondary"], "description": "Figure pixels/supplements not provided; no values inferred."}],
  "queries": [
    {"query_id": "Q01", "question": "Compare papers on mat_c without blending values.", "query_type": "cross_paper_comparison", "concept": "mat_c"},
    {"query_id": "Q02", "question": "Audit conflicts, cited claims, and do-not-merge boundaries.", "query_type": "conflict_and_epistemic_audit"},
    {"query_id": "Q03", "question": "What grounded entities connect to s_p1?", "query_type": "entity_neighborhood", "entity": "s_p1", "max_hops": 2},
    {"query_id": "Q04", "question": "Can text determine missing figure pixels or s_p1 vs s_p2 superiority?", "query_type": "boundary_check", "entity_a": "s_p1", "entity_b": "s_p2", "missing_modality_note": "No pixels/supplements; conditions differ."}
  ]
}
```

---

## Deeper References & Exception Handling

Consult `references/ontology_and_rules.md`, `references/exception_playbook.md`, `schemas/*.json`, `templates/query_templates.json`, or `examples/minimal_demo/` only if needed.
- **Missing file / unreadable PDF**: Never fabricate text; `kg_engine.py` marks `status: "partial"`, logs exact cause in `uncertainty`, and outputs readable sources.
- **Unmatched quote**: Check `closest_match_hint`, paste real verbatim substring, re-run `kg_engine.py run`.
- **No path / missing modality**: Return `status: "cannot_determine"` / `"no_match"` — never invent an edge.
- **Tight budget**: Commit `/app/output/result.json` early with core verified nodes/edges/queries, then enrich if turns remain.
