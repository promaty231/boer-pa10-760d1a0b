# Literature Knowledge Graph Ontology & Grounding Rules

This reference defines the exact modeling rules used by `kg_engine.py` and audited by `validate_submission.py`.

## 1. Entity Taxonomy (抽得准)

Every node MUST correspond to a real scientific object explicitly mentioned in the input corpus—never inferred from background knowledge.

| Core Type | Scope & Examples |
|---|---|
| `Researcher` | Named authors, research groups, or cited scholars explicitly named in text |
| `Material` | Chemical compounds, physical samples, alloys, tissues, biomarkers, reagents, cell lines |
| `Method` | Algorithms, neural architectures, assays, synthesis protocols, statistical/experimental techniques |
| `Task` | Scientific problem, benchmark task, clinical endpoint, prediction/synthesis objective |
| `Metric` | Quantitative measurement, score, physical quantity, unit-bearing parameter |
| `Conclusion` | Specific author claim, quantitative finding, or cited conclusion anchored to explicit conditions |
| `Dataset` | Named benchmark, corpus, clinical cohort, or experimental dataset (specialized subtype) |
| `Condition` | Temperature, dosage, hyperparameter, baseline configuration, cohort criterion |
| `Instrument` | Microscope, spectrometer, sequencer, compute/measurement apparatus |
| `Phenomenon` | Physical/biological mechanism, failure mode, phase transition, clinical symptom |

## 2. Two-Tier Concept vs. Study-Instance Architecture (对得齐)

To solve **alias normalization** WITHOUT **cross-paper over-merging**, every node has `scope_level`:

1. **`concept` (Abstract Canonical Concept)**:
   - Represents a general scientific method family, standard metric, chemical class, or canonical task (e.g., `Density Functional Theory (DFT)`, `F1-score`, `TiO2`).
   - Eligible for cross-paper merge ONLY when both papers refer to the same canonical concept.
   - Every merge MUST create an entry in `alignment_decisions` with `decision: "merged"`, `category`, `candidate_mentions`, `canonical_node_id`, `rationale`, and verbatim `evidence` from each merged source.

2. **`study_instance` (Paper-Scoped Concrete Instance)**:
   - Represents a specific physical sample, trained model checkpoint/variant, patient cohort/dataset split, experimental setup, or study-specific quantitative conclusion (e.g., `Paper1: TiO2 sample (annealed 500C)`, `Paper2: TiO2 catalyst (commercial P25)`).
   - MUST set `scoped_source_id` to its single `source_id` and `cross_paper: false`.
   - MUST NEVER be merged across papers, even when two papers share the exact same surface term!
   - Link each `study_instance` to its abstract parent concept via `INSTANCE_OF` (`study_instance -> concept`).
   - Record an explicit `alignment_decisions` entry with `decision: "do_not_merge"` explaining why shared terminology does NOT imply identical physical samples, model instances, datasets, or experimental conditions.

### Anti-Trap Rules for Cross-Paper Alignment
- **Root metadata isolation**: Root-level DOI, title, and authors in `case.json` or `material.json` belong ONLY to the primary paper. Never copy them onto `secondary-material.json` or other papers.
- **Multi-format trap**: Two files representing the same paper in different formats (e.g., `.json` + `.md` + `.xml` of the same DOI/text) constitute ONE `source_id`. They NEVER count as cross-paper evidence (`cross_paper: true` requires >= 2 genuinely independent papers).
- **No forced alias merging**: Do not force every surface similarity into a merge. Preserve `do_not_merge` and `unresolved` decisions transparently.

## 3. Relation Taxonomy & Epistemic Hygiene (连得对)

Only create an edge when explicit textual evidence supports the relation, its **direction**, and its **applicability conditions**.

