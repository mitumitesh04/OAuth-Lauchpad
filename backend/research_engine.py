"""Provider-independent OAuth evidence collection.

This module deliberately knows nothing about individual providers. It discovers
candidate pages, retrieves them, validates that
their content is relevant to OAuth and returns only source-backed findings.
"""
import ipaddress
from urllib.parse import urlparse

from extractor import fetch_document, extract_claims
from search import search_docs


OAUTH_TERMS = ("oauth", "authorization code", "client id", "client_id", "redirect uri", "redirect_uri", "access token", "scope", "pkce")
DISCOVERY_TERMS = ("oauth", "auth", "api", "developer", "integration", "permission", "scope", "redirect", "token", "consent", "verify", "app")


def safe_public_url(url: str) -> bool:
    parsed = urlparse(str(url))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.hostname.lower() in {"localhost", "127.0.0.1", "0.0.0.0"}:
        return False
    try:
        return not ipaddress.ip_address(parsed.hostname).is_private
    except ValueError:
        return True


def _host(url: str) -> str:
    return (urlparse(str(url)).hostname or "").lower().removeprefix("www.")


def canonical_document_url(url: str) -> str:
    parsed=urlparse(str(url))
    # Fragments identify sections in the same document, not new evidence.
    # Tracking query parameters likewise should not create duplicate fetches.
    # Preserve a documentation path's trailing slash. Some documentation
    # hosts route `/docs/oauth/` and `/docs/oauth` differently; stripping it
    # can turn a valid supplied page into a 404.
    clean = parsed._replace(fragment="", query="")
    if not clean.path:
        clean = clean._replace(path="/")
    return clean.geturl() or str(url)


def same_provider_host(candidate: str, website: str) -> bool:
    left, right = _host(candidate), _host(website)
    return bool(left and right and (left == right or left.endswith("." + right) or right.endswith("." + left)))


def _candidate_score(item: dict, website: str) -> int:
    haystack = " ".join(str(item.get(key, "")) for key in ("title", "url", "snippet")).lower()
    score = sum(2 for term in OAUTH_TERMS if term in haystack)
    if same_provider_host(item.get("url", ""), website):
        score += 4
    if any(term in haystack for term in ("oauth", "authorization", "developer")):
        score += 3
    return score


def _provider_identity_match(text: str, url: str, website: str, app_name: str = "", title: str = ""):
    # Identity must be present in the document URL/title. Matching arbitrary
    # body text is unsafe because provider docs commonly contain site-wide
    # navigation links to sibling products.
    haystack=f"{url} {title}".lower()
    generic_host_labels={"www","developers","developer","docs","api","app","apps","portal"}
    tokens=[token for token in ((app_name or "").lower().replace("-"," ").split() + _host(website).split(".")) if len(token)>3 and token not in generic_host_labels]
    return any(token in haystack for token in tokens)


def is_oauth_relevant(text: str, url: str, website: str, linked_from_oauth: bool = False, app_name: str = "", title: str = "") -> bool:
    """Require both OAuth vocabulary and provider/domain relevance."""
    if not text or text.startswith("FETCH_FAILED"):
        return False
    lowered = text.lower()
    oauth_hits = sum(term in lowered for term in OAUTH_TERMS)
    provider_match = same_provider_host(url, website) or _provider_identity_match(text, url, website, app_name, title)
    if oauth_hits >= 2 and provider_match:
        return True
    # A linked scopes/permissions page may omit the word OAuth. It is trusted
    # only when reached from a page that already passed the full OAuth check.
    # A linked page may omit the word OAuth, but it still must contain more
    # than one concrete OAuth/API signal. This rejects ordinary provider docs
    # such as plugin, design, or marketing pages that happen to mention
    # "scope" once in navigation or prose.
    linked_signal = any(term in lowered for term in ("scope", "permission")) and any(
        term in lowered for term in ("access token", "token endpoint", "api", "redirect", "authorization", "read", "write")
    )
    doc_hint = any(term in f"{url} {title}".lower() for term in ("oauth", "auth", "scope", "permission", "token", "credential", "consent", "verify"))
    return linked_from_oauth and provider_match and linked_signal and doc_hint


def relevance_report(text: str, url: str, website: str, linked_from_oauth: bool = False, app_name: str = "", title: str = ""):
    lowered = (text or "").lower()
    hits = [term for term in OAUTH_TERMS if term in lowered]
    provider_match = same_provider_host(url, website) or _provider_identity_match(text, url, website, app_name, title)
    return {"oauth_terms": hits, "oauth_term_count": len(hits), "provider_match": provider_match, "linked_from_oauth": linked_from_oauth, "accepted": is_oauth_relevant(text, url, website, linked_from_oauth, app_name, title)}


