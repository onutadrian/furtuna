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


def load_document():
    return json.loads(CONTENT.read_text(encoding="utf-8"))


def fields(document):
    return [field for section in document["sections"] for field in section["fields"]]


def load_catalog():
    return json.loads((TEMPLATES / "catalog.json").read_text(encoding="utf-8"))


def revision():
    digest = hashlib.sha256()
    paths = [CONTENT, *sorted(path for path in TEMPLATES.rglob("*") if path.suffix in {".html", ".json"}), *(ROOT / path for path in OUTPUTS.values())]
    for path in paths:
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(path.read_bytes())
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


def apply_edits(document, edits, allow_incomplete=False):
    if not isinstance(edits, dict) or set(edits) not in ({"fields", "seo"}, {"fields", "seo", "sections"}):
        raise ContentError("The editing request is incomplete. Reload the editor and try again.")
    result = copy.deepcopy(document)
    catalog = load_catalog()
    structure = edits.get("sections", [{"id": section["id"], "template": section["template"], "label": section["label"]} for section in document["sections"]])
    if not isinstance(structure, list) or not 1 <= len(structure) <= 80:
        raise ContentError("Keep the project overview and up to 79 content sections.")
    result["sections"] = []
    seen = set()
    for index, section in enumerate(structure):
        if not isinstance(section, dict) or set(section) != {"id", "template", "label"}:
            raise ContentError("Section settings are incomplete.")
        identifier, template = section["id"], section["template"]
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", identifier) or identifier in seen:
            raise ContentError("Each section needs its own valid identifier.")
        if not isinstance(template, str) or template not in catalog:
            raise ContentError("Choose a section type from the existing layout library.")
        if (index == 0) != (identifier == "hero") or (index == 0) != (template == "original-hero"):
            raise ContentError("The project overview must remain first and cannot change its layout.")
        seen.add(identifier)
        definition = catalog[template]
        canonical_fields = [{"id": identifier + "." + field["key"], "label": field["label"], "kind": field["kind"], "values": {"ro": "", "en": ""}} for field in definition["fields"]]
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
                text_value(value, label, required=definition.get("required", False) and not allow_incomplete)
                if field["kind"] in {"image", "video"} and (value or not allow_incomplete):
                    media_path(value, field["kind"])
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


def render(document, language, preview=False):
    if language not in OUTPUTS:
        raise ContentError("Choose Romanian or English.")
    document = apply_edits(document, editable_values(document), allow_incomplete=preview)
    catalog = load_catalog()
    output, grid_sections = [], []

    def flush_grid():
        if grid_sections:
            output.append('        <div class="full-width-grid">\n' + "\n\n".join(grid_sections) + '\n        </div>')
            grid_sections.clear()

    for section in document["sections"]:
        definition = catalog[section["template"]]
        values = {"asset.compare-icon": os.path.relpath(ROOT / "media/compare-icon.svg", (ROOT / OUTPUTS[language]).parent)}
        fragment = (TEMPLATES / definition["file"]).read_text(encoding="utf-8").rstrip()
        for field in section["fields"]:
            key = field["id"][len(section["id"]) + 1:]
            value = field["values"][language]
            if preview and field["kind"] == "text":
                fragment = re.sub(
                    r'(<(?:p|h1)\b[^>]*)(>\s*\{\{' + re.escape(key) + r'\}\})',
                    lambda match: match.group(1) + ' data-editor-field="' + field["id"] + '"' + match.group(2), fragment,
                )
            if field["kind"] in {"image", "video"}:
                if not value and preview:
                    pattern = r'<(?:img|video)\b[^>]*src="\{\{' + re.escape(key) + r'\}\}"[^>]*>(?:</video>)?'
                    placeholder = '<div class="editor-media-placeholder"><img class="editor-placeholder-proxy" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==" alt=""><span>Choose ' + field["kind"] + ' in the editor</span></div>'
                    fragment = re.sub(pattern, placeholder, fragment)
                else:
                    value = os.path.relpath(ROOT / value.lstrip("/"), (ROOT / OUTPUTS[language]).parent)
            values[key] = html.escape(value, quote=field["kind"] != "text")
        fragment = substitute(fragment, values)
        if preview:
            fragment = fragment.replace('<div ', '<div data-editor-section="' + section["id"] + '" ', 1)
        if definition["grid"]:
            grid_sections.append(fragment)
        else:
            flush_grid()
            output.append(fragment)
    flush_grid()
    body = "\n\n".join(output) + "\n\n"
    settings = document["seo"][language]
    shell_values = {
        "case_study": body,
        "seo.title": html.escape(settings["title"], quote=True),
        "seo.description": html.escape(settings["description"], quote=True),
        "seo.image": html.escape("https://furtuna.ro" + settings["image"], quote=True),
    }
    return substitute((TEMPLATES / ("agricover." + language + ".html")).read_text(encoding="utf-8"), shell_values)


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
    if expected_revision != revision():
        raise ConflictError("Files changed outside this editor. Reload to avoid overwriting newer changes.")
    # Validate and render both languages before touching any of the published files.
    outputs = {ROOT / path: render(document, language).encode("utf-8") for language, path in OUTPUTS.items()}
    outputs[CONTENT] = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup = ROOT / "tools" / "editor" / ".local" / "history" / timestamp
    originals = {path: path.read_bytes() for path in outputs}
    for path, data in originals.items():
        atomic_write(backup / path.relative_to(ROOT), data)
    try:
        for path, data in outputs.items():
            atomic_write(path, data)
    except OSError:
        for path, data in originals.items():
            atomic_write(path, data)
        raise
    return revision()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Validate the editor content and generated case-study pages.")
    parser.add_argument("--check", action="store_true", help="Check generated pages without writing anything.")
    arguments = parser.parse_args()
    document = load_document()
    changed = [str(path) for language, path in OUTPUTS.items() if (ROOT / path).read_text(encoding="utf-8") != render(document, language)]
    if arguments.check:
        if changed:
            parser.exit(1, "Generated pages differ: " + ", ".join(changed) + "\n")
        print("Both Agricover pages match their content and shared layout.")
    else:
        for language, path in OUTPUTS.items():
            atomic_write(ROOT / path, render(document, language).encode("utf-8"))
        print("Generated both Agricover pages. Nothing has been committed or published.")
