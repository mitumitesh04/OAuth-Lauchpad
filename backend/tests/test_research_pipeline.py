import json
import os
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, Path(__file__).parents[1].as_posix())

import research_agent


def make_evidence(provider, source_url, marker):
    return [{
        "url": source_url,
        "title": f"{provider} OAuth documentation",
        "text": f"{provider} OAuth authorization code flow. Register redirect URI. Client ID uses {marker}.",
        "claims": [{"type":"flow","claim":f"{provider} documents authorization code flow","source_url":source_url,"source_title":f"{provider} OAuth documentation","verification_status":"verified"}],
        "source_type":"official",
        "verification_status":"verified",
    }]


class FakeGeminiResponse:
    status_code = 200

    def __init__(self, provider, source_url):
        self.provider = provider
        self.source_url = source_url

    def raise_for_status(self):
        return None

    def json(self):
        return {"candidates":[{"content":{"parts":[{"text":json.dumps({
            "provider_overview":{"enables":f"{self.provider} OAuth", "oauth_documentation_url":self.source_url},
            "difficulty":"Medium", "active_effort":"1 hour", "approval_wait":"Not publicly documented",
            "time_estimates":{}, "prerequisites":[{"item":"Provider account","requirement":"Required","source":self.source_url}],
            "registration":{}, "oauth_configuration":[{"setting":"Flow","what":"Authorization code","details":"Verified","source":self.source_url}],
            "scopes":[], "setup_steps":[{"number":1,"title":"Register app","instructions":"Use the provider console","source_url":self.source_url}],
            "verification":{"development":"Not publicly documented","source":self.source_url},
            "blockers":[], "testing_steps":[], "sources":[], "evidence_claims":[], "uncertainties":[]
        })}]}}]}


class ResearchPipelineTests(unittest.TestCase):
    def test_source_type_is_preserved_from_research_evidence(self):
        sources = research_agent._sources([{
            "url":"https://secondary.example.com/figma-oauth",
            "title":"Secondary OAuth reference",
            "text":"OAuth documentation",
            "source_type":"secondary",
        }])
        self.assertEqual(sources[0]["source_type"], "secondary")

    def test_scope_tokens_keep_permission_action_and_are_deduplicated(self):
        guide = {"oauth_configuration": []}
        claims = [
            {"type":"scope","claim":"Scope/permission documented as file_content:read: reads file content.","source_url":"https://figma.example.com/oauth"},
            {"type":"scope","claim":"Scope/permission documented as file_content:read: reads file content.","source_url":"https://figma.example.com/oauth"},
        ]
        result = research_agent._apply_extracted_claims(guide, claims)
        self.assertEqual([item["name"] for item in result["scopes"]], ["file_content:read"])

    def test_extracted_claims_do_not_become_repeated_configuration_rows(self):
        guide={"oauth_configuration":[{"setting":"Authorization flow","what":"Authorization code","source":"https://alpha.example.com/oauth"}]}
        claims=[{"type":"flow","claim":f"OAuth claim {i}","source_url":"https://alpha.example.com/oauth"} for i in range(20)]
        result=research_agent._apply_extracted_claims(guide, claims)
        self.assertEqual(len(result["oauth_configuration"]), 1)

    def test_complete_pipeline_passes_retrieved_findings_to_generator_for_two_providers(self):
        captured_prompts=[]

        def fake_post(url, **kwargs):
            prompt=kwargs["json"]["contents"][0]["parts"][0]["text"]
            captured_prompts.append(prompt)
            provider="Alpha" if "Alpha" in prompt else "Beta"
            source=f"https://{provider.lower()}.example.com/oauth"
            return FakeGeminiResponse(provider, source)

        with patch.dict(os.environ, {"GEMINI_API_KEY":"test-key", "RESEARCH_DEBUG":"1"}, clear=False), \
             patch.object(research_agent, "collect_evidence", side_effect=[make_evidence("Alpha", "https://alpha.example.com/oauth", "ALPHA_CLIENT"), make_evidence("Beta", "https://beta.example.com/oauth", "BETA_CLIENT")]), \
             patch.object(research_agent.httpx, "post", side_effect=fake_post):
            alpha, _ = research_agent.research("Alpha", "https://alpha.example.com", "Read Alpha records")
            beta, _ = research_agent.research("Beta", "https://beta.example.com", "Read Beta records")

        self.assertEqual(alpha["research_mode"], "gemini")
        self.assertEqual(beta["research_mode"], "gemini")
        self.assertIn("ALPHA_CLIENT", captured_prompts[0])
        self.assertIn("BETA_CLIENT", captured_prompts[1])
        self.assertNotIn("BETA_CLIENT", captured_prompts[0])
        self.assertNotIn("ALPHA_CLIENT", captured_prompts[1])
        for guide, source in ((alpha, "https://alpha.example.com/oauth"), (beta, "https://beta.example.com/oauth")):
            stages=[entry["stage"] for entry in guide["debug_trace"]]
            self.assertIn("guide_generation_input", stages)
            self.assertIn("guide_generation_output", stages)
            self.assertTrue(guide["evidence_claims"])
            self.assertEqual(guide["evidence_claims"][0]["source_url"], source)
            self.assertTrue(guide["sources"])


if __name__ == "__main__":
    unittest.main()
