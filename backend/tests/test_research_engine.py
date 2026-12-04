import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, __import__("pathlib").Path(__file__).parents[1].as_posix())

from research_engine import collect_evidence, evidence_claims, evidence_sources, is_oauth_relevant, validate_guide
from search import supplied_url_candidates


DOCS = {
    "https://alpha.example.com/oauth": (
        "Alpha OAuth",
        "OAuth 2.0 authorization code. Register a redirect URI. Use client_id and client_secret. Request `tickets:read` scope.",
        [{"url": "https://alpha.example.com/oauth/scopes", "title": "OAuth scopes"}],
    ),
    "https://alpha.example.com/oauth/scopes": (
        "Alpha scopes",
        "The `tickets:read` scope reads support tickets. The `tickets:write` scope updates tickets.",
        [],
    ),
    "https://beta.example.com/auth": (
        "Beta authorization",
        "OAuth authorization code flow. Redirect URI is required. Exchange the code at the access token endpoint. PKCE is supported.",
        [],
    ),
    "https://beta.example.com/about": (
        "Beta about",
        "We help teams work better. This page contains no integration instructions.",
        [],
    ),
}


def fake_fetch(url):
    title, text, links = DOCS.get(url, (url, "", []))
    return text, title, links


class ResearchEngineTests(unittest.TestCase):
    def test_supplied_documentation_path_is_not_replaced_by_homepage(self):
        self.assertEqual(
            supplied_url_candidates("https://provider.example.com/docs/oauth?utm_source=test"),
            ["https://provider.example.com/docs/oauth", "https://provider.example.com"],
        )

    @patch("research_engine.fetch_document", side_effect=fake_fetch)
    @patch("research_engine.search_docs")
    def test_unfamiliar_provider_collects_claims_and_follows_docs(self, search, fetch):
        search.return_value = [{"url": "https://alpha.example.com/oauth", "title": "Alpha OAuth docs", "snippet": "OAuth"}]
        evidence = collect_evidence("Alpha", "https://alpha.example.com")
        urls = {item["url"] for item in evidence}
        self.assertEqual(urls, {"https://alpha.example.com/oauth", "https://alpha.example.com/oauth/scopes"})
        claims = evidence_claims(evidence)
        self.assertTrue(any(claim["type"] == "scope" for claim in claims))
        self.assertTrue(all(claim["source_url"] in urls for claim in claims))

    @patch("research_engine.fetch_document", side_effect=fake_fetch)
    @patch("research_engine.search_docs")
    def test_same_process_works_for_a_second_unfamiliar_provider(self, search, fetch):
        search.return_value = [{"url": "https://beta.example.com/auth", "title": "Beta OAuth", "snippet": "OAuth"}]
        evidence = collect_evidence("Beta", "https://beta.example.com")
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["source_type"], "official")
        self.assertTrue(any(claim["type"] == "redirect_uri" for claim in evidence_claims(evidence)))

    @patch("research_engine.fetch_document", side_effect=fake_fetch)
    @patch("research_engine.search_docs")
    def test_unrelated_pages_are_not_evidence(self, search, fetch):
        search.return_value = [{"url": "https://beta.example.com/about", "title": "About", "snippet": "company"}]
        self.assertEqual(collect_evidence("Beta", "https://beta.example.com"), [])
        self.assertFalse(is_oauth_relevant(DOCS["https://beta.example.com/about"][1], "https://beta.example.com/about", "https://beta.example.com"))

    def test_completeness_validator_reports_missing_evidence(self):
        issues = validate_guide({"oauth_configuration": [], "scopes": []}, [], evidence_sources([]))
        self.assertTrue(any("No claim-level OAuth evidence" in issue for issue in issues))
        self.assertTrue(any("setup_steps" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
