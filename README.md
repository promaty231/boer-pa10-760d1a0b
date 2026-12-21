# Literature Knowledge Graph Construction Skill (`literature-knowledge-graph` v2)

A self-contained, zero-dependency Agent Skill for building, incrementally updating, auditing, and querying **evidence-grounded scientific knowledge graphs** from multi-paper literature corpora (JATS JSON/XML, PDF, Markdown, plain text).

---

## 1. Directory Layout & Resources

| Path | Role | Dependencies / Notes |
|---|---|---|
| `SKILL.md` | Agent Skill entry point (YAML frontmatter + inline ontology + Revision-2 traps + inline JSON example + fast 3-step workflow) | Self-contained; loaded directly by the Agent Harness |
| `SUBMISSION.md` | Submission summary covering 好任务 / 好作品 / 好效果 + local synthetic ablation verification | Required root documentation |
| `README.md` | Complete usage guide, CLI reference, architecture, limitations, and troubleshooting | Human & Agent reference |
| `scripts/inspect_case.py` | Step 1 intake (v2): parses `case.json`, `task.md`, `corpus-manifest.json` (list/dict/nested shapes), `primary-material.json`, `secondary-material.json`, aggregated `material.json`, blocks/tables/subsections, JATS `.xml` (plus XML-content `.txt`), `.pdf`, `.md`, `.txt`; isolates primary/secondary metadata; deduplicates multi-format same-paper copies; prints section TOC; verifies XML inline formulas | Python 3.8+ stdlib only (optional `pdftotext`/PDF libs if PDF present) |
| `scripts/kg_engine.py` | Step 2 engine (v2): forgiving-input unified `run` (auto-staged v1→v2 preserving `E001`.. IDs!), plus backward-compatible `build`/`update`/`query`; 4-tier offset-mapped verbatim quote snapper & same-paper locator repair; two-tier `concept` vs. `study_instance` anti-over-merge guard; epistemic downgrade guard; deterministic graph query engine; auto-populates `output_contract`; exports JSON, GraphML, Mermaid, and judge-ready `report.md` | Python 3.8+ stdlib only |
| `scripts/validate_submission.py` | Step 3 self-audit (v2): 14 deterministic quality gates checking `output_contract`, `case_id`, verbatim quote grounding, anti-fake-PDF-page honesty, metadata isolation, cross-paper validity, epistemic hygiene, query coverage (`>=3`), uncertainty & `change_log`, and artifact integrity | Python 3.8+ stdlib only |
| `schemas/kg_schema.json` | Formal JSON Schema (Draft 2020-12) for `knowledge_graph.json` | Reusable schema |
| `schemas/query_schema.json` | Formal JSON Schema for executed queries and grounded subgraphs | Reusable schema |
| `references/ontology_and_rules.md` | Extended entity/relation taxonomy, two-tier modeling, epistemic & conflict rules | Grounding specification |
| `references/exception_playbook.md` | Deterministic exception handling for missing files, scanned PDFs, JATS-only locators, linearized math, homonyms, and empty queries | Reliability guide |
| `templates/query_templates.json` | 6 parameterized reusable graph query templates | Query authoring template |
| `examples/minimal_demo/` | Self-contained **synthetic illustrative** 2-paper demo: `input/` corpus, one `kg_draft.json` for `kg_engine.py run`, and `expected_summary.md` with the real verified output | Illustrative example only; zero `.xml`/`.graphml`/`.mmd` files in package |

---

## 2. Requirements & Installation

- **Python**: Python 3.8+ (`python3`). **Zero third-party Python packages required** (100% standard library).
- **Optional PDF runtime tools** (only invoked if `.pdf` inputs are present): `pdftotext` (Poppler), `pypdf`/`fitz`/`pdfplumber`, or `tesseract` for scanned PDFs.
- **Installation**: Place this directory under `/skills/weekly-skill` (or any Agent Skill discovery directory). No `pip install` or build step is needed.
- **Package hygiene**: Text-only UTF-8 files (LF line endings) obeying submission whitelist extensions — ZERO `.xml`, `.graphml`, `.mmd`, `.pyc`, `__pycache__`, binaries, or credentials. (At *runtime*, `kg_engine.py` writes `.graphml` and `.mmd` under `/app/output/`.)

