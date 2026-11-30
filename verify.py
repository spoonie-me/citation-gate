"""Deterministic check: does this DOI or PMID belong to the title the document claims?

Only the identifier is sent out (to PubMed, Crossref and doi.org). Titles are compared on this machine.
"""
import html
import http.client
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "citation-gate/0.1"
# Printable ASCII only, and no quotes, backticks, stars, square brackets, pipes or commas.
DOI_RE = re.compile(r"\b10\.\d{4,9}/(?:(?![\"'`*\[\]|,]|</)[!-~])+", re.I)
PMID_RE = re.compile(r"\bPMIDs?\b[\s:*#]*(\d{1,9}(?:\s*(?:[,;]|and)\s*\d{6,9}(?![\d./]))*)", re.I)
PMID_URL_RE = re.compile(r"(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/(\d{1,9})", re.I)
TAGS_RE = re.compile(r"</?(?:i|b|em|strong|sub|sup|scp|span|mml:\w+)(?:\s[^<>]*)?/?>", re.I)
NEGATIONS = {"no", "not", "non", "without", "never", "nor", "לא", "ללא", "אין", "nicht", "kein", "keine"}
_last_call = 0.0


class LookupFailed(Exception):
    """The service could not be reached. This says nothing about the citation."""


def fetch_json(url: str):
    """Return parsed JSON, or None on 404. Anything else raises LookupFailed."""
    global _last_call
    time.sleep(max(0.0, 0.4 - (time.monotonic() - _last_call)))  # stay under PubMed's 3 per second
    _last_call = time.monotonic()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise LookupFailed(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError) as exc:
        raise LookupFailed(str(exc)) from exc


def clean_doi(raw: str) -> str:
    doi = re.sub(r"^\s*(https?://(dx\.)?doi\.org/|doi\s*:\s*)", "", raw.strip(), flags=re.I)
    doi = re.split(r"[?#]|<br", doi, maxsplit=1, flags=re.I)[0]  # web address parts, not the DOI
    doi = doi.rstrip(".,;:]}>\"'_~/")
    doi = re.sub(r"(\.full(\.pdf)?|/full|/abstract|/pdf)$", "", doi, flags=re.I)
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1].rstrip(".,;:")
    return doi


def decode(text: str) -> str:
    return re.sub(r"%2F", "/", text, flags=re.I)


def occurrences(text: str):
    """Every DOI and PMID mention as (identifier, line_number, start, end) in the decoded text."""
    found = []
    offset = 0
    for number, line in enumerate(decode(text).splitlines(True), 1):
        line = re.sub(r"%2F", "/", line, flags=re.I)
        for m in DOI_RE.finditer(line):
            found.append((clean_doi(m.group(0)), number, offset + m.start(), offset + m.end()))
        for m in PMID_RE.finditer(line):
            for digits in re.findall(r"\d+", m.group(1)):
                found.append((f"PMID:{digits}", number, offset + m.start(), offset + m.end()))
        for m in PMID_URL_RE.finditer(line):
            found.append((f"PMID:{m.group(1)}", number, offset + m.start(), offset + m.end()))
        offset += len(line)
    return sorted(found, key=lambda f: (f[2], f[0]))


def find_identifiers(text: str):
    """Every DOI and PMID in the text, with line numbers, so none can be silently skipped."""
    unique = dict.fromkeys((identifier, line) for identifier, line, _, _ in occurrences(text))
    return [{"identifier": i, "line": n} for i, n in unique]


def words(title: str):
    """Comparable tokens. Signs such as CD4+, CD4-, < and > are kept because they change meaning."""
    text = html.unescape(TAGS_RE.sub("", html.unescape(title)))
    text = unicodedata.normalize("NFKD", text.casefold()).replace("\u2212", "-")
    text = text.replace("=\u0338", "\u2260")  # NFKD splits the not-equal sign
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.findall(r"\d+(?:\.\d+)+|[^\W_]+(?:\+|-(?![^\W_]))?|[<>\u2264\u2265\u2260\u2248\u2191\u2193=\u00b1+%]|(?<![^\W_])-(?=\d)", text)


