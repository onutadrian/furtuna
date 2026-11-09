"""Editor-backed prototype content, retaining the existing gallery routes and runtime."""

import ast
import html
import json
import os
from pathlib import Path
import re

import model


def source_items():
    return json.loads((model.ROOT / "content/playground-source.json").read_text(encoding="utf-8"))


def item_documents(overrides=None):
    documents = [model.load_document(item["id"]) for item in model.list_documents() if item["kind"] == "playground-item"]
    if overrides:
        documents = [overrides.get(item["project"], item) for item in documents]
    return documents


def field_values(document):
    return {field["id"].split(".", 1)[1]: field["values"] for field in model.fields(document)}


def runtime_items(overrides=None):
    items = source_items()
    for document in item_documents(overrides):
        values = field_values(document)
        item = items[document["item_slug"]]
        item.update(title=values["title"]["en"], titleRo=values["title"]["ro"], description=values["description"]["en"], descriptionRo=values["description"]["ro"], src=values["media-src"]["en"])
        if values["media-src"]["ro"] != values["media-src"]["en"]:
            item["srcRo"] = values["media-src"]["ro"]
        if "media-alt" in values:
            item["alt"] = values["media-alt"]["en"]
            if values["media-alt"]["ro"] != values["media-alt"]["en"]:
                item["altRo"] = values["media-alt"]["ro"]
    return items


def gallery_values(language, overrides=None):
    values = {}
    output = Path("playground/index.html" if language == "ro" else "en/playground/index.html")
    for document in item_documents(overrides):
        fields = field_values(document)
        prefix = "prototype." + document["item_slug"] + "."
        originals = document.get("gallery_originals", {}).get(language, {})
        data = {"src": fields["media-src"][language], "label": fields["gallery-label"][language], "alt": fields["media-alt"][language]}
        for key, value in data.items():
            if key in originals and originals[key]["value"] == value:
                values[prefix + key] = originals[key]["source"]
            elif key == "src":
                values[prefix + key] = html.escape(os.path.relpath(model.ROOT / value.lstrip("/"), (model.ROOT / output).parent), quote=True)
            else:
                values[prefix + key] = html.escape(value, quote=key != "label")
    return values


def generated_script(overrides=None):
    source = model.read_file(model.ROOT / "scripts/script.js")
    start = source.index("const playgroundItems = ")
    end = source.index("\nlet playgroundDetailTransitionItem", start)
    declaration = "const playgroundItems = window.FurtunaPlaygroundDraft || " + json.dumps(runtime_items(overrides), ensure_ascii=False, indent=4) + ";\n"
    return source[:start] + declaration + source[end:]


