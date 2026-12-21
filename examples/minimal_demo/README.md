# Minimal Illustrative Demo (Synthetic 2-Paper Corpus)

> **Notice**: Files in `examples/minimal_demo/` are **synthetic illustrative examples** only, demonstrating the Skill's CLI, two-tier concept/instance alignment, XML formula verification, and 14-gate validation. They are **not** official evaluation cases.
> The sample publisher XML is stored as `input/secondary-publisher-sample.txt` (identical JATS markup) to satisfy the package's text-only extension whitelist; real `.xml` files are parsed identically at runtime.

## What this demo exercises

1. Two independent papers (`synth_primary`, `synth_secondary`), JATS paragraph IDs, `has_pdf: false`.
2. **Root metadata isolation**: `case.json` root DOI/title/authors belong only to Paper 1.
3. **XML formula verification**: `inspect_case.py xml-check` recovers `10^{-4} mol L^{-1}`, `TiO_{2}`, `Table 1` from the linearized text.
4. **Two-tier alignment**: merges the abstract `Titanium dioxide (TiO2)` concept across papers (`decision: "merged"`), keeps the TF-500 thin film and P25 slurry samples separate (`decision: "do_not_merge"`).
5. **Within-source conflict**: Paper 2 abstract (`92.5%`) vs. Results/Table 1 (`89.8%, SD 1.4%`) MB degradation.
6. **Grounded queries + missing-modality boundary check** for the unsupplied SEM figure.

See [`kg_draft.json`](./kg_draft.json) for the exact input and [`expected_summary.md`](./expected_summary.md) for the real, verified output of running it.

## Run it

```bash
SKILL_DIR="."
WORK_DIR="/tmp/kg_demo/work"
OUT_DIR="/tmp/kg_demo/output"

python3 -B "$SKILL_DIR/scripts/inspect_case.py" inspect \
  --input-dir "$SKILL_DIR/examples/minimal_demo/input" --work-dir "$WORK_DIR"

python3 -B "$SKILL_DIR/scripts/kg_engine.py" run \
  --index "$WORK_DIR/corpus_index.json" \
  --draft "$SKILL_DIR/examples/minimal_demo/kg_draft.json" \
  --output-dir "$OUT_DIR"

python3 -B "$SKILL_DIR/scripts/validate_submission.py" \
  --index "$WORK_DIR/corpus_index.json" --output-dir "$OUT_DIR"
```
