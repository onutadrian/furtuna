# FURTUNA Local Content Editor

## Open It

Double-click `Open Editor.command` in the project folder. Keep its Terminal window open while editing. It uses the Python already available on this Mac, with no Node or third-party packages.

The editor is at <http://127.0.0.1:8765/__editor/>. The same server also previews the existing portfolio pages. It only listens on this computer, not on the local network.

If that address is already in use by this editor, open it in your browser instead of launching another copy. Press Control-C in the editor's Terminal window to stop it.

## Connected Pages

Under **Page**, open the dropdown showing the current page to switch between all six case studies, the homepage, CV/Resume, Projects, Playground, and eleven prototype entries. Romanian and English are stored independently. The imports preserve the existing page bodies, including layout, copy, media, and animation hooks.

Case studies support reordering, adding, duplicating, removing, renaming, and changing sections using 18 layouts from the existing design system. The project overview stays first; case-study navigation and footer remain protected. Main pages and prototype entries support text, media, and link editing inside their existing layouts, not case-study section composition. Footer content on main pages is editable per page; there is not yet a shared global header/footer settings panel.

1. Select a section in the left column.
2. Choose RO or EN. The other language is available as a collapsible reference.
3. Edit plain text in the left panel, or **double-click an eyebrow, heading, or paragraph in the preview** to edit it directly. Press Enter or click away to apply; Escape cancels. This edits the original content, never GSAP's generated wrappers.
4. Use **Refresh preview** to view the draft without saving it.
5. Use **Save locally** or Command-S to save content and regenerate the affected outputs in both languages.

**Saving does not commit, push, or publish anything.** Publishing remains a separate Git operation. Refreshing the browser discards unsaved work; the editor warns before leaving. Discard edits resets both languages to their last saved versions. Saving, switching languages, refreshing the preview, and composition operations first finish any active inline text edit so the last change is not lost.

## Compose A Page

- Select a section in the preview or the outline. The preview shows a blue selection box and a six-icon action bar for case studies. Change a section's layout using the section-type dropdown in the left panel.
- Text-section outlines and the toolbar follow the actual left- or right-aligned text container, not the wider grid row. This is preview-only; the public layout is unchanged.
- Drag its handle in the outline or preview to reorder. Move up/down buttons provide an alternative.
- **Insert** opens the visual section library. Choose whether to insert before or after the selected section, then pick a layout. **Add section** opens the same library.
- **Section type** changes the selected section's layout. Matching text and media are retained. If content has no matching place in the new layout, a confirmation lists it before it leaves the draft.
- **Duplicate** copies both languages. **Remove** asks for confirmation and removes the section from both languages.
- **Undo/Redo** keep up to 40 composition and inline-edit snapshots for the current browser session. They remain available after a local save; save again to persist an undo. Standard text-box undo remains browser-native.
- Section names, order, and layout are shared between languages. Copy, captions, and assets remain independently editable.

New sections start with empty content, not borrowed testimonials or images from another project. Blank media appears as a draft placeholder. Saving is blocked until required fields and media are supplied in both languages. Inserting and changing layouts refreshes the preview automatically; ordinary left-panel typing still uses the Refresh preview button.

Desktop preview fills the available pane at its actual width. Mobile preview uses a 390px layout, scaled down only when needed. Switching modes reloads the preview so SplitText recalculates its line wrappers correctly. Use **Open** for a preview in a separate tab (without editing controls). Preview links are disabled to keep you in the case study; preview analytics and cookie banners are suppressed. Public pages retain their original behavior. Inline editing supports plain text; pasted line breaks are normalized to spaces within the edited paragraph.

Media browsing selects existing local files; it does not upload, convert, resize, or delete them. Selecting an untracked file does not add it to Git. New assets still need to be committed when publishing. Paragraph fields accept plain text, not HTML; the page controls visual line wrapping.

## Create A Case Study

Choose **+ New case study**, enter a project name and a unique page address, then create the draft. This saves a private content file and page shells, not public pages. Fill in the overview, client, work-card description, and hero video in both languages, then add the sections you need. A completed **Save locally** generates `/work/your-project/` and `/en/work/your-project/` and appends its card to the Projects page. The homepage featured projects remain curated separately. The existing next-project link starts with Suvoda; configuring project-to-project navigation is still a template change.

