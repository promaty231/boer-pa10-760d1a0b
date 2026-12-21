#!/usr/bin/env python3
"""
inspect_case.py — Universal intake, metadata-boundary guard, multi-format
deduplicator, corpus indexer, and JATS XML formula verifier for Literature
Knowledge Graph construction (v2).

Zero third-party dependencies (Python 3.8+ standard library only).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def sha256_text(text: str) -> str:
    return hashlib.sha256(norm_ws(text).encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def word_shingles(text: str, k: int = 5) -> Set[str]:
    words = re.findall(r"[a-z0-9\u4e00-\u9fff]+", (text or "").lower())
    if len(words) < k:
        return set(words)
    return {" ".join(words[i : i + k]) for i in range(0, min(len(words) - k + 1, 2500))}


def text_overlap_metrics(text_a: str, text_b: str) -> Tuple[float, float, int]:
    """Return (containment_ratio, jaccard_ratio, min_shingle_count)."""
    sa = word_shingles(text_a)
    sb = word_shingles(text_b)
    if not sa or not sb:
        return 0.0, 0.0, 0
    inter = len(sa & sb)
    min_len = min(len(sa), len(sb))
    union = len(sa | sb)
    containment = inter / min_len if min_len else 0.0
    jaccard = inter / union if union else 0.0
    return containment, jaccard, min_len


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def elem_id_attr(elem: ET.Element) -> Optional[str]:
    return (
        elem.attrib.get("id")
        or elem.attrib.get("{http://www.w3.org/XML/1998/namespace}id")
        or elem.attrib.get("rid")
    )


def render_jats_element(elem: ET.Element) -> str:
    """Render JATS inline markup preserving <sub>, <sup>, <tex-math>, and <alternatives>."""
    tag = strip_ns(elem.tag)
    if tag == "tex-math":
        return f"[TEX:{norm_ws(''.join(elem.itertext()))}]"
    if tag == "alternatives":
        # Prefer <tex-math> inside <alternatives> to avoid duplicating tex + mathml
        for child in elem:
            if strip_ns(child.tag) == "tex-math":
                return render_jats_element(child)
        for child in elem:
            if strip_ns(child.tag) == "math":
                return f"[MATH:{norm_ws(''.join(child.itertext()))}]"
    parts: List[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        ctag = strip_ns(child.tag)
        inner = render_jats_element(child)
        if ctag == "sub":
            parts.append(f"_{{{inner}}}")
        elif ctag == "sup":
            parts.append(f"^{{{inner}}}")
        else:
            parts.append(inner)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def read_text_utf8(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def safe_load_json(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    try:
        return json.loads(read_text_utf8(path)), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def looks_like_xml(path: Path) -> bool:
    if path.suffix.lower() == ".xml":
        return True
    try:
        head = read_text_utf8(path)[:400].lstrip()
        return head.startswith("<?xml") or (
            head.startswith("<!--") and ("<article" in head or "<jats" in head or "<book" in head)
        ) or bool(re.match(r"^<(article|jats|pmc-articleset|front|body)\b", head, re.IGNORECASE))
    except Exception:
        return False


def norm_rel_str(p: str) -> str:
    return str(p).replace("\\", "/").lstrip("./")


def flatten_table_dict(obj: Dict[str, Any]) -> str:
    """Turn a table dict (caption/label/headers/rows/columns) into readable searchable text."""
    parts: List[str] = []
    for k in ("label", "title", "caption"):
        v = obj.get(k)
        if isinstance(v, str) and norm_ws(v):
            parts.append(norm_ws(v))
    headers = obj.get("headers") or obj.get("columns")
    if isinstance(headers, list) and headers:
        parts.append(" | ".join(norm_ws(str(x)) for x in headers))
    rows = obj.get("rows") or obj.get("data")
    if isinstance(rows, list):
        for r in rows:
            if isinstance(r, list):
                parts.append(" | ".join(norm_ws(str(x)) for x in r))
            elif isinstance(r, dict):
                parts.append(" | ".join(f"{k}: {norm_ws(str(v))}" for k, v in r.items()))
    return norm_ws(" ; ".join(parts))


# ---------------------------------------------------------------------------
# JATS XML parsing
# ---------------------------------------------------------------------------

def parse_jats_xml(path: Path) -> Dict[str, Any]:
    """Extract metadata (strictly from front/article-meta), paragraphs, formulas, and tables."""
    result: Dict[str, Any] = {
        "doi": None,
        "title": None,
        "authors": [],
        "license": None,
        "paragraphs": [],
        "tables": [],
        "parse_error": None,
    }
    try:
        raw = read_text_utf8(path)
        root = ET.fromstring(raw)
    except Exception as exc:
        result["parse_error"] = f"{type(exc).__name__}: {exc}"
        return result

    # Article metadata strictly from <front>/<article-meta> to avoid grabbing cited <ref-list> DOIs
    meta_roots: List[ET.Element] = [
        e for e in root.iter() if strip_ns(e.tag) == "article-meta"
    ]
    if not meta_roots:
        meta_roots = [e for e in root.iter() if strip_ns(e.tag) == "front"] or [root]

    for mroot in meta_roots[:1]:
        for elem in mroot.iter():
            tag = strip_ns(elem.tag)
            if tag == "article-id" and elem.attrib.get("pub-id-type") == "doi" and not result["doi"]:
                result["doi"] = norm_ws("".join(elem.itertext()))
            elif tag == "article-title" and not result["title"]:
                result["title"] = norm_ws("".join(elem.itertext()))
            elif tag == "license" and not result["license"]:
                href = elem.attrib.get("{http://www.w3.org/1999/xlink}href") or elem.attrib.get("href")
                ltxt = norm_ws("".join(elem.itertext()))
                result["license"] = href or (ltxt[:120] if ltxt else None)
            elif tag == "contrib" and elem.attrib.get("contrib-type", "author") == "author":
                surname = ""
                given = ""
                collab = ""
                for sub in elem.iter():
                    st = strip_ns(sub.tag)
                    if st == "surname" and not surname:
                        surname = norm_ws("".join(sub.itertext()))
                    elif st == "given-names" and not given:
                        given = norm_ws("".join(sub.itertext()))
                    elif st == "collab" and not collab:
                        collab = norm_ws("".join(sub.itertext()))
                name = norm_ws(f"{given} {surname}") or collab
                if name and name not in result["authors"]:
                    result["authors"].append(name)

    para_counter = 0

    def walk_sec(node: ET.Element, sec_title: str) -> None:
        nonlocal para_counter
        current_title = sec_title
        for child in node:
            ctag = strip_ns(child.tag)
            if ctag == "title":
                t = norm_ws("".join(child.itertext()))
                if t:
                    current_title = t
            elif ctag in ("p", "disp-formula", "statement"):
                para_counter += 1
                pid = elem_id_attr(child) or f"xml-p-{para_counter:04d}"
                plain = norm_ws("".join(child.itertext()))
                markup = norm_ws(render_jats_element(child))
                if plain:
                    result["paragraphs"].append(
                        {
                            "paragraph_id": pid,
                            "section": current_title,
                            "text": plain,
                            "markup_text": markup,
                            "location_type": "xml_id",
                            "pdf_page": None,
                        }
                    )
            elif ctag in (
                "sec", "abstract", "body", "app", "app-group", "boxed-text",
                "list", "list-item", "def-list", "def-item", "def", "notes", "fn-group", "fn",
            ):
                next_title = "Abstract" if ctag == "abstract" else current_title
                walk_sec(child, next_title)
            elif ctag == "table-wrap":
                tid = elem_id_attr(child) or f"table-{len(result['tables']) + 1}"
                label = ""
                caption = ""
                rows: List[List[str]] = []
                for sub in child.iter():
                    st = strip_ns(sub.tag)
                    if st == "label" and not label:
                        label = norm_ws("".join(sub.itertext()))
                    elif st == "caption" and not caption:
                        caption = norm_ws(render_jats_element(sub))
                    elif st == "tr":
                        row = [
                            norm_ws(render_jats_element(cell))
                            for cell in sub
                            if strip_ns(cell.tag) in ("th", "td")
                        ]
                        if row:
                            rows.append(row)
                result["tables"].append(
                    {"table_id": tid, "label": label, "caption": caption, "rows": rows}
                )
                flat_rows = " ; ".join(" | ".join(r) for r in rows[:30])
                t_plain = norm_ws(f"{label} {caption} {flat_rows}")
                if t_plain:
                    result["paragraphs"].append(
                        {
                            "paragraph_id": tid,
                            "section": f"{current_title} [Table]",
                            "text": t_plain,
                            "markup_text": t_plain,
                            "location_type": "xml_id",
                            "pdf_page": None,
                        }
                    )
            elif ctag == "fig":
                fid = elem_id_attr(child) or f"fig-{para_counter + 1}"
                cap = norm_ws(render_jats_element(child))
                if cap:
                    result["paragraphs"].append(
                        {
                            "paragraph_id": fid,
                            "section": f"{current_title} [Figure Caption]",
                            "text": norm_ws("".join(child.itertext())),
                            "markup_text": cap,
                            "location_type": "xml_id",
                            "pdf_page": None,
                        }
                    )

    for child in root.iter():
        if strip_ns(child.tag) in ("abstract", "body", "app-group"):
            walk_sec(child, "Abstract" if strip_ns(child.tag) == "abstract" else "Body")
    # Avoid duplicating paragraphs when <abstract> lives inside <front> and <body/> parsed separately
    seen_pids: Set[Tuple[str, str]] = set()
    deduped: List[Dict[str, Any]] = []
    for p in result["paragraphs"]:
        key = (p["paragraph_id"], p["text"][:80])
        if key not in seen_pids:
            seen_pids.add(key)
            deduped.append(p)
    result["paragraphs"] = deduped
    return result


# ---------------------------------------------------------------------------
# JSON / Markdown / Text / PDF paragraph extraction
# ---------------------------------------------------------------------------

def extract_authors_list(raw: Any) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [norm_ws(x) for x in re.split(r"[;\n]+", raw) if norm_ws(x)]
    if isinstance(raw, list):
        out: List[str] = []
        for item in raw:
            if isinstance(item, str) and norm_ws(item):
                out.append(norm_ws(item))
            elif isinstance(item, dict):
                name = (
                    item.get("name")
                    or item.get("full_name")
                    or item.get("display_name")
                    or norm_ws(f"{item.get('given', '')} {item.get('family', '')}")
                    or norm_ws(f"{item.get('given_names', '')} {item.get('surname', '')}")
                    or norm_ws(f"{item.get('first_name', '')} {item.get('last_name', '')}")
                )
                if name:
                    out.append(norm_ws(name))
        return out
    return []


def extract_meta_from_dict(obj: Dict[str, Any], fallback_sid: Optional[str] = None) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "doi": obj.get("doi") or obj.get("DOI"),
        "title": obj.get("title") or obj.get("article_title") or obj.get("paper_title"),
        "authors": extract_authors_list(
            obj.get("authors") or obj.get("author") or obj.get("author_list") or obj.get("creators")
        ),
        "license": obj.get("license") or obj.get("licence") or obj.get("license_url"),
        "source_id": str(obj.get("source_id") or obj.get("paper_id") or obj.get("doc_id") or fallback_sid)
        if (obj.get("source_id") or obj.get("paper_id") or obj.get("doc_id") or fallback_sid)
        else None,
        "year": obj.get("year") or obj.get("pub_year") or obj.get("publication_year"),
    }
    for sub_key in ("metadata", "meta", "article_meta", "paper_meta", "source_meta", "front", "header", "biblio"):
        sub = obj.get(sub_key)
        if isinstance(sub, dict):
            meta["doi"] = meta["doi"] or sub.get("doi") or sub.get("DOI")
            meta["title"] = meta["title"] or sub.get("title") or sub.get("article_title")
            if not meta["authors"]:
                meta["authors"] = extract_authors_list(sub.get("authors") or sub.get("author") or sub.get("creators"))
            meta["license"] = meta["license"] or sub.get("license") or sub.get("licence")
            meta["year"] = meta["year"] or sub.get("year") or sub.get("pub_year")
    return meta


CONTAINER_KEYS = (
    "paragraphs",
    "sections",
    "subsections",
    "body_paragraphs",
    "body",
    "blocks",
    "chunks",
    "passages",
    "entries",
    "records",
    "items",
    "units",
    "lines",
    "documents",
    "papers",
    "articles",
    "sources",
    "materials",
    "corpus",
    "tables",
    "figures",
    "captions",
    "footnotes",
    "appendices",
    "content",
)

TEXT_FIELD_KEYS = (
    "text",
    "content",
    "body",
    "paragraph",
    "plain_text",
    "raw_text",
    "snippet",
    "excerpt",
    "passage",
    "markdown",
    "sentence",
    "value",
    "caption",
    "description",
    "abstract",
)

PID_FIELD_KEYS = (
    "paragraph_id",
    "jats_id",
    "jats_paragraph_id",
    "source_paragraph_id",
    "para_id",
    "pid",
    "block_id",
    "elem_id",
    "element_id",
    "chunk_id",
    "passage_id",
    "table_id",
    "fig_id",
    "figure_id",
    "id",
    "loc",
    "locator",
    "anchor",
    "ref",
)


def extract_paragraphs_from_json(data: Any, default_source_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Flexibly parse scientific paper JSON into metadata + normalized paragraphs.
    Handles nested dicts, lists, section->paragraphs dicts, id->text dicts,
    table objects, blocks, subsections, and multi-paper aggregated material.json.
    """
    meta = extract_meta_from_dict(data, default_source_id) if isinstance(data, dict) else {
        "doi": None, "title": None, "authors": [], "license": None, "source_id": default_source_id, "year": None
    }
    paragraphs: List[Dict[str, Any]] = []
    per_source_meta: Dict[str, Dict[str, Any]] = {}
    counter = 0

    def record_source_meta(sid: Optional[str], obj: Dict[str, Any]) -> None:
        if not sid:
            return
        m = extract_meta_from_dict(obj, sid)
        existing = per_source_meta.setdefault(sid, {"doi": None, "title": None, "authors": [], "license": None})
        for k in ("doi", "title", "license"):
            if not existing.get(k) and m.get(k):
                existing[k] = m[k]
        if not existing.get("authors") and m.get("authors"):
            existing["authors"] = m["authors"]

    def add_para(
        text: str,
        pid: Optional[str],
        section: str,
        src_id: Optional[str],
        loc_type: str = "jats_paragraph_id",
        pdf_page: Optional[int] = None,
    ) -> None:
        nonlocal counter
        cleaned = norm_ws(text)
        if not cleaned:
            return
        counter += 1
        final_pid = str(pid).strip() if pid and str(pid).strip() else f"p-{counter:04d}"
        paragraphs.append(
            {
                "paragraph_id": final_pid,
                "section": norm_ws(str(section or "Body")) or "Body",
                "text": cleaned,
                "source_id": src_id or meta["source_id"],
                "location_type": loc_type,
                "pdf_page": pdf_page,
            }
        )

    def pick_first_str(obj: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
        for k in keys:
            v = obj.get(k)
            if isinstance(v, str) and norm_ws(v):
                return v
        return None

    def is_id_to_text_map(d: Dict[str, Any]) -> bool:
        """Detect dicts like {'s2-p1': 'Text...', 's2-p2': 'More...'} or {'Abstract': ['p1', 'p2']}."""
        if not d:
            return False
        struct_keys = (
            set(CONTAINER_KEYS)
            | set(TEXT_FIELD_KEYS)
            | set(PID_FIELD_KEYS)
            | {
                "doi", "DOI", "title", "authors", "author", "license", "licence",
                "rows", "headers", "columns", "data", "label",
                "source_id", "paper_id", "doc_id", "document_id", "article_id",
                "location_type", "pdf_page", "page", "section", "section_title",
                "section_name", "heading", "metadata", "meta", "article_meta",
            }
        )
        if any(k in struct_keys for k in d):
            return False
        str_vals = [v for v in d.values() if isinstance(v, str) and norm_ws(v)]
        list_vals = [v for v in d.values() if isinstance(v, list) and v and all(isinstance(x, (str, dict)) for x in v)]
        dict_vals = [v for v in d.values() if isinstance(v, dict)]
        if list_vals and (len(str_vals) + len(list_vals)) >= max(1, int(len(d) * 0.6)):
            return True
        if str_vals and not dict_vals and len(str_vals) >= max(1, int(len(d) * 0.6)):
            # Require at least one sentence-length value so metadata key-values aren't misread as paragraphs
            return any(len(norm_ws(v)) >= 20 for v in str_vals)
        return False

    def walk_items(
        obj: Any,
        current_section: str = "Body",
        current_src: Optional[str] = None,
        hint_key: Optional[str] = None,
    ) -> None:
        if isinstance(obj, list):
            for item in obj:
                walk_items(item, current_section, current_src, hint_key)
            return

        if isinstance(obj, str):
            add_para(obj, hint_key, current_section, current_src)
            return

        if not isinstance(obj, dict):
            return

        # Skip pure schema/notice/manifest metadata dicts
        if set(obj.keys()) <= {"_notice", "schema_version", "license", "licence"}:
            return

        src = (
            obj.get("source_id")
            or obj.get("paper_id")
            or obj.get("doc_id")
            or obj.get("document_id")
            or obj.get("article_id")
            or current_src
        )
        src_str = str(src) if src else None

        # Detect paper-level metadata embedded inside aggregated material.json
        has_paper_children = any(k in obj for k in ("paragraphs", "sections", "body", "blocks", "full_text"))
        if src_str and has_paper_children and any(k in obj for k in ("doi", "DOI", "title", "authors", "metadata")):
            record_source_meta(src_str, obj)

        # Handle id->text or section->list maps cleanly (e.g. {"s1-p1": "...", "s1-p2": "..."})
        if is_id_to_text_map(obj):
            for k, v in obj.items():
                if isinstance(v, str):
                    add_para(v, str(k), current_section, src_str)
                elif isinstance(v, list):
                    # Check if key looks like a section name or paper id
                    next_sec = str(k) if hint_key in ("sections", "section_map", "body") else current_section
                    next_src = str(k) if hint_key in ("papers", "documents", "sources", "articles") else src_str
                    walk_items(v, next_sec, next_src, None)
            return

        # Section name update
        sec_candidate = (
            obj.get("section")
            or obj.get("section_title")
            or obj.get("heading")
            or obj.get("section_name")
            or (obj.get("title") if any(k in obj for k in ("paragraphs", "subsections", "blocks", "content", "items", "body")) else None)
        )
        sec = str(sec_candidate) if isinstance(sec_candidate, str) and norm_ws(sec_candidate) else current_section

        pdf_page_raw = obj.get("pdf_page") if "pdf_page" in obj else obj.get("page")
        pdf_page = pdf_page_raw if isinstance(pdf_page_raw, int) else None
        # Note: treat generic `page` only as pdf_page when explicitly marked location_type == "pdf_page"
        if "pdf_page" not in obj and obj.get("location_type") != "pdf_page":
            pdf_page = None
        loc_type = str(obj.get("location_type") or ("pdf_page" if pdf_page is not None else "jats_paragraph_id"))
        if loc_type not in ("jats_paragraph_id", "pdf_page", "markdown_section_line", "xml_id", "text_line"):
            loc_type = "pdf_page" if pdf_page is not None else "jats_paragraph_id"

        # Table object handling
        if ("rows" in obj or "data" in obj) and ("headers" in obj or "columns" in obj or "caption" in obj or "table_id" in obj):
            tbl_txt = flatten_table_dict(obj)
            pid = pick_first_str(obj, PID_FIELD_KEYS) or hint_key
            if tbl_txt:
                add_para(tbl_txt, pid, f"{sec} [Table]", src_str, loc_type, pdf_page)
            return

        # Check if object carries nested containers
        active_containers = [
            ck for ck in CONTAINER_KEYS
            if isinstance(obj.get(ck), (list, dict)) and obj.get(ck)
        ]

        # Direct paragraph record (string text field, no nested containers)
        if not active_containers:
            text_val = pick_first_str(obj, tuple(k for k in TEXT_FIELD_KEYS if k != "abstract"))
            if text_val:
                pid = pick_first_str(obj, PID_FIELD_KEYS) or hint_key
                add_para(text_val, pid, sec, src_str, loc_type, pdf_page)
                return

        # Abstract string or nested
        if isinstance(obj.get("abstract"), str) and norm_ws(obj["abstract"]):
            add_para(obj["abstract"], "abstract", "Abstract", src_str, loc_type, pdf_page)
        elif isinstance(obj.get("abstract"), (list, dict)):
            walk_items(obj["abstract"], "Abstract", src_str, "abstract")

        # Handle direct string body alongside sections/paragraphs
        if active_containers:
            for tk in ("text", "paragraph", "plain_text"):
                if isinstance(obj.get(tk), str) and norm_ws(obj[tk]):
                    pid = pick_first_str(obj, PID_FIELD_KEYS)
                    add_para(obj[tk], pid, sec, src_str, loc_type, pdf_page)
                    break

        # Recurse into containers
        for ck in active_containers:
            val = obj[ck]
            next_sec = sec
            if ck == "tables":
                next_sec = f"{sec} [Tables]" if sec != "Body" else "Tables"
            elif ck in ("figures", "captions"):
                next_sec = f"{sec} [Figures]" if sec != "Body" else "Figures"
            elif ck == "footnotes":
                next_sec = "Footnotes"
            elif ck == "appendices":
                next_sec = "Appendix"
            # Support dict mapping paper_id -> paper dict (e.g. {"primary": {...}, "secondary": {...}})
            if isinstance(val, dict) and ck in ("papers", "documents", "sources", "articles", "materials"):
                for pk, pv in val.items():
                    if isinstance(pv, dict):
                        record_source_meta(str(pv.get("source_id") or pk), pv)
                        walk_items(pv, "Body", str(pv.get("source_id") or pk), pk)
                    else:
                        walk_items(pv, "Body", str(pk), pk)
            elif isinstance(val, dict) and ck == "sections":
                for sk, sv in val.items():
                    walk_items(sv, str(sk), src_str, ck)
            else:
                walk_items(val, next_sec, src_str, ck)

        # Fallback: full_text string
        for fk in ("full_text", "fulltext", "raw_content"):
            if isinstance(obj.get(fk), str) and norm_ws(obj[fk]) and not paragraphs:
                for idx, blk in enumerate(re.split(r"\n\s*\n+", obj[fk]), 1):
                    add_para(blk, f"p-{idx:04d}", sec, src_str, "text_line", None)

    # Top-level dict mapping {"primary": {...}, "secondary": {...}}
    if isinstance(data, dict) and not any(k in data for k in CONTAINER_KEYS) and not pick_first_str(data, TEXT_FIELD_KEYS):
        paper_like_keys = [
            k for k, v in data.items()
            if isinstance(v, dict) and any(ck in v for ck in ("paragraphs", "sections", "body", "blocks", "full_text", "abstract"))
        ]
        if paper_like_keys:
            for pk in paper_like_keys:
                pv = data[pk]
                psid = str(pv.get("source_id") or pv.get("paper_id") or pk)
                record_source_meta(psid, pv)
                walk_items(pv, "Body", psid, pk)
            return {"metadata": meta, "per_source_metadata": per_source_meta, "paragraphs": paragraphs}

    walk_items(data)
    return {"metadata": meta, "per_source_metadata": per_source_meta, "paragraphs": paragraphs}


def parse_markdown_or_text(path: Path, source_id: str) -> Dict[str, Any]:
    raw = read_text_utf8(path)
    lines = raw.splitlines()
    title = None
    section = "Body"
    paragraphs: List[Dict[str, Any]] = []
    buf: List[str] = []
    buf_start_line = 1
    p_idx = 0

    def flush(end_line: int) -> None:
        nonlocal p_idx, buf
        txt = norm_ws(" ".join(buf))
        if txt:
            p_idx += 1
            paragraphs.append(
                {
                    "paragraph_id": f"L{buf_start_line}-L{end_line}",
                    "section": section,
                    "text": txt,
                    "source_id": source_id,
                    "location_type": "markdown_section_line" if path.suffix.lower() == ".md" else "text_line",
                    "pdf_page": None,
                }
            )
        buf = []

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            flush(i - 1)
            heading = stripped.lstrip("#").strip()
            if not title and stripped.startswith("# "):
                title = heading
            section = heading or section
            buf_start_line = i + 1
        elif not stripped:
            flush(i - 1)
            buf_start_line = i + 1
        else:
            if not buf:
                buf_start_line = i
            buf.append(stripped)
    flush(len(lines))

    return {
        "metadata": {"doi": None, "title": title, "authors": [], "license": None, "source_id": source_id},
        "paragraphs": paragraphs,
    }


def parse_pdf(path: Path, source_id: str) -> Dict[str, Any]:
    """Attempt real PDF extraction via pdftotext or installed Python PDF libraries."""
    paragraphs: List[Dict[str, Any]] = []
    parse_status = "ok"
    notes = ""
    pages_text: List[str] = []

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                pages_text = proc.stdout.split("\f")
        except Exception as exc:
            notes = f"pdftotext failed: {exc}"

    if not pages_text:
        for mod_name in ("fitz", "pypdf", "PyPDF2", "pdfplumber"):
            try:
                if mod_name == "fitz":
                    import fitz  # type: ignore

                    doc = fitz.open(str(path))
                    pages_text = [page.get_text("text") for page in doc]
                elif mod_name in ("pypdf", "PyPDF2"):
                    mod = __import__(mod_name)
                    reader = mod.PdfReader(str(path))
                    pages_text = [(p.extract_text() or "") for p in reader.pages]
                elif mod_name == "pdfplumber":
                    import pdfplumber  # type: ignore

                    with pdfplumber.open(str(path)) as pdf:
                        pages_text = [(p.extract_text() or "") for p in pdf.pages]
                if any(t.strip() for t in pages_text):
                    break
            except Exception:
                continue

    if not pages_text or not any(t.strip() for t in pages_text):
        parse_status = "pdf_text_empty_needs_ocr"
        notes = (
            "PDF yielded no extractable text layer (possibly scanned or missing PDF tool). "
            "Check ocr-tool (tesseract/pdftoppm) or mark source as partial/unreadable."
        )
    else:
        for page_num, page_txt in enumerate(pages_text, 1):
            blocks = [norm_ws(b) for b in re.split(r"\n\s*\n+", page_txt) if norm_ws(b)]
            for b_idx, blk in enumerate(blocks, 1):
                paragraphs.append(
                    {
                        "paragraph_id": f"page_{page_num}_p{b_idx:02d}",
                        "section": f"PDF Page {page_num}",
                        "text": blk,
                        "source_id": source_id,
                        "location_type": "pdf_page",
                        "pdf_page": page_num,
                    }
                )

    return {
        "metadata": {"doi": None, "title": path.stem, "authors": [], "license": None, "source_id": source_id},
        "paragraphs": paragraphs,
        "parse_status": parse_status,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Output contract extraction
# ---------------------------------------------------------------------------

def extract_output_contract(case_data: Dict[str, Any]) -> Dict[str, Any]:
    raw_contract = (
        case_data.get("output_contract")
        or case_data.get("output_schema")
        or case_data.get("contract")
        or case_data.get("expected_output")
        or {}
    )
    required_fields: List[str] = []
    field_descriptions: Dict[str, Any] = {}
    field_types: Dict[str, str] = {}

    def register_props(props: Dict[str, Any], add_all_if_empty: bool = True) -> None:
        for k, v in props.items():
            ks = str(k)
            field_descriptions[ks] = v
            if isinstance(v, dict) and isinstance(v.get("type"), str):
                field_types[ks] = v["type"]
            elif isinstance(v, str):
                low = v.strip().lower()
                if low in ("array", "list"):
                    field_types[ks] = "array"
                elif low in ("object", "dict", "map"):
                    field_types[ks] = "object"
                elif low in ("string", "str", "text"):
                    field_types[ks] = "string"
            if add_all_if_empty and ks not in required_fields:
                required_fields.append(ks)

    # Known wrapper keys under which a real case.json may nest the actual
    # required-fields list one or more levels deep, e.g.
    # {"output_schema": {"deliverables": {"required_fields": [...]}}}.
    _WRAPPER_KEYS = ("schema", "deliverables", "contract", "output_schema", "spec", "definition", "output_contract")
    _REQUIRED_KEYS = ("required", "required_fields", "required_keys", "fields_required")
    _PROPS_KEYS = ("properties", "fields", "field_definitions")

    def find_required_list(node: Any, depth: int = 0):
        """Recursively search for a required-fields list under common aliases,
        descending through known wrapper keys (bounded depth to avoid runaway
        recursion on malformed/cyclic-looking input)."""
        if not isinstance(node, dict) or depth > 4:
            return None, None
        for rk in _REQUIRED_KEYS:
            val = node.get(rk)
            if isinstance(val, list) and val:
                props = None
                for pk in _PROPS_KEYS:
                    if isinstance(node.get(pk), dict):
                        props = node[pk]
                        break
                return val, props
        for wk in _WRAPPER_KEYS:
            child = node.get(wk)
            if isinstance(child, dict):
                found, props = find_required_list(child, depth + 1)
                if found:
                    return found, props
        return None, None

    if isinstance(raw_contract, list):
        required_fields = [str(x) for x in raw_contract]
    elif isinstance(raw_contract, dict):
        req_src, props = find_required_list(raw_contract)
        if isinstance(req_src, list):
            required_fields = [str(x) for x in req_src]
        if isinstance(props, dict):
            register_props(props, add_all_if_empty=not bool(required_fields))
        if not required_fields:
            # Fallback: no required-list found anywhere nested; treat direct
            # non-meta top-level keys as the field list (legacy behavior).
            schema_meta_keys = {
                "$schema", "$id", "$defs", "definitions", "type", "title", "schema",
                "description", "additionalProperties", "required", "required_fields",
                "examples", "items", "required_files", "notes", "format",
                "deliverables", "output_schema", "contract", "spec", "definition",
            }
            for k, v in raw_contract.items():
                if k in schema_meta_keys:
                    continue
                field_descriptions[str(k)] = v
                if isinstance(v, dict) and isinstance(v.get("type"), str):
                    field_types[str(k)] = v["type"]
                if k not in required_fields:
                    required_fields.append(str(k))

    for core in ("case_id", "status", "sources", "uncertainty"):
        if core not in required_fields:
            required_fields.append(core)

    return {
        "raw": raw_contract,
        "required_fields": required_fields,
        "field_descriptions": field_descriptions,
        "field_types": field_types,
    }


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------

def _pick_manifest_file(item: Dict[str, Any]) -> Optional[str]:
    for k in ("file", "path", "material_file", "json_file", "text_file", "filename", "local_path", "material_path", "artifact"):
        v = item.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    files = item.get("files")
    if isinstance(files, list):
        for f in files:
            if isinstance(f, str) and f.strip().lower().endswith((".json", ".pdf", ".md", ".txt")):
                return f.strip()
    arts = item.get("artifacts")
    if isinstance(arts, dict):
        for k in ("json", "material", "text", "pdf", "md"):
            v = arts.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def _pick_manifest_xml(item: Dict[str, Any]) -> Optional[str]:
    for k in ("xml_file", "publisher_xml", "source_xml", "jats_xml", "xml_path"):
        v = item.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    arts = item.get("artifacts")
    if isinstance(arts, dict) and isinstance(arts.get("xml"), str):
        return arts["xml"].strip()
    files = item.get("files")
    if isinstance(files, list):
        for f in files:
            if isinstance(f, str) and f.strip().lower().endswith(".xml"):
                return f.strip()
    return None


def parse_manifest(manifest_data: Any) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    raw_list: List[Any] = []

    if isinstance(manifest_data, list):
        raw_list = manifest_data
    elif isinstance(manifest_data, dict):
        for key in ("papers", "documents", "sources", "corpus", "materials", "entries", "items", "articles"):
            val = manifest_data.get(key)
            if isinstance(val, list):
                raw_list = val
                break
            if isinstance(val, dict):
                for k, v in val.items():
                    if isinstance(v, dict):
                        item = dict(v)
                        item.setdefault("role", k)
                        item.setdefault("source_id", item.get("source_id") or k)
                        raw_list.append(item)
                break
        if not raw_list:
            for k, v in manifest_data.items():
                if isinstance(v, dict) and any(
                    f in v for f in ("doi", "DOI", "title", "file", "path", "source_id", "authors", "material_file", "xml_file")
                ):
                    item = dict(v)
                    item.setdefault("role", k)
                    item.setdefault("source_id", k)
                    raw_list.append(item)

    for idx, item in enumerate(raw_list, 1):
        if not isinstance(item, dict):
            continue
        sid = (
            item.get("source_id")
            or item.get("id")
            or item.get("paper_id")
            or item.get("doc_id")
            or item.get("role")
            or f"paper_{idx}"
        )
        role_raw = str(item.get("role") or ("primary" if idx == 1 else "secondary" if idx == 2 else "additional")).lower()
        if "prim" in role_raw or role_raw in ("paper1", "paper_1", "main"):
            role = "primary"
        elif "sec" in role_raw or role_raw in ("paper2", "paper_2"):
            role = "secondary"
        else:
            role = "additional"
        entries.append(
            {
                "source_id": str(sid),
                "role": role,
                "doi": item.get("doi") or item.get("DOI"),
                "title": item.get("title") or item.get("article_title"),
                "authors": extract_authors_list(item.get("authors") or item.get("author") or item.get("creators")),
                "license": item.get("license") or item.get("licence"),
                "source_hash": item.get("sha256") or item.get("hash") or item.get("source_hash") or item.get("digest"),
                "file": _pick_manifest_file(item),
                "xml_file": _pick_manifest_xml(item),
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Main inspection workflow
# ---------------------------------------------------------------------------

def cmd_inspect(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    warnings: List[Dict[str, str]] = []
    if not input_dir.exists():
        print(f"[ERROR] Input directory not found: {input_dir}", file=sys.stderr)
        return 1

    all_files = sorted(
        p for p in input_dir.rglob("*") if p.is_file() and not p.name.startswith(".")
    )
    rel_map = {p.relative_to(input_dir).as_posix(): p for p in all_files}

    # 1. Load case.json and task.md
    case_path = next((p for p in all_files if p.name == "case.json"), None)
    task_path = next((p for p in all_files if p.name.lower() == "task.md"), None)
    case_data: Dict[str, Any] = {}
    if case_path:
        loaded, err = safe_load_json(case_path)
        if err or not isinstance(loaded, dict):
            warnings.append({"code": "case_json_parse_error", "message": f"Failed to parse {case_path.name}: {err}"})
        else:
            case_data = loaded
    else:
        warnings.append({"code": "missing_case_json", "message": "No case.json found in input directory."})

    task_text = read_text_utf8(task_path) if task_path else ""
    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name)
    contract = extract_output_contract(case_data)

    # Record root metadata strictly as primary-paper-only boundary
    case_meta = extract_meta_from_dict(case_data)
    root_meta = {
        "doi": case_meta.get("doi"),
        "title": case_meta.get("title"),
        "authors": case_meta.get("authors") or [],
        "note": "Root DOI/title/authors belong strictly to the primary paper (if applicable) and MUST NOT be copied onto secondary papers.",
    }

    # 2. Load corpus-manifest.json if present
    manifest_path = next(
        (p for p in all_files if "manifest" in p.name.lower() and p.suffix.lower() == ".json"),
        None,
    )
    manifest_entries: List[Dict[str, Any]] = []
    if manifest_path:
        mdata, merr = safe_load_json(manifest_path)
        if merr:
            warnings.append({"code": "manifest_parse_error", "message": f"Failed to parse {manifest_path.name}: {merr}"})
        else:
            manifest_entries = parse_manifest(mdata)

    # 3. Parse all XML files (including XML-content .txt files declared via manifest xml_file)
    declared_xml_names: Set[str] = {
        Path(norm_rel_str(e["xml_file"])).name for e in manifest_entries if e.get("xml_file")
    }
    xml_parsed: Dict[str, Dict[str, Any]] = {}
    for xp in all_files:
        if xp.suffix.lower() == ".xml" or xp.name in declared_xml_names or (xp.suffix.lower() == ".txt" and looks_like_xml(xp)):
            rel = xp.relative_to(input_dir).as_posix()
            parsed_x = parse_jats_xml(xp)
            xml_parsed[rel] = parsed_x
            if parsed_x["parse_error"]:
                warnings.append({"code": "xml_parse_error", "message": f"{rel}: {parsed_x['parse_error']}"})

    # Identify per-paper material files vs aggregated material.json
    reserved_names = {"case.json"}
    if manifest_path:
        reserved_names.add(manifest_path.name)

    primary_json = next((p for p in all_files if p.name in ("primary-material.json", "primary_material.json", "primary.json")), None)
    secondary_json = next((p for p in all_files if p.name in ("secondary-material.json", "secondary_material.json", "secondary.json")), None)
    agg_material_json = next((p for p in all_files if p.name in ("material.json", "materials.json", "corpus.json")), None)

    sources: List[Dict[str, Any]] = []
    consumed_paths: Set[Path] = set()

    def attach_xml_if_matched(src_entry: Dict[str, Any], preferred_xml: Optional[str] = None) -> None:
        if preferred_xml:
            norm_pref = norm_rel_str(preferred_xml)
            candidate = input_dir / norm_pref
            if not candidate.exists():
                candidate = next((p for p in all_files if p.name == Path(norm_pref).name), None)  # type: ignore
            if candidate and candidate.exists():
                rel = candidate.relative_to(input_dir).as_posix()
                src_entry["xml_verification_file"] = rel
                consumed_paths.add(candidate)
                xp_info = xml_parsed.get(rel) or parse_jats_xml(candidate)
                xml_parsed[rel] = xp_info
                if not src_entry.get("doi") and xp_info.get("doi"):
                    src_entry["doi"] = xp_info["doi"]
                if (not src_entry.get("title") or src_entry["title"] == src_entry["source_id"]) and xp_info.get("title"):
                    src_entry["title"] = xp_info["title"]
                if not src_entry.get("authors") and xp_info.get("authors"):
                    src_entry["authors"] = xp_info["authors"]
                if not src_entry.get("license") and xp_info.get("license"):
                    src_entry["license"] = xp_info["license"]
                return
        for rel, xp_info in xml_parsed.items():
            xp = input_dir / rel
            if xp in consumed_paths:
                continue
            doi_match = (
                src_entry.get("doi")
                and xp_info.get("doi")
                and src_entry["doi"].strip().lower() == xp_info["doi"].strip().lower()
            )
            role_tok = src_entry.get("role", "").lower()
            sid_tok = src_entry.get("source_id", "").lower()
            name_low = xp.name.lower()
            role_match = (role_tok in ("primary", "secondary") and role_tok in name_low) or (len(sid_tok) >= 4 and sid_tok in name_low)
            if doi_match or role_match:
                src_entry["xml_verification_file"] = rel
                consumed_paths.add(xp)
                if not src_entry.get("doi") and xp_info.get("doi"):
                    src_entry["doi"] = xp_info["doi"]
                if (not src_entry.get("title") or src_entry["title"] == src_entry["source_id"]) and xp_info.get("title"):
                    src_entry["title"] = xp_info["title"]
                if not src_entry.get("authors") and xp_info.get("authors"):
                    src_entry["authors"] = xp_info["authors"]
                if not src_entry.get("license") and xp_info.get("license"):
                    src_entry["license"] = xp_info["license"]
                break

    def ingest_file(
        path: Path,
        source_id: str,
        role: str,
        manifest_meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        consumed_paths.add(path)
        rel = path.relative_to(input_dir).as_posix()
        suffix = path.suffix.lower()
        parse_status = "ok"
        notes = ""
        has_pdf = suffix == ".pdf"
        paragraphs: List[Dict[str, Any]] = []
        fmeta: Dict[str, Any] = {}

        if suffix == ".json":
            loaded, err = safe_load_json(path)
            if err:
                parse_status = "json_parse_error"
                notes = err
                warnings.append({"code": "json_parse_error", "message": f"{rel}: {err}"})
            else:
                parsed = extract_paragraphs_from_json(loaded, default_source_id=source_id)
                fmeta = parsed["metadata"]
                paragraphs = parsed["paragraphs"]
        elif suffix == ".xml" or (suffix == ".txt" and rel in xml_parsed):
            xp_info = xml_parsed.get(rel) or parse_jats_xml(path)
            fmeta = {
                "doi": xp_info["doi"],
                "title": xp_info["title"],
                "authors": xp_info["authors"],
                "license": xp_info.get("license"),
            }
            paragraphs = xp_info["paragraphs"]
            if xp_info["parse_error"]:
                parse_status = "xml_parse_error"
                notes = xp_info["parse_error"]
        elif suffix in (".md", ".txt"):
            parsed = parse_markdown_or_text(path, source_id)
            fmeta = parsed["metadata"]
            paragraphs = parsed["paragraphs"]
        elif suffix == ".pdf":
            parsed = parse_pdf(path, source_id)
            fmeta = parsed["metadata"]
            paragraphs = parsed["paragraphs"]
            parse_status = parsed["parse_status"]
            notes = parsed["notes"]
            if parse_status != "ok":
                warnings.append({"code": parse_status, "message": f"{rel}: {notes}"})

        for p in paragraphs:
            p["source_id"] = source_id

        m = manifest_meta or {}
        loc_types = sorted({p.get("location_type", "jats_paragraph_id") for p in paragraphs})
        location_type = loc_types[0] if len(loc_types) == 1 else ("mixed" if loc_types else ("pdf_page" if has_pdf else "jats_paragraph_id"))

        # Strict per-paper metadata isolation: NEVER copy root_meta onto secondary!
        doi = m.get("doi") or fmeta.get("doi")
        title = m.get("title") or fmeta.get("title")
        authors = m.get("authors") or fmeta.get("authors") or []
        if role == "primary":
            doi = doi or root_meta["doi"]
            title = title or root_meta["title"]
            if not authors:
                authors = root_meta["authors"]

        full_text = " ".join(p["text"] for p in paragraphs)
        entry: Dict[str, Any] = {
            "source_id": source_id,
            "role": role,
            "doi": doi,
            "title": title or source_id,
            "authors": authors,
            "license": m.get("license") or fmeta.get("license"),
            "source_hash": m.get("source_hash") or sha256_file(path),
            "text_fingerprint": sha256_text(full_text) if full_text else None,
            "files": [rel],
            "alternate_formats": [],
            "xml_verification_file": None,
            "location_type": location_type,
            "has_pdf": has_pdf,
            "paragraph_count": len(paragraphs),
            "parse_status": parse_status,
            "notes": notes,
            "paragraphs": paragraphs,
        }
        attach_xml_if_matched(entry, m.get("xml_file"))
        return entry

    def resolve_manifest_path(entry: Dict[str, Any], idx: int) -> Optional[Path]:
        raw_f = entry.get("file")
        if raw_f:
            norm_f = norm_rel_str(raw_f)
            cand = input_dir / norm_f
            if cand.exists() and cand.is_file():
                return cand
            base_match = next((p for p in all_files if p.name == Path(norm_f).name), None)
            if base_match:
                return base_match
        # Fallback by role or filename match
        if entry["role"] == "primary" and primary_json and primary_json not in consumed_paths:
            return primary_json
        if entry["role"] == "secondary" and secondary_json and secondary_json not in consumed_paths:
            return secondary_json
        # Try matching source_id in filename (excluding manifest/case/agg)
        sid_low = entry["source_id"].lower()
        for p in all_files:
            if p in consumed_paths or p.name in reserved_names or p == task_path or p == agg_material_json:
                continue
            if len(sid_low) >= 4 and sid_low in p.stem.lower() and p.suffix.lower() in (".json", ".pdf", ".md", ".txt"):
                return p
        return None

    # Case A: Manifest drives paper ingestion
    if manifest_entries:
        for idx, entry in enumerate(manifest_entries, 1):
            fpath = resolve_manifest_path(entry, idx)
            if fpath and fpath not in consumed_paths:
                sources.append(ingest_file(fpath, entry["source_id"], entry["role"], entry))
            elif fpath and fpath in consumed_paths:
                # Duplicate manifest pointer to same file
                existing = next((s for s in sources if fpath.relative_to(input_dir).as_posix() in s["files"]), None)
                if existing:
                    warnings.append({
                        "code": "manifest_duplicate_file",
                        "message": f"Manifest entry '{entry['source_id']}' points to already-ingested file '{fpath.name}'.",
                    })
            else:
                # Check if agg_material_json contains paragraphs for this source_id before declaring missing
                found_in_agg = False
                if agg_material_json and agg_material_json.exists():
                    adata, aerr = safe_load_json(agg_material_json)
                    if not aerr and adata is not None:
                        aparsed = extract_paragraphs_from_json(adata, default_source_id="primary")
                        matched_p = [p for p in aparsed["paragraphs"] if str(p.get("source_id") or "") == entry["source_id"]]
                        if matched_p:
                            found_in_agg = True
                            full_txt = " ".join(x["text"] for x in matched_p)
                            psmeta = aparsed.get("per_source_metadata", {}).get(entry["source_id"], {})
                            src_obj = {
                                "source_id": entry["source_id"],
                                "role": entry["role"],
                                "doi": entry.get("doi") or psmeta.get("doi"),
                                "title": entry.get("title") or psmeta.get("title") or entry["source_id"],
                                "authors": entry.get("authors") or psmeta.get("authors") or [],
                                "license": entry.get("license") or psmeta.get("license"),
                                "source_hash": entry.get("source_hash") or sha256_file(agg_material_json),
                                "text_fingerprint": sha256_text(full_txt),
                                "files": [agg_material_json.relative_to(input_dir).as_posix()],
                                "alternate_formats": [],
                                "xml_verification_file": None,
                                "location_type": matched_p[0].get("location_type", "jats_paragraph_id"),
                                "has_pdf": False,
                                "paragraph_count": len(matched_p),
                                "parse_status": "ok",
                                "notes": "Extracted from aggregated material.json by matching source_id.",
                                "paragraphs": matched_p,
                            }
                            attach_xml_if_matched(src_obj, entry.get("xml_file"))
                            sources.append(src_obj)
                if not found_in_agg:
                    warnings.append({
                        "code": "missing_file",
                        "message": f"Manifest file '{entry.get('file')}' for source '{entry['source_id']}' not found.",
                    })
                    sources.append(
                        {
                            "source_id": entry["source_id"],
                            "role": entry["role"],
                            "doi": entry.get("doi"),
                            "title": entry.get("title") or entry["source_id"],
                            "authors": entry.get("authors") or [],
                            "license": entry.get("license"),
                            "source_hash": entry.get("source_hash"),
                            "text_fingerprint": None,
                            "files": [],
                            "alternate_formats": [],
                            "xml_verification_file": entry.get("xml_file"),
                            "location_type": "jats_paragraph_id",
                            "has_pdf": False,
                            "paragraph_count": 0,
                            "parse_status": "missing_file",
                            "notes": f"Declared in manifest but file '{entry.get('file')}' is missing.",
                            "paragraphs": [],
                        }
                    )

    # Case B: Explicit primary-material.json / secondary-material.json not consumed by manifest
    if primary_json and primary_json not in consumed_paths:
        sources.append(ingest_file(primary_json, "primary", "primary"))
    if secondary_json and secondary_json not in consumed_paths:
        sources.append(ingest_file(secondary_json, "secondary", "secondary"))

    # Handle aggregated material.json carefully (avoid duplicating already-ingested primary/secondary)
    if agg_material_json and agg_material_json not in consumed_paths:
        if sources:
            consumed_paths.add(agg_material_json)
            # Check if material.json carries any unindexed paragraph IDs
            adata, aerr = safe_load_json(agg_material_json)
            extra_note = ""
            if not aerr and adata is not None:
                aparsed = extract_paragraphs_from_json(adata, default_source_id="primary")
                known_texts = {norm_ws(p["text"])[:80] for s in sources for p in s["paragraphs"]}
                unseen = [p for p in aparsed["paragraphs"] if norm_ws(p["text"])[:80] not in known_texts]
                if unseen:
                    extra_note = f" Note: {len(unseen)} paragraph(s) in {agg_material_json.name} did not match individual files verbatim; review if needed."
            warnings.append(
                {
                    "code": "aggregated_index_detected",
                    "message": (
                        f"'{agg_material_json.relative_to(input_dir).as_posix()}' detected alongside individual paper files; "
                        f"treated as aggregated index (not an extra independent paper).{extra_note}"
                    ),
                }
            )
        else:
            loaded, err = safe_load_json(agg_material_json)
            consumed_paths.add(agg_material_json)
            if err:
                warnings.append({"code": "json_parse_error", "message": f"{agg_material_json.name}: {err}"})
            else:
                parsed = extract_paragraphs_from_json(loaded, default_source_id="primary")
                grouped: Dict[str, List[Dict[str, Any]]] = {}
                for p in parsed["paragraphs"]:
                    sid = str(p.get("source_id") or "primary")
                    grouped.setdefault(sid, []).append(p)
                for idx, (sid, plist) in enumerate(grouped.items(), 1):
                    role = "primary" if idx == 1 else ("secondary" if idx == 2 else "additional")
                    full_txt = " ".join(x["text"] for x in plist)
                    psmeta = parsed.get("per_source_metadata", {}).get(sid, {})
                    entry = {
                        "source_id": sid,
                        "role": role,
                        "doi": psmeta.get("doi") or (root_meta["doi"] if role == "primary" else None),
                        "title": psmeta.get("title") or (root_meta["title"] if role == "primary" else None) or sid,
                        "authors": psmeta.get("authors") or (root_meta["authors"] if role == "primary" else []),
                        "license": psmeta.get("license"),
                        "source_hash": sha256_file(agg_material_json),
                        "text_fingerprint": sha256_text(full_txt),
                        "files": [agg_material_json.relative_to(input_dir).as_posix()],
                        "alternate_formats": [],
                        "xml_verification_file": None,
                        "location_type": plist[0].get("location_type", "jats_paragraph_id") if plist else "jats_paragraph_id",
                        "has_pdf": False,
                        "paragraph_count": len(plist),
                        "parse_status": "ok",
                        "notes": f"Split from aggregated {agg_material_json.name} by source_id.",
                        "paragraphs": plist,
                    }
                    attach_xml_if_matched(entry)
                    sources.append(entry)

    # Case C: Any remaining content files (.pdf, .json, .md, .txt, .xml)
    for p in all_files:
        if p in consumed_paths or p.name in reserved_names or p == task_path:
            continue
        if p.suffix.lower() not in (".json", ".md", ".txt", ".pdf", ".xml"):
            continue
        rel = p.relative_to(input_dir).as_posix()
        role = "primary" if not sources else ("secondary" if len(sources) == 1 else "additional")
        cand = ingest_file(p, p.stem, role)
        if p.suffix.lower() == ".json" and cand["paragraph_count"] == 0 and cand["parse_status"] == "ok":
            warnings.append(
                {
                    "code": "non_corpus_json_skipped",
                    "message": f"Skipped auxiliary JSON '{rel}' (0 paragraphs extracted; not a paper corpus file).",
                }
            )
            continue
        cand_text = " ".join(x["text"] for x in cand["paragraphs"])

        # Deduplicate multi-format copies of the SAME paper (safe overlap threshold!)
        matched_existing: Optional[Dict[str, Any]] = None
        for existing in sources:
            if existing["paragraph_count"] == 0:
                continue
            ex_text = " ".join(x["text"] for x in existing["paragraphs"])
            same_doi = (
                existing.get("doi")
                and cand.get("doi")
                and existing["doi"].strip().lower() == cand["doi"].strip().lower()
            )
            containment, jaccard, min_sh = text_overlap_metrics(ex_text, cand_text)
            text_dup = jaccard >= 0.70 or (containment >= 0.88 and min_sh >= 40)
            if same_doi or text_dup:
                matched_existing = existing
                break

        if matched_existing is not None:
            matched_existing["alternate_formats"].append(rel)
            if cand["has_pdf"]:
                matched_existing["has_pdf"] = True
            if rel in xml_parsed and not matched_existing.get("xml_verification_file"):
                matched_existing["xml_verification_file"] = rel
            warnings.append(
                {
                    "code": "same_paper_multiformat_deduplicated",
                    "message": (
                        f"File '{rel}' matches existing source '{matched_existing['source_id']}' "
                        "(same DOI or high text overlap); grouped as alternate format, NOT an independent paper."
                    ),
                }
            )
        else:
            sources.append(cand)

    # Locator & modality boundary warnings
    if sources and not any(s["has_pdf"] for s in sources):
        warnings.append(
            {
                "code": "no_pdf_in_bundle",
                "message": (
                    "No PDF files present in input bundle. All locations are JATS/text paragraph IDs — "
                    "NEVER fabricate PDF page numbers (e.g., 'Page 1'). Keep pdf_page=null."
                ),
            }
        )
    if any(s.get("xml_verification_file") for s in sources):
        warnings.append(
            {
                "code": "xml_formula_verification_available",
                "message": (
                    "Publisher XML available for verifying linearized inline formulas, subscripts, superscripts, and tables. "
                    "Use `inspect_case.py xml-check` whenever checking chemical/mathematical expressions."
                ),
            }
        )
    if len(sources) >= 2 and (root_meta["doi"] or root_meta["title"] or root_meta["authors"]):
        warnings.append(
            {
                "code": "root_metadata_primary_only",
                "message": (
                    "Root DOI/title/authors in case.json belong ONLY to the primary paper; "
                    "never apply them to secondary papers."
                ),
            }
        )

    corpus_index = {
        "schema_version": "2.0.0",
        "case_id": case_id,
        "input_dir": str(input_dir),
        "all_input_files": list(rel_map.keys()),
        "root_case_metadata": root_meta,
        "output_contract": contract,
        "task_excerpt": task_text[:3000],
        "independent_paper_count": len([s for s in sources if s["parse_status"] == "ok" and s["paragraph_count"] > 0]),
        "warnings": warnings,
        "sources": sources,
    }

    index_path = work_dir / "corpus_index.json"
    index_path.write_text(json.dumps(corpus_index, ensure_ascii=False, indent=2), encoding="utf-8")

    # Write result_skeleton.json matching output_contract
    skeleton: Dict[str, Any] = {"case_id": case_id}
    for field in contract["required_fields"]:
        skeleton.setdefault(field, None)
    skeleton["status"] = "partial"
    skeleton["sources"] = [
        {k: v for k, v in s.items() if k not in ("paragraphs", "text_fingerprint")}
        for s in sources
    ]
    skeleton["uncertainty"] = []
    skeleton["change_log"] = []
    (work_dir / "result_skeleton.json").write_text(
        json.dumps(skeleton, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Compact human/LLM-readable case_brief.md including section TOC!
    lines: List[str] = [
        f"# Case Intake Brief — `{case_id}`",
        "",
        f"- **Independent readable papers**: {corpus_index['independent_paper_count']} (total declared sources: {len(sources)})",
        f"- **Input files discovered**: {', '.join(corpus_index['all_input_files']) or '(none)'}",
        f"- **Required `output_contract` fields**: `{', '.join(contract['required_fields'])}`",
        "",
        "## Papers Inventory",
        "",
        "| source_id | role | DOI | title | paragraphs | location_type | has_pdf | xml_check | alt_formats |",
        "|---|---|---|---|---:|---|---|---|---|",
    ]
    for s in sources:
        lines.append(
            f"| `{s['source_id']}` | {s['role']} | {s.get('doi') or 'unreported'} | "
            f"{(s.get('title') or '')[:60]} | {s['paragraph_count']} | `{s['location_type']}` | "
            f"{s['has_pdf']} | {s.get('xml_verification_file') or '-'} | "
            f"{', '.join(s.get('alternate_formats') or []) or '-'} |"
        )

    lines += ["", "## Section Table of Contents", ""]
    for s in sources:
        if not s["paragraphs"]:
            continue
        sec_counts: Dict[str, int] = {}
        for p in s["paragraphs"]:
            sc = p.get("section") or "Body"
            sec_counts[sc] = sec_counts.get(sc, 0) + 1
        toc_str = ", ".join(f"{k} ({v})" for k, v in list(sec_counts.items())[:12])
        if len(sec_counts) > 12:
            toc_str += f", +{len(sec_counts) - 12} more"
        lines.append(f"- **`{s['source_id']}`** ({s['paragraph_count']} paras): {toc_str}")

    lines += ["", "## Guardrails & Warnings", ""]
    if warnings:
        for w in warnings:
            lines.append(f"- **`{w['code']}`**: {w['message']}")
    else:
        lines.append("- None.")

    lines += [
        "",
        "## Next Commands",
        "```bash",
        f"python3 -B /skills/weekly-skill/scripts/inspect_case.py read --index {index_path} --source <source_id> --start 0 --limit 60",
        "```",
    ]
    brief_path = work_dir / "case_brief.md"
    brief_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------------------
# Subcommand: read
# ---------------------------------------------------------------------------

def cmd_read(args: argparse.Namespace) -> int:
    data, err = safe_load_json(Path(args.index))
    if err or not isinstance(data, dict):
        print(f"[ERROR] Could not read index: {err}", file=sys.stderr)
        return 1

    id_filter = {x.strip() for x in args.ids.split(",") if x.strip()} if args.ids else None
    regex = re.compile(args.search, re.IGNORECASE) if args.search else None

    for src in data.get("sources", []):
        if args.source and src["source_id"] != args.source:
            continue
        paras = src.get("paragraphs", [])
        filtered = []
        for p in paras:
            if id_filter and p["paragraph_id"] not in id_filter:
                continue
            if args.section and args.section.lower() not in (p.get("section") or "").lower():
                continue
            if regex and not regex.search(p.get("text", "")):
                continue
            filtered.append(p)

        sliced = filtered[args.start : args.start + args.limit]
        print(
            f"=== SOURCE: {src['source_id']} ({src['role']}) | DOI: {src.get('doi') or 'unreported'} | "
            f"showing {len(sliced)}/{len(filtered)} matching paragraphs (offset={args.start}) ==="
        )
        print(f"Title: {src.get('title')}")
        if src.get("authors"):
            print(f"Authors: {', '.join(src['authors'][:10])}")
        if src.get("license"):
            print(f"License: {src['license']}")
        print()
        for p in sliced:
            loc = f"pdf_p.{p['pdf_page']}/{p['paragraph_id']}" if p.get("pdf_page") else p["paragraph_id"]
            print(f"[{p['source_id']} | {loc} | {p.get('section', 'Body')}]")
            print(p["text"])
            print()
    return 0


# ---------------------------------------------------------------------------
# Subcommand: xml-check
# ---------------------------------------------------------------------------

def cmd_xml_check(args: argparse.Namespace) -> int:
    xml_path = Path(args.xml)
    if not xml_path.exists():
        print(f"[ERROR] XML file not found: {xml_path}", file=sys.stderr)
        return 1
    parsed = parse_jats_xml(xml_path)
    if parsed["parse_error"]:
        print(f"[ERROR] XML parse error: {parsed['parse_error']}", file=sys.stderr)
        return 1

    print(f"XML Metadata | DOI: {parsed['doi']} | Title: {parsed['title']} | Authors: {', '.join(parsed['authors'][:8])}")
    print()

    regex = re.compile(args.search, re.IGNORECASE) if args.search else None
    matched = 0
    for p in parsed["paragraphs"]:
        if args.id and p["paragraph_id"] != args.id:
            continue
        if regex and not (regex.search(p["text"]) or regex.search(p["markup_text"])):
            continue
        matched += 1
        print(f"[XML {p['paragraph_id']} | {p['section']}]")
        print(f"  PLAIN : {p['text']}")
        print(f"  MARKUP: {p['markup_text']}")
        print()
        if matched >= args.limit:
            break

    if args.tables or (not args.id and not args.search):
        for tbl in parsed["tables"]:
            print(f"[TABLE {tbl['table_id']} | {tbl['label']}] {tbl['caption']}")
            for row in tbl["rows"][:25]:
                print("  | " + " | ".join(row) + " |")
            print()
    return 0


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Literature KG corpus intake and JATS XML verifier.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect /input directory and build corpus_index.json.")
    p_ins.add_argument("--input-dir", default="/input", help="Input directory containing case.json and materials.")
    p_ins.add_argument("--work-dir", default="/app/work", help="Working directory for corpus_index.json.")
    p_ins.set_defaults(func=cmd_inspect)

    p_read = sub.add_parser("read", help="Read indexed paragraphs cleanly in bounded chunks.")
    p_read.add_argument("--index", default="/app/work/corpus_index.json", help="Path to corpus_index.json.")
    p_read.add_argument("--source", default=None, help="Filter by source_id.")
    p_read.add_argument("--section", default=None, help="Substring filter on section title.")
    p_read.add_argument("--search", default=None, help="Regex filter on paragraph text.")
    p_read.add_argument("--ids", default=None, help="Comma-separated paragraph_ids to read.")
    p_read.add_argument("--start", type=int, default=0, help="Start offset.")
    p_read.add_argument("--limit", type=int, default=60, help="Max paragraphs to print.")
    p_read.set_defaults(func=cmd_read)

    p_xml = sub.add_parser("xml-check", help="Inspect original JATS XML (or XML-content .txt) for exact formulas/subscripts/tables.")
    p_xml.add_argument("--xml", required=True, help="Path to JATS XML file.")
    p_xml.add_argument("--id", default=None, help="Exact JATS paragraph/element id.")
    p_xml.add_argument("--search", default=None, help="Regex search across XML paragraphs.")
    p_xml.add_argument("--tables", action="store_true", help="Print XML tables.")
    p_xml.add_argument("--limit", type=int, default=20, help="Max paragraphs to print.")
    p_xml.set_defaults(func=cmd_xml_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
