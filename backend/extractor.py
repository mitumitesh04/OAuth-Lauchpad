import re
import json
import httpx
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

MAX_PAGE_BYTES = 1_500_000
MAX_TEXT_CHARS = 24_000


def _normalise(value: str) -> str:
    return " ".join((value or "").replace("\xa0", " ").split())


def _looks_like_scope_token(value: str) -> bool:
    token = (value or "").strip(" `.,;()[]{}\"").lower()
    if value != value.lower():
        return False
    if not token or token.startswith(("http", "localhost", "api.")):
        return False
    if token.endswith((".json", ".png", ".jpg", ".js", ".css", ".html")):
        return False
    parts = re.split(r"[.:]", token)
    if len(parts) < 2 or any(len(part) < 2 for part in parts):
        return False
    # Scope catalogs commonly end in an action. Require that for short
    # two-part tokens, while allowing namespaced scopes with three+ segments.
    return len(parts) >= 3 or parts[-1] in {"read", "write", "publish", "delete", "manage", "admin", "full"}


def _json_document_strings(value):
    """Return human-readable strings from serialized documentation data only."""
    output = []
    if isinstance(value, dict):
        for child in value.values():
            output.extend(_json_document_strings(child))
    elif isinstance(value, list):
        for child in value:
            output.extend(_json_document_strings(child))
    elif isinstance(value, str):
        text = _normalise(value)
        lowered = text.lower()
        code_markers = ("(()=>", "function(", "window.", "const ", "webpack", "sentry", "__next", "<script", "${")
        if len(text) >= 40 and not any(marker in lowered for marker in code_markers):
            output.append(text)
    return output


def _parse_response(response):
    content_type = response.headers.get("content-type", "").lower()
    raw = response.content[:MAX_PAGE_BYTES]
    if "json" in content_type or response.url.path.endswith(".json"):
        return _normalise(raw.decode("utf-8", "ignore")), str(response.url), []
    soup = BeautifulSoup(raw, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else str(response.url)
    links = []
    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(str(response.url), anchor["href"])
        if urlparse(absolute).scheme in {"http", "https"}:
            links.append({"url": absolute, "title": _normalise(anchor.get_text(" ", strip=True))[:160]})
    embedded = []
    for script in soup.find_all("script"):
        value = script.string or script.get_text(" ")
        script_type = (script.get("type") or "").lower()
        # Only inspect explicit JSON data blocks. Never append raw JavaScript:
        # login/bootstrap bundles often contain strings such as client_id,
        # scope and redirect_uri that are unrelated to provider documentation.
        if value and ("json" in script_type or script.get("id") in {"__NEXT_DATA__", "__data__"}):
            try:
                embedded.extend(_json_document_strings(json.loads(value)))
            except (json.JSONDecodeError, TypeError):
                pass
    content = soup.find("main") or soup.find("article") or soup.find(attrs={"role": "main"}) or soup.body or soup
    for tag in content.find_all(["script", "style", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    text = _normalise(content.get_text(" "))
    # Some docs shells put the article in serialized Next.js/Docusaurus data.
    if len(text) < 500 and embedded:
        text = _normalise(f"{text} {' '.join(embedded)}")
    return text[:MAX_TEXT_CHARS], title, links


def fetch_document(url: str):
    try:
        with httpx.Client(timeout=18, follow_redirects=True, headers={
            "User-Agent": "OAuthLaunchpadResearch/0.2 (+documentation extraction)",
            "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.9,*/*;q=0.1",
        }) as client:
            response = client.get(url)
            response.raise_for_status()
            return _parse_response(response)
    except Exception as exc:
        # Preserve the transport reason in the trace so a failed fetch cannot
        # be mistaken for an empty or irrelevant documentation page.
        detail = str(exc).replace("\n", " ")[:240]
        return f"FETCH_FAILED: {type(exc).__name__}: {detail}", url, []


def fetch_text(url: str):
    return fetch_document(url)[0]


def discover_links(url: str, limit: int = 12):
    _, _, links = fetch_document(url)
    host = urlparse(url).netloc.lower()
    keywords = ("oauth", "auth", "api", "developer", "integration", "permission", "scope", "redirect", "consent", "verify", "app", "token")
    relevant, seen = [], set()
    for link in links:
        target = link["url"]
        target_host = urlparse(target).netloc.lower()
        haystack = f"{target.lower()} {link.get('title', '').lower()}"
        same_host = target_host == host or target_host.endswith("." + host) or host.endswith("." + target_host)
        if same_host and any(word in haystack for word in keywords) and target not in seen:
            seen.add(target)
            relevant.append(link)
    return relevant[:limit]


def extract_claims(text: str, url: str, title: str = ""):
    """Extract conservative source-linked OAuth facts from retrieved text."""
    if not text or text.startswith("FETCH_FAILED"):
        return []
    claims, seen = [], set()

    def add(kind, claim):
        claim = _normalise(claim)
        key = (kind, claim.lower())
        lowered = claim.lower()
        code_markers = ("const ", "window.", "(()=>", "function(", "${", "*redacted*", "ipltEvents".lower())
        if len(claim) > 24 and key not in seen and not any(marker in lowered for marker in code_markers):
            seen.add(key)
            claims.append({"type": kind, "claim": claim[:700], "source_url": url, "source_title": title or url, "verification_status": "verified"})

    patterns = [
        ("redirect_uri", r"[^.]{0,180}(?:redirect\s*uri|callback\s*url|redirect URL|redirect urls)[^.]{0,260}[.]?"),
        ("authorization_endpoint", r"[^.]{0,120}(?:authorization URL|authorize endpoint|authorization endpoint)[^.]{0,260}[.]?"),
        ("token_endpoint", r"[^.]{0,120}(?:access token URL|token endpoint|token URL)[^.]{0,260}[.]?"),
        ("flow", r"[^.]{0,120}(?:authorization code|OAuth 2\.0|OAuth 2\.1|PKCE)[^.]{0,260}[.]?"),
        ("credentials", r"[^.]{0,120}(?:client[_ ]?id|client[_ ]?secret)[^.]{0,260}[.]?"),
        ("verification", r"[^.]{0,120}(?:verification|review|approval|publishing|production|sandbox|test mode)[^.]{0,300}[.]?"),
        ("prerequisite", r"[^.]{0,120}(?:must|need|requires|required|prerequisite|only .* can)[^.]{0,260}[.]?"),
    ]
    for kind, pattern in patterns:
        for match in re.findall(pattern, text, flags=re.IGNORECASE):
            add(kind, match)
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if not re.search(r"scope|permission", sentence, re.IGNORECASE):
            continue
        tokens = re.findall(r"`([^`]{2,80})`|\b([a-z][a-z0-9_-]*(?:[.:][a-z0-9_-]+){1,})\b", sentence, re.IGNORECASE)
        for left, right in tokens:
            name = left or right
            if left and not re.fullmatch(r"[a-z][a-z0-9_.-]*(?::[a-z0-9_.-]+)?", left, re.IGNORECASE):
                continue
            lowered_name = (name or "").lower()
            if _looks_like_scope_token(name) and not lowered_name.startswith(("client", "redirect")) and ".com" not in lowered_name:
                add("scope", f"Scope/permission documented as {name}: {sentence}")
    return claims[:80]
