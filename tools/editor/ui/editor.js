'use strict';

const ui = Object.fromEntries(Array.from(document.querySelectorAll('[id]'), element => [element.id, element]));
const state = { document: null, saved: null, revision: null, token: null, language: 'ro', section: 'hero', busy: false, media: [], pick: null, previewVersion: 0, editVersion: 0, catalog: {}, past: [], future: [], dragging: null, insertTarget: null, previewReady: false, inlineActive: false, flushCounter: 0, pendingFlush: new Map() };
state.project = new URLSearchParams(location.search).get('page') || 'agricover';
if (state.project === 'capabilities') state.project = 'agricover';
state.pages = [];
function composable() { return !state.document.kind || state.document.kind === 'case-study'; }

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function allFields() { return state.document.sections.flatMap(section => section.fields); }
function edits(document = state.document) {
    return { fields: Object.fromEntries(document.sections.flatMap(section => section.fields).map(field => [field.id, field.values])), seo: document.seo, sections: document.sections.map(({id, template, label}) => ({id, template, label})) };
}
function stable(value) {
    if (Array.isArray(value)) return value.map(stable);
    if (value && typeof value === 'object') return Object.fromEntries(Object.keys(value).sort().map(key => [key, stable(value[key])]));
    return value;
}
function dirty() { return state.saved && (state.inlineActive || JSON.stringify(stable(state.document)) !== JSON.stringify(stable(state.saved))); }

async function flushInlineEdit() {
    if (!state.previewReady) return !state.inlineActive;
    const request = ++state.flushCounter;
    return new Promise(resolve => {
        const timeout = setTimeout(() => {
            state.pendingFlush.delete(request);
            if (state.inlineActive) notice('Finish editing the preview text before continuing.', true);
            resolve(!state.inlineActive);
        }, 1500);
        state.pendingFlush.set(request, () => { clearTimeout(timeout); resolve(true); });
        ui.preview.contentWindow.postMessage({type:'furtuna-editor-flush', request}, location.origin);
    });
}

function notice(message = '', error = false) {
    ui.notice.textContent = message;
    ui.notice.hidden = !message;
    ui.notice.classList.toggle('is-error', error);
}

function updateStatus() {
    const changed = dirty();
    ui.save.disabled = state.loading || state.busy || !changed;
    ui.discard.disabled = state.loading || state.busy || !changed;
    const pickerDisabled = state.loading || state.busy || !state.pages.length;
    ui['page-select'].setAttribute('aria-disabled', String(Boolean(pickerDisabled)));
    if (pickerDisabled) ui['page-picker'].open = false;
    ui['new-case'].disabled = state.loading || state.busy;
    for (const id of ['language-ro', 'language-en', 'desktop', 'mobile', 'add-section']) ui[id].disabled = Boolean(state.loading);
    ui['save-status'].textContent = state.loading ? 'Loading content...' : state.busy ? 'Saving locally...' : changed ? 'Unsaved changes' : 'Saved on your Mac';
    ui['save-status'].classList.toggle('is-dirty', Boolean(changed));
    const stale = state.editVersion !== state.previewVersion;
    ui['preview-state'].textContent = stale ? 'Preview needs refreshing' : 'Draft preview / not published';
    ui['preview-state'].classList.toggle('is-stale', stale);
    ui.undo.disabled = state.loading || !state.past.length;
    ui.redo.disabled = state.loading || !state.future.length;
}

async function request(path, payload) {
    const response = await fetch('/__editor/api/' + path, payload ? {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Editor-Token': state.token }, body: JSON.stringify(payload)
    } : { cache: 'no-store' });
    if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('The local editor is unavailable. Reopen it and try again.');
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'The request could not be completed.');
    return result;
}

function changed(preserveRedo = false) { state.editVersion += 1; if (!preserveRedo) state.future = []; updateStatus(); }

