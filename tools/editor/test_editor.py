"""Run with: python3 -B -m unittest discover -s tools/editor -v"""

import copy
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

import model
import server


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.original_root = model.ROOT
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        shutil.copytree(model.ROOT / "content", self.root / "content")
        documents = [model.load_document(item["id"]) for item in model.list_documents()]
        output_paths = {path for document in documents for path in model.output_paths(document).values()}
        output_paths.update(Path(path) for path in ("scripts/script.js", "robots.txt", "sitemap.xml",
                                                    "playground/detail/index.html", "en/playground/detail/index.html"))
        for path in output_paths:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(model.ROOT / path, self.root / path)
        assets = {field["values"][language] for document in documents for field in model.fields(document) if field["kind"] in {"image", "video"} for language in ("ro", "en") if field["values"][language]}
        assets.update(settings["image"] for document in documents for settings in document["seo"].values())
        assets.add("/media/og-image.webp")
        for asset in assets:
            path = self.root / asset.lstrip("/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"0123456789")
        self.patches = [
            patch.object(model, "ROOT", self.root),
            patch.object(model, "CONTENT", self.root / "content/agricover.json"),
            patch.object(model, "TEMPLATES", self.root / "content/templates"),
            patch.object(server, "ROOT", self.root),
        ]
        for item in self.patches:
            item.start()
        self.http = None

    def tearDown(self):
        if self.http:
            self.http.shutdown()
            self.http.server_close()
            self.thread.join(timeout=3)
        for item in reversed(self.patches):
            item.stop()
        self.temporary.cleanup()

    def start_server(self):
        self.http = server.EditorServer(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def request(self, method, path, payload=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        body = json.dumps(payload).encode() if payload is not None else None
        request_headers = {
            "Origin": "http://127.0.0.1:" + str(self.http.server_port),
            "X-Editor-Token": self.http.token,
            "Content-Type": "application/json",
        }
        request_headers.update(headers or {})
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        data, status, metadata = response.read(), response.status, dict(response.getheaders())
        connection.close()
        if "application/json" in metadata.get("Content-Type", ""):
            data = json.loads(data)
        return status, data, metadata

    def test_generation_preserves_both_bodies_exactly(self):
        document = model.load_document()
        for language, path in model.OUTPUTS.items():
            generated = model.render(document, language)
            self.assertEqual(generated.split("<body", 1)[1], (self.original_root / path).read_text().split("<body", 1)[1])
            self.assertIn('<meta name="description"', generated)
            self.assertIn('content="https://furtuna.ro' + document["seo"][language]["image"] + '"', generated)

    def test_bilingual_edits_are_independent_and_escaped(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["introduction.text-2"]["en"] = 'A <script>alert("hello")</script> & a new heading.'
        updated = model.apply_edits(document, edits)
        self.assertIn('A &lt;script&gt;alert("hello")&lt;/script&gt; &amp; a new heading.', model.render(updated, "en"))
        self.assertNotIn('alert(', model.render(updated, "ro"))
        self.assertEqual(document, model.load_document())

    def test_attributes_cannot_break_out(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["wallet-media.image-1-alt"]["en"] = '" onerror="alert(1)'
        updated = model.apply_edits(document, edits)
        self.assertIn('alt="&quot; onerror=&quot;alert(1)"', model.render(updated, "en"))

    def test_rejects_invalid_or_missing_media(self):
        for path in ("https://example.com/image.webp", "/media/../../index.html", "/media/missing.webp", "/media/og-image.webp?x=1"):
            with self.subTest(path=path), self.assertRaises(model.ContentError):
                model.media_path(path, "image")
        with self.assertRaises(model.ContentError):
            model.media_path("/media/work/agricover/hero.webm", "image")

    def test_rejects_incomplete_fields_and_languages(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"].pop("hero.text-1")
        with self.assertRaises(model.ContentError):
            model.apply_edits(document, edits)
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["hero.text-1"].pop("en")
        with self.assertRaises(model.ContentError):
            model.apply_edits(document, edits)

    def test_save_updates_only_local_content_and_pages_with_backups(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["hero.text-1"]["en"] = "Updated project"
        original = model.revision()
        current = model.save_document(model.apply_edits(document, edits), original)
        self.assertNotEqual(original, current)
        self.assertIn("Updated project", (self.root / model.OUTPUTS["en"]).read_text())
        self.assertNotIn("Updated project", (self.root / model.OUTPUTS["ro"]).read_text())
        self.assertEqual(len(list((self.root / "tools/editor/.local/history").glob("*/content/agricover.json"))), 1)
        self.assertEqual(model.load_document()["sections"][0]["fields"][0]["values"]["en"], "Updated project")

    def test_external_file_changes_block_overwriting(self):
        document = model.load_document()
        original = model.revision()
        path = self.root / model.OUTPUTS["ro"]
        path.write_text(path.read_text() + "<!-- An external edit -->")
        with self.assertRaises(model.ConflictError):
            model.save_document(document, original)
        self.assertIn("An external edit", path.read_text())

    def test_missing_template_field_blocks_generation(self):
        with self.assertRaises(model.ContentError):
            model.substitute("{{missing.value}}", {})

    def test_preview_does_not_write_or_include_trackers(self):
        original = model.revision()
        preview = server.preview_html(model.load_document(), "en")
        self.assertNotIn("h._hjSettings", preview)
        self.assertNotIn("gtag(", preview)
        self.assertNotIn("googletagmanager.com", preview)
        self.assertIn('<meta name="robots" content="noindex, nofollow">', preview)
        self.assertNotIn('rel="canonical"', preview)
        self.assertIn("ScrollTrigger.min.js", preview)
        self.assertEqual(original, model.revision())

    def test_analytics_uses_only_furtuna_stream_and_stays_out_of_previews(self):
        tracked_pages = 0
        for item in model.list_documents():
            document = model.load_document(item["id"])
            for language in ("ro", "en"):
                with self.subTest(page=item["id"], language=language):
                    page = model.render(document, language)
                    ids = set(re.findall(r"\bG-[A-Z0-9]{6,}\b", page))
                    if ids:
                        tracked_pages += 1
                        self.assertEqual(ids, {"G-LMGRK8FTS6"})
                        self.assertEqual(page.count("googletagmanager.com/gtag/js?id=G-LMGRK8FTS6"), 1)
                        self.assertEqual(page.count("gtag('config', 'G-LMGRK8FTS6')"), 1)
                    preview = server.preview_html(document, language)
                    self.assertNotIn("googletagmanager.com", preview)
                    self.assertNotIn("gtag(", preview)
        self.assertGreater(tracked_pages, 0)

    def test_inline_edit_bindings_exist_only_in_preview(self):
        document = model.load_document()
        preview = server.preview_html(document, "en")
        for field in model.fields(document):
            if field["kind"] == "text":
                self.assertEqual(preview.count('data-editor-field="' + field["id"] + '"'), 1)
        self.assertIn('src="/__editor/preview.js"', preview)
        self.assertIn('"language": "en"', preview)
        self.assertNotIn("data-editor-field", model.render(document, "en"))

    def test_editor_icons_and_theme_are_editor_only(self):
        self.start_server()
        status, icons, headers = self.request("GET", "/__editor/preview-icons.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", {key.lower(): value for key, value in headers.items()}["content-type"])
        symbols = ElementTree.fromstring(icons).findall("{http://www.w3.org/2000/svg}symbol")
        self.assertTrue(
            {"drag", "up", "down", "insert", "duplicate", "remove", "export", "panel-sections", "panel-fields"}
            .issubset(symbol.get("id") for symbol in symbols)
        )
        self.assertEqual(self.request("GET", "/__editor/theme.css")[0], 200)
        self.assertEqual(self.request("GET", "/tools/editor/ui/preview-icons.svg")[0], 404)

    def test_api_preview_and_local_save(self):
        self.start_server()
        status, project, _ = self.request("GET", "/__editor/api/project")
        self.assertEqual(status, 200)
        payload = {"revision": project["revision"], "edits": model.editable_values(project["document"]), "language": "en"}
        before = model.revision()
        status, result, _ = self.request("POST", "/__editor/api/preview", payload)
        self.assertEqual(status, 200)
        self.assertTrue(result["url"].startswith("/en/work/agricover/?editor-preview="))
        self.assertEqual(model.revision(), before)
        status, page, _ = self.request("GET", result["url"])
        self.assertEqual(status, 200)
        self.assertIn(b'lang="en"', page)
        status, _, _ = self.request("POST", "/__editor/api/save", payload)
        self.assertEqual(status, 200)

    def test_cross_origin_and_missing_token_writes_are_blocked(self):
        self.start_server()
        for headers in ({"Origin": "https://example.com"}, {"X-Editor-Token": "wrong"}, {"Host": "example.com"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", "/__editor/api/save", {}, headers)[0], 403)

    def test_private_files_and_directory_listings_are_not_served(self):
        self.start_server()
        for path in ("/content/agricover.json", "/.git/config", "/tools/editor/server.py", "/media/", "/media/../../content/agricover.json"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 404)
        self.assertEqual(self.request("GET", "/__editor/")[0], 200)

    def test_video_range_requests(self):
        self.start_server()
        status, data, headers = self.request("GET", "/media/work/agricover/hero.webm", headers={"Range": "bytes=2-5"})
        self.assertEqual(status, 206)
        self.assertEqual(data, b"2345")
        self.assertEqual(headers["Content-Range"], "bytes 2-5/10")
        self.assertEqual(self.request("GET", "/media/work/agricover/hero.webm", headers={"Range": "bytes=99-100"})[0], 416)

    def test_order_is_shared_by_both_languages(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["sections"][1], edits["sections"][2] = edits["sections"][2], edits["sections"][1]
        updated = model.apply_edits(document, edits)
        for language in ("ro", "en"):
            page = model.render(updated, language, preview=True)
            self.assertLess(page.index('data-editor-section="overview"'), page.index('data-editor-section="introduction"'))
        self.assertEqual(model.load_document(), document)

    def test_composition_can_be_saved_and_regenerated(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["sections"].insert(2, {"id": "new-section", "template": "text-left", "label": "New text section"})
        for key in ("text-1", "text-2"):
            edits["fields"]["new-section." + key] = copy.deepcopy(edits["fields"]["introduction." + key])
        updated = model.apply_edits(document, edits)
        model.save_document(updated, model.revision())
        saved = model.load_document()
        self.assertEqual(len(saved["sections"]), 19)
        self.assertEqual(saved["sections"][2]["template"], "text-left")
        for language, path in model.OUTPUTS.items():
            self.assertEqual((self.root / path).read_text(), model.render(saved, language))

    def test_hero_is_protected_and_section_ids_are_unique(self):
        document = model.load_document()
        for action in ("move-hero", "remove-hero", "duplicate-id", "unknown-layout"):
            edits = copy.deepcopy(model.editable_values(document))
            if action == "move-hero":
                edits["sections"][0], edits["sections"][1] = edits["sections"][1], edits["sections"][0]
            elif action == "remove-hero":
                edits["sections"].pop(0)
            elif action == "duplicate-id":
                edits["sections"].append(edits["sections"][1])
            else:
                edits["sections"][1]["template"] = "../../private"
            with self.subTest(action=action), self.assertRaises(model.ContentError):
                model.apply_edits(document, edits)

    def test_incomplete_new_section_previews_but_cannot_save(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        definition = model.load_catalog()["image-asym-left"]
        edits["sections"].insert(1, {"id": "new-section", "template": "image-asym-left", "label": "New visual"})
        for field in definition["fields"]:
            edits["fields"]["new-section." + field["key"]] = copy.deepcopy(field["defaults"])
        updated = model.apply_edits(document, edits, allow_incomplete=True)
        page = model.render(updated, "ro", preview=True)
        self.assertIn("Choose image in the editor", page)
        self.assertIn('class="editor-placeholder-proxy"', page)
        self.assertNotIn('<img src=""', page)
        with self.assertRaises(model.ContentError):
            model.apply_edits(document, edits)
        before = model.revision()
        with self.assertRaises(model.ContentError):
            model.save_document(updated, before)
        self.assertEqual(before, model.revision())

    def test_removing_a_section_removes_its_content_without_touching_others(self):
        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        edits["sections"] = [section for section in edits["sections"] if section["id"] != "wallet-heading"]
        edits["fields"] = {key: value for key, value in edits["fields"].items() if not key.startswith("wallet-heading.")}
        updated = model.apply_edits(document, edits)
        page = model.render(updated, "en", preview=True)
        self.assertNotIn('data-editor-section="wallet-heading"', page)
        self.assertIn('data-editor-section="wallet-media"', page)

    def test_all_library_layouts_render_as_static_markup(self):
        document = model.load_document()
        for template, definition in model.load_catalog().items():
            if definition["hidden"]:
                continue
            edits = copy.deepcopy(model.editable_values(document))
            edits["sections"].append({"id": "library-test", "template": template, "label": "Library test"})
            for field in definition["fields"]:
                value = "/media/og-image.webp" if field["kind"] == "image" else "/media/work/agricover/hero.webm" if field["kind"] == "video" else "Test content"
                edits["fields"]["library-test." + field["key"]] = {"ro": value, "en": value}
            with self.subTest(template=template):
                updated = model.apply_edits(document, edits)
                page = model.render(updated, "en")
                self.assertIn('class="' + definition["layout"] + '"', page)
                self.assertNotIn("data-editor-section=", page)
                self.assertNotIn("editor-section-toolbar", page)
                self.assertNotIn("{{", page)

    def test_gallery_can_move_across_grid_boundaries(self):
        from html.parser import HTMLParser

        class GridParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.gallery_parent = None
            def handle_starttag(self, tag, attributes):
                classes = dict(attributes).get("class", "")
                if classes == "cs-int-drag":
                    self.gallery_parent = self.stack[-1][1]
                if tag not in {"img", "meta", "link", "source", "br", "hr", "input"}:
                    self.stack.append((tag, classes))
            def handle_endtag(self, tag):
                self.assertion = self.stack.pop() if self.stack else None
                if self.assertion is not None and self.assertion[0] != tag:
                    raise AssertionError("Unbalanced generated layout")

        document = model.load_document()
        edits = copy.deepcopy(model.editable_values(document))
        gallery = next(section for section in edits["sections"] if section["id"] == "dashboard")
        edits["sections"].remove(gallery)
        edits["sections"].insert(1, gallery)
        updated = model.apply_edits(document, edits)
        parser = GridParser()
        parser.feed(model.render(updated, "ro"))
        self.assertNotEqual(parser.gallery_parent, "full-width-grid")
        self.assertEqual(parser.stack, [])

    def test_imported_pages_preserve_original_body_markup(self):
        for item in model.list_documents():
            document = model.load_document(item["id"])
            if document.get("virtual"):
                continue
            for language, path in model.output_paths(document).items():
                with self.subTest(page=item["id"], language=language):
                    original = model.read_file(self.original_root / path)
                    generated = model.render(document, language)
                    self.assertEqual(original.split("<body", 1)[1], generated.split("<body", 1)[1])

    def test_project_selector_and_nondefault_page_preview(self):
        self.start_server()
        status, result, _ = self.request("GET", "/__editor/api/project?project=suvoda")
        self.assertEqual(status, 200)
        self.assertEqual(result["document"]["project"], "suvoda")
        self.assertGreater(len(result["pages"]), 15)
        payload = {"project": "suvoda", "revision": result["revision"], "edits": model.editable_values(result["document"]), "language": "en"}
        status, preview, _ = self.request("POST", "/__editor/api/preview", payload)
        self.assertEqual(status, 200)
        self.assertTrue(preview["url"].startswith("/en/work/suvoda/"))
        self.assertEqual(self.request("GET", preview["url"])[0], 200)

    def test_retired_capabilities_page_is_not_served_or_editable(self):
        self.start_server()
        _, result, _ = self.request("GET", "/__editor/api/project")
        self.assertNotIn("capabilities", {page["id"] for page in result["pages"]})
        for route in ("capabilities/index.html", "en/capabilities/index.html"):
            with self.subTest(route=route):
                self.assertFalse((self.original_root / route).exists())
                self.assertEqual(self.request("GET", "/" + route)[0], 404)
        with self.assertRaises(model.ContentError):
            model.load_document("capabilities")

    def test_regular_pages_keep_their_layouts_and_edit_bilingual_content(self):
        document = model.load_document("home")
        edits = copy.deepcopy(model.editable_values(document))
        heading = next(field for field in model.fields(document) if field["kind"] == "text")
        edits["fields"][heading["id"]]["en"] = "Updated English home heading"
        updated = model.apply_edits(document, edits)
        self.assertIn("Updated English home heading", model.render(updated, "en"))
        self.assertNotIn("Updated English home heading", model.render(updated, "ro"))
        edits["sections"].reverse()
        with self.assertRaises(model.ContentError):
            model.apply_edits(document, edits)

    def test_home_showcase_and_project_cards_render_in_both_languages(self):
        document = model.load_document("home")
        for language in ("ro", "en"):
            with self.subTest(language=language):
                rendered = model.render(document, language)
                sections = ("home-hero", "home-showcase", "home-intro", "home-featured-projects", "home-social-proof", "home-footer")
                offsets = [rendered.index('class="' + section + '"') for section in sections]
                self.assertEqual(offsets, sorted(offsets))
                self.assertEqual(rendered.count('class="home-showcase-slide"'), 4)
                showcase = rendered[offsets[1]:offsets[2]]
                self.assertIn('class="home-showcase-progress"', showcase)
                self.assertIn('class="home-showcase-cursor"', showcase)
                self.assertNotIn(' loop ', showcase)
                self.assertNotIn('class="home-showcase-controls"', showcase)
                self.assertEqual(rendered.count('class="home-project-card '), 5)
                self.assertNotIn("media/home/hero.webp", rendered)
                links = [rendered.index('href="work/' + project + '/index.html" class="home-project-card')
                         for project in ("suvoda", "agricover", "elifinty", "sanopass", "benefit")]
                self.assertEqual(links, sorted(links))
                self.assertIn('data-editor-section="showcase"', model.render(document, language, preview=True))

    def test_new_case_study_draft_and_listing_generation(self):
        document = model.create_case_study("new-test-case", "New test case")
        self.assertTrue(model.content_path("new-test-case").is_file())
        self.assertFalse((self.root / "work/new-test-case/index.html").exists())
        self.assertNotIn("/work/new-test-case/", model.render_sitemap())
        self.assertIn("Choose video in the editor", model.render(document, "ro", preview=True))
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["hero.text-5"] = {"ro": "Client test", "en": "Test client"}
        edits["fields"]["hero.card-description"] = {"ro": "Rezumat test", "en": "Test summary"}
        edits["fields"]["hero.video-1-src"] = {"ro": "/media/work/agricover/hero.webm", "en": "/media/work/agricover/hero.webm"}
        updated = model.apply_edits(document, edits)
        model.save_document(updated, model.revision("new-test-case"))
        for language, path in model.output_paths(updated).items():
            self.assertIn("New test case", model.read_file(self.root / path))
        listing = model.read_file(self.root / "en/work/all/index.html")
        self.assertIn('href="/en/work/new-test-case/"', listing)
        self.assertIn("Test summary", listing)
        self.assertIn("Test client", listing)
        self.assertIn("https://furtuna.ro/en/work/new-test-case/", model.read_file(self.root / "sitemap.xml"))
        with self.assertRaises(model.ConflictError):
            model.create_case_study("new-test-case", "Another project")
        with self.assertRaises(model.ConflictError):
            model.create_case_study("suvoda", "Another project")

    def test_prototype_edits_update_static_pages_runtime_and_gallery(self):
        import playground_content

        document = model.load_document("prototype-interaction-study")
        detail = model.read_file(self.root / "playground/detail/index.html")
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["hero.description"]["en"] = "Updated prototype description"
        edits["fields"]["hero.gallery-label"]["en"] = "Updated Govee label"
        updated = model.apply_edits(document, edits)
        model.save_document(updated, model.revision(document["project"]))
        items = playground_content.runtime_items()
        self.assertEqual(items["interaction-study"]["description"], "Updated prototype description")
        self.assertEqual(items["interaction-study"]["descriptionRo"], edits["fields"]["hero.description"]["ro"])
        self.assertIn("Updated prototype description", model.read_file(self.root / "scripts/script.js"))
        self.assertIn("Updated Govee label", model.read_file(self.root / "en/playground/index.html"))
        self.assertNotIn("Updated Govee label", model.read_file(self.root / "playground/index.html"))
        self.assertIn("Updated prototype description", model.read_file(self.root / "en/playground/interaction-study/index.html"))
        self.assertNotIn("Updated prototype description", model.read_file(self.root / "playground/interaction-study/index.html"))
        self.assertEqual(detail, model.read_file(self.root / "playground/detail/index.html"))

    def test_prototype_draft_uses_current_copy_and_canonical_item_route(self):
        document = model.load_document("prototype-interaction-study")
        edits = copy.deepcopy(model.editable_values(document))
        edits["fields"]["hero.title"]["en"] = "Draft prototype title"
        updated = model.apply_edits(document, edits)
        page = server.preview_html(updated, "en")
        self.assertIn("window.FurtunaPlaygroundDraft=", page)
        self.assertIn("Draft prototype title", page)
        self.start_server()
        payload = {"project": document["project"], "revision": model.revision(document["project"]), "edits": edits, "language": "en"}
        status, result, _ = self.request("POST", "/__editor/api/preview", payload)
        self.assertEqual(status, 200)
        self.assertTrue(result["url"].startswith("/en/playground/interaction-study/?editor-preview="))
        self.assertEqual(self.request("GET", result["url"])[0], 200)

    def test_sitemap_and_page_metadata_agree_for_all_public_routes(self):
        from import_pages import Tree
        from seo import ORIGIN, route_paths

        sitemap = ElementTree.fromstring(model.render_sitemap())
        sitemap_urls = {node.text for node in sitemap.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
        canonicals = set()
        for item in model.list_documents():
            if item["draft"]:
                continue
            document = model.load_document(item["id"])
            paths = route_paths(model.output_paths(document))
            for language in ("ro", "en"):
                with self.subTest(page=item["id"], language=language):
                    page = model.render(document, language)
                    tree = Tree(page)
                    canonical = ORIGIN + paths[language]
                    self.assertNotIn(canonical, canonicals)
                    canonicals.add(canonical)
                    links = [node.attrs for node in tree.nodes if node.tag == "link"]
                    self.assertEqual([link["href"] for link in links if link.get("rel") == "canonical"], [canonical])
                    self.assertEqual({link["hreflang"]: link["href"] for link in links if "hreflang" in link},
                                     {"ro": ORIGIN + paths["ro"], "en": ORIGIN + paths["en"], "x-default": ORIGIN + paths["ro"]})
                    script = next(node for node in tree.nodes if node.attrs.get("type") == "application/ld+json")
                    schema = json.loads(page[script.open_end:script.close_start])
                    self.assertTrue(any(node.get("url") == canonical and node.get("inLanguage") == language for node in schema["@graph"]))
                    self.assertNotIn('content="noindex', page)
                    if item["kind"] == "playground-item":
                        heading = next(node for node in tree.nodes if "data-playground-detail-title" in node.attrs)
                        media = next(node for node in tree.nodes if node.tag in {"img", "video"} and "playground-detail-media" in node.classes)
                        self.assertTrue(page[heading.open_end:heading.close_start].strip())
                        self.assertTrue(media.attrs["src"])
        self.assertEqual(canonicals, sitemap_urls)
        self.assertEqual(model.render_sitemap(), model.read_file(self.root / "sitemap.xml"))

    def test_crawler_files_and_legacy_detail_route(self):
        self.start_server()
        status, robots, _ = self.request("GET", "/robots.txt")
        self.assertEqual(status, 200)
        self.assertIn(b"Sitemap: https://furtuna.ro/sitemap.xml", robots)
        self.assertEqual(self.request("GET", "/sitemap.xml")[0], 200)
        status, page, _ = self.request("GET", "/playground/detail/?item=interaction-study")
        self.assertEqual(status, 200)
        self.assertIn(b'content="noindex, follow"', page)

    def test_creation_api_does_not_publish_incomplete_case(self):
        self.start_server()
        status, result, _ = self.request("POST", "/__editor/api/create", {"slug": "draft-case", "name": "Draft case"})
        self.assertEqual(status, 201)
        self.assertEqual(result["project"], "draft-case")
        status, project, _ = self.request("GET", "/__editor/api/project?project=draft-case")
        self.assertEqual(status, 200)
        payload = {"project": "draft-case", "revision": project["revision"], "edits": model.editable_values(project["document"]), "language": "ro"}
        status, preview, _ = self.request("POST", "/__editor/api/preview", payload)
        self.assertEqual(status, 200)
        self.assertEqual(self.request("GET", preview["url"])[0], 200)
        self.assertEqual(self.request("POST", "/__editor/api/save", payload)[0], 400)
        self.assertFalse((self.root / "work/draft-case/index.html").exists())

    def test_unsafe_links_are_rejected(self):
        for value in ("javascript:alert(1)", "data:text/html,hello", "//example.com", "/page\\other"):
            with self.subTest(value=value), self.assertRaises(model.ContentError):
                model.link_value(value)


if __name__ == "__main__":
    unittest.main()
