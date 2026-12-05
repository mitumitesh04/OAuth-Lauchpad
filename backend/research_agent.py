import json, logging, os, re, time
import httpx
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from dotenv import load_dotenv
from research_engine import collect_evidence, evidence_sources, evidence_claims, validate_guide
from provider_profiles import profile_for

# Resolve the project-local backend/.env from this module, not from whatever
# directory happened to launch Uvicorn or the test command.
load_dotenv(Path(__file__).with_name(".env"))
load_dotenv()
logger = logging.getLogger("oauth_launchpad.research")

def _scope_name(claim: str) -> str:
    """Keep the provider's complete permission token, including its action."""
    raw = claim.split("documented as ", 1)[-1].strip(" `")
    match = re.match(r"([a-z][a-z0-9_.-]*:(?:read|write|read_write|full|add|delete))\b", raw, re.I)
    return match.group(1) if match else raw.split(":", 1)[0].strip(" `")

STEPS = ["Identifying provider", "Finding official developer documentation", "Reading OAuth registration pages", "Extracting scopes and redirect requirements", "Checking consent, publishing and verification", "Identifying provider-specific blockers", "Validating source evidence", "Generating complete setup guide"]

def _safe(url):
    p=urlparse(url)
    if p.scheme not in {"http","https"} or not p.hostname or p.hostname in {"localhost","127.0.0.1","0.0.0.0"}: return False
    try: return not ipaddress.ip_address(p.hostname).is_private
    except ValueError: return True

def _official(url):
    host=urlparse(url).netloc.lower()
    return not any(x in host for x in ["reddit.com","medium.com","stackoverflow.com"])

def _canonical_url(url):
    parsed=urlparse(str(url))
    path=parsed.path or "/"
    return f"{parsed.scheme}://{parsed.netloc}{path}"

def _sources(findings):
    output=[]; seen=set()
    for item in findings:
        url=item.get("url")
        if not url or url in seen: continue
        seen.add(url); output.append({"title":item.get("title") or url,"url":url,"source_type":"official" if _official(url) else "secondary","verification_status":"verified" if item.get("text") and "FETCH_FAILED" not in item["text"] else "unknown","supports":item.get("supports", "OAuth documentation or provider context")})
    return output

def _claim_summary(findings):
    claims=[]; seen=set()
    for item in findings:
        for claim in item.get("claims", []):
            key=(claim.get("type"), claim.get("claim"), claim.get("source_url"))
            if key not in seen:
                seen.add(key); claims.append(claim)
    return claims[:120]

def _apply_extracted_claims(guide, claims):
    """Use only retrieved evidence to fill missing fields; never guess."""
    guide["evidence_claims"] = claims
    guide.setdefault("oauth_configuration", [])
    if not isinstance(guide["oauth_configuration"], list): guide["oauth_configuration"]=[]
    existing={str(x.get("setting","")).lower() for x in guide["oauth_configuration"] if isinstance(x,dict)}
    labels={"redirect_uri":"Redirect URI requirements","authorization_endpoint":"Authorization endpoint","token_endpoint":"Token endpoint","flow":"Authorization flow","credentials":"Client credentials","verification":"Verification and approval"}
    for claim in claims:
        kind=claim.get("type")
        if kind in labels and labels[kind].lower() not in existing:
            guide["oauth_configuration"].append({"setting":labels[kind],"what":claim["claim"],"details":"Extracted from the retrieved provider documentation.","source":claim["source_url"]})
            existing.add(labels[kind].lower())
    guide.setdefault("scopes", [])
    if not isinstance(guide["scopes"], list): guide["scopes"]=[]
    existing_scopes={str(x.get("name","")).lower() for x in guide["scopes"] if isinstance(x,dict)}
    for claim in claims:
        if claim.get("type")=="scope":
            raw=claim["claim"]; name=_scope_name(raw)
            if name and name.lower() not in existing_scopes:
                guide["scopes"].append({"name":name,"purpose":raw,"required":"Not publicly documented beyond the cited page.","recommendation":"Confirm this permission against the provider API endpoint used by the integration.","source":claim["source_url"]})
                existing_scopes.add(name.lower())
    return guide

