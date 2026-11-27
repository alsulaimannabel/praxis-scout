"""Live test against Nebius with FIXTURE pages (no Tavily needed).
Skipped when NEBIUS_API_KEY is absent or SCOUT_LIVE=0."""
import os
import unittest

from scout import config, pipeline
from tests.fixtures import FIXTURE_PAGES, FIXTURE_URL


@unittest.skipUnless(config.get("NEBIUS_API_KEY") and os.environ.get("SCOUT_LIVE", "1") != "0", "needs Nebius key")
class PipelineLiveTests(unittest.TestCase):
    def test_end_to_end_on_fixture(self):
        events = []
        run = pipeline.Run({"_fixture_pages": FIXTURE_PAGES, "_fixture_url": FIXTURE_URL,
                            "_fixture_name": "FIXTURE Privatpraxis Dr. Beispiel", "city": "Berlin",
                            "specialty": "Plastische Chirurgie", "lang": "de"},
                           lambda e, d: events.append((e, d)))
        run.run()
        kinds = [e for e, _ in events]
        self.assertIn("done", kinds, [d for e, d in events if e == "error"])
        p = run.practices[0]
        self.assertIn("score", p)
        self.assertGreaterEqual(p["evidence"]["verified"], 1, p.get("dropped"))
        self.assertIn("draft", p)
        self.assertTrue(p["draft"].get("body"), p["draft"])
        self.assertGreater(run.totals()["usd"], 0)
        print("\nFIXTURE RUN:", run.totals(), p["evidence"]["label"], "rules passed:", p["draft"]["rules"]["passed"])
        print(p["draft"]["subject"]); print(p["draft"]["body"])


if __name__ == "__main__":
    unittest.main()
