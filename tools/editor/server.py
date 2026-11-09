#!/usr/bin/env python3
"""Loopback-only editing and preview. No third-party Python packages required."""

import argparse
from collections import OrderedDict
import hmac
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser

from model import (
    CONTENT, ROOT, OUTPUTS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS,
    ConflictError, ContentError, apply_edits, load_catalog, load_document, render, revision, save_document,
    list_documents, output_paths, create_case_study,
)

UI = Path(__file__).resolve().parent / "ui"
PUBLIC_DIRECTORIES = {"media", "styles", "scripts", "vendor", "work", "en", "resume", "playground"}
PUBLIC_EXTENSIONS = {".html", ".css", ".js", ".mjs", ".woff", ".woff2", ".ttf", ".ico", *IMAGE_EXTENSIONS, *VIDEO_EXTENSIONS}
MAX_BODY = 512 * 1024


def preview_html(document, language):
    page = render(document, language, preview=True)
    # Preview drafts must not send analytics events or Hotjar recordings.
    page = re.sub(r"<script\b[^>]*>.*?</script>", lambda match: "" if any(
        marker in match.group(0) for marker in ("googletagmanager.com", "gtag(", "h._hjSettings")
    ) else match.group(0), page, flags=re.S)
    configuration = json.dumps({
        "composable": document.get("kind", "case-study") == "case-study",
        "language": language,
        "texts": {field["id"]: {"value": field["values"][language], "label": field["label"]} for section in document["sections"] for field in section["fields"] if field["kind"] == "text"},
        "sections": [{"id": section["id"], "template": section["template"], "label": section["label"]} for section in document["sections"]],
        "layouts": [{"id": key, "label": item["label"]} for key, item in load_catalog().items() if not item["hidden"]],
    }, ensure_ascii=False).replace("<", "\\u003c")
    preview_script = '<link rel="stylesheet" href="/__editor/preview.css">\n<script id="editor-preview-data" type="application/json">' + configuration + '</script>\n<script src="/__editor/preview.js" defer></script>\n'
    if document.get("kind") == "playground-item":
        from playground_content import runtime_items
        data = json.dumps(runtime_items({document["project"]: document}), ensure_ascii=False).replace("<", "\\u003c")
        preview_script = '<script>window.FurtunaPlaygroundDraft=' + data + ';</script>\n' + preview_script
    return page.replace("</head>", preview_script + "</head>")


class EditorServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.drafts = OrderedDict()
        super().__init__(address, EditorHandler)

    @property
    def origins(self):
        return {"http://127.0.0.1:" + str(self.server_port), "http://localhost:" + str(self.server_port)}


class EditorHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        self._remaining_bytes = None
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        super().end_headers()

    def valid_host(self):
        return "http://" + self.headers.get("Host", "") in self.server.origins

    def send_bytes(self, data, content_type, status=HTTPStatus.OK):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, payload, status=HTTPStatus.OK):
        self.send_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def do_GET(self):
        if not self.valid_host():
            self.send_error(HTTPStatus.FORBIDDEN, "Only local editor addresses are allowed.")
            return
        parts = urlsplit(self.path)
        if parts.path == "/__editor/api/project":
            with self.server.lock:
                try:
                    project = parse_qs(parts.query).get("project", ["agricover"])[0]
                    self.send_json({"document": load_document(project), "revision": revision(project), "token": self.server.token, "catalog": load_catalog(), "pages": list_documents()})
                except ContentError as error:
                    self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            return
        if parts.path == "/__editor/api/media":
            kind = parse_qs(parts.query).get("kind", ["image"])[0]
            extensions = VIDEO_EXTENSIONS if kind == "video" else IMAGE_EXTENSIONS
            items = []
            for path in sorted((ROOT / "media").rglob("*")):
                if path.suffix.lower() in extensions and path.is_file() and path.resolve().is_relative_to((ROOT / "media").resolve()):
                    items.append({"path": "/" + path.relative_to(ROOT).as_posix(), "name": path.name, "bytes": path.stat().st_size})
            self.send_json({"items": items})
            return
        try:
            super().do_GET()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self):
        if not self.valid_host():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        super().do_HEAD()

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") not in self.server.origins:
            self.send_error(HTTPStatus.FORBIDDEN, "Editing is only allowed from this local editor.")
            return
        if not hmac.compare_digest(self.headers.get("X-Editor-Token", ""), self.server.token):
            self.send_error(HTTPStatus.FORBIDDEN, "Reload the editor before saving.")
            return
        route = urlsplit(self.path).path
        if route not in {"/__editor/api/preview", "/__editor/api/save", "/__editor/api/create"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY or self.headers.get_content_type() != "application/json":
                raise ContentError("Send a JSON editing request smaller than 512 KB.")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ContentError("The editing request must be an object.")
            with self.server.lock:
                if route.endswith("/create"):
                    document = create_case_study(request.get("slug"), request.get("name"))
                    self.send_json({"project": document["project"]}, HTTPStatus.CREATED)
                    return
                project = request.get("project", "agricover")
                if request.get("revision") != revision(project):
                    raise ConflictError("Files changed outside this editor. Reload to avoid overwriting newer changes.")
                document = apply_edits(load_document(project), request.get("edits"), allow_incomplete=route.endswith("/preview"))
                if route.endswith("/save"):
                    current_revision = save_document(document, request.get("revision"))
                    self.send_json({"document": document, "revision": current_revision})
                else:
                    language = request.get("language", "ro")
                    if language not in OUTPUTS:
                        raise ContentError("Choose Romanian or English.")
                    draft = secrets.token_urlsafe(16)
                    output = output_paths(document)[language]
                    self.server.drafts[draft] = (output, preview_html(document, language))
                    while len(self.server.drafts) > 32:
                        self.server.drafts.popitem(last=False)
                    url = "/" + ("" if output.parent == Path(".") else output.parent.as_posix() + "/")
                    if not (ROOT / output).parent.is_dir():
                        url = "/" + output.as_posix()
                    url += "?editor-preview=" + draft
                    if document.get("item_slug"):
                        url += "&item=" + document["item_slug"]
                    self.send_json({"url": url})
        except ConflictError as error:
            self.send_json({"error": str(error)}, HTTPStatus.CONFLICT)
        except (ContentError, ValueError, TypeError, UnicodeError) as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except OSError:
            self.send_json({"error": "The files could not be saved. Your changes are still in the editor."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def translate_path(self, path):
        pathname = unquote(urlsplit(path).path)
        if pathname in {"/__editor", "/__editor/"}:
            return str(UI / "index.html")
        if pathname in {"/__editor/editor.js", "/__editor/editor.css", "/__editor/preview.js", "/__editor/preview.css"}:
            return str(UI / pathname.rsplit("/", 1)[-1])
        return super().translate_path(path)

    def send_head(self):
        pathname = unquote(urlsplit(self.path).path)
        if pathname.startswith("/__editor"):
            if pathname not in {"/__editor", "/__editor/", "/__editor/editor.js", "/__editor/editor.css", "/__editor/preview.js", "/__editor/preview.css"}:
                self.send_error(HTTPStatus.NOT_FOUND)
                return None
        else:
            path = (ROOT / pathname.lstrip("/")).resolve()
            if not path.is_relative_to(ROOT) or any(part.startswith(".") for part in Path(pathname).parts):
                self.send_error(HTTPStatus.NOT_FOUND)
                return None
            relative = path.relative_to(ROOT)
            if relative.parts and relative.parts[0] not in PUBLIC_DIRECTORIES and relative.as_posix() != "index.html":
                self.send_error(HTTPStatus.NOT_FOUND)
                return None
            if path.is_dir() or pathname.endswith("/"):
                path = path / "index.html"
            draft = parse_qs(urlsplit(self.path).query).get("editor-preview", [None])[0]
            if draft:
                with self.server.lock:
                    entry = self.server.drafts.get(draft)
                if not entry or path != ROOT / entry[0]:
                    self.send_error(HTTPStatus.NOT_FOUND, "This preview expired. Refresh it in the editor.")
                    return None
                self.send_bytes(entry[1].encode("utf-8"), "text/html; charset=utf-8")
                return None
            if path.suffix.lower() not in PUBLIC_EXTENSIONS or not path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return None
            range_header = self.headers.get("Range")
            if range_header and path.suffix.lower() in VIDEO_EXTENSIONS:
                size = path.stat().st_size
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header)
                if not match or not any(match.groups()):
                    self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    return None
                first, last = match.groups()
                start = int(first) if first else max(0, size - int(last))
                end = min(int(last), size - 1) if first and last else size - 1
                if start > end or start >= size:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", "bytes */" + str(size))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                stream = path.open("rb")
                stream.seek(start)
                self._remaining_bytes = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", self.guess_type(str(path)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", "bytes {}-{}/{}".format(start, end, size))
                self.send_header("Content-Length", str(self._remaining_bytes))
                self.end_headers()
                return stream
        return super().send_head()

    def list_directory(self, path):
        self.send_error(HTTPStatus.NOT_FOUND)
        return None

    def copyfile(self, source, outputfile):
        if self._remaining_bytes is None:
            return super().copyfile(source, outputfile)
        while self._remaining_bytes:
            chunk = source.read(min(64 * 1024, self._remaining_bytes))
            if not chunk:
                break
            outputfile.write(chunk)
            self._remaining_bytes -= len(chunk)

    def log_message(self, format, *args):
        if args and (str(args[0]).startswith("POST") or len(args) > 1 and str(args[1]) not in {"200", "206", "304"}):
            super().log_message(format, *args)


def main():
    parser = argparse.ArgumentParser(description="Open the local FURTUNA content editor.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the editor in your default browser.")
    arguments = parser.parse_args()
    if not CONTENT.is_file():
        parser.exit(1, "The Agricover content file is missing.\n")
    try:
        server = EditorServer(("127.0.0.1", arguments.port))
    except OSError as error:
        parser.exit(1, "Could not open the local editor: {}.\n".format(error))
    url = "http://127.0.0.1:{}/__editor/".format(server.server_port)
    print("FURTUNA content editor: " + url, flush=True)
    print("Local only. Saving never commits or publishes. Press Control-C to stop.", flush=True)
    if arguments.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