function outline() {
    ui.sections.replaceChildren();
    ui['section-count'].textContent = String(state.document.sections.length).padStart(2, '0');
    state.document.sections.forEach((section, index) => {
        const row = element('div', 'section-row');
        if (index > 0 && composable()) {
            const handle = element('button', 'section-drag');
            handle.type = 'button';
            handle.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/__editor/preview-icons.svg#drag"/></svg>';
            handle.draggable = true;
            handle.setAttribute('aria-label', 'Drag ' + section.label);
            handle.title = 'Drag to reorder. You can also use Move up / Move down.';
            handle.addEventListener('dragstart', event => {
                state.dragging = section.id;
                event.dataTransfer.setData('text/plain', section.id);
                event.dataTransfer.effectAllowed = 'move';
            });
            handle.addEventListener('dragend', () => { state.dragging = null; clearDropTargets(); });
            row.append(handle);
            row.addEventListener('dragover', event => {
                if (!state.dragging || state.dragging === section.id) return;
                event.preventDefault();
                clearDropTargets();
                row.dataset.drop = event.clientY < row.getBoundingClientRect().top + row.offsetHeight / 2 ? 'before' : 'after';
            });
            row.addEventListener('drop', event => {
                event.preventDefault();
                if (state.dragging) dropSection(state.dragging, section.id, row.dataset.drop || 'before');
                state.dragging = null; clearDropTargets();
            });
        }
        const button = element('button', 'section-link');
        button.dataset.section = section.id;
        button.append(element('span', '', String(index + 1).padStart(2, '0')), element('span', '', section.label));
        button.addEventListener('click', () => chooseSection(section.id));
        row.append(button);
        ui.sections.append(row);
    });
    if (!state.document.virtual) {
        const search = element('button', 'section-link is-search');
        search.dataset.section = 'seo';
        search.append(element('span', '', 'S'), element('span', '', 'Search & sharing'));
        search.addEventListener('click', () => chooseSection('seo'));
        ui.sections.append(search);
    }
}

function focusPreview(scroll = true) {
    if (!state.document) return;
    const id = state.section === 'seo' ? 'hero' : state.section;
    ui.preview.contentWindow?.postMessage({ type: 'furtuna-editor-section', id, scroll }, location.origin);
}

function chooseSection(id, scroll = true) {
    state.section = id;
    document.querySelectorAll('[data-section]').forEach(button => button.setAttribute('aria-current', String(button.dataset.section === id)));
    renderFields();
    ui['form-scroll'].scrollTop = 0;
    focusPreview(scroll);
}

function clearDropTargets() { document.querySelectorAll('[data-drop]').forEach(node => node.removeAttribute('data-drop')); }
function snapshot() { return { document: structuredClone(state.document), section: state.section }; }
function remember() { state.past.push(snapshot()); if (state.past.length > 40) state.past.shift(); state.future = []; }
function composed(message) { changed(true); outline(); chooseSection(state.section); notice(message); refreshPreview(); }
function uniqueId() { return 'section-' + crypto.randomUUID(); }

async function moveSection(id, direction) {
    if (!await flushInlineEdit()) return;
    if (!composable()) return;
    const index = state.document.sections.findIndex(section => section.id === id);
    const target = index + direction;
    if (index < 1 || target < 1 || target >= state.document.sections.length) return;
    remember();
    const [section] = state.document.sections.splice(index, 1);
    state.document.sections.splice(target, 0, section);
    state.section = id;
    composed('Section moved in both languages. Save locally when you are ready.');
}

async function dropSection(id, targetId, placement) {
    if (!await flushInlineEdit()) return;
    if (!composable()) return;
    if (id === targetId || id === 'hero' || targetId === 'hero' || !['before', 'after'].includes(placement)) return;
    const index = state.document.sections.findIndex(section => section.id === id);
    if (index < 1 || !state.document.sections.some(section => section.id === targetId)) return;
    remember();
    const [section] = state.document.sections.splice(index, 1);
    const target = state.document.sections.findIndex(section => section.id === targetId);
    state.document.sections.splice(target + (placement === 'after' ? 1 : 0), 0, section);
    state.section = id;
    composed('Section reordered in both languages.');
}

function makeSection(template, id = uniqueId()) {
    const definition = state.catalog[template];
    return {
        id, label: definition.label, layout: definition.layout, template,
        fields: definition.fields.map(field => ({id: id + '.' + field.key, label: field.label, kind: field.kind, values: structuredClone(field.defaults)}))
    };
}