| Relation Type | Direction | Semantics & Mandatory Constraints |
|---|---|---|
| `USES` | `directed` | Study/Method uses Material, Dataset, Instrument, or Sub-Method |
| `APPLIES_TO` | `directed` | Method applied to Task or Material |
| `EVALUATED_BY` | `directed` | Method/Material/Task evaluated with Metric |
| `COMPARES_WITH` | `undirected` | Neutral comparison between two Methods/Materials/Conditions (no superiority claim) |
| `OUTPERFORMS` | `directed` | Head outperforms Tail; **MUST** populate `conditions` (dataset/sample, metric, exact reported values, baseline) |
| `SUPPORTS` | `directed` | Evidence/Finding/Method supports a Conclusion or Hypothesis |
| `CONTRADICTS` | `directed`/`undirected` | Finding/Conclusion contradicts another Finding/Conclusion (either within-source or cross-source) |
| `CAUSES_OR_AFFECTS` | `directed` | Factor/Material/Condition causally or experimentally affects Metric/Phenomenon (not mere co-occurrence!) |
| `HAS_CONCLUSION` | `directed` | Study/Method/Material yields a Conclusion |
| `AUTHORED_BY` | `directed` | Method/Paper/Conclusion authored or proposed by Researcher |
| `INSTANCE_OF` | `directed` | Paper-scoped `study_instance` instantiates an abstract `concept` |
| `CONDITIONAL_ON` | `directed` | Conclusion/Finding depends on explicit Condition |
| `ASSOCIATED_WITH` | `undirected` | Statistical correlation or co-variation explicitly reported without causal proof |
| `UNRESOLVED_RELATION` | `undirected` | Relation asked about or candidate link that cannot be determined from corpus |

### Mandatory Epistemic Attribution Rules
Every edge MUST set `attribution` and `evidence_strength`:
- **`author_primary_finding`**: Directly measured, implemented, or proved by the paper's own experiments/analysis. Can use `direct_experimental`, `quantitative_comparison`, or `direct_methodological`.
- **`cited_prior_work`**: Reported by the paper via citation/literature review ("Previous studies showed...", "Smith et al. reported..."). **MUST** use `evidence_strength: "cited_secondary"` — NEVER `direct_experimental`!
- **`hypothesis_or_speculation`**: Hedged language ("may", "could", "might", "we hypothesize", "potentially", "suggests possible"). **MUST** use `evidence_strength: "hedged_or_speculative"` — NEVER upgrade to confirmed fact!
- **`methodological_assumption`** / **`background_definition`**: Standard definitions or modeling assumptions.

### Conflict Taxonomy
Every edge MUST set `conflict_status`:
- `consistent`: No conflict observed within or across sources.
- `within_source_conflict`: Discrepancy inside a single paper (e.g., abstract vs. table vs. discussion, or internal caveat/contradiction).
- `cross_source_conflict`: Direct tension between findings in two independent papers.
- `condition_dependent_difference`: Different numeric values or directions across papers explained by differing samples, datasets, or experimental conditions (MUST NOT be collapsed into a single blended conclusion!).
- `unreported`: Applicable comparison/value not reported in source text.

## 4. Provenance & Locator Discipline (查得到、回得去)

Every substantial node and edge MUST have at least one `evidence` item containing:
- `source_id`: Independent paper ID (from `corpus_index.json`)
- `paragraph_id`: Exact locator ID (e.g., organizer JATS paragraph ID, or `page_N_pM` for actual PDFs)
- `location_type`: `jats_paragraph_id` | `pdf_page` | `markdown_section_line` | `xml_id` | `text_line`
- `pdf_page`: Integer ONLY when the source is an actual PDF; **`null`** when the bundle provides JATS JSON/XML without a PDF! Never label a self-rendered page 1 as an original PDF page.
- `quote`: Exact verbatim substring from that paragraph (typically 15–280 characters) so `kg_engine.py` can verify `char_span` deterministically.
- `xml_verified_formula`: When a paragraph contains linearized math/subscripts/superscripts and an original XML file (e.g. `secondary-publisher.xml`) is present, record the XML-verified notation here.
