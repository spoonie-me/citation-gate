import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

import safe_files  # noqa: E402
import server  # noqa: E402
import verify  # noqa: E402
from mcp_stdio import handle  # noqa: E402

REAL = "The PRISMA 2020 statement: an updated guideline for reporting systematic reviews"


def can_link():
    """Windows only allows links with Developer Mode or admin rights."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            (Path(folder) / "link").symlink_to(folder)
        except OSError:
            return False
    return True


def crossref(title):
    return lambda url: {"message": {"title": [title]}}


class Compare(unittest.TestCase):
    def verdict(self, claimed, real=REAL):
        return verify.compare(claimed, [real])[0]

    def test_same_title_ignores_case_dot_and_tags(self):
        self.assertEqual(self.verdict(REAL.upper() + ".", "The <i>PRISMA</i> 2020 statement: an updated guideline for reporting systematic reviews"), "MATCH")

    def test_invented_title(self):
        self.assertEqual(self.verdict("Daily breathing exercises cure chronic knee pain"), "MISMATCH")

    def test_shortened_title_goes_to_a_human(self):
        self.assertEqual(self.verdict("The PRISMA 2020 statement: an"), "CHECK_BY_HAND")

    def test_one_added_not_is_never_a_match(self):
        self.assertNotEqual(self.verdict("Exercise does not improve sleep in older adults", "Exercise does improve sleep in older adults"), "MATCH")

    def test_very_short_main_title_is_not_called_wrong(self):
        self.assertEqual(self.verdict("The PRISMA 2020 statement"), "CHECK_BY_HAND")

    def test_hebrew_same_title(self):
        self.assertEqual(self.verdict("שינה ובריאות במבוגרים", "שינה ובריאות במבוגרים."), "MATCH")

    def test_translated_title_goes_to_a_human(self):
        self.assertEqual(self.verdict("שינה ובריאות במבוגרים", "Sleep and health in adults"), "CHECK_BY_HAND")


class Lookup(unittest.TestCase):
    def test_doi_cleaning_keeps_balanced_brackets(self):
        self.assertEqual(verify.clean_doi("https://doi.org/10.1016/S0140-6736(20)30183-5)."), "10.1016/S0140-6736(20)30183-5")

    def test_match_and_mismatch(self):
        self.assertEqual(verify.verify("10.1136/bmj.n71", REAL, crossref(REAL))["verdict"], "MATCH")
        self.assertEqual(verify.verify("10.1136/bmj.n71", "Something entirely different here", crossref(REAL))["verdict"], "MISMATCH")

    def test_network_failure_is_not_called_fake(self):
        def down(url):
            raise verify.LookupFailed("offline")
        self.assertEqual(verify.verify("PMID: 1", REAL, down)["verdict"], "COULD_NOT_CHECK")

    def test_unregistered_and_non_crossref_doi(self):
        self.assertEqual(verify.verify("10.9999/nope", REAL, lambda url: None)["verdict"], "NOT_FOUND")
        elsewhere = lambda url: None if "crossref" in url else {"responseCode": 1}
        self.assertEqual(verify.verify("10.5281/zenodo.1", REAL, elsewhere)["verdict"], "CHECK_BY_HAND")

    def test_only_the_identifier_leaves(self):
        urls = []
        verify.verify("10.1136/bmj.n71", "A private claimed title", lambda url: urls.append(url) or {"message": {"title": [REAL]}})
        self.assertFalse(any("private" in u.lower() for u in urls))


class Gate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "a.md").write_text(f"1. \"{REAL}\". doi:10.1136/bmj.n71\n2. Other. PMID: 123\n", encoding="utf-8")
        patch = mock.patch.object(server, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def test_skipped_and_rewritten_references_show_up(self):
        out = server.check_document("a.md", [{"identifier": "doi:10.1136/bmj.n71", "claimed_title": "A title from model memory"}])
        self.assertEqual([r["verdict"] for r in out["results"]], ["TITLE_NOT_IN_DOCUMENT", "NOT_SUBMITTED"])

    def run_doc(self, text, citations, real=REAL):
        (self.root / "b.md").write_text(text, encoding="utf-8")
        with mock.patch.object(server, "verify", lambda i, t: verify.verify(i, t, crossref(real))):
            return [r["verdict"] for r in server.check_document("b.md", citations)["results"]]

    def cite(self, title, identifier="10.1136/bmj.n71"):
        return {"identifier": identifier, "claimed_title": title}

    def test_title_from_another_reference_is_refused(self):
        text = f"1. Wrong words here. doi:10.1136/bmj.n71\n2. {REAL}. PMID: 5\n"
        self.assertEqual(self.run_doc(text, [self.cite(REAL)])[0], "TITLE_NOT_IN_DOCUMENT")

    def test_every_mention_is_checked(self):
        text = f"1. \"{REAL}\". doi:10.1136/bmj.n71\n2. \"An invented title about knees\". doi:10.1136/bmj.n71\n"
        verdicts = self.run_doc(text, [self.cite(REAL), self.cite("An invented title about knees")])
        self.assertEqual(verdicts, ["MATCH", "CHECK_BY_HAND"])  # the real title is elsewhere in the document

    def test_dropping_a_not_never_matches(self):
        text = "1. Walking does not improve sleep in older adults. doi:10.1136/bmj.n71\n"
        verdicts = self.run_doc(text, [self.cite("improve sleep in older adults")], "Improve sleep in older adults")
        self.assertEqual(verdicts, ["CHECK_BY_HAND"])

    def test_text_around_a_title_never_gives_match(self):
        for line in ['Improve sleep. No effect. doi:10.1136/bmj.n71',
                     '"Improve sleep", but not in adults. "x" doi:10.1136/bmj.n71',
                     '"Improve sleep? A myth debunked" doi:10.1136/bmj.n71',
                     '"Improve sleep"\nAn invented title doi:10.1136/bmj.n71']:
            verdicts = self.run_doc(line + "\n", [self.cite("Improve sleep")], "Improve sleep")
            self.assertNotEqual(verdicts, ["MATCH"], line)

    def test_two_identifiers_and_wrapped_references(self):
        text = f'"{REAL}"\ndoi:10.1136/bmj.n71 PMID: 33782057\n'
        verdicts = self.run_doc(text, [self.cite(REAL), self.cite(REAL, "PMID:33782057")])
        self.assertNotIn("TITLE_NOT_IN_DOCUMENT", verdicts[:1])

    def test_decimals_and_signs(self):
        self.assertNotEqual(verify.compare("Doses of 1.5 hours", ["Doses of 1-5 hours"])[0], "MATCH")

    def test_markdown_and_urls(self):
        text = ("[10.1136/bmj.n71](https://doi.org/10.1136/bmj.n71) **doi:10.1/x** `10.1234/abc` "
                "https://doi.org/10.1136%2Fbmj.n72\nPMIDs: 11, 1234567\nhttps://pubmed.ncbi.nlm.nih.gov/13/\n"
                "**PMID:** 14\n10.1234/y,patient=Jane\n")
        got = {f["identifier"] for f in verify.find_identifiers(text)}
        self.assertEqual(got, {"10.1136/bmj.n71", "10.1234/abc", "10.1136/bmj.n72", "PMID:11", "PMID:1234567",
                               "PMID:13", "PMID:14", "10.1234/y"})

    def test_signs_change_meaning(self):
        self.assertNotEqual(verify.compare("Outcomes in CD4+ cells", ["Outcomes in CD4- cells"])[0], "MATCH")
        self.assertNotEqual(verify.compare("Adults with BMI < 25", ["Adults with BMI > 25"])[0], "MATCH")

    def test_round1_symbols_and_links(self):
        ne, minus = chr(0x2260), chr(0x2212)
        for a, b in [("dose " + ne + " placebo", "dose = placebo"), ("Outcomes in CD4" + minus + " cells", "Outcomes in CD4 cells"),
                     ("Response in 50% of adults", "Response in 50 of adults")]:
            self.assertNotEqual(verify.compare(a, [b])[0], "MATCH", a)
        for text in ["https://doi.org/10.1136/bmj.n71?utm_source=x", "https://x.org/10.1136/bmj.n71#sec1",
                     "https://x.org/10.1136/bmj.n71.full", "10.1136/bmj.n71<br>", "https://x.org/10.1136/bmj.n71/full"]:
            self.assertEqual(verify.find_identifiers(text)[0]["identifier"], "10.1136/bmj.n71", text)

    def test_round1_other_quotes_and_whole_reference_copied(self):
        line = chr(0xAB) + "Fake title here" + chr(0xBB) + f' comment on "{REAL}" doi:10.1136/bmj.n71\n'
        self.assertEqual(self.run_doc(line, [self.cite(REAL)]), ["CHECK_BY_HAND"])
        whole = f"Page MJ, Smith A, Jones B, Brown C, White D, Green E, Black F. {REAL}. Some Journal of Things"
        self.assertEqual(self.run_doc(whole + ". doi:10.1136/bmj.n71\n", [self.cite(whole)]), ["CHECK_BY_HAND"])

    def test_round3_no_false_accusation(self):
        line = f'1. {REAL}. doi:10.1136/bmj.n71 "free full text"\n'
        self.assertEqual(self.run_doc(line, [self.cite("free full text")]), ["CHECK_BY_HAND"])
        two = f'1. "Another paper title here" doi:10.1136/bmj.n72; see also doi:10.1136/bmj.n71\n'
        verdicts = self.run_doc(two, [self.cite("Another paper title here"), self.cite("Another paper title here", "10.1136/bmj.n72")])
        self.assertNotIn("MISMATCH", verdicts)

    def test_round3_retracted_record_is_shouted(self):
        out = verify.verify("10.1136/bmj.n71", REAL, crossref("RETRACTED: " + REAL))
        self.assertEqual(out["verdict"], "CHECK_BY_HAND")
        self.assertIn("RETRACTED", out["reason"])

    def test_odd_api_answer(self):
        self.assertEqual(verify.verify("10.1136/bmj.n71", REAL, lambda u: {"message": []})["verdict"], "COULD_NOT_CHECK")

    @unittest.skipUnless(can_link(), "this system does not allow links")
    def test_linked_output_is_not_followed(self):
        (self.root / "out").symlink_to(tempfile.gettempdir())
        with self.assertRaises(ValueError):
            safe_files.write_output(self.root, "x.md", "x")

    def test_report_is_written(self):
        with mock.patch.object(server, "verify", lambda i, t: verify.verify(i, t, crossref(REAL))):
            out = server.check_document("a.md", [{"identifier": "10.1136/bmj.n71", "claimed_title": REAL}])
        self.assertIn("MATCH", Path(out["report_saved_to"]).read_text(encoding="utf-8"))

    def test_cannot_leave_the_folder(self):
        for name in ["../a.md", "/etc/hosts", "out/x.md"]:
            with self.assertRaises(ValueError):
                safe_files.read(self.root, name)

    @unittest.skipUnless(can_link(), "this system does not allow links")
    def test_linked_file_is_not_listed(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            target = Path(elsewhere) / "secret.md"
            target.write_text("x", encoding="utf-8")
            (self.root / "link.md").symlink_to(target)
            self.assertNotIn("link.md", safe_files.listing(self.root))


class Protocol(unittest.TestCase):
    def test_handshake_list_call(self):
        init = handle({"id": 1, "method": "initialize", "params": {}}, "x", server.TOOLS)
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIsNone(handle({"method": "notifications/initialized"}, "x", server.TOOLS))
        listed = handle({"id": 2, "method": "tools/list"}, "x", server.TOOLS)
        self.assertEqual(len(listed["result"]["tools"]), 3)
        bad = handle({"id": 3, "method": "tools/call", "params": {"name": "read_document", "arguments": {"name": "../x"}}}, "x", server.TOOLS)
        self.assertTrue(bad["result"]["isError"])
        json.dumps(listed)


if __name__ == "__main__":
    unittest.main()
