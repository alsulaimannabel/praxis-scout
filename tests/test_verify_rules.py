import unittest

from scout import verify, rules, export
from tests.fixtures import FIXTURE_PAGES, FIXTURE_URL, FIXTURE_URL_KONTAKT


class VerifyTests(unittest.TestCase):
    def test_exact_quote_is_verified(self):
        claims = [{"claim": "self-pay only", "quote": "ausschliesslich Privatpatienten und Selbstzahler", "url": FIXTURE_URL}]
        v, d = verify.verify_claims(claims, FIXTURE_PAGES)
        self.assertEqual(len(v), 1)
        self.assertEqual(d, [])
        self.assertTrue(v[0]["verified"])

    def test_whitespace_and_case_are_normalised(self):
        claims = [{"claim": "x", "quote": "  AUSSCHLIESSLICH   privatpatienten UND\nSelbstzahler ", "url": FIXTURE_URL}]
        v, d = verify.verify_claims(claims, FIXTURE_PAGES)
        self.assertEqual(len(v), 1)

    def test_planted_fake_quote_is_dropped(self):
        claims = [
            {"claim": "real", "quote": "Eine Online-Terminbuchung bieten wir derzeit nicht an", "url": FIXTURE_URL_KONTAKT},
            {"claim": "fake", "quote": "Wir nutzen bereits einen KI Telefonassistenten", "url": FIXTURE_URL},
        ]
        v, d = verify.verify_claims(claims, FIXTURE_PAGES)
        self.assertEqual([c["claim"] for c in v], ["real"])
        self.assertEqual(d[0]["reason"], "quote not found in source")
        self.assertEqual(verify.summary(v, d)["label"], "1 of 2 claims verified")

    def test_quote_from_wrong_url_is_dropped(self):
        claims = [{"claim": "x", "quote": "ausschliesslich Privatpatienten und Selbstzahler", "url": "https://other.example/"}]
        v, d = verify.verify_claims(claims, FIXTURE_PAGES)
        self.assertEqual(v, [])
        self.assertEqual(d[0]["reason"], "url not among fetched pages")

    def test_too_short_quote_is_dropped(self):
        v, d = verify.verify_claims([{"claim": "x", "quote": "Berlin", "url": FIXTURE_URL}], FIXTURE_PAGES)
        self.assertEqual(d[0]["reason"], "quote too short")

    def test_same_host_other_path_still_matches(self):
        claims = [{"claim": "x", "quote": "Online-Terminbuchung bieten wir derzeit nicht an", "url": "https://fixture-praxis.example/impressum"}]
        v, d = verify.verify_claims(claims, FIXTURE_PAGES)
        self.assertEqual(len(v), 1)


GOOD_BODY = ("Sehr geehrte Frau Dr. Beispiel,\n\nauf Ihrer Kontaktseite (fixture-praxis.example/kontakt) steht, dass Sie derzeit "
             "keine Online-Terminbuchung anbieten. SpitalVerse baut KI-Dokumentation und einen Telefonassistenten fuer "
             "Privatpraxen. Haetten Sie Interesse an einem kurzen Austausch?\n\nMit freundlichen Gruessen\nIhr SpitalVerse-Team")


class RulesTests(unittest.TestCase):
    def test_good_draft_passes(self):
        r = rules.check_draft("Kurze Frage zur Terminvergabe", GOOD_BODY, [FIXTURE_URL_KONTAKT])
        self.assertTrue(r["passed"], r)

    def test_du_form_fails(self):
        r = rules.check_draft("Hallo", GOOD_BODY.replace("Haetten Sie", "Hast du"), [FIXTURE_URL_KONTAKT])
        self.assertFalse(r["passed"])
        self.assertFalse(next(c for c in r["checks"] if c["name"] == "Sie-Form")["ok"])

    def test_dashes_fail(self):
        for dash in (chr(0x2014), chr(0x2013), " - "):
            r = rules.check_draft("Betreff", GOOD_BODY + f" Noch ein Satz {dash} mit Strich?", [FIXTURE_URL_KONTAKT])
            self.assertFalse(next(c for c in r["checks"] if c["name"] == "No dashes")["ok"], repr(dash))

    def test_price_fails(self):
        r = rules.check_draft("Angebot", GOOD_BODY.replace("Privatpraxen.", "Privatpraxen ab 990 €."), [FIXTURE_URL_KONTAKT])
        self.assertFalse(next(c for c in r["checks"] if c["name"] == "No prices")["ok"])

    def test_missing_source_fails(self):
        r = rules.check_draft("Betreff", GOOD_BODY.replace("(fixture-praxis.example/kontakt) ", ""), [FIXTURE_URL_KONTAKT])
        self.assertFalse(next(c for c in r["checks"] if c["name"] == "Has verified source link")["ok"])

    def test_word_limit(self):
        long_body = GOOD_BODY + " Wort" * 130 + "?"
        r = rules.check_draft("Betreff", long_body, [FIXTURE_URL_KONTAKT])
        self.assertFalse(next(c for c in r["checks"] if c["name"].startswith("Max"))["ok"])

    def test_marketing_phrase_fails(self):
        r = rules.check_draft("Betreff", GOOD_BODY.replace("KI-Dokumentation", "revolutionaere KI-Dokumentation"), [FIXTURE_URL_KONTAKT])
        self.assertFalse(next(c for c in r["checks"] if c["name"] == "No marketing phrases")["ok"])


class ExportTests(unittest.TestCase):
    def test_export_shape_and_approval_gate(self):
        run = {"city": "Berlin", "specialty": "Plastische Chirurgie", "practices": [{
            "name": "Privatpraxis Dr. Beispiel", "website": FIXTURE_URL, "public_email": "praxis@fixture-praxis.example",
            "score": {"total": 80}, "claims": [{"url": FIXTURE_URL}],
            "draft": {"status": "pending", "subject": "S", "body": "B"}}]}
        rows = export.rows_from_run(run)
        self.assertEqual(rows[0]["id"], "SCOUT-privatpraxis-dr-beispiel")
        self.assertEqual(rows[0]["company"], "SpitalVerse")
        self.assertEqual(rows[0]["approved_draft"], "")
        run["practices"][0]["draft"]["status"] = "approved"
        self.assertIn("Betreff: S", export.rows_from_run(run)[0]["approved_draft"])
        csv_text = export.to_csv(run)
        self.assertTrue(csv_text.startswith("id,name,company,city,segment,email,website,score,approved_draft,sources"))
        eml = export.to_eml(run["practices"][0])
        self.assertIn("X-Unsent: 1", eml)


if __name__ == "__main__":
    unittest.main()