---

## 3. CLI Reference

### `scripts/inspect_case.py`
- `inspect --input-dir /input --work-dir /app/work`  
  Discovers files, parses `case.json` + `output_contract` + `corpus-manifest.json` + paper materials, isolates primary/secondary metadata, deduplicates multi-format same-paper copies, writes `corpus_index.json`, `case_brief.md` (with section TOC), and `result_skeleton.json`.
- `read --index /app/work/corpus_index.json [--source <id>] [--section <substr>] [--search <regex>] [--ids <id1,id2>] [--start 0 --limit 60]`  
  Prints bounded paragraph slices with exact `source_id` and `paragraph_id` locators.
- `xml-check --xml <path/to/publisher.xml> [--id <p_id>] [--search <regex>] [--tables]`  
  Extracts original JATS `<sub>`, `<sup>`, `<tex-math>`, `<alternatives>`, and `<table-wrap>` markup to verify linearized JSON formulas. (Also accepts XML-formatted `.txt` files.)

### `scripts/kg_engine.py`
- `run --index <corpus_index.json> --draft <kg_draft.json> [--queries <queries.json>] [--contract-map <overrides.json>] --output-dir <dir> [--strict]`  
  **Recommended fast path**: accepts a single unified JSON draft (forgiving field aliases + symbolic node IDs), automatically stages multi-paper builds as `v1` (primary) → `v2` (secondary) preserving node IDs, snaps minor quote drift back to exact verbatim substrings, executes >=4 grounded queries, auto-populates `output_contract`, and always writes all 7 deliverables (`result.json`, `knowledge_graph.json`, `knowledge_graph.graphml`, `knowledge_graph.mmd`, `alignment_audit.json`, `query_results.json`, `report.md`).
- `build --index <corpus_index.json> --draft <draft.json> [...]`  
  Builds a verified KG (auto-stages if multi-paper).
- `update --index <corpus_index.json> --base <kg_v1.json> --delta <paper2_draft.json> [--alignment <alignment_plan.json>] [...]`  
  Incrementally merges a new paper into an existing graph while preserving all existing node IDs (`E001`..), enforcing the `study_instance` anti-over-merge guard, and recording a full `change_log`.
- `query --index <corpus_index.json> --graph <knowledge_graph.json> --queries <queries.json> [...]`  
  Re-runs deterministic graph queries (`entity_neighborhood`, `path_finding`, `cross_paper_comparison`, `conflict_and_epistemic_audit`, `filter_edges`, `boundary_check`) and refreshes deliverables.

### `scripts/validate_submission.py`
- `--index /app/work/corpus_index.json --output-dir /app/output [--report-out /app/work/validation_report.json]`  
  Audits 14 deterministic gates (`G01`–`G14`) and prints actionable hints for any failed check.

---

## 4. Scope, Limitations & Failure Handling

- **Applicable scope**: Single-paper and multi-paper scientific literature (biomedical, materials, chemistry, physics, CS/AI, clinical/environmental) supplied as JATS JSON/XML, Markdown, plain text, or text-layer PDFs.
- **Known limits**:
  - Image pixels, plots without tabular values, external supplementary files, and raw clinical/experimental datasets are **not** inferred when absent from the input bundle; they are recorded under `uncertainty` (`missing_modality`).
  - Scanned image-only PDFs require an external OCR layer (`ocr-tool`) before text grounding; otherwise the source is flagged as `pdf_text_empty_needs_ocr` (`status: "partial"`).
  - Extraction accuracy still benefits from faithful agent reading of bounded chunks via `inspect_case.py read`; `kg_engine.py` + `validate_submission.py` deterministically catch and report quote/locator/attribution/alignment/contract drift so agents recover cleanly within budget.
- **Self-check**: Run the synthetic minimal demo in `examples/minimal_demo/README.md` to verify end-to-end health.
