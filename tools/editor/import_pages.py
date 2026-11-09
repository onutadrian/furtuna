"""One-time import of existing static pages into the editor's content model."""

import argparse
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re

import model


VOID = {"img", "meta", "link", "input", "br", "hr", "source", "area", "base", "embed", "wbr", "track"}


class Node:
    def __init__(self, tag, attrs, start, open_end, parent):
        self.tag, self.attrs, self.start, self.open_end, self.parent = tag, dict(attrs), start, open_end, parent
        self.end, self.close_start = open_end, open_end
        self.children = []

    @property
    def classes(self):
        return self.attrs.get("class", "").split()


class Tree(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source, self.stack, self.nodes, self.texts = source, [], [], []
        self.starts = [0] + [match.end() for match in re.finditer("\n", source)]
        self.feed(source)

    def source_offset(self):
        line, column = self.getpos()
        return self.starts[line - 1] + column

    def handle_starttag(self, tag, attrs):
        start = self.source_offset()
        node = Node(tag, attrs, start, start + len(self.get_starttag_text()), self.stack[-1] if self.stack else None)
        if node.parent:
            node.parent.children.append(node)
        self.nodes.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1].tag == tag:
            node = self.stack.pop()
            node.close_start = self.source_offset()
            node.end = self.source.find(">", self.source_offset()) + 1

    def handle_data(self, text):
        if self.stack:
            start = self.source_offset()
            self.append_text(start, start + len(text))

    def append_text(self, start, end):
        parent = self.stack[-1]
        if self.texts and self.texts[-1][0] is parent and self.texts[-1][2] == start:
            self.texts[-1] = (parent, self.texts[-1][1], end)
        else:
            self.texts.append((parent, start, end))

    def handle_entityref(self, name):
        if self.stack:
            start = self.source_offset()
            self.append_text(start, start + len(name) + 2)

    def handle_charref(self, name):
        if self.stack:
            start = self.source_offset()
            self.append_text(start, start + len(name) + 3)


def inside(node, ancestor):
    while node is not None:
        if node is ancestor:
            return True
        node = node.parent
    return False


def normalized(raw, breaks=False):
    if breaks:
        raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]*>", "", raw))
    return "\n".join(" ".join(line.split()) for line in text.split("\n")) if breaks else " ".join(text.split())


def local_url(raw, page):
    if raw.startswith(("https:", "http:", "mailto:", "tel:", "#")):
        return raw
    return posixpath.normpath("/" + str(Path(page).parent) + "/" + raw) if not raw.startswith("/") else raw


def edit_source(source, replacements):
    previous = len(source)
    for start, end, value in sorted(replacements, reverse=True):
        if end > previous:
            raise ValueError("Overlapping content fields while importing HTML")
        source = source[:start] + value + source[end:]
        previous = start
    return source


def write(path, value):
    model.atomic_write(path, value.encode("utf-8"))