async function duplicateSection(id) {
    if (!await flushInlineEdit()) return;
    if (!composable()) return;
    const index = state.document.sections.findIndex(section => section.id === id);
    if (index < 1 || state.document.sections.length >= 80) return;
    remember();
    const section = structuredClone(state.document.sections[index]);
    section.id = uniqueId(); section.label = section.label.slice(0, 93) + ' / copy';
    section.fields.forEach(field => { field.id = section.id + field.id.slice(id.length); });
    state.document.sections.splice(index + 1, 0, section);
    state.section = section.id;
    composed('Duplicated the section with its Romanian and English content.');
}

async function removeSection(id) {
    if (!await flushInlineEdit()) return;
    if (!composable()) return;
    const index = state.document.sections.findIndex(section => section.id === id);
    if (index < 1 || !confirm('Remove this section from both languages? You can undo this change.')) return;
    remember();
    state.document.sections.splice(index, 1);
    state.section = state.document.sections[Math.min(index, state.document.sections.length - 1)].id;
    composed('Section removed from the draft. Undo restores it.');
}

async function changeLayout(id, template) {
    if (!await flushInlineEdit()) return;
    if (!composable()) return;
    const index = state.document.sections.findIndex(section => section.id === id);
    const old = state.document.sections[index];
    if (index < 1 || !state.catalog[template] || state.catalog[template].hidden || old.template === template) return;
    const next = makeSection(template, id);
    next.label = old.label;
    const used = new Set();
    next.fields.forEach(field => {
        let candidate = old.fields.find(item => !used.has(item.id) && item.kind === field.kind && item.label === field.label);
        if (!candidate && ['image', 'video', 'alt'].includes(field.kind)) candidate = old.fields.find(item => !used.has(item.id) && item.kind === field.kind);
        if (!candidate && field.kind === 'text' && ['Heading', 'Description'].includes(field.label)) candidate = old.fields.find(item => !used.has(item.id) && item.kind === 'text' && ['Heading', 'Description'].includes(item.label));
        if (candidate) { field.values = structuredClone(candidate.values); used.add(candidate.id); }
    });
    const unused = old.fields.filter(field => !used.has(field.id) && Object.values(field.values).some(value => value.trim()));
    if (unused.length && !confirm('This layout cannot use: ' + unused.map(field => field.label).join(', ') + '. These values will leave the draft; Undo restores the previous section. Continue?')) { renderCompositionControls(); return; }
    remember();
    state.document.sections[index] = next;
    composed('Layout changed in both languages. Matching content was kept; Undo restores the previous layout.');
}

async function openSectionLibrary(target = state.section, placement = 'after') {
    if (!await flushInlineEdit()) return;
    if (!composable()) return;
    if (!state.document || state.document.sections.length >= 80) { notice('This pilot supports up to 80 sections.', true); return; }
    state.insertTarget = target === 'seo' ? state.document.sections.at(-1).id : target;
    ui['insert-placement'].value = placement;
    ui['insert-placement'].querySelector('[value="before"]').disabled = state.insertTarget === 'hero';
    ui['section-layouts'].replaceChildren();
    let previousGroup = '';
    Object.entries(state.catalog).filter(([, definition]) => !definition.hidden).forEach(([template, definition]) => {
        if (definition.group !== previousGroup) {
            ui['section-layouts'].append(element('h3', 'layout-group-heading', definition.group));
            previousGroup = definition.group;
        }
        const button = element('button', 'layout-choice');
        button.type = 'button';
        const diagram = element('div', 'layout-diagram');
        diagram.dataset.layout = definition.layout;
        const imageCount = definition.fields.filter(field => ['image', 'video'].includes(field.kind)).length;
        for (let index = 0; index < Math.max(1, imageCount); index++) diagram.append(element('span'));
        button.append(diagram, element('strong', '', definition.label), element('small', '', definition.fields.filter(field => ['image', 'video'].includes(field.kind)).map(field => field.kind).join(' + ') || 'Eyebrow + heading'));
        button.addEventListener('click', () => {
            remember();
            const section = makeSection(template);
            const index = state.document.sections.findIndex(section => section.id === state.insertTarget);
            const offset = ui['insert-placement'].value === 'before' && index > 0 ? 0 : 1;
            state.document.sections.splice(index + offset, 0, section);
            state.section = section.id;
            ui['section-library'].close();
            composed('Section added to both languages. Fill in the content and select media before saving.');
        });
        ui['section-layouts'].append(button);
    });
    ui['section-library'].showModal();
}