Blank drafts appear in the page selector with `/ draft`. They can be previewed before all required content is ready. The all-pages generator skips unpublished drafts. There is no delete-project button yet.

## Edit Prototypes

Pick an entry from the **Prototypes** group, or click its media in the main Playground preview. Each entry has a detail heading, description, gallery label, media, and alternative text. Saving updates both static detail pages, the gallery, and the runtime data used by old bookmarks. The current detail URLs are `/playground/<item>/` and `/en/playground/<item>/`. Older `detail/?item=...` URLs still work but are not indexable. Main Playground copy is edited separately through the Playground page.

## Search And Sharing

Edit the title, description, and sharing image in **Search & sharing**. Published pages get clean canonical URLs, reciprocal language links, and structured data generated from the same content. `robots.txt` points crawlers at the generated `sitemap.xml`; local drafts and legacy duplicate routes are excluded. Public search crawlers can access the portfolio; the file does not set a separate AI-training policy.

After deployment, submit `https://furtuna.ro/sitemap.xml` in Search Console. Check URL Inspection on the homepage, a case study, and a prototype before measuring indexing or search performance.

## Files And Generation

- `content/agricover.json`: field definitions and independent RO/EN values.
- `content/pages/*.json`: imported case studies, main pages, and prototype entries.
- `content/playground-source.json`: original prototype-data seed, overlaid by editable prototype content.
- `content/templates/catalog.json`: trusted layout definitions and field schemas.
- `content/templates/sections/*.html`: section templates with the existing class names and animation hooks. Imported variants preserve original markup; library variants supply reusable case-study section types.
- `content/templates/pages/*.html`: imported page shells and original wrapper scaffolds, including language-specific markup.
- `content/templates/agricover.ro.html` and `agricover.en.html`: existing language-specific page shells, including navigation, footer, and script dependencies.
- `work/agricover/index.html` and `en/work/agricover/index.html`: generated static output, committed for Apache deployment.

Edit case-study copy and order through the editor or content file. Make shared layout changes in the section templates, not the generated pages. Page shells remain separate until a later site-wide refactor. The renderer groups regular sections into the existing full-width grid and keeps full-bleed galleries outside it, even after reordering.

To regenerate after intentionally editing content or templates:

```sh
python3 -B tools/editor/model.py --project all
```

To verify the generated pages without writing:

```sh
python3 -B tools/editor/model.py --project all --check
```

Use `--project suvoda` (or another page identifier) to generate/check one page. With no project argument, the command retains its original Agricover-only behavior. Use the editor rather than the importer for normal editing; `import_pages.py` is a one-time migration tool and intentionally skips existing documents.

The site deployed to Apache remains ordinary HTML, CSS, JavaScript, and media. Python and the editor do not run on production. The `content` and `tools` folders include Apache rules denying web access to their source files.

## Safeguards

- Text and attributes are escaped before generating HTML.
- Media must exist under the project's media folder and match the expected file type.
- A save renders and validates both languages before writing.
- External edits to content, templates, or generated pages block a stale editor save.
- Each save backs up the previous content and affected output files under `tools/editor/.local/history/`. This includes shared prototype data or the work listing when applicable. This history is ignored by Git. It is a recovery aid, not a replacement for Git commits.
- The local API checks the request origin, host, and session token. Private project folders and directory listings are not served by the local server.

If a conflict is reported, keep any unsaved wording you need before reloading. Review and reconcile the external file changes first. To recover a previous saved version, stop the editor and restore the matching content and page files together from a history folder or Git.

## Checks

```sh
python3 -B -m unittest discover -s tools/editor -v
```

The tests exercise original-body preservation, page selection, retired routes, new-project creation, generated project cards, prototype data/gallery updates, protected main-page layouts, independent translations, escaping, media/link validation, previews, saves, backups, stale edits, private files, request checks, video byte ranges, composition, and preview-only inline bindings. All save tests use temporary project copies, not the real content. Browser checks additionally exercise actual typing, cancellation, language switching, undo, and new-project drafts.

## Next Phases

After the editing workflow is approved: address copy/paste behavior in animation wrappers; complete semantic headings, sitemap/crawler rules, structured data, unique playground pages and metadata; then measure and optimize loading performance. These SEO, AI readability, and performance changes remain separate from the content migration.
