"""Build the M1 document collection (data prep, not application code).

Sources: three LibreTexts pages (text fetched through Exa /contents) and
five open-access PMC review articles (CC BY 4.0, JATS XML from NCBI E-utilities).
Output: data/docs/<doc_id>.txt and data/manifest.json.
Requires EXA_API_KEY in the environment or in an ignored .env file.
"""
import datetime, hashlib, json, logging, os, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "data" / "docs"
MAX_WORDS = 1500          # excerpt cap, cut at a paragraph boundary
XLINK = "{http://www.w3.org/1999/xlink}href"
log = logging.getLogger("collection")

LIBRETEXTS = [  # (doc_id, url, license label, license url)
    ("D01", "https://bio.libretexts.org/Bookshelves/Introductory_and_General_Biology/General_Biology_(Boundless)/10%3A_Cell_Reproduction/10.03%3A_Control_of_the_Cell_Cycle/10.3C%3A_Regulator_Molecules_of_the_Cell_Cycle"),
    ("D02", "https://bio.libretexts.org/Bookshelves/Introductory_and_General_Biology/General_Biology_(Boundless)/10%3A_Cell_Reproduction/10.03%3A_Control_of_the_Cell_Cycle/10.3B%3A_Regulation_of_the_Cell_Cycle_at_Internal_Checkpoints"),
    ("D03", "https://bio.libretexts.org/Bookshelves/Cell_and_Molecular_Biology/Basic_Cell_and_Molecular_Biology_(Bergtrom)/19%3A_Cell_Division_and_the_Cell_Cycle/19.05%3A_Disruption_of_the_Cell_Cycle_Checkpoints_Can_Cause_Cancer"),
]
# Verified on the LibreTexts page tags (authorname:, license:, licenseversion:) and page text, 2026-12-19.
LT_META = {
    "D01": dict(authors=["Boundless (now Lumen Learning)"], book="General Biology (Boundless)", license="CC BY-SA 4.0",
                license_url="https://creativecommons.org/licenses/by-sa/4.0/",
                license_evidence="page tags license:ccbysa + licenseversion:40; page lists upstream OpenStax (CC BY) and Wikipedia/Wiktionary (CC BY-SA) sources"),
    "D02": dict(authors=["Boundless (now Lumen Learning)"], book="General Biology (Boundless)", license="CC BY-SA 4.0",
                license_url="https://creativecommons.org/licenses/by-sa/4.0/",
                license_evidence="page tags license:ccbysa + licenseversion:40"),
    "D03": dict(authors=["Gerald Bergtrom"], book="Basic Cell and Molecular Biology (Bergtrom)", license="CC BY (version not stated on page)",
                license_url=None, source_listed_on_page="https://dc.uwm.edu/biosci_facbooks_bergtrom/10/",
                license_evidence="page tag license:ccby, no licenseversion tag; the UWM source page returned no content to an automated request"),
}
PMC = [("D04", "PMC9090780"), ("D05", "PMC7736809"), ("D06", "PMC6534075"),
       ("D07", "PMC6993828"), ("D08", "PMC9273091")]


def load_key():
    if os.environ.get("EXA_API_KEY"):
        return os.environ["EXA_API_KEY"]
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("EXA_API_KEY="):
            return line.split("=", 1)[1].strip().strip("\"'")
    sys.exit("EXA_API_KEY missing")


def http(req, tries=4):
    for i in range(tries):
        try:
            return urllib.request.urlopen(req, timeout=90).read()
        except Exception as exc:
            log.warning("request failed (%s), try %d/%d", exc, i + 1, tries)
            time.sleep(5 * (i + 1))
    raise RuntimeError("request failed")


def cut(paragraphs):
    out, n = [], 0
    for p in paragraphs:
        w = len(p.split())
        if n and n + w > MAX_WORDS:
            break
        out.append(p); n += w
    return out, n