function renderCompositionControls() {
    const panel = ui['section-controls'];
    panel.replaceChildren();
    panel.hidden = state.section === 'seo';
    if (panel.hidden) return;
    if (!composable()) { panel.append(element('p', 'field-help', 'This page keeps its existing layout. Edit its copy, media, and links below; double-click text in the preview to edit it directly.')); return; }
    const index = state.document.sections.findIndex(section => section.id === state.section);
    const section = state.document.sections[index];
    const locked = index === 0;
    const nameLabel = element('label', 'composition-label', 'Section name');
    const name = element('input'); name.id = 'section-name'; name.value = section.label; name.maxLength = 100;
    nameLabel.htmlFor = name.id;
    name.addEventListener('change', () => {
        if (!name.value.trim()) { name.value = section.label; return; }
        remember(); section.label = name.value.trim();
        changed(); outline(); chooseSection(section.id, false);
    });
    const label = element('label', 'composition-label', 'Section type');
    const select = element('select'); select.id = 'section-type'; select.disabled = locked; label.htmlFor = select.id;
    if (state.catalog[section.template].hidden) {
        const option = element('option', '', locked ? 'Project overview / protected' : 'Current layout / ' + section.layout.split(' ')[0].replace('cs-', ''));
        option.value = section.template; select.append(option);
    }
    Object.entries(state.catalog).filter(([, definition]) => !definition.hidden).forEach(([template, definition]) => {
        const option = element('option', '', definition.label); option.value = template; select.append(option);
    });
    select.value = section.template;
    select.addEventListener('change', () => changeLayout(section.id, select.value));
    const buttons = element('div', 'composition-actions');
    for (const [text, action, disabled] of [
        ['Move up', () => moveSection(section.id, -1), index <= 1], ['Move down', () => moveSection(section.id, 1), locked || index === state.document.sections.length - 1],
        ['Insert', () => openSectionLibrary(section.id), false], ['Duplicate', () => duplicateSection(section.id), locked], ['Remove', () => removeSection(section.id), locked]
    ]) {
        const button = element('button', 'button button--outline', text); button.type = 'button'; button.disabled = disabled; button.addEventListener('click', action); buttons.append(button);
    }
    panel.append(nameLabel, name, label, select, buttons, element('p', 'field-help', locked ? 'The project overview stays first. Header and footer are protected.' : 'Order and layout changes apply to both languages. Select a section in the preview or drag its handle in the outline.'));
}

async function restoreHistory(direction) {
    if (!await flushInlineEdit()) return;
    const source = direction === 'undo' ? state.past : state.future;
    const destination = direction === 'undo' ? state.future : state.past;
    if (!source.length) return;
    destination.push(snapshot());
    const previous = source.pop(); state.document = previous.document; state.section = previous.section;
    composed(direction === 'undo' ? 'Undid the last composition or inline text edit.' : 'Redid the composition or inline text edit.');
}

function thumbnail(path, kind) {
    const node = element(kind === 'video' ? 'video' : 'img', 'media-thumb');
    if (!path.startsWith('/media/')) return node;
    node.src = path;
    if (kind === 'video') { node.controls = true; node.muted = true; node.playsInline = true; node.preload = 'metadata'; }
    else { node.alt = ''; node.loading = 'lazy'; }
    return node;
}