def scripts(tokens):
    return {unicodedata.name(c, "?").split()[0] for t in tokens for c in t if c.isalpha()}


def compare(claimed: str, candidates):
    """Return (verdict, reason). candidates = acceptable forms of the real title."""
    c = words(claimed)
    if len(c) < 2:
        return "CHECK_BY_HAND", "claimed title is too short to compare"
    best = 0.0
    for candidate in candidates:
        r = words(candidate)
        if not r:
            continue
        if c == r:
            return "MATCH", "same title"
        if len(c) >= 3 and r[:len(c)] == c and not (NEGATIONS & set(r[len(c):])):
            return "CHECK_BY_HAND", "claimed title is a shortened start of the real title"
        shared = len(set(c) & set(r))
        best = max(best, shared / max(len(set(c)), len(set(r))))
    all_real = [w for candidate in candidates for w in words(candidate)]
    if not all_real:
        return "CHECK_BY_HAND", "the record has no readable title"
    if not (scripts(c) & scripts(all_real)):
        return "CHECK_BY_HAND", "claimed title and record use different alphabets (translated title?)"
    if best >= 0.5:
        return "CHECK_BY_HAND", f"titles are close but not the same (word overlap {best:.2f})"
    return "MISMATCH", ("the identifier is real but its record has a different title "
                        f"(or a translation of it, word overlap {best:.2f})")


def result(identifier, claimed, verdict, reason, real_title=None, url=None):
    if real_title and re.match(r"\W*(retracted|withdrawn|retraction)\b", TAGS_RE.sub("", html.unescape(real_title)), re.I):
        verdict, reason = "CHECK_BY_HAND", "THE RECORD'S TITLE SAYS RETRACTED OR WITHDRAWN. Open it before using it"
    return {"identifier": identifier, "claimed_title": claimed, "verdict": verdict,
            "reason": reason, "real_title": real_title, "url": url}


def verify_pmid(identifier, pmid, claimed, fetch):
    data = fetch("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&retmode=json&id=" + pmid)
    if data is None or "result" not in data:
        raise LookupFailed("unexpected PubMed answer")
    record = data["result"].get(pmid)
    if not record or record.get("error"):
        return result(identifier, claimed, "NOT_FOUND", "PubMed has no record with this PMID")
    title = record.get("title", "")
    verdict, reason = compare(claimed, [title])
    return result(identifier, claimed, verdict, reason, title, f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")


def verify_doi(identifier, doi, claimed, fetch):
    quoted = urllib.parse.quote(doi, safe="")
    url = "https://doi.org/" + doi
    data = fetch("https://api.crossref.org/works/" + quoted)
    if data is not None:
        message = data.get("message", {})
        titles = message.get("title") or []
        if titles:
            subtitles = message.get("subtitle") or []
            candidates = [titles[0]] + [f"{titles[0]}: {s}" for s in subtitles]
            verdict, reason = compare(claimed, candidates)
            return result(identifier, claimed, verdict, reason, candidates[-1], url)
    handle_record = fetch("https://doi.org/api/handles/" + urllib.parse.quote(doi, safe="/"))
    if handle_record and handle_record.get("responseCode") == 1:
        return result(identifier, claimed, "CHECK_BY_HAND",
                      "the DOI exists but Crossref has no title for it (it may be registered elsewhere)", url=url)
    return result(identifier, claimed, "NOT_FOUND", "this DOI is not registered")


def verify(identifier: str, claimed_title: str, fetch=fetch_json):
    raw = str(identifier).strip()
    pmid = re.fullmatch(r"(?:PMID\s*:?\s*)?(\d{1,9})", raw, re.I)
    try:
        if pmid:
            return verify_pmid(raw, pmid.group(1), claimed_title, fetch)
        doi = clean_doi(raw)
        if DOI_RE.fullmatch(doi):
            return verify_doi(raw, doi, claimed_title, fetch)
    except (LookupFailed, http.client.HTTPException, OSError, AttributeError, TypeError, KeyError, IndexError) as exc:
        return result(raw, claimed_title, "COULD_NOT_CHECK", f"lookup failed ({exc}). Try again.")
    return result(raw, claimed_title, "NOT_AN_IDENTIFIER", "expected a DOI or a PMID")