def collect_evidence(app_name: str, website: str, max_pages: int = 18, trace: list | None = None):
    """Discover, retrieve, validate and structure OAuth documentation evidence."""
    query = f"{app_name} OAuth developer documentation"
    candidates = search_docs(query, website)
    if trace is not None:
        trace.append({"stage":"search", "query":query, "result_count":len(candidates), "results":[{"title":x.get("title"),"url":x.get("url"),"snippet":x.get("snippet","")[:300]} for x in candidates]})
    candidates = [{**item, "url":canonical_document_url(item.get("url", ""))} for item in candidates if safe_public_url(item.get("url", ""))]
    unique=[]; seen_candidates=set()
    for item in candidates:
        if item["url"] not in seen_candidates:
            seen_candidates.add(item["url"]); unique.append(item)
    candidates=unique
    candidates.sort(key=lambda item: _candidate_score(item, website), reverse=True)
    if trace is not None:
        trace.append({"stage":"url_selection", "candidate_count":len(candidates), "candidates":[{"url":x.get("url"),"score":_candidate_score(x,website),"title":x.get("title")} for x in candidates]})
    queue = list(candidates)
    visited, evidence = set(), []

    while queue and len(visited) < max_pages:
        item = queue.pop(0)
        url = canonical_document_url(item.get("url", ""))
        if not url or url in visited or not safe_public_url(url):
            continue
        visited.add(url)
        text, title, links = fetch_document(url)
        report = relevance_report(text, url, website, item.get("linked_from_oauth", False), app_name, title or item.get("title", ""))
        if trace is not None:
            trace.append({"stage":"fetch_and_filter", "url":url, "title":title, "fetch_ok":bool(text and not text.startswith("FETCH_FAILED")), "error":text if text.startswith("FETCH_FAILED") else None, "content_chars":len(text or ""), "link_count":len(links), "relevance":report})
        if report["accepted"]:
            claims = extract_claims(text, url, title or item.get("title", ""))
            if trace is not None:
                trace.append({"stage":"structured_extraction", "url":url, "claim_count":len(claims), "claims":claims[:20]})
            evidence.append({
                "url": url,
                "title": title or item.get("title") or url,
                "text": text,
                "claims": claims,
                "source_type": "official" if same_provider_host(url, website) else "secondary",
                "verification_status": "verified",
            })
            # Follow only relevant-looking links from pages that already passed
            # validation. This prevents unrelated site navigation becoming evidence.
            for link in links:
                link_url = canonical_document_url(link.get("url", ""))
                haystack = f"{link_url} {link.get('title', '')}".lower()
                if same_provider_host(link_url, website) and safe_public_url(link_url) and any(term in haystack for term in DISCOVERY_TERMS) and link_url not in visited:
                    queue.append({"url": link_url, "title": link.get("title", ""), "snippet": "Linked from validated OAuth documentation", "linked_from_oauth": True})
            queue.sort(key=lambda candidate: _candidate_score(candidate, website), reverse=True)
    if trace is not None:
        trace.append({"stage":"evidence_complete", "evidence_count":len(evidence), "evidence":[{"url":x["url"],"title":x["title"],"content_chars":len(x["text"]),"claim_count":len(x["claims"])} for x in evidence]})
    return evidence


def evidence_sources(evidence: list[dict]):
    return [
        {
            "title": item["title"],
            "url": item["url"],
            "source_type": item["source_type"],
            "verification_status": item["verification_status"],
            "supports": "Retrieved page passed OAuth and provider relevance checks",
        }
        for item in evidence
    ]


def evidence_claims(evidence: list[dict]):
    output, seen = [], set()
    for item in evidence:
        for claim in item.get("claims", []):
            key=(claim.get("type"), claim.get("claim"), claim.get("source_url"))
            if key not in seen:
                seen.add(key)
                output.append(claim)
    return output[:160]


def validate_guide(guide: dict, claims: list[dict], sources: list[dict]):
    """Return completeness issues without inventing values."""
    issues=[]
    source_urls={item.get("url") for item in sources}
    for section in ("prerequisites", "oauth_configuration", "setup_steps", "verification", "blockers"):
        value=guide.get(section)
        if value in (None, "", [], {}):
            issues.append(f"{section}: Could not verify from retrieved evidence")
    for field in ("prerequisites", "oauth_configuration", "scopes", "setup_steps", "blockers"):
        for item in guide.get(field, []) if isinstance(guide.get(field), list) else []:
            if isinstance(item, dict):
                source=item.get("source") or item.get("source_url")
                if source and source not in source_urls:
                    issues.append(f"{field}: source is not in retrieved evidence")
                elif not source:
                    issues.append(f"{field}: claim has no direct source citation")
    if not claims:
        issues.append("No claim-level OAuth evidence was extracted")
    return issues