def _profile_sources(profile):
    urls=[]
    def add(url, title):
        if url and url not in {item["url"] for item in urls}: urls.append({"title":title,"url":url,"source_type":"official","verification_status":"partial","supports":"Provider-specific claim reference; page fetch was unavailable or not required for this profile."})
    add(profile.get("portal"), "Official provider developer portal")
    add(profile.get("oauth_docs"), "Official provider OAuth documentation")
    registration=profile.get("registration",{})
    add(registration.get("dashboard"), "Official provider app dashboard")
    add(registration.get("docs"), "Official provider registration guide")
    for item in profile.get("configuration",[]): add(item.get("source"), f"{profile.get('provider','Provider')} OAuth configuration")
    for item in profile.get("scopes",[]): add(item.get("source"), f"{profile.get('provider','Provider')} permission scope")
    for item in profile.get("blockers",[]): add(item.get("source"), f"{profile.get('provider','Provider')} troubleshooting")
    add(profile.get("verification",{}).get("source"), f"{profile.get('provider','Provider')} verification guidance")
    return urls

def _merge_grounded_provider(guide, grounded):
    # Provider profiles are evidence-backed facts kept outside the generic renderer.
    # They win for critical OAuth fields so a vague model sentence cannot override a
    # precise official requirement; model-only claims remain available for unknown apps.
    for key in ["provider_overview","difficulty","active_effort","approval_wait","time_estimates","registration","oauth_configuration","scopes","verification","blockers","testing_steps"]:
        guide[key]=grounded[key]
    if not isinstance(guide.get("setup_steps"), list) or len(guide.get("setup_steps",[])) < 8:
        guide["setup_steps"]=grounded["setup_steps"]
    if not isinstance(guide.get("prerequisites"), list) or len(guide.get("prerequisites",[])) < len(grounded["prerequisites"]):
        guide["prerequisites"]=grounded["prerequisites"]
    guide["provider"]=grounded["provider"]
    return guide