function addField(field, getter, setter) {
    const wrapper = element('div', 'field');
    const heading = element('div', 'field-label');
    const label = element('label', '', field.label);
    const id = 'field-' + field.id;
    label.htmlFor = id;
    const counter = element('span', 'field-counter');
    heading.append(label, counter);
    wrapper.append(heading);
    const value = getter(state.language);
    const isMedia = ['image', 'video'].includes(field.kind);
    const multiline = field.kind === 'text' && (value.length > 90 || value.includes('\n') || ['Heading', 'Description', 'Search description'].includes(field.label));
    const input = element(multiline ? 'textarea' : 'input');
    input.id = id;
    if (!multiline) input.type = 'text';
    input.lang = state.language;
    input.value = value;
    input.spellcheck = !isMedia && field.kind !== 'link';
    input.maxLength = field.limit || 20000;
    if (multiline) input.rows = Math.max(3, Math.min(9, Math.ceil(value.length / 42)));
    const updateCounter = () => { counter.textContent = isMedia ? '' : input.value.length + ' characters'; };
    let remembered = false;
    input.addEventListener('focus', () => { remembered = false; });
    updateCounter();
    input.addEventListener('input', () => { if (!remembered) { remember(); remembered = true; } setter(state.language, input.value); updateCounter(); changed(); });
    if (isMedia) {
        const row = element('div', 'media-input');
        const browse = element('button', 'button button--outline', 'Browse');
        browse.type = 'button';
        browse.setAttribute('aria-label', 'Choose ' + field.label.toLowerCase());
        let thumb = thumbnail(value, field.kind);
        const updateMedia = path => {
            remember();
            input.value = path;
            setter(state.language, path);
            thumb.replaceWith(thumbnail(path, field.kind));
            thumb = wrapper.querySelector('.media-thumb');
            changed();
        };
        input.addEventListener('change', () => {
            thumb.replaceWith(thumbnail(input.value, field.kind));
            thumb = wrapper.querySelector('.media-thumb');
        });
        browse.addEventListener('click', () => openLibrary(field.kind, updateMedia));
        row.append(input, browse);
        wrapper.append(row, thumb);
    } else wrapper.append(input);
    const otherLanguage = state.language === 'ro' ? 'en' : 'ro';
    const details = element('details');
    const summary = element('summary', '', otherLanguage === 'ro' ? 'Romanian reference' : 'English reference');
    details.append(summary, element('p', 'translation', getter(otherLanguage) || '(Empty)'));
    wrapper.append(details);
    if (field.kind === 'alt') wrapper.append(element('p', 'field-help', 'Describe what the image shows. Leave empty only if it is decorative.'));
    ui.fields.append(wrapper);
}

function renderFields() {
    ui.fields.replaceChildren();
    renderCompositionControls();
    if (state.section === 'seo') {
        ui['section-number'].textContent = 'Search & sharing';
        ui['section-title'].textContent = 'How this page is found';
        ui['section-layout'].textContent = 'Page metadata is saved alongside your case-study copy.';
        [
            { id: 'seo.title', key: 'title', label: 'Page title', kind: 'text', limit: 200 },
            { id: 'seo.description', key: 'description', label: 'Search description', kind: 'text', limit: 1000 },
            { id: 'seo.image', key: 'image', label: 'Sharing image', kind: 'image' }
        ].forEach(field => addField(field, language => state.document.seo[language][field.key], (language, value) => { state.document.seo[language][field.key] = value; }));
        return;
    }
    const section = state.document.sections.find(section => section.id === state.section);
    ui['section-number'].textContent = 'Section ' + String(state.document.sections.indexOf(section) + 1).padStart(2, '0');
    ui['section-title'].textContent = section.label;
    const layouts = {
        'project-hero': 'Project title, metadata, and opening video.',
        'cs-txt-main-left': 'Text section / aligned left.', 'cs-txt-main-right': 'Text section / aligned right.',
        'cs-fig-1-asym-left': 'Media with a caption on the left.', 'cs-fig-1-asym-right': 'Media with a caption on the right.',
        'cs-fig-1-full-right': 'Full-width media with a right-aligned caption.',
        'cs-fig-1x1-left': 'Two side-by-side media items.', 'cs-fig-1x1-asym-left': 'An asymmetric pair with a left-hand caption.',
        'cs-fig-1x2-asym-right': 'One large visual and two smaller supporting visuals.', 'cs-int-drag': 'Two visuals in the existing draggable gallery.'
    };
    ui['section-layout'].textContent = layouts[section.layout.split(' ')[0]] || (composable() ? 'Existing case-study section.' : 'Existing page layout.');
    section.fields.filter(field => !field.languages || field.languages.includes(state.language)).forEach(field => addField(field, language => field.values[language], (language, value) => { field.values[language] = value; }));
}

function fitMobilePreview() {
    const viewport = ui['preview-viewport'];
    if (viewport.dataset.previewSize !== 'mobile' || !ui.preview.offsetWidth) return;
    const scale = Math.min(1, viewport.clientWidth / ui.preview.offsetWidth);
    if (!scale) return;
    ui.preview.style.setProperty('--mobile-preview-height', Math.ceil(viewport.clientHeight / scale) + 'px');
    ui.preview.style.setProperty('--mobile-preview-scale', scale);
}