def import_items():
    from import_pages import Tree, head_shell, json_write, normalized, write, edit_source

    source_path = model.ROOT / "content/playground-source.json"
    if source_path.exists():
        print("Prototype content is already connected.")
        return
    script = model.read_file(model.ROOT / "scripts/script.js")
    literal = script[script.index("const playgroundItems = ") + len("const playgroundItems = "):script.index("\nlet playgroundDetailTransitionItem")].strip().removesuffix(";").strip()
    items = {}
    string = r"'(?:\\.|[^'\\])*'"
    for match in re.finditer(r"('([^']+)')\s*:\s*\{(.*?)\n\s*\}", literal, re.S):
        values = {}
        for field in re.finditer(r"([A-Za-z]+)\s*:\s*(" + string + r")", match.group(3)):
            values[field.group(1)] = ast.literal_eval(field.group(2))
        items[match.group(2)] = values
    if len(items) != 11 or any(not {"title", "titleRo", "description", "descriptionRo", "type", "src"}.issubset(item) for item in items.values()):
        raise ValueError("Unexpected prototype data; refusing a partial import.")
    catalog = model.load_catalog()
    galleries = {language: model.read_file(model.ROOT / ("playground/index.html" if language == "ro" else "en/playground/index.html")) for language in ("ro", "en")}
    gallery_trees = {language: Tree(source) for language, source in galleries.items()}
    for slug, item in items.items():
        identifier = "prototype-" + slug
        original_gallery, gallery_labels = {}, {}
        for language in ("ro", "en"):
            anchor = next(node for node in gallery_trees[language].nodes if node.attrs.get("data-playground-slug") == slug)
            image = next(node for node in gallery_trees[language].nodes if node.tag in {"img", "video"} and anchor.start < node.start < anchor.end)
            label = next(node for node in gallery_trees[language].nodes if node.tag == "span" and anchor.start < node.start < anchor.end)
            tag = galleries[language][image.start:image.open_end]
            src = re.search(r'\bsrc="([^"]*)"', tag).group(1)
            raw_label = galleries[language][label.open_end:label.close_start]
            gallery_labels[language] = normalized(raw_label)
            original_gallery[language] = {"src": {"value": item["src"], "source": src}, "label": {"value": gallery_labels[language], "source": raw_label}}
            if "alt" in image.attrs:
                raw_alt = re.search(r'\balt="([^"]*)"', tag).group(1)
                original_gallery[language]["alt"] = {"value": image.attrs["alt"], "source": raw_alt}
        definition_fields = [
            {"key": "title", "label": "Heading", "kind": "text", "required": True},
            {"key": "description", "label": "Description", "kind": "text", "required": True},
            {"key": "gallery-label", "label": "Gallery label", "kind": "text", "required": True},
            {"key": "media-src", "label": item["type"].capitalize(), "kind": item["type"], "required": True},
            {"key": "media-alt", "label": "Alternative text", "kind": "alt"},
        ]
        for field in definition_fields:
            field["defaults"] = {"ro": "", "en": ""}
        localized = {"title": {"ro": item["titleRo"], "en": item["title"]}, "description": {"ro": item["descriptionRo"], "en": item["description"]}, "gallery-label": gallery_labels, "media-src": {"ro": item["src"], "en": item["src"]}, "media-alt": {"ro": item.get("alt", ""), "en": item.get("alt", "")}}
        template = "entry-" + slug
        files, shells = {}, {}
        for language, route in (("ro", "playground/detail/index.html"), ("en", "en/playground/detail/index.html")):
            source = model.read_file(model.ROOT / route)
            tree = Tree(source)
            root = next(node for node in tree.nodes if "playground-detail-page" in node.classes)
            replacements = []
            for attribute, key in (("data-playground-detail-title", "title"), ("data-playground-detail-description", "description")):
                node = next(node for node in tree.nodes if attribute in node.attrs)
                replacements.append((node.open_end - root.start, node.close_start - root.start, "{{" + key + "}}"))
            media = next(node for node in tree.nodes if "data-playground-detail-media" in node.attrs)
            markup = '<video class="playground-detail-media" autoplay loop muted playsinline src="{{media-src}}"></video>' if item["type"] == "video" else '<img class="playground-detail-media" src="{{media-src}}" alt="{{media-alt}}">'
            replacements.append((media.open_end - root.start, media.close_start - root.start, markup))
            files[language] = "sections/" + template + "." + language + ".html"
            write(model.TEMPLATES / files[language], edit_source(source[root.start:root.end], replacements))
            shell, _ = head_shell(source[:root.start] + "{{case_study}}" + source[root.end:])
            shells[language] = "pages/" + identifier + "." + language + ".html"
            write(model.TEMPLATES / shells[language], shell)
        catalog[template] = {"label": item["title"], "layout": "playground-detail-page", "group": "Prototype content", "hidden": True, "grid": False, "file": files["ro"], "files": files, "fields": definition_fields}
        document = {"schema_version": 2, "project": identifier, "name": item["title"], "kind": "playground-item", "virtual": True, "item_slug": slug, "gallery_originals": original_gallery, "dependencies": ["scripts/script.js", "playground/index.html", "en/playground/index.html", "content/pages/playground.json"], "outputs": {"ro": "playground/detail/index.html", "en": "en/playground/detail/index.html"}, "shells": shells, "seo": {language: {"title": "FURTUNA - " + localized["title"][language], "description": localized["description"][language], "image": "/media/og-image.webp"} for language in ("ro", "en")}, "sections": [{"id": "hero", "label": "Prototype content", "layout": "playground-detail-page", "template": template, "fields": [{"id": "hero." + field["key"], "label": field["label"], "kind": field["kind"], "values": localized[field["key"]]} for field in definition_fields]}]}
        json_write(model.content_path(identifier), document)
    json_write(source_path, items)
    json_write(model.TEMPLATES / "catalog.json", catalog)
    for language in ("ro", "en"):
        page = model.load_document("playground")
        path = model.TEMPLATES / page["body_scaffolds"][language]
        source = model.read_file(path)
        tree = Tree(source)
        replacements = []
        for anchor in tree.nodes:
            slug = anchor.attrs.get("data-playground-slug")
            if slug not in items:
                continue
            image = next(node for node in tree.nodes if node.tag in {"img", "video"} and anchor.start < node.start < anchor.end)
            label = next(node for node in tree.nodes if node.tag == "span" and anchor.start < node.start < anchor.end)
            tag = source[image.start:image.open_end]
            for attribute in ["src"] + (["alt"] if "alt" in image.attrs else []):
                match = re.search(r'\b' + attribute + r'="([^"]*)"', tag)
                replacements.append((image.start + match.start(1), image.start + match.end(1), "{{prototype." + slug + "." + attribute + "}}"))
            replacements.append((label.open_end, label.close_start, "{{prototype." + slug + ".label}}"))
        write(path, edit_source(source, replacements))
    script = script.replace("const playgroundItems = {", "const playgroundItems = window.FurtunaPlaygroundDraft || {", 1)
    script = script.replace("function createPlaygroundDetailMedia(item) {", "function createPlaygroundDetailMedia(item) {\n    const isRomanian = window.location.pathname.startsWith('/playground/');\n    item = { ...item, src: isRomanian ? item.srcRo || item.src : item.src, alt: isRomanian ? item.altRo || item.alt : item.alt };", 1)
    write(model.ROOT / "scripts/script.js", script)
    print("Connected:", len(items), "prototype detail entries")


if __name__ == "__main__":
    import_items()
