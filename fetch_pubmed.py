import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

# PubMed API
BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

# Search for publications added to PubMed recently
SEARCH_DAYS = 7
MAX_RESULTS = 100

SEARCHES = {
    "sirna": (
        '("small interfering RNA"[Title/Abstract] '
        'OR "siRNA"[Title/Abstract] '
        'OR "RNA interference"[Title/Abstract]) '
        'AND (delivery OR therapeutic OR targeting '
        'OR modification OR nanoparticle)'
    ),

    "pln": (
        '"phospholamban"[Title/Abstract] '
        'OR "PLN-R14del"[Title/Abstract] '
        'OR "PLN R14del"[Title/Abstract] '
        'OR "PLN cardiomyopathy"[Title/Abstract]'
    )
}


def request_pubmed(endpoint, parameters):
    parameters["tool"] = "AnnetsDaily"
    url = BASE_URL + endpoint + "?" + urllib.parse.urlencode(parameters)

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "AnnetsDaily/1.0"}
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def search_pubmed(query):
    response = request_pubmed(
        "esearch.fcgi",
        {
            "db": "pubmed",
            "term": query,
            "retmax": MAX_RESULTS,
            "retmode": "json",
            "reldate": SEARCH_DAYS,
            "datetype": "edat",
            "sort": "date"
        }
    )

    data = json.loads(response)
    return data["esearchresult"]["idlist"]


def get_text(element):
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def fetch_articles(ids, section):
    if not ids:
        return []

    response = request_pubmed(
        "efetch.fcgi",
        {
            "db": "pubmed",
            "id": ",".join(ids),
            "rettype": "xml",
            "retmode": "xml"
        }
    )

    root = ET.fromstring(response)
    articles = []

    for record in root.findall(".//PubmedArticle"):
        pmid = record.findtext(".//MedlineCitation/PMID")

        title = get_text(
            record.find(".//Article/ArticleTitle")
        )

        abstract_parts = record.findall(
            ".//Article/Abstract/AbstractText"
        )

        abstract = " ".join(
            get_text(part) for part in abstract_parts
        )

        journal = record.findtext(
            ".//Article/Journal/Title"
        ) or "PubMed"

        language = record.findtext(
            ".//Article/Language"
        ) or "eng"

        doi = ""

        for identifier in record.findall(".//ArticleId"):
            if identifier.get("IdType") == "doi":
                doi = identifier.text or ""

        if not pmid or not title:
            continue

        articles.append({
            "id": f"pubmed-{pmid}",
            "section": section,
            "title": title,
            "summary": (
                abstract[:500] + "..."
                if len(abstract) > 500
                else abstract
            ) or "No abstract available.",
            "background": abstract,
            "source": journal,
            "date": record.findtext(
                ".//PubMedPubDate/Year"
            ) or "",
            "language": language,
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "doi": doi
        })

    return articles


def main():
    all_articles = {}

    for section, query in SEARCHES.items():
        print(f"Searching PubMed: {section}")

        ids = search_pubmed(query)
        print(f"Found {len(ids)} publications")

        articles = fetch_articles(ids, section)

        for article in articles:
            # Keep the same paper in both sections if relevant
            key = (article["id"], article["section"])
            all_articles[key] = article

    output = {
        "updated": datetime.now(timezone.utc).isoformat(),
        "articles": list(all_articles.values())
    }

    Path("articles.json").write_text(
        json.dumps(output, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print(f"Saved {len(all_articles)} articles")


if __name__ == "__main__":
    main()