let previewRequest = 0;
async function refreshPreview() {
    if (!state.document) return;
    if (!await flushInlineEdit()) return;
    const requestId = ++previewRequest;
    const editVersion = state.editVersion;
    ui['refresh-preview'].disabled = true;
    ui['preview-loading'].hidden = false;
    state.previewReady = false;
    try {
        const result = await request('preview', { project: state.project, revision: state.revision, edits: edits(), language: state.language });
        if (requestId !== previewRequest) return;
        state.previewVersion = editVersion;
        ui.preview.src = result.url;
        ui['open-preview'].href = result.url;
        ui['open-preview'].setAttribute('aria-disabled', 'false');
        ui['preview-language'].textContent = state.language === 'ro' ? 'Romanian preview' : 'English preview';
        updateStatus();
    } catch (error) { notice(error.message, true); ui['preview-loading'].hidden = true; }
    finally { if (requestId === previewRequest) ui['refresh-preview'].disabled = false; }
}

async function save() {
    if (state.loading) return;
    if (!await flushInlineEdit()) return;
    if (state.busy || !dirty()) return;
    state.busy = true;
    updateStatus();
    // Keep typing safe: only the submitted snapshot is marked as saved.
    const submitted = structuredClone(state.document);
    try {
        const values = edits(submitted);
        const result = await request('save', { project: state.project, revision: state.revision, edits: values });
        state.revision = result.revision;
        state.saved = structuredClone(result.document);
        notice('Saved on your Mac. Both language pages are updated. Nothing has been committed or published.');
    } catch (error) { notice(error.message, true); }
    finally { state.busy = false; updateStatus(); }
    await refreshPreview();
}

async function openLibrary(kind, pick) {
    state.pick = pick;
    state.media = [];
    ui['library-title'].textContent = kind === 'video' ? 'Choose a video' : 'Choose an image';
    ui['media-results'].replaceChildren();
    ui['library-status'].textContent = 'Reading your media folder...';
    ui['media-search'].value = state.document.kind === 'playground-item' ? 'playground' : composable() && !state.document.new_case ? state.project : '';
    ui['media-library'].showModal();
    ui['media-search'].focus();
    try {
        state.media = (await request('media?kind=' + kind)).items;
        renderMedia();
    } catch (error) { ui['library-status'].textContent = error.message; }
}

function renderMedia() {
    const query = ui['media-search'].value.toLowerCase().trim();
    const matches = state.media.filter(item => item.path.toLowerCase().includes(query));
    ui['library-status'].textContent = matches.length + ' files. Choose an existing asset; original files are never changed.';
    ui['media-results'].replaceChildren();
    matches.forEach(item => {
        const button = element('button', 'media-choice');
        button.type = 'button';
        const video = /\.(webm|mp4)$/i.test(item.path);
        const image = video ? element('div', 'video-placeholder', 'Video / ' + (item.bytes / 1024 / 1024).toFixed(1) + ' MB') : element('img');
        if (!video) { image.src = item.path; image.alt = ''; image.loading = 'lazy'; }
        button.append(image, element('strong', '', item.name), element('small', '', item.path));
        button.addEventListener('click', () => { state.pick(item.path); ui['media-library'].close(); });
        ui['media-results'].append(button);
    });
}

for (const toggle of document.querySelectorAll('.panel-toggle')) {
    const panel = ui[toggle.getAttribute('aria-controls')];
    const label = toggle.getAttribute('aria-label').toLowerCase();
    toggle.addEventListener('click', () => {
        panel.hidden = !panel.hidden;
        toggle.setAttribute('aria-expanded', String(!panel.hidden));
        toggle.title = (panel.hidden ? 'Show ' : 'Hide ') + label;
    });
}

