import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, __import__("pathlib").Path(__file__).parents[1].as_posix())

from research_engine import canonical_document_url, collect_evidence, evidence_claims, evidence_sources, is_oauth_relevant, validate_guide
from extractor import _parse_response, extract_claims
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
    def test_documentation_trailing_slash_is_preserved(self):
        self.assertEqual(
            canonical_document_url("https://developers.example.com/docs/oauth/?utm_source=test#scopes"),
            "https://developers.example.com/docs/oauth/",
        )

    def test_login_bootstrap_metadata_is_not_oauth_documentation(self):
        class Response:
            url = __import__("httpx").URL("https://figma.com/login")
            headers = {"content-type": "text/html"}
            content = b'''<html><head><title>Sign in</title></head><body><main>Sign in to continue</main>
            <script>window.__DATA__={"google_client_id":"abc","sentry_dsn":"https://x","oauth":true};</script>
            </body></html>'''

        text, title, _ = _parse_response(Response())
        self.assertNotIn("google_client_id", text)
        self.assertEqual(extract_claims(text, str(Response.url), title), [])

    def test_raw_javascript_is_not_research_evidence_but_json_doc_text_is(self):
        class Response:
            url = __import__("httpx").URL("https://hubspot.example.com/oauth")
            headers = {"content-type": "text/html"}
            content = b'''<html><head><title>OAuth</title></head><body><main>Loading...</main>
            <script>const x={"scope":"${t}=*REDACTED*","redirect_uri":"/callback"};</script>
            <script id="__NEXT_DATA__" type="application/json">{"article":"OAuth authorization code flow. Register a redirect URI and exchange the code for an access token."}</script>
            </body></html>'''

        text, _, _ = _parse_response(Response())
        self.assertIn("authorization code flow", text)
        self.assertNotIn("*REDACTED*", text)
        self.assertFalse(any("REDACTED" in claim["claim"] for claim in extract_claims(text, str(Response.url))))

    def test_dotted_and_colon_scopes_are_extracted_from_scope_text(self):
        claims = extract_claims(
            "Required scopes include `crm.objects.contacts.read` and `file_content:read` for the API permissions.",
            "https://provider.example.com/oauth",
        )
        names = {claim["claim"].split("documented as ", 1)[-1].split(":", 1)[0].strip(" `") for claim in claims if claim["type"] == "scope"}
        self.assertIn("crm.objects.contacts.read", names)
        self.assertIn("file_content", names)
        self.assertNotIn("e.g", names)
        self.assertNotIn("app-hsmeta.json", names)
        self.assertNotIn("req.Header.Add", names)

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

    def test_linked_page_needs_oauth_api_signals(self):
        self.assertFalse(is_oauth_relevant("This page has one scope mention.", "https://beta.example.com/docs/plugins", "https://beta.example.com", linked_from_oauth=True, title="Plugin guide"))
        self.assertFalse(is_oauth_relevant("Scopes and permissions control access to the API.", "https://beta.example.com/docs/making-network-requests", "https://beta.example.com", linked_from_oauth=True, title="Making Network Requests"))
        self.assertTrue(is_oauth_relevant("Scopes and permissions control access to the API. Read and write access tokens are issued after authorization.", "https://beta.example.com/docs/scopes", "https://beta.example.com", linked_from_oauth=True, title="OAuth scopes"))

    def test_completeness_validator_reports_missing_evidence(self):
        issues = validate_guide({"oauth_configuration": [], "scopes": []}, [], evidence_sources([]))
        self.assertTrue(any("No claim-level OAuth evidence" in issue for issue in issues))
        self.assertTrue(any("setup_steps" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
