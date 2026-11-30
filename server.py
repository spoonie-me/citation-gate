#!/usr/bin/env python3
"""Citation Gate MCP server. The model reads and extracts. This code decides and writes the report."""
import html
import os
import re
from pathlib import Path

import safe_files
from mcp_stdio import serve
from verify import clean_doi, decode, find_identifiers, occurrences, verify, words

ROOT = Path(os.environ.get("CITATION_GATE_DIR") or Path(__file__).parent / "demo").expanduser()
MAX_CITATIONS = 40


def key(identifier):
    text = str(identifier).strip().lower().replace(" ", "")
    if text.startswith("pmid"):
        return "pmid:" + text[4:].lstrip(":")
    return "pmid:" + text if text.isdigit() else clean_doi(text).lower()


def list_documents():
    return {"documents": safe_files.listing(ROOT)}


def read_document(name):
    text = safe_files.read(ROOT, name)
    return {"name": name,
            "lines": [f"{i}: {line}" for i, line in enumerate(text.splitlines(), 1)],
            "identifiers_found_by_code": find_identifiers(text)}


QUOTED_RE = re.compile(r'"([^"\n]+)"|\u201c([^\u201d\n]+)\u201d')


def reference_spans(text):
    """For each mention: (identifier, line number, the identifier's line, the whole reference text).

    The reference text is the identifier's line plus the lines above it, back to a blank line
    or a line holding another identifier.
    """
    lines = decode(text).splitlines()
    mentions = occurrences(text)
    with_identifier = {m[1] for m in mentions}
    spans = []
    for identifier, number, _, _ in mentions:
        first = number
        while first > 1 and lines[first - 2].strip() and (first - 1) not in with_identifier:
            first -= 1
        spans.append((identifier, number, lines[number - 1], "\n".join(lines[first - 1:number])))
    return spans


def written_in(title, span):
    wanted, have = words(title), words(span)
    size = len(wanted)
    return bool(size) and any(have[i:i + size] == wanted for i in range(len(have) - size + 1))


def clearly_marked(title, line):
    """True only if the line has exactly one quoted passage and it is the whole title."""
    if re.search("[\u00ab\u00bb\u201e\u2039\u203a\u300c\u300d]|(?<!\\w)['\\u2018][^'\\u2019]+['\\u2019](?!\\w)", line):
        return False  # a second quoting style on the line: code cannot tell which is the title
    quoted = [a or b for a, b in QUOTED_RE.findall(line)]
    return len(quoted) == 1 and words(quoted[0]) == words(title)


def cell(value):
    text = html.escape(str(value or ""), quote=False).replace("\n", " ")
    text = re.sub(r"(?i)\bwww\.", "www&#8203;.", text.replace("://", ":&#8203;//"))
    return re.sub(r"([\\`*_\[\]|!~])", r"\\\1", text)


def check_document(name, citations):
    """Check every mention of every identifier and save a report the model cannot edit."""
    text = safe_files.read(ROOT, name)
    spans = reference_spans(text)
    if len(spans) > MAX_CITATIONS:
        raise ValueError(f"more than {MAX_CITATIONS} identifiers. Split the document")
    if not isinstance(citations, list) or not all(isinstance(c, dict) and "identifier" in c for c in citations):
        raise ValueError("citations must be a list of {identifier, claimed_title}")
    claimed = {}
    for c in citations:
        claimed.setdefault(key(c["identifier"]), []).append(str(c.get("claimed_title", "")))
    rows, checked = [], {}
    for identifier, line, own_line, span in spans:
        titles = claimed.get(key(identifier), [])
        here = [t for t in titles if written_in(t, span)]
        if not titles:
            row = blank_row(identifier, "", "NOT_SUBMITTED", "the model did not supply a title for this identifier")
        elif not here:
            row = blank_row(identifier, titles[0], "TITLE_NOT_IN_DOCUMENT",
                            "this title is not written in this reference. Copy it exactly. Retry once")
        else:
            title = max(here, key=lambda t: (clearly_marked(t, own_line), len(t)))
            if (key(identifier), title) not in checked:
                checked[(key(identifier), title)] = verify(identifier, title)
            row = dict(checked[(key(identifier), title)], identifier=identifier)
            if row["verdict"] == "MATCH" and not clearly_marked(title, own_line):
                row.update(verdict="CHECK_BY_HAND",
                           reason="the titles agree, but the document does not mark this title with quotes on the "
                                  "same line, so code cannot tell where it starts and ends. Read the whole reference")
        alone_on_line = sum(1 for other in spans if other[1] == line) == 1
        doubt = (not clearly_marked(row["claimed_title"], own_line) or not alone_on_line
                 or (row.get("real_title") and written_in(row["real_title"], text)))
        if row["verdict"] == "MISMATCH" and doubt:
            row.update(verdict="CHECK_BY_HAND", reason="the copied text differs from the record's title, but this reference "
                       "is not clear enough to call it wrong (no single quoted title, more than one identifier on the line, "
                       "or the real title is also written). Read the reference")
        row["line"] = line
        rows.append(row)
    present = {key(s[0]) for s in spans}
    ignored = [c["identifier"] for c in citations if key(c["identifier"]) not in present]
    counts = {}
    for row in rows:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    report = [f"# Citation check: {cell(name)}", "",
              "Checks that each DOI or PMID belongs to the title written with it. "
              "It does NOT check that the paper supports the claim. "
              "References without a DOI or PMID are not checked. This is not a retraction check.", "",
              f"Mentions found: {len(rows)}. " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())), "",
              "| Line | Identifier | Result | Title in document | Real title | Why |",
              "|---|---|---|---|---|---|"]
    report += ["| " + " | ".join(cell(r[k]) if k != "verdict" else r[k] for k in
                                 ("line", "identifier", "verdict", "claimed_title", "real_title", "reason")) + " |"
               for r in rows]
    path = safe_files.write_output(ROOT, Path(name).stem + "-" + Path(name).suffix.lstrip(".") + "-report.md", "\n".join(report) + "\n")
    return {"report_saved_to": str(path), "counts": counts, "results": rows,
            "ignored_because_not_in_document": ignored}


def blank_row(identifier, title, verdict, reason):
    return {"identifier": identifier, "claimed_title": title, "verdict": verdict,
            "reason": reason, "real_title": None, "url": None}


def obj(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


STRING = {"type": "string"}
TOOLS = {
    "list_documents": {"fn": list_documents, "description": "List the documents that can be checked.",
                       "schema": obj({}, [])},
    "read_document": {"fn": read_document, "schema": obj({"name": STRING}, ["name"]),
                      "description": "Read a document with line numbers, plus every DOI and PMID code found in it."},
    "check_document": {
        "fn": check_document,
        "description": "Check each DOI/PMID against the title the document gives for it, and save the report. "
                       "claimed_title must be copied exactly from the document, never from memory. Always send the complete list.",
        "schema": obj({"name": STRING, "citations": {"type": "array", "items": obj(
            {"identifier": STRING, "claimed_title": STRING}, ["identifier", "claimed_title"])}},
            ["name", "citations"])},
}

if __name__ == "__main__":
    serve("citation-gate", TOOLS)