for (const language of ['ro', 'en']) {
    ui['language-' + language].addEventListener('click', async () => {
        if (state.language === language) return;
        if (!await flushInlineEdit()) return;
        state.language = language;
        for (const value of ['ro', 'en']) ui['language-' + value].setAttribute('aria-pressed', String(language === value));
        renderFields();
        refreshPreview();
    });
}
for (const id of ['desktop', 'mobile']) {
    ui[id].addEventListener('click', () => {
        const viewport = ui['preview-viewport'];
        if (viewport.dataset.previewSize === id) return;
        viewport.dataset.previewSize = id;
        ui.desktop.setAttribute('aria-pressed', String(id === 'desktop'));
        ui.mobile.setAttribute('aria-pressed', String(id === 'mobile'));
        fitMobilePreview();
        refreshPreview();
    });
}
ui.save.addEventListener('click', save);
ui.discard.addEventListener('click', async () => {
    if (!await flushInlineEdit()) return;
    if (!dirty() || !confirm('Discard all unsaved edits in both languages?')) return;
    remember(); state.document = structuredClone(state.saved);
    if (!state.document.sections.some(section => section.id === state.section)) state.section = 'hero';
    state.editVersion += 1;
    outline(); chooseSection(state.section); updateStatus(); notice(); refreshPreview();
});
ui.undo.addEventListener('click', () => restoreHistory('undo'));
ui.redo.addEventListener('click', () => restoreHistory('redo'));
ui['add-section'].addEventListener('click', () => openSectionLibrary());
ui['close-section-library'].addEventListener('click', () => ui['section-library'].close());
ui.fields.addEventListener('submit', event => event.preventDefault());
ui['refresh-preview'].addEventListener('click', refreshPreview);
ui.preview.addEventListener('load', () => { ui['preview-loading'].hidden = true; fitMobilePreview(); focusPreview(); });
ui['close-library'].addEventListener('click', () => ui['media-library'].close());
ui['media-search'].addEventListener('input', renderMedia);
window.addEventListener('beforeunload', event => { if (dirty()) { event.preventDefault(); event.returnValue = ''; } });
window.addEventListener('keydown', event => { if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') { event.preventDefault(); save(); } });
window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.source !== ui.preview.contentWindow || !state.document || state.loading) return;
    const message = event.data;
    if (message?.type === 'furtuna-open-page' && state.pages.some(page => page.id === message.project)) { switchPage(message.project); return; }
    if (message?.type === 'furtuna-preview-ready') { state.previewReady = true; focusPreview(); return; }
    if (message?.type === 'furtuna-editor-flushed') {
        const resolve = state.pendingFlush.get(message.request);
        if (resolve) { state.pendingFlush.delete(message.request); resolve(); }
        return;
    }
    if (message?.type !== 'furtuna-composer' || !state.document.sections.some(section => section.id === message.id)) return;
    if (message.action === 'inline-start') { state.inlineActive = true; updateStatus(); return; }
    if (message.action === 'inline-text') {
        state.inlineActive = false;
        const field = allFields().find(field => field.id === message.field);
        if (!field || field.kind !== 'text' || !['ro', 'en'].includes(message.language) || typeof message.value !== 'string') { updateStatus(); return; }
        if (field.values[message.language] !== message.value) {
            const previewWasCurrent = state.previewVersion === state.editVersion;
            remember(); field.values[message.language] = message.value;
            state.editVersion += 1;
            if (previewWasCurrent) state.previewVersion = state.editVersion;
            const active = ui.fields.contains(document.activeElement) ? {id:document.activeElement.id, start:document.activeElement.selectionStart, end:document.activeElement.selectionEnd} : null;
            renderFields();
            if (active) { const input = document.getElementById(active.id); if (input) { input.focus(); input.setSelectionRange(active.start, active.end); } }
            notice('Preview text updated in the draft. Save locally when you are ready.');
        }
        updateStatus();
        return;
    }
    if (message.action === 'select') chooseSection(message.id, false);
    if (message.action === 'up') moveSection(message.id, -1);
    if (message.action === 'down') moveSection(message.id, 1);
    if (message.action === 'insert') openSectionLibrary(message.id);
    if (message.action === 'duplicate') duplicateSection(message.id);
    if (message.action === 'remove') removeSection(message.id);
    if (message.action === 'drop') dropSection(message.id, message.target, message.placement);
    if (message.action === 'save') save();
});
new ResizeObserver(fitMobilePreview).observe(ui['preview-viewport']);

