from urllib.parse import urlparse, parse_qs, unquote
import httpx
from bs4 import BeautifulSoup
from extractor import discover_links


def supplied_url_candidates(website: str):
    parsed = urlparse(str(website))
    if not parsed.scheme or not parsed.netloc:
        return []
    exact = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
    base = f"{parsed.scheme}://{parsed.netloc}"
    return [exact] if exact.rstrip('/') == base.rstrip('/') else [exact, base]


def _html_search(query: str):
    """Dependency-free DuckDuckGo fallback when the DDGS package is unavailable."""
    try:
        response=httpx.get("https://html.duckduckgo.com/html/", params={"q":query}, headers={"User-Agent":"OAuthLaunchpadResearch/0.2"}, timeout=15, follow_redirects=True)
        response.raise_for_status()
        soup=BeautifulSoup(response.text, "html.parser")
        output=[]
        for result in soup.select(".result")[:10]:
            anchor=result.select_one(".result__a")
            if not anchor or not anchor.get("href"): continue
            href=anchor["href"]
            parsed=urlparse(href)
            if "uddg" in parse_qs(parsed.query): href=unquote(parse_qs(parsed.query)["uddg"][0])
            snippet=result.select_one(".result__snippet")
            output.append({"title":anchor.get_text(" ",strip=True),"url":href,"snippet":snippet.get_text(" ",strip=True) if snippet else ""})
        return output
    except Exception:
        return []

def search_docs(query: str, website: str = ""):
    results = []
    try:
        from ddgs import DDGS
        queries = [f"{query} OAuth developer documentation", f"{query} OAuth redirect URI scopes client secret"]
        seen = set()
        for search_query in queries:
            for r in DDGS().text(search_query, max_results=6):
                url = r.get("href", "")
                if url and url not in seen:
                    seen.add(url)
                    results.append({"title": r.get("title", ""), "url": url, "snippet": r.get("body", "")})
    except Exception:
        pass
    if not results:
        results = _html_search(f"{query} OAuth developer documentation")
    if website:
        parsed = urlparse(str(website))
        for index, supplied in enumerate(supplied_url_candidates(str(website))):
            results.append({"title": f"{parsed.netloc} supplied documentation" if index == 0 else f"{parsed.netloc} developer site", "url": supplied, "snippet": "User supplied provider URL; preserve this path for direct documentation retrieval."})
        try:
            results.extend({"title": link.get("title") or "Provider documentation link", "url": link["url"], "snippet": "Discovered from the supplied provider website"} for link in discover_links(str(website)))
        except Exception:
            pass
    return results
