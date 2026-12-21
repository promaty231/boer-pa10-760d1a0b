#!/usr/bin/env python3
"""
validate_submission.py — 14-gate deterministic self-audit for Literature
Knowledge Graph outputs (v2).

Checks output_contract compliance, case_id match, verbatim provenance grounding
(using the same Unicode/micro/ligature normalization as kg_engine.py v2),
anti-fake-PDF-page honesty, primary/secondary metadata isolation, cross-paper
validity, two-tier concept/instance alignment hygiene, epistemic attribution,
executable query coverage (>=3), uncertainty & conflict transparency, and
artifact integrity.

Zero third-party dependencies (Python 3.8+ standard library only).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple


PLACEHOLDER_RE = re.compile(r"^\s*(todo|tbd|placeholder|xxx|fill\s+me)\s*$", re.IGNORECASE)
FAKE_PDF_PAGE_RE = re.compile(r"\b(pdf\s*page\s*\d+|original\s+pdf\s+page\s*\d+|原\s*pdf\s*第?\s*\d+\s*页)\b", re.IGNORECASE)


def norm_loose(text: str) -> str:
    s = text or ""
    char_map = {
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
        "\u2014": "-", "\u2015": "-", "\u2212": "-",
        "\u00b5": "μ", "\u00a0": " ", "\u2009": " ", "\u202f": " ",
        "\u200b": "", "\u00ad": "",
        "\ufb01": "fi", "\ufb02": "fl", "\ufb00": "ff",
        "\u00d7": "x", "\u2264": "<=", "\u2265": ">=", "\u00b1": "+/-",
    }
    out = []
    for ch in s:
        out.append(char_map.get(ch, unicodedata.normalize("NFKC", ch)))
    return re.sub(r"\s+", " ", "".join(out)).strip().lower()


def load_json(path: Path) -> Tuple[Any, str]:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")), ""
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def validate(index_path: Path, output_dir: Path) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, str] = {}

    corpus_index, err = load_json(index_path)
    if err or not isinstance(corpus_index, dict):
        return {
            "passed": False,
            "errors": [f"Cannot load corpus_index.json: {err}"],
            "warnings": [],
            "checks": {},
        }

    result_path = output_dir / "result.json"
    result, rerr = load_json(result_path)
    if rerr or not isinstance(result, dict):
        return {
            "passed": False,
            "errors": [f"Cannot load {result_path}: {rerr}"],
            "warnings": [],
            "checks": {},
        }

    src_by_id: Dict[str, Dict[str, Any]] = {}
    para_map: Dict[Tuple[str, str], str] = {}
    for s in corpus_index.get("sources", []):
        sid = str(s["source_id"])
        src_by_id[sid] = s
        for p in s.get("paragraphs", []):
            para_map[(sid, str(p["paragraph_id"]))] = p.get("text", "")

    # Gate 1: case_id match
    expected_cid = str(corpus_index.get("case_id", ""))
    actual_cid = str(result.get("case_id", ""))
    if not actual_cid or actual_cid != expected_cid:
        errors.append(f"[G01_CASE_ID] case_id mismatch: expected '{expected_cid}', got '{actual_cid}'.")
        checks["G01_case_id"] = "FAIL"
    else:
        checks["G01_case_id"] = "PASS"

    # Gate 2: output_contract required fields (empty lists [] are valid; None/missing/placeholder fail)
    req_fields = corpus_index.get("output_contract", {}).get("required_fields", [])
    missing_fields = []
    placeholder_fields = []
    for f in req_fields:
        if f not in result or result[f] is None:
            missing_fields.append(f)
        elif isinstance(result[f], str) and PLACEHOLDER_RE.match(result[f]):
            placeholder_fields.append(f)
    if missing_fields or placeholder_fields:
        if missing_fields:
            errors.append(
                f"[G02_CONTRACT] Missing required output_contract field(s): {missing_fields}. "
                "Add them via contract_overrides in your draft JSON or --contract-map."
            )
        if placeholder_fields:
            errors.append(f"[G02_CONTRACT] Placeholder value in field(s): {placeholder_fields}")
        checks["G02_output_contract"] = "FAIL"
    else:
        checks["G02_output_contract"] = "PASS"

    # Gate 3: honest status
    valid_statuses = {"completed", "partial", "cannot_determine", "failed"}
    if result.get("status") not in valid_statuses:
        errors.append(f"[G03_STATUS] Invalid status='{result.get('status')}' (expected one of {sorted(valid_statuses)}).")
        checks["G03_status"] = "FAIL"
    else:
        checks["G03_status"] = "PASS"

    # Gate 4: source metadata boundary (no root/primary DOI or title leaked to secondary)
    out_sources = result.get("sources") or []
    prim = next((s for s in out_sources if s.get("role") == "primary"), None)
    secs = [s for s in out_sources if s.get("role") == "secondary"]
    meta_leak = False
    if prim and secs:
        for sec in secs:
            if prim.get("doi") and sec.get("doi") and prim["doi"].strip().lower() == sec["doi"].strip().lower():
                errors.append(
                    f"[G04_META_LEAK] Secondary source '{sec.get('source_id')}' shares primary DOI '{prim['doi']}'! "
                    "Root/primary DOI must NEVER be applied to secondary paper."
                )
                meta_leak = True
            if prim.get("title") and sec.get("title") and prim["title"].strip().lower() == sec["title"].strip().lower():
                errors.append(
                    f"[G04_META_LEAK] Secondary source '{sec.get('source_id')}' shares primary title '{prim['title']}'!"
                )
                meta_leak = True
    checks["G04_metadata_isolation"] = "FAIL" if meta_leak else "PASS"

    # Locate KG nodes & edges
    kg = result.get("knowledge_graph") or {}
    nodes = kg.get("nodes") or result.get("nodes") or []
    edges = kg.get("edges") or result.get("edges") or []
    node_ids = {n.get("node_id") for n in nodes}

    if not nodes:
        errors.append("[G05_KG_NONEMPTY] Knowledge graph has 0 nodes.")
    if not edges:
        errors.append("[G05_KG_NONEMPTY] Knowledge graph has 0 edges.")

    # Gate 5, 6, 7: Provenance completeness, verbatim verification, anti-fake-PDF-page guard
    total_ev = 0
    verified_ev = 0
    prov_errors = 0
    fake_pdf_errors = 0
    any_pdf_in_bundle = any(bool(s.get("has_pdf")) for s in src_by_id.values())

    def check_ev_list(owner: str, ev_list: List[Dict[str, Any]]) -> Set[str]:
        nonlocal total_ev, verified_ev, prov_errors, fake_pdf_errors
        found_sids: Set[str] = set()
        if not ev_list:
            errors.append(f"[G05_PROVENANCE] {owner} has 0 evidence items.")
            prov_errors += 1
            return found_sids
        for ev in ev_list:
            total_ev += 1
            sid = str(ev.get("source_id") or "")
            pid = str(ev.get("paragraph_id") or "")
            quote = str(ev.get("quote") or "").strip()
            src = src_by_id.get(sid)
            if not src:
                errors.append(f"[G06_PROVENANCE] {owner} references unknown source_id='{sid}'.")
                prov_errors += 1
                continue
            found_sids.add(sid)
            if not src.get("has_pdf") and ev.get("pdf_page") is not None:
                errors.append(f"[G07_LOCATOR] {owner} sets pdf_page={ev.get('pdf_page')} on non-PDF source '{sid}'.")
                fake_pdf_errors += 1
            ptext = para_map.get((sid, pid))
            if ptext is None:
                errors.append(f"[G06_PROVENANCE] {owner} references nonexistent paragraph_id='{pid}' in '{sid}'.")
                prov_errors += 1
                continue
            if not quote:
                errors.append(f"[G06_PROVENANCE] {owner} has empty quote for ({sid} | {pid}).")
                prov_errors += 1
                continue
            if quote in ptext or (len(norm_loose(quote)) >= 4 and norm_loose(quote) in norm_loose(ptext)):
                verified_ev += 1
            else:
                hint = ev.get("closest_match_hint") or ""
                hint_msg = f" Hint: '{hint[:90]}'" if hint else ""
                errors.append(
                    f"[G06_QUOTE_VERIFY] {owner} quote mismatch in ({sid} | {pid}): '{quote[:80]}'.{hint_msg}"
                )
                prov_errors += 1
        return found_sids

    covered_sources: Set[str] = set()
    cross_paper_errors = 0

    for n in nodes:
        nid = n.get("node_id", "?")
        sids = check_ev_list(f"Node {nid} ({n.get('canonical_name')})", n.get("evidence") or [])
        covered_sources.update(sids)
        if n.get("cross_paper") and len(sids) < 2:
            errors.append(f"[G08_CROSS_PAPER] Node {nid} claims cross_paper=true but only has evidence from {sorted(sids)}.")
            cross_paper_errors += 1
        if n.get("scope_level") == "study_instance" and (n.get("cross_paper") or len(sids) > 1):
            errors.append(
                f"[G08_INSTANCE_SCOPE] study_instance node {nid} must be single-paper scoped (found sources={sorted(sids)})."
            )
            cross_paper_errors += 1

    epistemic_errors = 0
    for e in edges:
        eid = e.get("edge_id", "?")
        if e.get("head_id") not in node_ids or e.get("tail_id") not in node_ids:
            errors.append(f"[G05_EDGE_REF] Edge {eid} has dangling endpoint ({e.get('head_id')} -> {e.get('tail_id')}).")
            prov_errors += 1
        sids = check_ev_list(f"Edge {eid} ({e.get('relation_type')})", e.get("evidence") or [])
        covered_sources.update(sids)
        if e.get("cross_paper") and len(sids) < 2:
            errors.append(f"[G08_CROSS_PAPER] Edge {eid} claims cross_paper=true but only has evidence from {sorted(sids)}.")
            cross_paper_errors += 1
        if e.get("attribution") == "cited_prior_work" and e.get("evidence_strength") in ("direct_experimental", "quantitative_comparison"):
            errors.append(
                f"[G11_EPISTEMIC] Edge {eid} is cited_prior_work but labeled evidence_strength='{e.get('evidence_strength')}'."
            )
            epistemic_errors += 1
        if e.get("relation_type") == "OUTPERFORMS" and not e.get("conditions"):
            warnings.append(f"[G11_CONDITIONS] Edge {eid} (OUTPERFORMS) has empty conditions.")

    if not any_pdf_in_bundle:
        raw_summary = str(result.get("summary") or "")
        if FAKE_PDF_PAGE_RE.search(raw_summary):
            errors.append("[G07_LOCATOR] Summary references original PDF page numbers even though no PDF exists in bundle.")
            fake_pdf_errors += 1

    checks["G05_G06_provenance"] = "PASS" if prov_errors == 0 and total_ev > 0 else "FAIL"
    checks["G07_locator_honesty"] = "PASS" if fake_pdf_errors == 0 else "FAIL"
    checks["G08_cross_paper_honesty"] = "PASS" if cross_paper_errors == 0 else "FAIL"

    # Gate 9: Multi-paper coverage (only independent readable sources)
    readable_sources = {
        s["source_id"]
        for s in corpus_index.get("sources", [])
        if s.get("parse_status") == "ok" and s.get("paragraph_count", 0) > 0
    }
    missing_cov = sorted(readable_sources - covered_sources)
    if missing_cov:
        errors.append(f"[G09_COVERAGE] Readable source(s) have ZERO grounded nodes/edges in the KG: {missing_cov}")
        checks["G09_multi_paper_coverage"] = "FAIL"
    else:
        checks["G09_multi_paper_coverage"] = "PASS"

    # Gate 10: Entity alignment decisions
    aligns = result.get("alignment_decisions") or []
    if len(readable_sources) >= 2:
        if not aligns:
            errors.append("[G10_ALIGNMENT] Multi-paper corpus has 0 alignment_decisions recorded.")
            checks["G10_alignment"] = "FAIL"
        else:
            has_dnm = any(a.get("decision") == "do_not_merge" for a in aligns)
            if not has_dnm:
                warnings.append(
                    "[G10_ALIGNMENT] Multi-paper corpus has no explicit 'do_not_merge' decision recorded; "
                    "verify whether shared generic terms/samples/conditions should be explicitly documented as non-merged."
                )
            checks["G10_alignment"] = "PASS"
    else:
        checks["G10_alignment"] = "PASS"

    checks["G11_epistemic_hygiene"] = "PASS" if epistemic_errors == 0 else "FAIL"

    # Gate 12: Queries (>= 3 executed queries with subgraph & evidence)
    queries = result.get("queries") or []
    q_errors = 0
    if len(queries) < 3:
        errors.append(f"[G12_QUERIES] Expected >= 3 executed queries, found {len(queries)}.")
        q_errors += 1
    for q in queries:
        qid = q.get("query_id", "?")
        sg = q.get("subgraph") or {}
        if "node_ids" not in sg or "edge_ids" not in sg:
            errors.append(f"[G12_QUERIES] Query {qid} missing subgraph.node_ids/edge_ids.")
            q_errors += 1
        if q.get("status") == "answered" and not q.get("supporting_evidence"):
            errors.append(f"[G12_QUERIES] Query {qid} has status='answered' but 0 supporting_evidence items.")
            q_errors += 1
    checks["G12_queries"] = "PASS" if q_errors == 0 else "FAIL"

    # Gate 13: Uncertainty & change_log
    u_ok = isinstance(result.get("uncertainty"), list) and len(result["uncertainty"]) > 0
    cl_ok = isinstance(result.get("change_log"), list) and len(result["change_log"]) > 0
    if not u_ok:
        warnings.append("[G13_UNCERTAINTY] uncertainty list is empty; explicitly document missing modalities/unreported limits.")
    if not cl_ok:
        errors.append("[G13_CHANGELOG] change_log is missing or empty.")
    checks["G13_uncertainty_and_changelog"] = "PASS" if cl_ok else "FAIL"

    # Gate 14: result.json & declared artifacts exist and are non-empty
    art_errors = 0
    if not result_path.exists() or result_path.stat().st_size == 0:
        errors.append(f"[G14_ARTIFACT] {result_path} missing or empty.")
        art_errors += 1
    artifacts = result.get("artifacts") or {}
    for label, fname in artifacts.items():
        fpath = output_dir / str(fname)
        if not fpath.exists() or fpath.stat().st_size == 0:
            errors.append(f"[G14_ARTIFACT] Declared artifact '{label}' -> '{fpath}' is missing or empty.")
            art_errors += 1
    checks["G14_artifacts"] = "PASS" if art_errors == 0 else "FAIL"

    return {
        "passed": len(errors) == 0,
        "case_id": actual_cid,
        "stats": {
            "sources_readable": len(readable_sources),
            "sources_covered": len(covered_sources),
            "nodes": len(nodes),
            "edges": len(edges),
            "alignment_decisions": len(aligns),
            "conflicts": len(result.get("conflicts") or []),
            "queries": len(queries),
            "evidence_verified": verified_ev,
            "evidence_total": total_ev,
            "verification_rate": round(verified_ev / total_ev, 4) if total_ev else 0.0,
        },
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Validate /app/output/result.json against all 14 KG quality gates.")
    parser.add_argument("--index", default="/app/work/corpus_index.json")
    parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--report-out", default=None, help="Optional path to save JSON audit report.")
    args = parser.parse_args()

    audit = validate(Path(args.index), Path(args.output_dir))
    if args.report_out:
        Path(args.report_out).write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    status_banner = "PASS" if audit["passed"] else "FAIL"
    print(f"=== KG VALIDATION: {status_banner} (case_id={audit.get('case_id')}) ===")
    print(f"Stats: {json.dumps(audit.get('stats', {}), ensure_ascii=False)}")
    for k, v in audit.get("checks", {}).items():
        print(f"  [{v}] {k}")
    if audit["errors"]:
        print("\nErrors (FIX AND RE-RUN kg_engine.py):")
        for e in audit["errors"]:
            print(f"  - {e}")
    if audit["warnings"]:
        print("\nWarnings (Review):")
        for w in audit["warnings"]:
            print(f"  - {w}")

    return 0 if audit["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