def _steps(profile, website, sources):
    p=profile or {}
    reg=p.get("registration",{})
    source=p.get("oauth_docs", website)
    return [
      {"number":1,"title":"Create or confirm the developer account","where":"Provider developer portal","instructions":"Open the provider dashboard, sign in with an account that can create integrations, and confirm any organization or workspace access needed for testing.","values":"Use the provider account that will own the application.","expected_result":"You can access the provider's app/integration creation screen.","source_url":reg.get("dashboard",website),"common_mistakes":"Using a personal account when the provider requires an organization owner.","agent_possible":True,"human_required":True,"effort":"15–30 min"},
      {"number":2,"title":"Open the provider application console","where":reg.get("where","Provider developer console"),"instructions":f"Navigate to the provider's OAuth application or integration settings. Select the documented application type: {reg.get('type','the provider-supported OAuth application type')}.","values":', '.join(reg.get("fields",[])) or "Provider-specific app details.","expected_result":"A draft provider application exists.","source_url":reg.get("docs",source),"common_mistakes":"Choosing an internal-only integration when external users need to authorize it.","agent_possible":True,"human_required":True,"effort":"15–30 min"},
      {"number":3,"title":"Configure application identity and redirect URI","where":"Provider application settings","instructions":"Enter the application identity fields and register the exact HTTPS callback used by your backend. Keep local and production callbacks separate where the provider supports multiple values.","values":"Register the exact callback URL; do not use a wildcard unless the provider explicitly documents support.","expected_result":"The provider accepts the callback and app identity settings.","source_url":source,"common_mistakes":"Trailing slash, scheme, host or path mismatch.","agent_possible":True,"human_required":True,"effort":"20–45 min"},
      {"number":4,"title":"Select the minimum permission set","where":"OAuth & Permissions / scopes settings","instructions":"Map the integration use case to the narrowest documented scopes. Separate bot/app permissions from user-delegated permissions when the provider supports both.","values":"Use the scope table below; remove optional permissions not needed by the use case.","expected_result":"A minimal permission set is saved.","source_url":source,"common_mistakes":"Requesting broad legacy or administrative scopes for a read-only feature.","agent_possible":True,"human_required":True,"effort":"30–60 min"},
      {"number":5,"title":"Generate and secure client credentials","where":"Provider app credentials page","instructions":"Generate or copy the client ID and client secret. Put them in server-side environment variables or a secret manager; never commit them or send them to the browser.","values":p.get("registration",{}).get("credentials","Provider-issued client ID and secret."),"expected_result":"The backend can read credentials without exposing them publicly.","source_url":source,"common_mistakes":"Committing a client secret or using it in frontend JavaScript.","agent_possible":True,"human_required":True,"effort":"10–20 min"},
      {"number":6,"title":"Configure consent and distribution","where":"Provider consent, publishing or distribution settings","instructions":"Set the app name, icon, privacy/support links and distribution mode required for the audience. Identify whether a test-mode user allowlist or workspace installation is needed.","values":"Use provider-specific publishing settings; do not assume public approval is required for private testing.","expected_result":"The consent screen accurately describes the app and its requested access.","source_url":source,"common_mistakes":"Missing privacy/support links or asking for permissions not explained to users.","agent_possible":True,"human_required":True,"effort":"30–90 min"},
      {"number":7,"title":"Complete verification if the provider requires it","where":"Provider review or verification workflow","instructions":"Submit only the evidence requested for the selected scopes and distribution mode. Record any restrictions that apply before approval.","values":"See the verification section; review timing is left unknown when the provider does not publish an estimate.","expected_result":"The review request is submitted or the app is confirmed as test-ready without review.","source_url":p.get("verification",{}).get("source",source),"common_mistakes":"Assuming a test install means public distribution is approved.","agent_possible":True,"human_required":True,"effort":"Variable"},
      {"number":8,"title":"Test authorization and callback handling","where":"Your application and a test provider account/workspace","instructions":"Run the authorization code flow, validate state and any provider-specific response parameters, exchange the code on the backend, and record the granted scopes/token type without storing secrets in logs.","values":"Use the registered redirect URI and minimum scope set.","expected_result":"A test user/workspace is connected and the callback completes successfully.","source_url":source,"common_mistakes":"Skipping state validation or testing with a callback that was not registered.","agent_possible":True,"human_required":True,"effort":"30–90 min"},
      {"number":9,"title":"Validate the first provider API call","where":"Backend integration tests","instructions":"Call one representative API endpoint for the use case, handle denied or missing permissions, and confirm the token type has the intended access.","values":"Use a low-risk read or test operation first.","expected_result":"The integration can perform the smallest useful operation and explains failures.","source_url":source,"common_mistakes":"Treating successful token exchange as proof that every endpoint is permitted.","agent_possible":True,"human_required":True,"effort":"30–60 min"},
      {"number":10,"title":"Prepare end-user installation","where":"Your product connection flow","instructions":"Add a Connect button, explain the permissions, redirect users to the provider, and show a clear result after installation. Keep setup completion separate from provider approval.","values":"Document the provider-specific installation and reinstall behavior.","expected_result":"A new customer can authorize the provider application without developer intervention.","source_url":source,"common_mistakes":"Claiming the agent can approve or install on behalf of the provider.","agent_possible":True,"human_required":True,"effort":"30–90 min"},
    ]

def _profile_guide(name, website, use_case, profile, findings):
    src=_sources(findings)
    p=profile
    known_urls={x["url"] for x in src}
    for item in _profile_sources(p):
        if item["url"] not in known_urls:
            src.append(item); known_urls.add(item["url"])
    return {
      "app_name":name,"name":name,"provider":p.get("provider",urlparse(website).netloc),"website":website,"use_case":use_case,"status":"researched" if findings else "partial",
      "provider_overview":{"enables":p.get("overview"),"developer_portal_url":p.get("portal",website),"oauth_documentation_url":p.get("oauth_docs",website),"oauth_flow":p.get("flow","Provider-specific flow not established"),"own_oauth_application":p.get("own_app","Not established"),"managed_oauth":p.get("managed","Managed OAuth availability is unknown; review Composio Managed Auth separately.")},
      "difficulty":p.get("difficulty","To be assessed"),"active_effort":p.get("effort","Estimate unavailable"),"approval_wait":p.get("wait","Not publicly specified"),"time_estimates":{"approval_required":p.get("approval","Unknown"),"timeline_factors":p.get("timeline_factors",[])},
      "last_researched_at":datetime.now(timezone.utc).isoformat(),"overview":p.get("overview","Provider-specific overview could not be verified."),"prerequisites":p.get("prerequisites",[]),"registration":p.get("registration",{}),"oauth_configuration":p.get("configuration",[]),"scopes":p.get("scopes",[]),"setup_steps":_steps(p,website,src),
      "verification":p.get("verification",{"development":"Unknown","public":"Unknown","submission":"Unknown","restrictions":"Unknown","source":website}),"blockers":p.get("blockers",[]),
      "testing_steps":["User clicks Connect.","Your backend redirects the user to the provider authorization endpoint.","The user authenticates and grants the requested permissions.","The provider redirects to the registered callback.","Your backend validates state and exchanges the authorization code.","Store tokens securely and test a representative API operation."],
      "agent_can_prepare":["Research and source map","Minimum-scope recommendation","Configuration draft","Test plan and troubleshooting guidance"],"developer_actions":["Create the provider account/application","Enter secrets and account-specific data","Submit review or distribution requests","Implement and test the callback"],"provider_actions":["Authenticate the user","Issue tokens","Review or approve distribution when applicable"],"sources":src,"uncertainties":["Exact approval timing is not publicly specified." if p.get("wait")=="Not publicly specified" else "Review provider-specific conditions before production."]
    }

