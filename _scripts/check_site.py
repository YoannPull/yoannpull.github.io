"""Smoke-test the static website after a full Quarto render. No network access needed."""
from collections import defaultdict
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

site = Path(__file__).resolve().parents[1] / "docs"
root = "https://yoannpull.github.io/"


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.html = path.read_text(encoding="utf-8")
        self.ids, self.links, self.headings = set(), [], []
        self.meta = defaultdict(list)
        self.feed(self.html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "meta":
            self.meta[a.get("name", a.get("property"))].append(a.get("content"))
        if tag == "link" and a.get("rel") == "canonical":
            self.meta["canonical"].append(a["href"])
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        if tag == "img":
            assert "alt" in a, a
        for key in ("href", "src"):
            if a.get(key):
                self.links.append(a[key])


def public_url(path):
    return root + re.sub(r"index\.html$", "", path.relative_to(site).as_posix())


pages = {public_url(p): Page(p) for p in site.rglob("index.html")}
legacy = pages.pop(root + "mywebsite/")
assert legacy.meta["canonical"] == [root] and "url=../" in legacy.html
sitemap = ElementTree.parse(site / "sitemap.xml")
urls = [loc.text for loc in sitemap.findall(".//{*}loc")]
assert sorted(urls) == sorted(pages), "Missing, duplicate or extraneous sitemap URL"
assert "Sitemap: " + root + "sitemap.xml" in (site / "robots.txt").read_text()
assert (site / "CV_Yoann_Pull.pdf").read_bytes() == (site.parent / "CV_Yoann_Pull.pdf").read_bytes()
assert (site / "styles.css").read_bytes() == (site.parent / "styles.css").read_bytes()
papers = 0
descriptions = set()
for url, page in pages.items():
    meta = page.meta
    assert meta["canonical"] == meta["og:url"] == [url], url
    assert len(meta["description"]) == 1 and meta["description"] == meta["og:description"], url
    assert meta["og:title"] and "noindex" not in " ".join(meta["robots"]), url
    descriptions.add(meta["description"][0])
    assert page.headings.count(1) == 1 and page.headings[0] == 1, url
    assert all(b <= a + 1 for a, b in zip(page.headings, page.headings[1:])), url
    assert "?invalid meta" not in page.html and ".qmd\"" not in page.html, url
    data = [json.loads(s) for s in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page.html, re.S)]
    if url in (root, root + "about/"):
        person = data[0] if url == root else data[0]["mainEntity"]
        assert person["@id"] == root + "#person" and person["@type"] == "Person", url
    if "paper-page" in page.html:
        papers += 1
        paper, = data
        assert paper["@type"] == "ScholarlyArticle" and paper["url"] == url, url
        assert [paper["name"]] == meta["citation_title"] and "abstract" in page.ids, url
        assert [a["name"] for a in paper["author"]] == meta["citation_author"], url
        assert any(a.get("@id") == root + "#person" for a in paper["author"]), url
        assert meta["citation_abstract_html_url"] == [url] and meta["citation_publication_date"], url
        assert "citation.bib" in page.links and paper["sameAs"] in page.links, url
        bib = (site / urlsplit(url).path.lstrip("/") / "citation.bib").read_text()
        assert bib in unescape(page.html) and "year = {" + meta["citation_year"][0] + "}" in bib, url
    else:
        assert not meta["citation_title"], url
assert len(descriptions) == len(pages)
missing = Page(site / "404.html")
assert "noindex" in missing.meta["robots"]
checked = 0
for url, page in {**pages, root + "404.html": missing, root + "mywebsite/": legacy}.items():
    for href in page.links:
        target = urljoin(url, href)
        if target.startswith(root):
            parsed = urlsplit(target)
            path = site / unquote(parsed.path).lstrip("/")
            path = path / "index.html" if path.is_dir() else path
            assert path.is_file(), (url, href)
            if parsed.fragment and path.name == "index.html":
                assert unquote(parsed.fragment) in pages[public_url(path)].ids, (url, href)
            checked += 1
print(f"Passed: {len(pages)} pages, {papers} papers, {checked} internal references, sitemap and CV.")
