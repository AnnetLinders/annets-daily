"""Collect PubMed papers and add short AI summaries when a free API is available."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
SEARCH_DAYS = 7
MAX_RESULTS_PER_SEARCH = 100
MAX_AI_REQUESTS = 15  # Initial conservative cap for the free tier
SEARCHES = {
    "sirna": ('("small interfering RNA"[Title/Abstract] OR "siRNA"[Title/Abstract] '
              'OR "RNA interference"[Title/Abstract]) '
              'AND (delivery OR therapeutic OR targeting OR modification OR nanoparticle)'),
    "pln": ('"phospholamban"[Title/Abstract] OR "PLN-R14del"[Title/Abstract] '
            'OR "PLN R14del"[Title/Abstract] OR "PLN cardiomyopathy"[Title/Abstract]'),
}


def request(url, payload=None, headers=None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {"User-Agent": "AnnetsDaily/1.1"})
    with urllib.request.urlopen(req, timeout=40) as response:
        return response.read()


def pubmed(endpoint, params):
    params = dict(params, tool="AnnetsDaily")
    return request(BASE + endpoint + "?" + urllib.parse.urlencode(params))


def text(element):
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def search(query):
    data = json.loads(pubmed("esearch.fcgi", {
        "db": "pubmed", "term": query, "retmax": MAX_RESULTS_PER_SEARCH,
        "retmode": "json", "reldate": SEARCH_DAYS, "datetype": "edat", "sort": "date"
    }))
    return data["esearchresult"]["idlist"]


def fetch(ids, section):
    if not ids:
        return []
    root = ET.fromstring(pubmed("efetch.fcgi", {
        "db": "pubmed", "id": ",".join(ids), "rettype": "xml", "retmode": "xml"
    }))
    results = []
    for record in root.findall(".//PubmedArticle"):
        pmid = record.findtext(".//MedlineCitation/PMID")
        title = text(record.find(".//Article/ArticleTitle"))
        if not pmid or not title:
            continue
        abstract = " ".join(text(part) for part in record.findall(".//Article/Abstract/AbstractText"))
        doi = next((i.text or "" for i in record.findall(".//ArticleId")
                    if i.get("IdType") == "doi"), "")
        pub_year = record.findtext(".//Article/Journal/JournalIssue/PubDate/Year") or ""
        results.append({
            "id": f"pubmed-{pmid}", "section": section, "title": title,
            "summary": (abstract[:500] + "…") if len(abstract) > 500 else (abstract or "No abstract available."),
            "background": abstract, "source": record.findtext(".//Article/Journal/Title") or "PubMed",
            "date": pub_year, "language": record.findtext(".//Article/Language") or "eng",
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "doi": doi,
            "summary_type": "abstract_excerpt",
        })
    return results


def summarize(article, key):
    prompt = (
        "Summarize this scientific abstract in 1-2 accurate sentences (maximum 65 words). "
        "State the main finding and its significance, noting if evidence is preclinical. "
        "Do not invent findings, clinical implications, or details absent from the abstract. "
        "Write in the same language as the supplied abstract. Return only the summary.\n\n"
        f"Title: {article['title']}\nAbstract: {article['background'][:10000]}"
    )
    response = json.loads(request(OPENROUTER_URL, {
        "model": "openrouter/free",  # Only free models; no paid fallback
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 180,
        "temperature": 0.2,
    }, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}))
    summary = response["choices"][0]["message"]["content"]
    if not isinstance(summary, str) or len(summary.strip()) < 20:
        raise ValueError("AI returned an empty or unusually short summary")
    return summary.strip()


def main():
    articles = {}
    for section, query in SEARCHES.items():
        ids = search(query)
        print(f"{section}: {len(ids)} PubMed IDs", flush=True)
        for article in fetch(ids, section):
            articles[(article["id"], section)] = article
        time.sleep(0.4)  # Be courteous to NCBI's public API

    # Reuse existing summaries to conserve the free quota on subsequent runs.
    previous = {}
    if Path("articles.json").exists():
        try:
            for item in json.loads(Path("articles.json").read_text(encoding="utf-8")).get("articles", []):
                if item.get("summary_type") == "ai":
                    previous[(item.get("id"), item.get("section"))] = item.get("summary", "")
        except (ValueError, OSError, AttributeError):
            pass

    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    attempts = 0
    for identifier, article in articles.items():
        if identifier in previous:
            article["summary"] = previous[identifier]
            article["summary_type"] = "ai"
        elif key and article["background"] and attempts < MAX_AI_REQUESTS:
            attempts += 1
            try:
                article["summary"] = summarize(article, key)
                article["summary_type"] = "ai"
                print(f"AI summarized {article['id']}", flush=True)
            except (urllib.error.URLError, ValueError, KeyError, IndexError, TypeError) as error:
                print(f"AI unavailable for {article['id']}: {error}; retaining abstract excerpt", flush=True)
            time.sleep(1)

    output = {"updated": datetime.now(timezone.utc).isoformat(), "articles": list(articles.values())}
    Path("articles.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(articles)} publication entries; AI requests attempted: {attempts}", flush=True)


if __name__ == "__main__":
    main()