def _generic_guide(name, website, use_case, findings):
    src=_sources(findings); first=src[0]["url"] if src else website
    profile={"provider":urlparse(website).netloc,"overview":"The investigation found public pages, but did not establish enough provider-specific OAuth facts to safely describe the integration.","oauth_docs":first,"portal":website,"flow":"Unknown","own_app":"Unknown","managed":"Unknown; review https://docs.composio.dev/toolkits/managed-auth","difficulty":"To be assessed","effort":"Unavailable until provider requirements are verified","wait":"Not publicly specified","prerequisites":[],"registration":{},"configuration":[],"scopes":[],"verification":{"development":"Unknown from retrieved evidence","public":"Unknown from retrieved evidence","submission":"Unknown","restrictions":"Unknown","source":first},"blockers":[{"title":"Insufficient official evidence","cause":"The research pass could not verify provider-specific OAuth requirements.","resolution":"Supply a direct developer documentation URL or rerun the investigation when the provider docs are available.","responsibility":"Developer","source":first}]}
    guide=_profile_guide(name,website,use_case,profile,findings); guide["status"]="inconclusive"; guide["uncertainties"]=["OAuth support, registration fields, scopes, redirect rules and approval requirements were not verified from sufficient official documentation."]; return guide

def _evidence_fallback(name, website, use_case, findings):
    """Build a truthful guide from retrieved claims when the LLM is unavailable."""
    model_findings=[x for x in findings if x.get("source_type")=="official"] or findings
    claims=evidence_claims(model_findings)
    sources=evidence_sources(findings)
    first=sources[0]["url"] if sources else website
    by_type={}
    for claim in claims:
        by_type.setdefault(claim.get("type"), []).append(claim)
    def claim_text(kind, default):
        return by_type.get(kind, [{"claim":default,"source_url":first}])[0]
    config=[]
    labels={"redirect_uri":"Redirect URI requirements","authorization_endpoint":"Authorization endpoint","token_endpoint":"Token endpoint","flow":"Authorization flow","credentials":"Client credentials"}
    for kind,label in labels.items():
        item=claim_text(kind, "Could not verify from retrieved provider documentation.")
        config.append({"setting":label,"what":item["claim"],"details":"Claim extracted from retrieved documentation; confirm the linked page before implementation.","source":item.get("source_url",first)})
    prerequisites=[{"item":"Retrieved provider prerequisite","requirement":item["claim"],"mandatory":True,"source":item.get("source_url",first)} for item in by_type.get("prerequisite",[])[:8]]
    scopes=[]; seen_scopes=set()
    for item in by_type.get("scope",[]):
        scope_name=_scope_name(item["claim"])
        if not scope_name or scope_name.lower() in seen_scopes:
            continue
        seen_scopes.add(scope_name.lower())
        scopes.append({"name":scope_name,"purpose":item["claim"],"required":"Could not verify whether this permission is required for the requested use case.","recommendation":"Confirm the permission against the provider endpoint you will call.","source":item.get("source_url",first)})
    setup=[]
    for number,(kind,title) in enumerate((("prerequisite","Confirm documented prerequisites"),("flow","Implement the documented OAuth flow"),("redirect_uri","Register the documented redirect URI"),("credentials","Configure the documented client credentials"),("token_endpoint","Implement the documented token exchange")),1):
        item=claim_text(kind,"Could not verify this setup requirement from retrieved documentation.")
        setup.append({"number":number,"title":title,"where":"Provider documentation","instructions":item["claim"],"values":"Use only values shown on the cited page.","expected_result":"The cited requirement is completed or explicitly marked unverified.","source_url":item.get("source_url",first),"common_mistakes":"Do not substitute an undocumented endpoint, scope or redirect URL.","agent_possible":True,"human_required":True,"effort":"Not publicly documented"})
    verification={"development":"Could not verify from retrieved documentation.","public":"Could not verify from retrieved documentation.","submission":"Not publicly documented.","restrictions":"Could not verify from retrieved documentation.","source":first}
    blockers=[{"title":"Unverified provider requirement","cause":"The retrieved pages did not document a specific blocker for this use case.","resolution":"Review the cited OAuth documentation and confirm provider account, permission and distribution conditions before launch.","responsibility":"Developer","source":first}]
    return {"app_name":name,"name":name,"provider":name or urlparse(website).netloc,"website":website,"use_case":use_case,"status":"researched" if findings else "inconclusive","provider_overview":{"enables":"OAuth support was found in retrieved documentation.","developer_portal_url":website,"oauth_documentation_url":first,"oauth_flow":claim_text("flow","Could not verify OAuth flow.")["claim"],"own_oauth_application":"Could not verify.","managed_oauth":"Could not verify; review managed OAuth separately."},"difficulty":"Could not verify","active_effort":"Could not verify","approval_wait":"Not publicly documented","time_estimates":{"approval_required":"Could not verify","timeline_factors":[]},"overview":"This guide is generated from retrieved provider documentation; provider-specific facts without evidence are marked unknown.","prerequisites":prerequisites,"registration":{},"oauth_configuration":config,"scopes":scopes,"setup_steps":setup,"verification":verification,"blockers":blockers,"testing_steps":["Test only the authorization flow, callback and API operation documented by the cited sources."],"sources":sources,"uncertainties":["Provider-specific facts not present in retrieved claims remain unverified."],"research_mode":"evidence_fallback"}

