"""Canonical URLs, structured data, and sitemap for the static portfolio."""

import html
import json
import re
from xml.sax.saxutils import escape


ORIGIN = "https://furtuna.ro"
PERSON_ID = ORIGIN + "/#adrian-furtuna"
SITE_ID = ORIGIN + "/#website"
LOCALES = {"ro": "ro_RO", "en": "en_US"}
LANGUAGE_LINK = re.compile(r'^[ \t]*<link rel="(?:canonical"|alternate" hreflang=)[^>]*>\r?\n', re.M)


def route_paths(outputs):
    return {
        language: "/" if path.parent.as_posix() == "." else "/" + path.parent.as_posix() + "/"
        for language, path in outputs.items()
    }


def structured_data(document, language, canonical):
    settings = document["seo"][language]
    project = document["project"]
    kind = document.get("kind", "case-study")
    person = {
        "@type": "Person",
        "@id": PERSON_ID,
        "name": "Adrian Furtuna",
        "url": ORIGIN + "/",
        "jobTitle": "Product Designer",
        "image": ORIGIN + "/media/home/adrian.webp",
        "sameAs": [
            "https://www.linkedin.com/in/adrian-furtuna/",
            "https://github.com/onutadrian",
            "https://x.com/OnutAdrian",
        ],
    }
    site = {"@type": "WebSite", "@id": SITE_ID, "url": ORIGIN + "/", "name": "FURTUNA",
            "inLanguage": ["ro", "en"], "publisher": {"@id": PERSON_ID}}
    page = {
        "@type": "ProfilePage" if project in {"home", "resume"} else
                 "CollectionPage" if project in {"work", "playground"} else "WebPage",
        "@id": canonical + "#page",
        "url": canonical,
        "name": settings["title"],
        "description": settings["description"],
        "inLanguage": language,
        "isPartOf": {"@id": SITE_ID},
    }
    graph = [person, site, page]
    if project in {"home", "resume"}:
        page["mainEntity"] = {"@id": PERSON_ID}
    elif kind in {"case-study", "playground-item"}:
        heading = next((field["values"][language] for section in document["sections"] if section["id"] == "hero"
                        for field in section["fields"] if field["id"] in {"hero.text-1", "hero.title"}), settings["title"])
        work = {
            "@type": "CreativeWork",
            "@id": canonical + "#work",
            "name": heading,
            "description": settings["description"],
            "inLanguage": language,
            "creator": {"@id": PERSON_ID},
            "url": canonical,
        }
        page["mainEntity"] = {"@id": work["@id"]}
        graph.append(work)
    return {"@context": "https://schema.org", "@graph": graph}


def enrich_head(page, document, language, paths, preview=False):
    head, end, rest = page.partition("</head>")
    head = LANGUAGE_LINK.sub("", head)
    if preview:
        tags = ['<meta name="robots" content="noindex, nofollow">']
    else:
        canonical = ORIGIN + paths[language]
        other = "ro" if language == "en" else "en"
        tags = [
            '<link rel="canonical" href="' + html.escape(canonical, quote=True) + '">',
            *('<link rel="alternate" hreflang="' + locale + '" href="' +
              html.escape(ORIGIN + paths[target], quote=True) + '">'
              for locale, target in (("ro", "ro"), ("en", "en"), ("x-default", "ro"))),
            '<meta property="og:url" content="' + html.escape(canonical, quote=True) + '">',
            '<meta property="og:site_name" content="FURTUNA">',
            '<meta property="og:locale" content="' + LOCALES[language] + '">',
            '<meta property="og:locale:alternate" content="' + LOCALES[other] + '">',
        ]
        data = json.dumps(structured_data(document, language, canonical), ensure_ascii=False)
        tags.append('<script type="application/ld+json">' + data.replace("<", "\\u003c") + '</script>')
    return head + "    " + "\n    ".join(tags) + "\n" + end + rest


def sitemap_xml(paths):
    urls = sorted({ORIGIN + route for locales in paths for route in locales.values()})
    entries = "\n".join("  <url><loc>" + escape(url) + "</loc></url>" for url in urls)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + entries + "\n</urlset>\n"