def jats_text(el):
    """Text of an element without citation markers, figures and tables."""
    parts = [el.text or ""]
    for ch in el:
        if ch.tag not in ("xref", "fig", "table-wrap", "supplementary-material", "disp-formula"):
            parts.append(jats_text(ch))
        parts.append(ch.tail or "")
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def pmc_doc(doc_id, pmcid, retrieved):
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={pmcid[3:]}&retmode=xml"
    root = ET.fromstring(http(urllib.request.Request(url, headers={"User-Agent": "ragsource-m1"})))
    art = root.find(".//article")
    title = jats_text(art.find(".//article-title"))
    lic = [l.get(XLINK) for l in art.iter("license") if l.get(XLINK)]
    lic += [(e.text or "").strip() for e in art.iter() if e.tag.endswith("license_ref")]
    lic += [e.get(XLINK) for e in art.iter("ext-link") if "creativecommons.org/licenses" in (e.get(XLINK) or "")]
    lic_url = next((u for u in lic if "/by/4.0" in u), None)
    if not lic_url:
        raise RuntimeError(f"{pmcid}: CC BY 4.0 not found in XML")
    paras = [f"{title}", ""]
    ab = art.find(".//front//abstract")
    body = []
    if ab is not None:
        body += [jats_text(p) for p in ab.iter("p")]
    for sec in art.findall(".//body/sec"):
        t = sec.find("title")
        if t is not None:
            body.append("## " + jats_text(t))
        body += [jats_text(p) for p in sec.iter("p")]
    body = [b for b in body if b]
    kept, words = cut(body)
    authors = []
    for c in art.findall(".//front//contrib[@contrib-type='author']")[:6]:
        sn, gn = c.findtext(".//surname"), c.findtext(".//given-names")
        if sn: authors.append(f"{gn or ''} {sn}".strip())
    year = art.findtext(".//front//pub-date/year")
    journal = art.findtext(".//journal-title")
    doi = art.findtext(".//article-id[@pub-id-type='doi']")
    return dict(doc_id=doc_id, title=title, source_url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
                source_type="peer-reviewed review article (PMC open access)", journal=journal, year=year,
                doi=doi, authors=authors, license="CC BY 4.0", license_url=lic_url,
                license_evidence="license element in PMC JATS XML + Europe PMC isOpenAccess=Y",
                text="\n\n".join(paras + kept), words=words, truncated=len(kept) < len(body), retrieved=retrieved)


def libretexts_docs(key, retrieved):
    body = json.dumps({"urls": [u for _, u in LIBRETEXTS], "text": {"maxCharacters": 20000}}).encode()
    req = urllib.request.Request("https://api.exa.ai/contents", body,
                                 {"x-api-key": key, "Content-Type": "application/json", "User-Agent": "ragsource-m1"})
    res = json.loads(http(req))
    log.info("Exa /contents cost: %s", res.get("costDollars"))
    by_url = {r["url"]: r for r in res["results"]}
    docs = []
    for doc_id, url in LIBRETEXTS:
        r = by_url[url]
        html = http(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ragsource-m1"})).decode("utf8", "ignore")
        tag = set(re.findall(r"license:(cc[a-z]+)", html))
        label = {"ccby": "CC BY", "ccbysa": "CC BY-SA"}.get(next(iter(tag), ""), None) if len(tag) == 1 else None
        if not label:
            raise RuntimeError(f"{doc_id}: license not verified ({tag})")
        paras = [p.strip() for p in re.split(r"\n\s*\n", r["text"]) if p.strip()]
        kept, words = cut(paras)
        docs.append(dict(doc_id=doc_id, title=re.sub(r" - Biology LibreTexts$", "", r["title"]), source_url=url,
                         source_type="open textbook page (LibreTexts)", journal=None, year=None, doi=None, authors=[],
                         license=label, license_url=None,
                         license_evidence="page license tag 'license:%s' in LibreTexts HTML" % next(iter(tag)),
                         text="\n\n".join([r["title"], ""] + kept), words=words,
                         truncated=len(kept) < len(paras), retrieved=retrieved))
    for d in docs:
        d.update(LT_META[d["doc_id"]])
    return docs


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    retrieved = datetime.date.today().isoformat()
    docs = libretexts_docs(load_key(), retrieved) + [pmc_doc(d, p, retrieved) for d, p in PMC]
    DOCS.mkdir(parents=True, exist_ok=True)
    manifest = []
    for d in docs:
        text = d.pop("text") + "\n"
        (DOCS / f"{d['doc_id']}.txt").write_text(text, encoding="utf8")
        d["sha256"] = hashlib.sha256(text.encode("utf8")).hexdigest()
        d["words_in_file"] = len(text.split())
        manifest.append(d)
        log.info("%s %s words=%d truncated=%s license=%s", d["doc_id"], d["title"][:50], d["words_in_file"], d["truncated"], d["license"])
    coll = hashlib.sha256("".join(m["sha256"] for m in manifest).encode()).hexdigest()
    (ROOT / "data" / "manifest.json").write_text(json.dumps({"collection_sha256": coll, "documents": manifest}, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    log.info("collection sha256 %s", coll)


if __name__ == "__main__":
    main()