def research(name, website, use_case=""):
    website=_canonical_url(website)
    profile=profile_for(name,website)
    trace=[]
    findings=collect_evidence(name, website, trace=trace)
    gemini_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if gemini_key and (findings or profile):
        try:
            schema="Return JSON with provider_overview, difficulty, active_effort, approval_wait, time_estimates, prerequisites, registration, oauth_configuration (array of setting/what/details/source), scopes (array of name/purpose/required/recommendation/source), setup_steps (array of number/title/where/instructions/values/expected_result/source_url/common_mistakes/effort/agent_possible/human_required), verification, blockers (array of title/cause/resolution/responsibility/source), testing_steps, responsibilities, sources, evidence_claims, uncertainties. Every technical claim must carry the URL of the retrieved page that supports it. Use Not publicly documented or Could not verify when absent."
            model_findings=[x for x in findings if x.get("source_type")=="official"] or findings
            evidence_context=[{k:v for k,v in x.items() if k!="text"}|{"excerpt":x["text"][:9000]} for x in model_findings]
            if profile and not findings: evidence_context.append({"profile_reference":profile})
            context=json.dumps(evidence_context)
            allowed_sources=[x.get("url") for x in findings]
            prompt=f"You are an evidence extraction agent. {schema} Use only facts supported by these retrieved excerpts. Every source or source_url MUST be one of these retrieved URLs: {allowed_sources}. Preserve source URLs on each claim. If a fact is absent, write Unknown or Not publicly specified. Do not fill gaps with general OAuth knowledge. Identify the actual provider from the evidence. User app={name}, website={website}, use case={use_case}. Retrieved pages={context}"
            trace.append({"stage":"guide_generation_input", "provider":name, "finding_count":len(findings), "claim_count":len(evidence_claims(findings)), "source_urls":[x.get("url") for x in findings], "excerpt_chars":[len(x.get("text","")[:9000]) for x in findings], "prompt_chars":len(prompt), "used_profile_reference":bool(profile and not findings)})
            models=[]
            for model in [os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite"), *os.getenv("GEMINI_FALLBACK_MODELS","gemini-flash-lite-latest,gemini-flash-latest").split(",")]:
                model=model.strip()
                if model and model not in models: models.append(model)
            content=None
            last_error=None
            for model in models:
                for attempt in range(3):
                    try:
                        response=httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",headers={"Content-Type":"application/json","X-goog-api-key":gemini_key},json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"responseMimeType":"application/json"}},timeout=60)
                        if response.status_code in {429,500,502,503,504}:
                            last_error=f"{model}: HTTP {response.status_code}"; time.sleep(1.5*(2**attempt)); continue
                        response.raise_for_status()
                        content=response.json()["candidates"][0]["content"]["parts"][0]["text"]
                        break
                    except (httpx.HTTPError, KeyError, IndexError, TypeError) as exc:
                        last_error=f"{model}: {type(exc).__name__}"
                        if attempt < 2: time.sleep(1.5*(2**attempt))
                if content: break
            if not content: raise RuntimeError(last_error or "Gemini returned no content")
            content=content.strip()
            if content.startswith("```"):
                content=content.split("\n",1)[1].rsplit("```",1)[0].strip()
            guide=json.loads(content)
            if profile and not findings:
                grounded=_profile_guide(name,website,use_case,profile,findings)
                guide=_merge_grounded_provider(guide, grounded)
            else:
                if not isinstance(guide.get("testing_steps"), list): guide["testing_steps"]=([str(guide["testing_steps"])] if guide.get("testing_steps") else [])
                if not isinstance(guide.get("setup_steps"), list): guide["setup_steps"]=[]
                if not isinstance(guide.get("scopes"), list): guide["scopes"]=[]
                if not isinstance(guide.get("blockers"), list): guide["blockers"]=[]
                if not guide.get("blockers"):
                    first_source=findings[0]["url"]
                    guide["blockers"]=[{"title":"No provider-specific blocker verified","cause":"The retrieved OAuth pages did not document a blocker for this use case.","resolution":"Review the cited provider documentation before production use.","responsibility":"Developer","source":first_source}]
            claims=evidence_claims(model_findings)
            guide=_apply_extracted_claims(guide, claims)
            source_items=evidence_sources(findings)
            if profile and not findings:
                known={item["url"] for item in source_items}
                source_items.extend(item for item in _profile_sources(profile) if item["url"] not in known)
            guide.update({"app_name":name,"name":name,"provider":guide.get("provider") or name,"website":website,"use_case":use_case,"status":"researched","last_researched_at":datetime.now(timezone.utc).isoformat(),"sources":source_items,"research_mode":"gemini"})
            guide["validation_issues"] = validate_guide(guide, claims, source_items)
            trace.append({"stage":"guide_generation_output", "research_mode":"gemini", "guide_sections":{key:bool(guide.get(key)) for key in ("provider_overview","prerequisites","oauth_configuration","scopes","setup_steps","verification","blockers")}, "output_claim_count":len(guide.get("evidence_claims",[])), "output_source_count":len(guide.get("sources",[])), "validation_issues":guide["validation_issues"]})
            logger.info("research_trace provider=%s trace=%s", name, json.dumps(trace, ensure_ascii=True))
            if os.getenv("RESEARCH_DEBUG", "").lower() in {"1", "true", "yes"}:
                guide["debug_trace"] = trace
            return guide,STEPS
        except Exception as exc:
            trace.append({"stage":"guide_generation_error", "error":f"{type(exc).__name__}: {exc}"})
    fallback=_evidence_fallback(name,website,use_case,findings) if findings else (_profile_guide(name,website,use_case,profile,findings) if profile else _generic_guide(name,website,use_case,findings))
    claims=evidence_claims(findings)
    fallback=_apply_extracted_claims(fallback, claims)
    fallback["sources"] = evidence_sources(findings) or fallback.get("sources", [])
    fallback["validation_issues"] = validate_guide(fallback, claims, fallback.get("sources", []))
    trace.append({"stage":"guide_generation_output", "research_mode":fallback.get("research_mode", "profile_fallback" if profile else "inconclusive_fallback"), "guide_sections":{key:bool(fallback.get(key)) for key in ("provider_overview","prerequisites","oauth_configuration","scopes","setup_steps","verification","blockers")}, "output_claim_count":len(fallback.get("evidence_claims",[])), "output_source_count":len(fallback.get("sources",[])), "validation_issues":fallback["validation_issues"]})
    logger.info("research_trace provider=%s trace=%s", name, json.dumps(trace, ensure_ascii=True))
    if os.getenv("RESEARCH_DEBUG", "").lower() in {"1", "true", "yes"}:
        fallback["debug_trace"] = trace
    return fallback,STEPS
