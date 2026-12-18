"""Normalize Quarto's research metadata in the generated site. Python 3, standard library only."""
import html
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from xml.etree import ElementTree as ET


class Head(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.fields = {}
        self.authors = []
        self.canonical = None
        self.feed(source.partition("</head>")[0])

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and "name" in attrs:
            if attrs["name"] == "citation_author":
                self.authors.append(attrs["content"])
            else:
                self.fields[attrs["name"]] = attrs.get("content")
        if tag == "link" and attrs.get("rel") == "canonical":
            self.canonical = attrs["href"]


def person(root):
    return {
        "@type": "Person", "@id": root + "#person", "name": "Yoann Pull", "url": root,
        "description": "PhD candidate in Economics at the University of Orléans and research scientist at Square Management.",
        "jobTitle": "Research Scientist",
        "worksFor": {"@type": "Organization", "name": "Square Management"},
        "affiliation": {"@type": "CollegeOrUniversity", "name": "University of Orléans"},
        "knowsAbout": ["Hypothesis testing", "Sequential inference", "Anytime-valid inference",
                       "E-values", "E-processes", "Universal inference", "Financial econometrics",
                       "Credit risk", "Stress testing"],
        "sameAs": [
            "https://orcid.org/0009-0003-4066-5066",
            "https://scholar.google.com/citations?user=lmJQgZsAAAAJ&hl=en",
            "https://github.com/YoannPull",
            "https://www.linkedin.com/in/yoann-pull/",
            "https://profiles.stanford.edu/yoann-pull",
        ],
    }


def article(head, root):
    c = head.fields
    authors = [{"@type": "Person", "name": name} for name in head.authors]
    for author in authors:
        if author["name"] == "Yoann Pull":
            author["@id"] = root + "#person"
    paper = {
        "@type": "ScholarlyArticle", "@id": head.canonical + "#article",
        "name": c["citation_title"], "author": authors, "url": head.canonical,
        "description": c["description"], "keywords": [word.strip() for word in c["citation_keywords"].split(",")],
        "datePublished": c.get("citation_online_date", c["citation_publication_date"]),
        "sameAs": c["citation_fulltext_html_url"],
    }
    if "citation_doi" in c:
        paper.update(identifier=c["citation_doi"], pageStart=c["citation_firstpage"],
                     pageEnd=c["citation_lastpage"],
                     isPartOf={"@type": "Periodical", "name": c["citation_journal_title"]})
    else:
        paper["creativeWorkStatus"] = "Preprint"
    return paper


def enrich(path):
    source = path.read_text(encoding="utf-8")
    head = Head(source)
    url = head.canonical
    if not url or "description" not in head.fields:
        return  # Static redirects are copied as-is.
    root = urljoin(url, "/")
    # description-meta does not populate Quarto's Open Graph fallback.
    source = re.sub(r'<meta property="og:(?:description|url|type)" [^>]*>\n?', '', source)
    description = html.escape(head.fields["description"], quote=True)
    tags = [f'<meta property="og:description" content="{description}">',
            f'<meta property="og:url" content="{html.escape(url)}">']
    data = None
    if url == root:
        data = person(root)
    elif url == root + "about/":
        data = {"@type": "ProfilePage", "url": url, "mainEntity": person(root)}
    elif "citation_title" in head.fields:
        data = article(head, root)
        # These pages describe the work. The publisher and arXiv links are
        # landing pages, not full-text HTML on this site.
        source = re.sub(r'<meta name="citation_fulltext_html_url" [^>]*>',
                        f'<meta name="citation_abstract_html_url" content="{url}">', source)
        # Classic BibTeX requires a year, and a note for unpublished papers.
        fields = ["  year = {" + head.fields["citation_year"] + "},"]
        arxiv = re.fullmatch(r"https://arxiv\.org/abs/(\d{4}\.\d+)", data["sameAs"])
        if arxiv:
            fields.extend(["  note = {arXiv:" + arxiv[1] + "},",
                           "  eprint = {" + arxiv[1] + "},", "  archivePrefix = {arXiv},"])
        source = source.replace("\n  date = {", "\n" + "\n".join(fields) + "\n  date = {", 1)
        bib = re.search(r'<code class="sourceCode bibtex">(.*?)</code>', source, re.S)
        if not bib or not head.authors:
            raise ValueError(f"Incomplete citation on {path}")
        path.with_name("citation.bib").write_text(html.unescape(bib[1]), encoding="utf-8")
        source = source.replace("BibTeX citation:", '<a href="citation.bib" download>Download BibTeX</a>')
    kind = "article" if head.authors else "website"
    tags.append(f'<meta property="og:type" content="{kind}">')
    if data:
        payload = json.dumps({"@context": "https://schema.org", **data}, ensure_ascii=False, indent=2)
        payload = payload.replace("<", "\\u003c")
        tags.append(f'<script type="application/ld+json">\n{payload}\n</script>')
    source = source.replace("</head>", "\n".join(tags) + "\n</head>", 1)
    # Use the same trailing-slash URLs in links, canonical tags and the sitemap.
    source = re.sub(r'(<a\b[^>]*? href="[^":?\x23]*/)index\.html(?=["?#])', r'\1', source)
    # Remove trailing whitespace in generated boilerplate, preserving code blocks.
    source = re.sub(r'(?ms)(<pre\b.*?</pre>)|[ \t]+$', lambda m: m[1] or '', source)
    source = source.replace('title="Toggle dark mode"><i', 'title="Toggle dark mode" aria-label="Toggle dark mode"><i')
    path.write_text(source, encoding="utf-8")


output = Path(os.environ["QUARTO_PROJECT_OUTPUT_DIR"])
for filename in os.environ["QUARTO_PROJECT_OUTPUT_FILES"].splitlines():
    if filename.endswith("index.html"):
        enrich(Path(filename))

# An incremental preview can contain both a previous canonical path and a
# freshly emitted index.html entry. Keep only the latest version of each.
sitemap = output / "sitemap.xml"
ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
ET.register_namespace("", ns)
tree = ET.parse(sitemap)
entries = {}
for entry in tree.getroot():
    loc = entry.find(f"{{{ns}}}loc")
    loc.text = re.sub(r"/index\.html$", "/", loc.text)
    entries[loc.text] = entry
tree.getroot()[:] = [entries[url] for url in sorted(entries)]
if hasattr(ET, "indent"):
    ET.indent(tree)
with sitemap.open("wb") as stream:
    tree.write(stream, encoding="utf-8", xml_declaration=True)
    stream.write(b"\n")