function renderPagePicker() {
    ui['page-options'].replaceChildren();
    const groups = [['case-study', 'Case studies'], ['page', 'Main pages'], ['playground-item', 'Prototypes']];
    for (const [kind, label] of groups) {
        const pages = state.pages.filter(page => kind === 'page' ? !['case-study', 'playground-item'].includes(page.kind) : page.kind === kind);
        if (!pages.length) continue;
        const group = element('section', 'page-group');
        group.append(element('h3', 'eyebrow', label));
        for (const page of pages) {
            const choice = element('button', 'page-choice', page.name + (page.draft ? ' / draft' : ''));
            choice.type = 'button';
            if (page.id === state.project) choice.setAttribute('aria-current', 'true');
            choice.addEventListener('click', () => { closePagePicker(true); switchPage(page.id); });
            group.append(choice);
        }
        ui['page-options'].append(group);
    }
}

async function load() {
    state.loading = true;
    previewRequest += 1;
    state.previewReady = false;
    ui['form-scroll'].inert = true;
    ui.sections.inert = true;
    ui.preview.src = 'about:blank';
    updateStatus();
    try {
        const result = await request('project?project=' + encodeURIComponent(state.project));
        state.document = result.document;
        state.catalog = result.catalog;
        state.saved = structuredClone(result.document);
        state.revision = result.revision;
        state.token = result.token;
        state.past = []; state.future = []; state.inlineActive = false;
        state.editVersion = 0; state.previewVersion = 0; state.previewReady = false;
        ui['page-name'].textContent = result.document.name;
        ui.preview.title = result.document.name + ' draft preview';
        ui['add-section'].hidden = !composable();
        state.pages = result.pages;
        renderPagePicker();
        history.replaceState(null, '', '/__editor/?page=' + encodeURIComponent(state.project));
        document.title = 'FURTUNA / ' + result.document.name + ' editor';
        notice();
        ui.workspace.setAttribute('aria-busy', 'false');
        outline(); chooseSection('hero'); updateStatus();
        state.loading = false;
        updateStatus();
        await refreshPreview();
        return true;
    } catch (error) { notice(error.message, true); return false; }
    finally {
        state.loading = false;
        ui['form-scroll'].inert = false;
        ui.sections.inert = false;
        updateStatus();
    }
}
async function switchPage(project) {
    if (state.loading || state.busy || project === state.project) return;
    if (!await flushInlineEdit() || dirty() && !confirm('Switch pages and discard the unsaved draft? Save locally first if you want to keep it.')) return;
    const previous = state.project;
    state.project = project;
    if (!await load()) state.project = previous;
}
function closePagePicker(restoreFocus = false) {
    ui['page-picker'].open = false;
    if (restoreFocus) ui['page-select'].focus();
}
ui['page-select'].addEventListener('click', event => {
    if (ui['page-select'].getAttribute('aria-disabled') === 'true') event.preventDefault();
});
ui['page-picker'].addEventListener('keydown', event => {
    if (event.key === 'Escape' && ui['page-picker'].open) {
        event.preventDefault();
        closePagePicker(true);
    }
});
ui['page-picker'].addEventListener('focusout', event => {
    if (!ui['page-picker'].contains(event.relatedTarget)) closePagePicker();
});
document.addEventListener('pointerdown', event => {
    if (ui['page-picker'].open && !ui['page-picker'].contains(event.target)) closePagePicker();
});
ui['new-case'].addEventListener('click', () => { ui['new-case-error'].textContent = ''; ui['new-case-dialog'].showModal(); });
ui['close-new-case'].addEventListener('click', () => ui['new-case-dialog'].close());
ui['new-case-name'].addEventListener('input', () => {
    if (!ui['new-case-slug'].dataset.edited) ui['new-case-slug'].value = ui['new-case-name'].value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
});
ui['new-case-slug'].addEventListener('input', () => { ui['new-case-slug'].dataset.edited = 'true'; });
ui['new-case-form'].addEventListener('submit', async event => {
    event.preventDefault();
    if (!await flushInlineEdit() || dirty() && !confirm('Create a new case study and discard the current unsaved draft?')) return;
    ui['create-case'].disabled = true;
    try {
        const result = await request('create', {name:ui['new-case-name'].value, slug:ui['new-case-slug'].value});
        ui['new-case-dialog'].close(); ui['new-case-form'].reset(); delete ui['new-case-slug'].dataset.edited;
        state.project = result.project; await load();
    } catch (error) { ui['new-case-error'].textContent = error.message; }
    finally { ui['create-case'].disabled = false; }
});
load();
