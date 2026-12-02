# Citation Gate

Is that the paper the reference says it is? A local model reads a health document. Plain code checks that every DOI and PMID in it belongs to the title written next to it.

A real identifier with an invented title opens a real page, so clicking the link does not catch it.

## Install on a Dell GB10 (Linux)

> Status, 2 December 2026: not tested with Portable Computer on a Dell GB10. On the author's GB10 (Ubuntu 26.04.1) the app said on-device models were unavailable because GPU memory capacity could not be determined, so no local model could run there. The steps below follow Perplexity's help pages. The Windows steps further down were run.

1. Install Portable Computer:

```bash
sudo curl -fsSL https://packages.perplexity.ai/perplexity.gpg -o /usr/share/keyrings/perplexity.gpg
echo "deb [signed-by=/usr/share/keyrings/perplexity.gpg] https://packages.perplexity.ai/deb stable main" | sudo tee /etc/apt/sources.list.d/perplexity.list
sudo apt-get update
sudo apt-get install perplexity
```

2. Open Perplexity, sign in, then in Settings > Local Inference download PPLX 27B or Qwen 27B. Select it under Local in the model menu.
3. Get this repo and run the tests. Tested with Python 3.9, 3.13 and 3.14. No packages to install.

```bash
git clone https://github.com/spoonie-me/citation-gate.git
cd citation-gate
python3 -m unittest discover -s tests
```

4. Settings > MCP servers > Add server > Local (stdio). Name: `citation-gate`. Command: `/usr/bin/python3`. Argument: the full path to `server.py`.
   To use your own folder, set the environment variable `CITATION_GATE_DIR` to its full path.
5. Skill: upload `skill/citation-gate/SKILL.md` if your app has a Skills page (Perplexity's help pages do not describe one).

## Install on Windows (Dell Pro Max 16 Plus)

> Status, 2 December 2026: on a Dell Pro Max 16 Plus (Windows) the tests pass, and in a new Local chat with PPLX 27B in Portable Computer the sample check gave MATCH, MATCH, MISMATCH (planted on purpose) and CHECK_BY_HAND. The model sometimes went beyond the tool (for example by searching the web) when the prompt did not tell it not to, so the prompt below says to use only the tool and report its results unchanged.

1. In the Perplexity app, sign in, then in Settings > Local Inference download PPLX 27B. When the card shows Ready, pick PPLX 27B under Local in the model menu. Local tools are used only in Local mode.
2. Install Python 3 from python.org, or with `winget install -e --id Python.Python.3.13`. Open a new PowerShell window afterwards.
3. Get this repo (Git, or GitHub's Download ZIP), open PowerShell in its folder and run the tests:

```powershell
python -m unittest discover -s tests
```

Tests that need links are skipped if Windows does not allow creating them.

4. Find the full path to Python (the app needs a full path, it does not search PATH):

```powershell
python -c "import sys; print(sys.executable)"
```

5. Menu > Settings > MCP servers > Add server > Local (stdio). Name: `citation-gate`. Command: the path from step 4. Argument: the full path to `server.py`. Press Test, then Add.
6. Skills: Perplexity's help pages do not describe adding a `SKILL.md`. If your app has a Skills page, upload `skill/citation-gate/SKILL.md`. Without it, check that the model gives the tool's verdicts unchanged.

If a PubMed lookup shows `COULD_NOT_CHECK` with a certificate error on a fresh Windows PC, run `curl.exe -sI https://eutils.ncbi.nlm.nih.gov` once, then stop the old server process (`Stop-Process -Id <its id>`, see `tasklist /v /fi "imagename eq python.exe"`) so Portable Computer starts a new one, and try again. Windows can fetch a missing root certificate for its own tools, and Python then trusts it. Certificate checking is never switched off.

## Try it without Portable Computer

On Windows use `py -3` in place of `python3`.

```bash
python3 tools/smoke_test.py
```

It prints `MATCH`, `MATCH`, `MISMATCH`, `CHECK_BY_HAND`.

## Run

Ask: `Use only the Citation Gate tools to check the references in sample-leaflet.md. Report each result exactly as the tool returns it. Do not search the web and do not change or upgrade any result.`

The sample is made up. Expected: references 1 and 2 `MATCH`, 3 `MISMATCH` (planted on purpose), 4 `CHECK_BY_HAND` (shortened title). The report is saved in `demo/out/`.

## How it works

- The model only copies titles. Code looks for identifiers itself (plain DOIs, doi.org links, `PMID:`, PubMed links), so a skipped one shows as `NOT_SUBMITTED`.
- A title must be written in that reference: the identifier's line and the lines above it, back to a blank line or another identifier. This cannot always tell references apart.
- `MATCH` is given only when the line with the identifier has exactly one quoted passage and it is the whole title. Titles that agree without that are `CHECK_BY_HAND`.
- Every mention is checked, including repeats.
- Code compares titles and writes the report.
- A failed lookup is `COULD_NOT_CHECK`, never "fake".

## What leaves the machine

The tool sends the text it recognised as a DOI or PMID to PubMed (eutils.ncbi.nlm.nih.gov), Crossref and doi.org. Those services see it and your IP address. It does not send titles or other document text. A DOI is cut at spaces, quotes, commas, square brackets, `?` and `#` (parentheses and `<>` can be part of a DOI), but whatever is typed directly onto the end of one is sent with it, so do not check confidential documents. It does not control what Portable Computer itself sends: check its approval prompts.

## Limits

- `MATCH` needs the title quoted on the identifier's line. `MISMATCH` also needs one identifier on that line and the real title not written anywhere in the document. Everything else is `CHECK_BY_HAND`.
- A title broken by a hyphen across two lines may not be recognised, and can then show `MISMATCH`. Open the link first.
- It does not check that a paper supports the claim.
- References without a DOI or PMID are not checked. Unusual formats may be missed. In a list after `PMIDs:`, numbers after the first are picked up only if 6 to 9 digits long.
- It checks the title only, not authors, journal or year. It is not a retraction check: it only warns when the record's own title says retracted or withdrawn.
- Many citation styles do not quote titles, so expect many `CHECK_BY_HAND` results on real documents. A title written below its identifier shows `TITLE_NOT_IN_DOCUMENT`.
- A quoted title that cites something else on the same line can still mislead it.
- `MISMATCH` can also mean a translated, differently spelled or shortened title. Open the link before accusing anyone.
- A match is not proof the reference is right. Open the ones that matter.
- Text and Markdown files only. Up to 40 mentions per file.

Other tools also check identifiers against titles, for example Scholar Sidekick. This one starts from a whole document, with a local model doing the reading.

Local MCP servers run outside Portable Computer's sandbox. This one only reads `.txt` and `.md` files directly inside its folder, and writes only to `out/` there.

Built with AI coding help. Apache 2.0.
