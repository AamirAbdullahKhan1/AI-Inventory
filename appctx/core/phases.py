"""Phases, document types and the coverage preview.

The document type is detected from the file's content: its title, document-control fields, headings and vocabulary.
The file name counts for little. Every reason for a detection is kept as an exact piece of the file's text, so the
user can see why, and correct it. Nothing here calls a model.
"""
import json
from pathlib import Path
import re

CONFIG = Path(__file__).resolve().parents[2] / "config" / "phases.json"
PHASES = ("pre_development", "post_development")
LEGACY_PHASES = {"design": "pre_development", "development": "post_development"}       # stored by earlier versions
TYPE_CODE = re.compile(r"(?<![A-Za-z])(BRD|PRD|FRD|NFR|HLD|LLD|ADR|SBOM|DPIA|ERD)(?![A-Za-z])")
CODE_TYPE = {"ERD": "DATA_MODEL"}


def canonical(phase):
    return LEGACY_PHASES.get(phase, phase)


def load_config(path=CONFIG):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _norm(text):
    return re.sub(r"\s+", " ", text.replace("‑", "-").replace("‐", "-")).strip().casefold()


def _has(text, phrase):
    """Phrase match on word boundaries; phrases that end in a space or punctuation match as written."""
    if not phrase[-1].isalnum() or not phrase[0].isalnum():
        return phrase in text
    return re.search(r"(?<![a-z0-9])(?<!non-)(?<!non )" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


def classify(ledger, filename=None, config=None):
    """Return {doc_type, confidence, needs_confirmation, also_covers, reasons, scores} for one parsed file."""
    config = config or load_config()
    types = config["doc_types"]
    artifact = ledger["artifact"]
    role = artifact.get("role")
    if role in ("diagram", "image"):
        return {"doc_type": "DIAGRAM", "confidence": "high" if role == "diagram" else "medium",
                "needs_confirmation": role != "diagram", "also_covers": [],
                "reasons": [{"signal": "format", "text": f"{artifact.get('format')} file read as a diagram"}], "scores": {"DIAGRAM": 10}}
    if role in ("iac", "sbom"):
        code, text = ("DEPLOYMENT", "an infrastructure file") if role == "iac" else ("SBOM", "a software bill of materials")
        return {"doc_type": code, "confidence": "high", "needs_confirmation": False, "also_covers": [],
                "reasons": [{"signal": "format", "text": text}], "scores": {code: 10}}
    if role == "api_spec":
        return {"doc_type": "API_SPEC", "confidence": "high", "needs_confirmation": False, "also_covers": [],
                "reasons": [{"signal": "format", "text": "an OpenAPI or AsyncAPI specification"}], "scores": {"API_SPEC": 10}}
    blocks = ledger["blocks"]
    headings = [b for b in blocks if b["kind"] == "heading"]
    scores = {code: 0 for code in types}
    reasons = {code: [] for code in types}

    def add(code, points, signal, text):
        if code in scores:
            scores[code] += points
            if len(reasons[code]) < 6:
                reasons[code].append({"signal": signal, "text": text[:160]})

    # 1. title: the first headings, or the first block when a file has no headings
    title_blocks = headings[:2] or blocks[:1]
    for block in title_blocks:
        text = _norm(block["original_text"])
        for code, spec in types.items():
            for phrase in spec.get("title", []):
                if _has(text, phrase):
                    add(code, 10, "title", block["original_text"])
                    break
    # 2. document-control fields: a type code inside an id such as XX-YY-BRD-001, or a "Document type" row
    for block in blocks[:6]:
        if block["kind"] != "table":
            continue
        for line in block["original_text"].splitlines():
            cells = line.split("\t")
            if len(cells) < 2:
                continue
            label, value = _norm(cells[0]), cells[1]
            if label in ("document id", "document number", "reference", "doc id", "id", "document type", "type", "title"):
                for code in {CODE_TYPE.get(m, m) for m in TYPE_CODE.findall(value)}:
                    add(code, 6, "document control", line.replace("\t", ": "))
                for code, spec in types.items():
                    if any(_has(_norm(value), p) for p in spec.get("title", [])):
                        add(code, 6, "document control", line.replace("\t", ": "))
    # 3. headings: each distinct heading keyword counts once, at most four per type
    seen = {code: set() for code in types}
    for block in headings[2:] if len(headings) > 2 else headings:
        text = _norm(block["original_text"])
        for code, spec in types.items():
            for phrase in spec.get("headings", []):
                if phrase not in seen[code] and len(seen[code]) < 4 and _has(text, phrase):
                    seen[code].add(phrase)
                    add(code, 2, "heading", block["original_text"])
    # 4. vocabulary in the body: each distinct phrase counts once, at most four per type
    body = _norm(" ".join(b["original_text"] for b in blocks))[:200_000]
    for code, spec in types.items():
        found = [p for p in spec.get("words", []) if _has(body, p)][:4]
        for phrase in found:
            add(code, 1, "wording", phrase.strip())
    # 5. the file name: a weak hint only
    stem = Path(filename or artifact.get("filename") or "").stem
    for token in re.split(r"[^A-Za-z]+", stem):
        code = CODE_TYPE.get(token.upper(), token.upper())
        if code in scores and code not in ("OTHER", "DIAGRAM"):
            add(code, 3, "file name", stem)
    if ledger.get("supplied_diagrams"):
        add("DIAGRAM", 4, "embedded diagram", f"{len(ledger['supplied_diagrams'])} diagram(s) inside the file")

    ranked = sorted(((s, c) for c, s in scores.items() if s > 0 and c not in ("OTHER",)), reverse=True)
    if not ranked or ranked[0][0] < 3:
        return {"doc_type": "OTHER", "confidence": "low", "needs_confirmation": True, "also_covers": [],
                "reasons": [{"signal": "none", "text": "no title, heading or wording matched a known document type"}],
                "scores": {c: s for s, c in ranked}}
    top, best = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0
    if best == "DIAGRAM" and len(ranked) > 1:          # a document with an embedded diagram stays a document
        top, best = ranked[1]
        second = ranked[2][0] if len(ranked) > 2 else 0
    if top >= 10 and top >= 1.5 * max(second, 1):
        confidence = "high"
    elif top >= 6:
        confidence = "medium"
    else:
        confidence = "low"
    also = [c for s, c in ranked if c != best and (s >= 10 or (c == "DIAGRAM" and s >= 4))]
    return {"doc_type": best, "confidence": confidence, "needs_confirmation": confidence != "high", "also_covers": also,
            "reasons": reasons[best], "scores": {c: s for s, c in ranked[:5]}}


def phase_check(phase, files, config=None):
    """files: [{filename, doc_type, also_covers}]. What the phase needs, what is there, and what each output section can expect."""
    config = config or load_config()
    phase = canonical(phase)
    if phase not in config["phases"]:
        raise ValueError(f"unknown phase '{phase}'; choose one of {', '.join(config['phases'])}")
    spec = config["phases"][phase]
    labels = {c: t["label"] for c, t in config["doc_types"].items()}
    have = {}
    for item in files:
        for code in [item.get("doc_type")] + list(item.get("also_covers") or []):
            if code:
                have.setdefault(code, []).append(item["filename"])

    def rows(groups):
        out = []
        for group in groups:
            by = sorted({f for code in group["any_of"] for f in have.get(code, [])})
            out.append({"any_of": group["any_of"], "labels": [labels[c] for c in group["any_of"]], "reason": group["reason"],
                        "satisfied_by": by, "present": bool(by)})
        return out

    required, recommended = rows(spec["required"]), rows(spec["recommended"])
    sections = []
    for section in config["sections"]:
        feeders = section["fed_by"]
        if not feeders:
            sections.append({"key": section["key"], "label": section["label"], "status": "always",
                             "message": "Always produced from what was read."})
            continue
        present = [c for c in feeders if c in have]
        absent = [c for c in feeders if c not in have]
        status = "covered" if len(present) >= 2 else "thin" if present else "not_covered"
        if status == "covered":
            message = "Fed by " + ", ".join(labels[c] for c in present) + "."
        elif status == "thin":
            message = f"Only {labels[present[0]]} feeds this section. Adding " + " or ".join(labels[c] for c in absent[:2]) + " would fill it out."
        else:
            message = "No uploaded document feeds this section. It will list what is missing. Add " + " or ".join(labels[c] for c in absent[:3]) + "."
        sections.append({"key": section["key"], "label": section["label"], "status": status, "fed_by_present": present, "message": message})
    warnings = [f"Required for the {spec['label']} phase and not uploaded: " + " or ".join(r["labels"]) + f" ({r['reason']}). "
                "The run still works; the sections that depend on it will be thin." for r in required if not r["present"]]
    unsure = [f"{i['filename']}: type '{labels.get(i['doc_type'], i['doc_type'])}' was detected with {i.get('confidence', 'low')} confidence; please confirm it."
              for i in files if i.get("needs_confirmation") and not i.get("confirmed")]
    return {"phase": phase, "phase_label": spec["label"], "required": required, "recommended": recommended,
            "sections": sections, "warnings": warnings, "to_confirm": unsure,
            "ready": not warnings}