def json_write(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def head_shell(source):
    title = re.search(r"<title>(.*?)</title>", source, re.S)
    description = re.search(r'<meta\s+(?:name|property)="(?:description|og:description)"\s+content="([^"]*)"', source, re.S)
    settings = {"title": normalized(title.group(1)) if title else "FURTUNA", "description": normalized(description.group(1)) if description else "FURTUNA / Adrian Furtuna", "image": "/media/og-image.webp"}
    source = re.sub(r"<title>.*?</title>", "<title>{{seo.title}}</title>", source, flags=re.S)
    for field, tags in (("title", ("og:title", "twitter:title")), ("description", ("description", "og:description", "twitter:description")), ("image", ("og:image", "twitter:image"))):
        for tag in tags:
            source = re.sub(r'(<meta\s+(?:name|property)="' + re.escape(tag) + r'"\s+content=")[^"]*(")', lambda match: match.group(1) + "{{seo." + field + "}}" + match.group(2), source, flags=re.S)
    if 'name="description"' not in source:
        source = source.replace("    <title>", '    <meta name="description" content="{{seo.description}}">\n\n    <title>')
    source = re.sub(r'(<meta[^>]+content="\{\{seo\.image\}\}"[^>]*>)\r\n', r'\1\n', source)
    return source, settings


def text_label(node, index):
    classes = node.parent.classes if node.parent else []
    if node.tag == "h1": return "Project title"
    if "_pre-heading" in classes: return "Eyebrow"
    if "_heading" in classes: return "Heading"
    if "_description" in classes: return "Description"
    if "_name" in classes: return "Name"
    if "_position" in classes: return "Role"
    if "_text" in classes: return "Text " + str(index)
    return "Text " + str(index)


def import_case_study(slug, name):
    if model.content_path(slug).exists():
        print("Already connected:", slug)
        return
    paths = {"ro": "work/" + slug + "/index.html", "en": "en/work/" + slug + "/index.html"}
    sources = {language: model.read_file(model.ROOT / path) for language, path in paths.items()}
    trees = {language: Tree(source) for language, source in sources.items()}
    blocks = {language: [node for node in tree.nodes if "project-hero" in node.classes or any(item.startswith("cs-") for item in node.classes)] for language, tree in trees.items()}
    if len(blocks["ro"]) != len(blocks["en"]):
        raise ValueError("The language section counts differ for " + slug)
    catalog = model.load_catalog()
    sections, recipes = [], {"ro": [], "en": []}
    for index, block in enumerate(blocks["ro"]):
        identifier = "hero" if index == 0 else "section-" + str(index)
        template = "import-" + slug + "-" + identifier
        targets = {language: [node for node in tree.nodes if inside(node, blocks[language][index]) and node.tag in {"h1", "p", "img", "video"} and "compare-icon.svg" not in node.attrs.get("src", "")] for language, tree in trees.items()}
        if [node.tag for node in targets["ro"]] != [node.tag for node in targets["en"]]:
            raise ValueError("The language fields differ for " + slug + " / " + identifier)
        definitions, values, substitutions = [], [], {"ro": [], "en": []}
        counts = {"text": 0, "image": 0, "video": 0}
        for target_index, node in enumerate(targets["ro"]):
            kind = "text" if node.tag in {"p", "h1"} else "image" if node.tag == "img" else "video"
            counts[kind] += 1
            if kind == "text":
                key = "text-" + str(counts[kind])
                originals, localized = {}, {}
                breaks = any(child.tag == "br" for child in node.children)
                for language in paths:
                    target = targets[language][target_index]
                    raw = sources[language][target.open_end:target.close_start]
                    localized[language] = normalized(raw, breaks)
                    originals[language] = {"value": localized[language], "source": raw}
                    substitutions[language].append((target.open_end - blocks[language][index].start, target.close_start - blocks[language][index].start, "{{" + key + "}}"))
                definitions.append({"key": key, "label": text_label(node, counts[kind]), "kind": kind, "defaults": {"ro": "", "en": ""}, "originals": originals, "line_breaks": breaks})
                values.append({"id": identifier + "." + key, "label": definitions[-1]["label"], "kind": kind, "values": localized})
            else:
                for attribute in ["src"] + (["alt"] if kind == "image" and any("alt" in targets[language][target_index].attrs for language in paths) else []):
                    key = kind + "-" + str(counts[kind]) + "-" + attribute
                    localized, originals = {}, {}
                    for language in paths:
                        target = targets[language][target_index]
                        raw = target.attrs.get(attribute, "")
                        localized[language] = local_url(raw, paths[language]) if attribute == "src" else raw
                        tag = sources[language][target.start:target.open_end]
                        match = re.search(r'\b' + attribute + r'="([^"]*)"', tag)
                        if match:
                            start, end = target.start + match.start(1), target.start + match.end(1)
                            originals[language] = {"value": localized[language], "source": sources[language][start:end]}
                            substitutions[language].append((start - blocks[language][index].start, end - blocks[language][index].start, "{{" + key + "}}"))
                    label = kind.capitalize() + " " + str(counts[kind]) + (" alternative text" if attribute == "alt" else "")
                    field_kind = kind if attribute == "src" else "alt"
                    definitions.append({"key": key, "label": label, "kind": field_kind, "defaults": {"ro": "", "en": ""}, "required": attribute == "src", "originals": originals})
                    values.append({"id": identifier + "." + key, "label": label, "kind": field_kind, "values": localized})
        files = {}
        for language in paths:
            current = blocks[language][index]
            fragment = sources[language][current.start:current.end]
            files[language] = "sections/" + template + "." + language + ".html"
            write(model.TEMPLATES / files[language], edit_source(fragment, substitutions[language]))
            recipes[language].append((current.start, current.end, "{{section." + identifier + "}}"))
        eyebrow = next((field["values"]["en"] for field in values if field["label"] == "Eyebrow"), "")
        label = "Project overview" if index == 0 else (eyebrow[:80] if eyebrow else block.attrs["class"].split()[0].replace("cs-", "").replace("-", " ").capitalize())
        catalog[template] = {"label": name + " / " + label, "group": "Imported layouts", "layout": block.attrs["class"], "file": files["ro"], "files": files, "grid": bool(block.parent and "full-width-grid" in block.parent.classes), "hidden": True, "fields": definitions}
        sections.append({"id": identifier, "label": label, "layout": block.attrs["class"], "fields": values, "template": template})
    document = {"schema_version": 2, "project": slug, "name": name, "kind": "case-study", "outputs": paths, "shells": {}, "body_scaffolds": {}, "original_structure": [{"id": section["id"], "template": section["template"]} for section in sections], "seo": {}, "sections": sections}
    for language, source in sources.items():
        start = blocks[language][0].start
        footer = next(node for node in trees[language].nodes if node.tag == "footer" and "home-footer" in node.classes)
        end = footer.start
        substitutions = [(left - start, right - start, value) for left, right, value in recipes[language]]
        document["body_scaffolds"][language] = "pages/" + slug + ".body." + language + ".html"
        write(model.TEMPLATES / document["body_scaffolds"][language], edit_source(source[start:end], substitutions))
        shell, settings = head_shell(source[:start] + "{{case_study}}" + source[end:])
        document["shells"][language] = "pages/" + slug + "." + language + ".html"
        document["seo"][language] = settings
        write(model.TEMPLATES / document["shells"][language], shell)
    json_write(model.TEMPLATES / "catalog.json", catalog)
    json_write(model.content_path(slug), document)
    for language in paths:
        generated = model.render(document, language)
        if generated.split("<body", 1)[1] != sources[language].split("<body", 1)[1]:
            raise ValueError("The imported body changed for " + slug + " / " + language)
    print("Connected:", name, "/", len(sections), "sections")


def node_signature(node, root):
    result = []
    while node is not root:
        siblings = [child for child in node.parent.children if child.tag == node.tag and child.classes == node.classes]
        result.append(node.tag + "." + ".".join(node.classes) + "[" + str(siblings.index(node)) + "]")
        node = node.parent
    return "/".join(reversed(result))


def fixed_roots(tree, project):
    result = []
    for node in tree.nodes:
        classes = node.classes
        footer = node.tag == "footer" and "home-footer" in classes
        if project == "home":
            selected = node.tag == "section" and any(item in classes for item in ("home-hero", "home-intro", "home-social-proof", "home-featured-projects"))
        elif project == "resume":
            selected = "resume-hero" in classes or any(item in classes for item in ("resume-section--fulltime", "resume-section--contract", "resume-section--writing"))
        elif project == "work":
            selected = "all-work-hero" in classes or "industries" in classes or "_item" in classes and node.parent and "work-items" in node.parent.classes
        elif project == "playground":
            selected = "playground-hero" in classes or "playground-webgl-item--copy" in classes
        else:
            selected = node.tag == "section" and not any(parent.tag == "section" for parent in ancestors(node))
        if selected or footer:
            result.append(node)
    return result


def ancestors(node):
    node = node.parent
    while node:
        yield node
        node = node.parent


def import_fixed_page(project, name, ro_path, en_path):
    if model.content_path(project).exists():
        print("Already connected:", project)
        return
    paths = {"ro": ro_path, "en": en_path}
    sources = {language: model.read_file(model.ROOT / path) for language, path in paths.items()}
    trees = {language: Tree(source) for language, source in sources.items()}
    blocks = {language: fixed_roots(tree, project) for language, tree in trees.items()}
    if not blocks["ro"] or len(blocks["ro"]) != len(blocks["en"]):
        raise ValueError("The page groups differ for " + project)
    catalog = model.load_catalog()
    sections, recipes = [], {"ro": [], "en": []}
    labels = {"home-hero": "Hero", "home-intro": "Introduction", "home-social-proof": "Client logos", "home-featured-projects": "Featured projects", "home-footer": "Footer", "resume-hero": "Profile introduction", "resume-section--fulltime": "Full-time experience", "resume-section--contract": "Contract experience", "resume-section--writing": "Writing", "all-work-hero": "Page introduction", "industries": "Industries", "playground-hero": "Page introduction", "playground-webgl-item--copy": "Gallery copy"}
    for index, block in enumerate(blocks["ro"]):
        identifier = "hero" if index == 0 else "section-" + str(index)
        template = "page-" + project + "-" + identifier
        collected, replacements = {}, {"ro": [], "en": []}
        for language in paths:
            current = blocks[language][index]
            text_counts = {}
            targets = []
            for node, start, end in trees[language].texts:
                if not inside(node, current) or not normalized(sources[language][start:end]) or node.tag not in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "span", "a", "strong", "em", "li", "button", "label", "figcaption", "blockquote"}:
                    continue
                signature = node_signature(node, current)
                count = text_counts.get(signature, 0)
                text_counts[signature] = count + 1
                key = "text-" + hashlib.sha1((signature + "/" + str(count)).encode()).hexdigest()[:12]
                tag_label = "Heading" if node.tag.startswith("h") else "Link label" if node.tag == "a" else "Description" if node.tag == "p" else next((item.strip("_").replace("-", " ").capitalize() for item in node.classes if item.startswith("_")), "Text")
                targets.append((key, tag_label, "text", start, end, normalized(sources[language][start:end]), bool(node.children)))
            for node in trees[language].nodes:
                if not inside(node, current): continue
                for attribute in (["src", "alt"] if node.tag == "img" else ["src"] if node.tag in {"video", "source"} else ["href"] if node.tag == "a" else []):
                    if attribute not in node.attrs or not node.attrs[attribute] and attribute != "alt": continue
                    raw = node.attrs[attribute]
                    if attribute == "src" and not local_url(raw, paths[language]).startswith("/media/"): continue
                    signature = node_signature(node, current) + "/" + attribute
                    kind = "link" if attribute == "href" else "alt" if attribute == "alt" else "image" if node.tag == "img" else "video"
                    key = kind + "-" + hashlib.sha1(signature.encode()).hexdigest()[:12]
                    tag = sources[language][node.start:node.open_end]
                    match = re.search(r'\b' + attribute + r'="([^"]*)"', tag)
                    if match:
                        label = "Link address" if kind == "link" else "Alternative text" if kind == "alt" else kind.capitalize()
                        value = local_url(raw, paths[language]) if attribute in {"src", "href"} else raw
                        targets.append((key, label, kind, node.start + match.start(1), node.start + match.end(1), value, False))
            for key, label, kind, start, end, value, inline_span in sorted(targets, key=lambda target: target[3]):
                entry = collected.setdefault(key, {"definition": {"key": key, "label": label, "kind": kind, "defaults": {"ro": "", "en": ""}, "originals": {}, "languages": [], "boundaries": {}, "inline_span": inline_span}, "values": {"ro": "", "en": ""}})
                raw = sources[language][start:end]
                entry["definition"]["originals"][language] = {"value": value, "source": raw}
                entry["definition"]["languages"].append(language)
                if kind == "text":
                    entry["definition"]["boundaries"][language] = {"prefix": re.match(r"\s*", raw).group(0), "suffix": re.search(r"\s*$", raw).group(0)}
                entry["values"][language] = value
                replacements[language].append((start - current.start, end - current.start, "{{" + key + "}}"))
        definitions = [entry["definition"] for entry in collected.values()]
        fields = [{"id": identifier + "." + key, "label": entry["definition"]["label"], "kind": entry["definition"]["kind"], "values": entry["values"], "languages": entry["definition"]["languages"]} for key, entry in collected.items()]
        files = {}
        for language in paths:
            current = blocks[language][index]
            fragment = sources[language][current.start:current.end]
            files[language] = "sections/" + template + "." + language + ".html"
            write(model.TEMPLATES / files[language], edit_source(fragment, replacements[language]))
            recipes[language].append((current.start, current.end, "{{section." + identifier + "}}"))
        label = next((labels[item] for item in block.classes if item in labels), "Project card " + str(index) if "_item" in block.classes else "Section " + str(index + 1))
        catalog[template] = {"label": name + " / " + label, "group": "Page layouts", "layout": block.attrs.get("class", "page-section"), "file": files["ro"], "files": files, "grid": False, "hidden": True, "fields": definitions}
        sections.append({"id": identifier, "label": label, "layout": catalog[template]["layout"], "fields": fields, "template": template})
    document = {"schema_version": 2, "project": project, "name": name, "kind": "page", "outputs": paths, "shells": {}, "body_scaffolds": {}, "seo": {}, "sections": sections}
    for language, source in sources.items():
        start, end = blocks[language][0].start, blocks[language][-1].end
        recipe = edit_source(source[start:end], [(left - start, right - start, value) for left, right, value in recipes[language]])
        document["body_scaffolds"][language] = "pages/" + project + ".body." + language + ".html"
        write(model.TEMPLATES / document["body_scaffolds"][language], recipe)
        shell, settings = head_shell(source[:start] + "{{case_study}}" + source[end:])
        document["shells"][language] = "pages/" + project + "." + language + ".html"
        document["seo"][language] = settings
        write(model.TEMPLATES / document["shells"][language], shell)
    json_write(model.TEMPLATES / "catalog.json", catalog)
    json_write(model.content_path(project), document)
    for language in paths:
        generated = model.render(document, language)
        if generated.split("<body", 1)[1] != sources[language].split("<body", 1)[1]:
            raise ValueError("The imported body changed for " + project + " / " + language)
    print("Connected:", name, "/", sum(len(section["fields"]) for section in sections), "fields")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-studies", action="store_true")
    parser.add_argument("--pages", action="store_true")
    args = parser.parse_args()
    if args.case_studies:
        for slug, name in [("suvoda", "Suvoda"), ("elifinty", "Elifinty / EliHub"), ("benefit", "Edenred / Benefit"), ("ibm-comprehend", "IBM / Comprehend"), ("sanopass", "Medlife / SanoPass")]:
            import_case_study(slug, name)
    if args.pages:
        for project, name, ro_path, en_path in [("home", "Homepage", "index.html", "en/index.html"), ("resume", "CV / Resume", "resume/index.html", "en/resume/index.html"), ("work", "Projects", "work/all/index.html", "en/work/all/index.html"), ("playground", "Playground", "playground/index.html", "en/playground/index.html")]:
            import_fixed_page(project, name, ro_path, en_path)
