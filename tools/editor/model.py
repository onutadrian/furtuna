"""Content validation and static generation for the local portfolio editor."""

import copy
import hashlib
import html
import json
import os
from pathlib import Path
import re
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlsplit

from seo import ORIGIN, enrich_head, route_paths, sitemap_xml


ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT / "content" / "agricover.json"
TEMPLATES = ROOT / "content" / "templates"
OUTPUTS = {"ro": Path("work/agricover/index.html"), "en": Path("en/work/agricover/index.html")}
SLOT = re.compile(r"\{\{([a-z0-9_.-]+)\}\}")
IMAGE_EXTENSIONS = {".webp", ".jpg", ".jpeg", ".png", ".svg", ".avif"}
VIDEO_EXTENSIONS = {".webm", ".mp4"}


class ContentError(ValueError):
    pass


class ConflictError(ContentError):
    pass


def read_file(path):
    return path.read_bytes().decode("utf-8")


def content_path(project="agricover"):
    if not isinstance(project, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", project):
        raise ContentError("Choose a valid page from the project list.")
    return CONTENT if project == "agricover" else ROOT / "content" / "pages" / (project + ".json")


def load_document(project="agricover"):
    path = content_path(project)
    if not path.is_file():
        raise ContentError("This page is not connected to the editor.")
    return json.loads(path.read_text(encoding="utf-8"))


def output_paths(document):
    return {language: Path(path) for language, path in document.get("outputs", OUTPUTS).items()}


def render_sitemap(overrides=None):
    published = {item["id"]: load_document(item["id"]) for item in list_documents() if not item["draft"]}
    published.update(overrides or {})
    return sitemap_xml(route_paths(output_paths(document)) for document in published.values() if not document.get("virtual"))


def list_documents():
    documents = [load_document()] if CONTENT.is_file() else []
    documents.extend(json.loads(path.read_text(encoding="utf-8")) for path in sorted((ROOT / "content" / "pages").glob("*.json")))
    return [{"id": item["project"], "name": item["name"], "kind": item.get("kind", "case-study"), "draft": not all((ROOT / path).exists() for path in output_paths(item).values())} for item in documents]


def fields(document):
    return [field for section in document["sections"] for field in section["fields"]]


def load_catalog():
    return json.loads((TEMPLATES / "catalog.json").read_text(encoding="utf-8"))


def revision(project="agricover"):
    digest = hashlib.sha256()
    document = load_document(project)
    paths = [content_path(project), *sorted(path for path in TEMPLATES.rglob("*") if path.suffix in {".html", ".json"}), *(ROOT / path for path in output_paths(document).values()), *(ROOT / path for path in document.get("dependencies", []))]
    for path in paths:
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(path.read_bytes() if path.is_file() else b"missing-output")
    return digest.hexdigest()


def media_path(value, kind):
    if not isinstance(value, str) or not value.startswith("/media/"):
        raise ContentError("Choose a file from this project's media folder.")
    if any(character in value for character in ("?", "#", "\\", "\x00")):
        raise ContentError("Media paths cannot contain queries or special path characters.")
    path = (ROOT / value.lstrip("/")).resolve()
    if not path.is_relative_to((ROOT / "media").resolve()) or not path.is_file():
        raise ContentError("The selected media file does not exist in the media folder.")
    extensions = IMAGE_EXTENSIONS if kind == "image" else VIDEO_EXTENSIONS
    if path.suffix.lower() not in extensions:
        raise ContentError("Choose an image file." if kind == "image" else "Choose a WebM or MP4 video.")
    return value


def text_value(value, label, limit=20000, required=False):
    if not isinstance(value, str) or len(value) > limit:
        raise ContentError("{} must be text under {} characters.".format(label, limit))
    if any(ord(character) < 32 and character not in "\n\t\r" for character in value):
        raise ContentError("{} contains an unsupported character.".format(label))
    if required and not value.strip():
        raise ContentError("{} cannot be empty.".format(label))
    return value


def link_value(value):
    parts = urlsplit(value)
    if value.startswith("//") or parts.scheme not in {"", "https", "http", "mailto", "tel"} or any(character in value for character in ("\x00", "\\", "\n", "\r")):
        raise ContentError("Use a local page address, a web link, or an email/phone link.")
    if not parts.scheme and not value.startswith(("/", "#")):
        raise ContentError("Local page links should start with / or #.")
    return value


def apply_edits(document, edits, allow_incomplete=False):
    if not isinstance(edits, dict) or set(edits) not in ({"fields", "seo"}, {"fields", "seo", "sections"}):
        raise ContentError("The editing request is incomplete. Reload the editor and try again.")
    result = copy.deepcopy(document)
    catalog = load_catalog()
    fixed = document.get("kind", "case-study") != "case-study"
    structure = edits.get("sections", [{"id": section["id"], "template": section["template"], "label": section["label"]} for section in document["sections"]])
    if not isinstance(structure, list) or not 1 <= len(structure) <= 80:
        raise ContentError("Keep the project overview and up to 79 content sections.")
    result["sections"] = []
    if fixed and [(item.get("id"), item.get("template")) for item in structure if isinstance(item, dict)] != [(item["id"], item["template"]) for item in document["sections"]]:
        raise ContentError("This page uses a protected layout. Its content is editable; its sections cannot be changed here.")
    seen = set()
    for index, section in enumerate(structure):
        if not isinstance(section, dict) or set(section) != {"id", "template", "label"}:
            raise ContentError("Section settings are incomplete.")
        identifier, template = section["id"], section["template"]
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", identifier) or identifier in seen:
            raise ContentError("Each section needs its own valid identifier.")
        if not isinstance(template, str) or template not in catalog:
            raise ContentError("Choose a section type from the existing layout library.")
        if not fixed and ((index == 0) != (identifier == "hero") or (index == 0) != (catalog[template]["layout"] == "project-hero")):
            raise ContentError("The project overview must remain first and cannot change its layout.")
        seen.add(identifier)
        definition = catalog[template]
        canonical_fields = [{"id": identifier + "." + field["key"], "label": field["label"], "kind": field["kind"], "values": {"ro": "", "en": ""}, **({"languages": field["languages"]} if "languages" in field else {})} for field in definition["fields"]]
        result["sections"].append({
            "id": identifier, "label": text_value(section["label"], "Section name", 100, required=True),
            "layout": definition["layout"], "fields": canonical_fields, "template": template,
        })
    expected = {field["id"] for field in fields(result)}
    if not isinstance(edits["fields"], dict) or set(edits["fields"]) != expected:
        raise ContentError("The section fields have changed. Reload before saving.")
    for section in result["sections"]:
        for field, definition in zip(section["fields"], catalog[section["template"]]["fields"]):
            values = edits["fields"][field["id"]]
            if not isinstance(values, dict) or set(values) != {"ro", "en"}:
                raise ContentError("Every field needs both a Romanian and an English value.")
            for language, value in values.items():
                label = section["label"] + " / " + field["label"] + " (" + language.upper() + ")"
                if language not in definition.get("languages", ("ro", "en")):
                    if value:
                        raise ContentError(label + " is not used in this language's layout.")
                    continue
                text_value(value, label, required=definition.get("required", False) and not allow_incomplete)
                if field["kind"] in {"image", "video"} and (value or not allow_incomplete):
                    media_path(value, field["kind"])
                if field["kind"] == "link" and value:
                    link_value(value)
                field["values"][language] = value
    if not isinstance(edits["seo"], dict) or set(edits["seo"]) != {"ro", "en"}:
        raise ContentError("Search settings need both languages.")
    for language in ("ro", "en"):
        settings = edits["seo"][language]
        if not isinstance(settings, dict) or set(settings) != {"title", "description", "image"}:
            raise ContentError("Search settings are incomplete.")
        result["seo"][language] = {
            "title": text_value(settings["title"], "Page title", 200, required=True),
            "description": text_value(settings["description"], "Search description", 1000, required=True),
            "image": media_path(settings["image"], "image"),
        }
    return result


def editable_values(document):
    return {
        "fields": {field["id"]: field["values"] for field in fields(document)}, "seo": document["seo"],
        "sections": [{"id": section["id"], "template": section["template"], "label": section["label"]} for section in document["sections"]],
    }


def substitute(template, values):
    def replace(match):
        key = match.group(1)
        if key not in values:
            raise ContentError("The layout is missing a value for {}.".format(key))
        return values[key]
    return SLOT.sub(replace, template)


def render(document, language, preview=False, related=None):
    if language not in OUTPUTS:
        raise ContentError("Choose Romanian or English.")
    document = apply_edits(document, editable_values(document), allow_incomplete=preview)
    catalog = load_catalog()
    outputs = output_paths(document)
    output, grid_sections = [], []
    fragments = {}

    def flush_grid():
        if grid_sections:
            output.append('        <div class="full-width-grid">\n' + "\n\n".join(grid_sections) + '\n        </div>')
            grid_sections.clear()

    for section in document["sections"]:
        definition = catalog[section["template"]]
        values = {"asset.compare-icon": os.path.relpath(ROOT / "media/compare-icon.svg", (ROOT / outputs[language]).parent)}
        fragment = read_file(TEMPLATES / definition.get("files", {}).get(language, definition["file"])).rstrip()
        for field, field_definition in zip(section["fields"], definition["fields"]):
            key = field["id"][len(section["id"]) + 1:]
            value = field["values"][language]
            if preview and field["kind"] == "text" and not field_definition.get("inline_span"):
                fragment = re.sub(
                    r'(<(?:p|h[1-6]|span|div|a|button|strong|em|li)\b[^>]*)(>\s*\{\{' + re.escape(key) + r'\}\})',
                    lambda match: match.group(1) + ' data-editor-field="' + field["id"] + '"' + match.group(2), fragment,
                )
            if field["kind"] in {"image", "video"}:
                if not value and preview:
                    pattern = r'<(?:img|video)\b[^>]*src="\{\{' + re.escape(key) + r'\}\}"[^>]*>(?:</video>)?'
                    placeholder = '<div class="editor-media-placeholder"><img class="editor-placeholder-proxy" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==" alt=""><span>Choose ' + field["kind"] + ' in the editor</span></div>'
                    fragment = re.sub(pattern, placeholder, fragment)
                else:
                    value = os.path.relpath(ROOT / value.lstrip("/"), (ROOT / outputs[language]).parent)
            if field["kind"] == "link" and value.startswith("/"):
                parts = urlsplit(value)
                value = os.path.relpath(ROOT / parts.path.lstrip("/"), (ROOT / outputs[language]).parent) + ("/" if parts.path.endswith("/") and not parts.path.endswith("index.html") else "") + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")
            values[key] = html.escape(value, quote=field["kind"] != "text")
            original = field_definition.get("originals", {}).get(language)
            if original and field["values"][language] == original["value"]:
                values[key] = original["source"]
            elif field["kind"] == "text" and field_definition.get("line_breaks"):
                values[key] = values[key].replace("\n", "<br>")
            if field["kind"] == "text" and not (original and field["values"][language] == original["value"]):
                boundary = field_definition.get("boundaries", {}).get(language, {})
                values[key] = boundary.get("prefix", "") + values[key] + boundary.get("suffix", "")
            if preview and field["kind"] == "text" and field_definition.get("inline_span"):
                values[key] = '<span data-editor-field="' + field["id"] + '">' + values[key] + '</span>'
        fragment = substitute(fragment, values)
        if preview:
            fragment = re.sub(r'<(div|section|article|main|footer)\b', lambda match: match.group(0) + ' data-editor-section="' + section["id"] + '"', fragment, count=1)
        fragments["section." + section["id"]] = fragment
        if definition["grid"]:
            grid_sections.append(fragment)
        else:
            flush_grid()
            output.append(fragment)
    flush_grid()
    body = "\n\n".join(output) + "\n\n"
    if document["project"] == "playground" and (ROOT / "content/playground-source.json").exists():
        from playground_content import gallery_values
        fragments.update(gallery_values(language, related))
    if document["project"] == "work":
        fragments["generated_cases"] = generated_case_cards(language, related)
    original_structure = [(item["id"], item["template"]) for item in document.get("original_structure", [])]
    if document.get("body_scaffolds") and (fixed_layout(document) or original_structure == [(item["id"], item["template"]) for item in document["sections"]]):
        body = substitute(read_file(TEMPLATES / document["body_scaffolds"][language]), fragments)
    settings = document["seo"][language]
    paths = route_paths(outputs)
    shell_values = {
        "case_study": body,
        "seo.title": html.escape(settings["title"], quote=True),
        "seo.description": html.escape(settings["description"], quote=True),
        "seo.image": html.escape(ORIGIN + settings["image"], quote=True),
        "seo.ro_path": html.escape(paths["ro"], quote=True),
        "seo.en_path": html.escape(paths["en"], quote=True),
    }
    shell = document.get("shells", {}).get(language, "agricover." + language + ".html")
    page = substitute(read_file(TEMPLATES / shell), shell_values)
    return enrich_head(page, document, language, paths, preview)


def fixed_layout(document):
    return document.get("kind", "case-study") != "case-study"


def generated_case_cards(language, overrides=None):
    cards = []
    overrides = overrides or {}
    for item in list_documents():
        if item["kind"] != "case-study":
            continue
        document = overrides.get(item["id"]) or load_document(item["id"])
        if not document.get("new_case") or item["draft"] and item["id"] not in overrides:
            continue
        try:
            document = apply_edits(document, editable_values(document))
        except ContentError:
            continue
        values = {field["id"]: field["values"][language] for field in fields(document)}
        title = html.escape(values["hero.text-1"])
        client = html.escape(values["hero.text-5"])
        description = html.escape(values["hero.card-description"])
        source = html.escape(values["hero.video-1-src"], quote=True)
        href = "/" + output_paths(document)[language].parent.as_posix() + "/"
        cards.append('\n                    <div class="_item"><a href="' + href + '"><div class="_visual"><video start-time="0" loop muted src="' + source + '"></video></div><div class="_meta"><div class="_heading-group"><div class="_client">' + client + '</div><div class="_title">' + title + '</div></div><div class="_description">' + description + '</div></div></a></div>\n')
    return "".join(cards)


def create_case_study(slug, name):
    path = content_path(slug)
    text_value(name, "Project name", 100, required=True)
    if slug in {"agricover", "all", "home", "resume", "work", "playground", "capabilities", "detail"}:
        raise ContentError("That address is reserved. Choose another project address.")
    outputs = {"ro": "work/" + slug + "/index.html", "en": "en/work/" + slug + "/index.html"}
    if path.exists() or any((ROOT / route).parent.exists() for route in outputs.values()):
        raise ConflictError("A page already uses that address. Choose another one.")
    catalog = load_catalog()
    template = "new-case-hero"
    if template not in catalog:
        definition = copy.deepcopy(catalog["original-hero"])
        definition["label"] = "New case study overview"
        definition["fields"].append({"key": "card-description", "label": "Work card description", "kind": "text", "defaults": {"ro": "", "en": ""}, "required": True})
        for field in definition["fields"]:
            if field["key"] in {"text-1", "text-5"}:
                field["required"] = True
        catalog[template] = definition
        atomic_write(TEMPLATES / "catalog.json", (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    defaults = {
        "text-1": {"ro": name.strip(), "en": name.strip()},
        "text-2": {"ro": "Tip", "en": "Type"}, "text-4": {"ro": "Client", "en": "Client"},
        "text-6": {"ro": "Stadiu", "en": "Stage"}, "text-8": {"ro": "Servicii", "en": "Services"},
        "text-10": {"ro": "An", "en": "Year"}, "text-11": {"ro": str(datetime.now(timezone.utc).year), "en": str(datetime.now(timezone.utc).year)},
    }
    hero = {"id": "hero", "label": "Project overview", "layout": "project-hero", "template": template,
            "fields": [{"id": "hero." + field["key"], "label": field["label"], "kind": field["kind"], "values": defaults.get(field["key"], copy.deepcopy(field["defaults"]))} for field in catalog[template]["fields"]]}
    document = {"schema_version": 2, "project": slug, "name": name.strip(), "kind": "case-study", "new_case": True, "dependencies": ["content/pages/work.json", "work/all/index.html", "en/work/all/index.html"], "outputs": outputs, "shells": {}, "seo": {}, "sections": [hero]}
    created = []
    try:
        for language in ("ro", "en"):
            shell_path = TEMPLATES / ("pages/" + slug + "." + language + ".html")
            if shell_path.exists():
                raise ConflictError("A template already uses that address.")
            source = (TEMPLATES / ("agricover." + language + ".html")).read_text(encoding="utf-8")
            source = source.replace("/work/agricover/", "/work/" + slug + "/")
            atomic_write(shell_path, source.encode("utf-8"))
            created.append(shell_path)
            document["shells"][language] = shell_path.relative_to(TEMPLATES).as_posix()
            document["seo"][language] = {"title": "FURTUNA - " + name.strip(), "description": ("Studiu de caz: " if language == "ro" else "Case study: ") + name.strip() + ".", "image": "/media/og-image.webp"}
        atomic_write(path, (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except Exception:
        for created_path in created:
            created_path.unlink()
        raise
    return document


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    descriptor, temporary = tempfile.mkstemp(prefix=".editor-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, previous_mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_document(document, expected_revision):
    project = document["project"]
    if expected_revision != revision(project):
        raise ConflictError("Files changed outside this editor. Reload to avoid overwriting newer changes.")
    # Validate and render both languages before touching any of the published files.
    document = apply_edits(document, editable_values(document))
    outputs = {} if document.get("virtual") else {ROOT / path: render(document, language).encode("utf-8") for language, path in output_paths(document).items()}
    related = {project: document}
    if document.get("new_case") and content_path("work").exists():
        work = load_document("work")
        outputs.update({ROOT / path: render(work, language, related=related).encode("utf-8") for language, path in output_paths(work).items()})
    if document.get("kind") == "playground-item":
        from playground_content import generated_script
        outputs[ROOT / "scripts/script.js"] = generated_script(related).encode("utf-8")
        gallery = load_document("playground")
        outputs.update({ROOT / path: render(gallery, language, related=related).encode("utf-8") for language, path in output_paths(gallery).items()})
    sitemap = render_sitemap(related).encode("utf-8")
    sitemap_path = ROOT / "sitemap.xml"
    if not sitemap_path.is_file() or sitemap_path.read_bytes() != sitemap:
        outputs[sitemap_path] = sitemap
    outputs[content_path(project)] = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup = ROOT / "tools" / "editor" / ".local" / "history" / timestamp
    originals = {path: path.read_bytes() if path.is_file() else None for path in outputs}
    for path, data in originals.items():
        if data is not None:
            atomic_write(backup / path.relative_to(ROOT), data)
    try:
        for path, data in outputs.items():
            atomic_write(path, data)
    except OSError:
        for path, data in originals.items():
            if data is not None:
                atomic_write(path, data)
            elif path.exists():
                path.unlink()
        raise
    return revision(project)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Validate the editor content and generated case-study pages.")
    parser.add_argument("--check", action="store_true", help="Check generated pages without writing anything.")
    parser.add_argument("--project", default="agricover", help="Page identifier, or 'all'.")
    arguments = parser.parse_args()
    documents = [load_document(item["id"]) for item in list_documents() if not item["draft"] or item["kind"] == "playground-item"] if arguments.project == "all" else [load_document(arguments.project)]
    changed = [str(path) for document in documents if not document.get("virtual") for language, path in output_paths(document).items() if not (ROOT / path).is_file() or read_file(ROOT / path) != render(document, language)]
    if any(document.get("kind") == "playground-item" for document in documents) and (ROOT / "content/playground-source.json").is_file():
        from playground_content import generated_script
        if generated_script() != read_file(ROOT / "scripts/script.js"):
            changed.append("scripts/script.js")
    if arguments.project == "all":
        sitemap = render_sitemap({document["project"]: document for document in documents})
        sitemap_path = ROOT / "sitemap.xml"
        if not sitemap_path.is_file() or read_file(sitemap_path) != sitemap:
            changed.append("sitemap.xml")
    if arguments.check:
        if changed:
            parser.exit(1, "Generated pages differ: " + ", ".join(changed) + "\n")
        print("Generated pages match their content and layouts ({} documents).".format(len(documents)))
    else:
        for document in documents:
            if document.get("virtual"):
                continue
            if document.get("new_case") and not all((ROOT / path).is_file() for path in output_paths(document).values()):
                continue
            for language, path in output_paths(document).items():
                atomic_write(ROOT / path, render(document, language).encode("utf-8"))
        if arguments.project == "all" and (ROOT / "content/playground-source.json").is_file():
            from playground_content import generated_script
            atomic_write(ROOT / "scripts/script.js", generated_script().encode("utf-8"))
        if arguments.project == "all":
            atomic_write(sitemap_path, sitemap.encode("utf-8"))
        print("Generated {} documents. Nothing has been committed or published.".format(len(documents)))
