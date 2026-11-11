'use strict';

(() => {
    if (window.parent === window) {
        document.querySelectorAll('[data-editor-section], [data-editor-field]').forEach(node => { node.removeAttribute('data-editor-section'); node.removeAttribute('data-editor-field'); });
        return;
    }
    const configuration = JSON.parse(document.getElementById('editor-preview-data').textContent);
    const sections = Array.from(document.querySelectorAll('[data-editor-section]'));
    const selectionBox = document.createElement('div');
    selectionBox.id = 'editor-selection-box';
    selectionBox.setAttribute('aria-hidden', 'true');
    selectionBox.hidden = true;
    for (let i = 0; i < 4; i++) selectionBox.append(document.createElement('span'));
    const toolbar = document.createElement('div');
    toolbar.id = 'editor-section-toolbar';
    toolbar.setAttribute('role', 'toolbar');
    toolbar.setAttribute('aria-label', 'Selected section controls');
    let selected = null;
    let surface = null;
    let scrollRequest = 0;
    let dragging = null;
    let editing = null;
    const controls = {};

    function send(action, extra = {}) {
        if (selected) window.parent.postMessage({ type: 'furtuna-composer', action, id: selected.dataset.editorSection, ...extra }, location.origin);
    }
    for (const [action, label] of [
        ['drag', 'Drag selected section'], ['up', 'Move section up'], ['down', 'Move section down'],
        ['insert', 'Insert section'], ['duplicate', 'Duplicate section'], ['remove', 'Delete section']
    ]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.title = label;
        button.setAttribute('aria-label', label);
        const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        const use = document.createElementNS(icon.namespaceURI, 'use');
        icon.setAttribute('viewBox', '0 0 24 24');
        icon.setAttribute('aria-hidden', 'true');
        use.setAttribute('href', '/__editor/preview-icons.svg#' + action);
        icon.append(use);
        button.append(icon);
        if (action === 'drag') {
            button.draggable = true;
            button.className = 'editor-drag-handle';
            button.addEventListener('dragstart', event => {
                dragging = selected.dataset.editorSection;
                event.dataTransfer.setData('text/plain', dragging);
                event.dataTransfer.effectAllowed = 'move';
            });
        } else button.addEventListener('click', () => send(action));
        toolbar.append(button); controls[action] = button;
    }
    toolbar.hidden = true;
    const hint = document.createElement('span');
    hint.id = 'editor-inline-hint';
    hint.setAttribute('role', 'status');
    hint.textContent = 'Double-click text to edit. Enter applies; Escape cancels.';
    document.body.append(selectionBox, toolbar, hint);
    const geometryObserver = new ResizeObserver(positionToolbar);
    geometryObserver.observe(document.body);

    function positionToolbar() {
        if (!surface) return;
        const rect = surface.getBoundingClientRect();
        const viewport = document.documentElement;
        const visible = rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < viewport.clientHeight;
        selectionBox.hidden = !visible;
        toolbar.hidden = !visible || configuration.composable === false;
        if (!visible) return;

        const inset = 5;
        const boxLeft = Math.max(inset, rect.left - inset);
        const boxRight = Math.min(viewport.clientWidth - inset, rect.right + inset);
        selectionBox.style.left = boxLeft + 'px';
        selectionBox.style.top = rect.top - inset + 'px';
        selectionBox.style.width = Math.max(0, boxRight - boxLeft) + 'px';
        selectionBox.style.height = rect.height + 2 * inset + 'px';
        if (toolbar.hidden) return;

        const margin = 12;
        const gap = 16;
        const left = rect.left - inset - gap - toolbar.offsetWidth;
        toolbar.style.left = Math.max(margin, left) + 'px';
        const minTop = viewport.clientHeight > toolbar.offsetHeight + 94 ? 82 : margin;
        toolbar.style.top = Math.max(minTop, Math.min(rect.top, viewport.clientHeight - toolbar.offsetHeight - margin)) + 'px';
    }

    async function select(target, scroll) {
        const request = ++scrollRequest;
        selected = target;
        if (surface && surface !== document.body) geometryObserver.unobserve(surface);
        surface = target.matches('.cs-txt-main-left, .cs-txt-main-right') ? target.querySelector(':scope > ._content') || target : target;
        geometryObserver.observe(surface);
        sections.forEach(section => section.toggleAttribute('data-editor-selected', section === target));
        const index = sections.indexOf(target);
        const locked = configuration.composable === false || target.dataset.editorSection === 'hero';
        controls.drag.disabled = locked; controls.drag.draggable = !locked;
        controls.up.disabled = locked || index <= 1;
        controls.down.disabled = locked || index === sections.length - 1;
        controls.remove.disabled = locked; controls.duplicate.disabled = locked;
        controls.insert.disabled = configuration.composable === false;
        positionToolbar();
        if (!scroll || editing) return;
        const earlierMedia = Array.from(document.querySelectorAll('img, video')).filter(media => media.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING);
        await Promise.race([
            Promise.all(earlierMedia.map(media => {
                if (media.tagName === 'IMG' ? media.complete : media.readyState >= 1) return;
                return new Promise(resolve => {
                    media.addEventListener(media.tagName === 'IMG' ? 'load' : 'loadedmetadata', resolve, { once: true });
                    media.addEventListener('error', resolve, { once: true });
                });
            })), new Promise(resolve => setTimeout(resolve, 4000))
        ]);
        await document.fonts.ready;
        if (request !== scrollRequest) return;
        requestAnimationFrame(() => {
            const top = target.getBoundingClientRect().top + window.scrollY - 140;
            if (typeof lenis !== 'undefined') lenis.scrollTo(top, { immediate: true, force: true });
            else window.scrollTo(0, top);
            positionToolbar();
        });
    }

    window.addEventListener('message', event => {
        if (event.origin !== location.origin || event.source !== window.parent) return;
        if (event.data?.type === 'furtuna-editor-flush') {
            finishEditing(false);
            window.parent.postMessage({type:'furtuna-editor-flushed', request: event.data.request}, location.origin);
            return;
        }
        if (event.data?.type !== 'furtuna-editor-section') return;
        const target = sections.find(section => section.dataset.editorSection === event.data.id);
        if (target) select(target, event.data.scroll !== false);
    });
    document.addEventListener('click', event => {
        if (toolbar.contains(event.target)) return;
        if (event.target.closest('a')) event.preventDefault();
        const prototype = event.target.closest('[data-playground-slug]');
        if (prototype) {
            window.parent.postMessage({type:'furtuna-open-page', project:'prototype-' + prototype.dataset.playgroundSlug}, location.origin);
            return;
        }
        const section = event.target.closest('[data-editor-section]');
        if (section) {
            select(section, false);
            send('select');
        }
    }, true);
    function finishEditing(cancel) {
        if (!editing) return;
        const current = editing;
        editing = null;
        const value = cancel ? current.before : current.node.textContent;
        current.node.removeEventListener('blur', current.blur);
        current.node.removeEventListener('keydown', current.keydown);
        current.node.removeEventListener('paste', current.paste);
        current.node.removeAttribute('contenteditable');
        current.node.classList.remove('editor-inline-active');
        if (current.role === null) current.node.removeAttribute('role'); else current.node.setAttribute('role', current.role);
        if (current.ariaLabel === null) current.node.removeAttribute('aria-label'); else current.node.setAttribute('aria-label', value);
        current.node.textContent = value;
        configuration.texts[current.id].value = value;
        hint.textContent = 'Double-click text to edit. Enter applies; Escape cancels.';
        window.parent.postMessage({type:'furtuna-composer', action:'inline-text', id:current.section, field:current.id, language:configuration.language, value}, location.origin);
        positionToolbar();
    }

    document.addEventListener('dblclick', event => {
        const node = event.target.closest('[data-editor-field]');
        if (!node || toolbar.contains(node) || editing?.node === node) return;
        const definition = configuration.texts[node.dataset.editorField];
        if (!definition) return;
        event.preventDefault();
        finishEditing(false);
        const section = node.closest('[data-editor-section]');
        select(section, false);
        send('select');
        let caret = definition.value.length;
        const selection = window.getSelection();
        if (selection.rangeCount && node.contains(selection.anchorNode)) {
            const range = document.createRange();
            range.selectNodeContents(node);
            range.setEnd(selection.anchorNode, selection.anchorOffset);
            caret = Math.min(caret, range.toString().length);
        }
        editing = {node, id:node.dataset.editorField, section:section.dataset.editorSection, before:definition.value, role:node.getAttribute('role'), ariaLabel:node.getAttribute('aria-label')};
        node.textContent = definition.value;
        node.contentEditable = 'true';
        node.classList.add('editor-inline-active');
        node.setAttribute('role', 'textbox');
        node.setAttribute('aria-label', 'Edit ' + definition.label);
        node.spellcheck = true;
        node.lang = configuration.language;
        editing.blur = () => finishEditing(false);
        editing.keydown = event => {
            if (event.isComposing) return;
            if (event.key === 'Escape' || event.key === 'Enter') { event.preventDefault(); finishEditing(event.key === 'Escape'); }
            if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') { event.preventDefault(); finishEditing(false); send('save'); }
        };
        editing.paste = event => {
            event.preventDefault();
            const text = event.clipboardData.getData('text/plain').replace(/\s*\r?\n\s*/g, ' ');
            const selection = window.getSelection();
            if (!selection.rangeCount) return;
            const range = selection.getRangeAt(0);
            range.deleteContents();
            const inserted = document.createTextNode(text);
            range.insertNode(inserted); range.setStartAfter(inserted); range.collapse(true);
            selection.removeAllRanges(); selection.addRange(range);
        };
        node.addEventListener('blur', editing.blur);
        node.addEventListener('keydown', editing.keydown);
        node.addEventListener('paste', editing.paste);
        node.focus();
        const range = document.createRange();
        if (node.firstChild) range.setStart(node.firstChild, caret); else range.selectNodeContents(node);
        range.collapse(true); selection.removeAllRanges(); selection.addRange(range);
        hint.textContent = 'Editing ' + definition.label + ' / Enter to apply / Escape to cancel';
        window.parent.postMessage({type:'furtuna-composer', action:'inline-start', id:section.dataset.editorSection}, location.origin);
    });
    document.addEventListener('dragover', event => {
        if (!dragging) return;
        const target = event.target.closest('[data-editor-section]');
        if (!target || target.dataset.editorSection === 'hero') return;
        event.preventDefault();
        sections.forEach(section => section.removeAttribute('data-editor-drop'));
        target.dataset.editorDrop = event.clientY < target.getBoundingClientRect().top + target.getBoundingClientRect().height / 2 ? 'before' : 'after';
    });
    document.addEventListener('drop', event => {
        if (!dragging) return;
        event.preventDefault();
        const target = event.target.closest('[data-editor-section]');
        if (target && target.dataset.editorSection !== dragging) send('drop', { target: target.dataset.editorSection, placement: target.dataset.editorDrop });
        dragging = null;
        sections.forEach(section => section.removeAttribute('data-editor-drop'));
    });
    document.addEventListener('dragend', () => { dragging = null; sections.forEach(section => section.removeAttribute('data-editor-drop')); });
    window.addEventListener('scroll', positionToolbar, { passive: true });
    window.addEventListener('resize', positionToolbar);
    document.addEventListener('load', positionToolbar, true);
    window.parent.postMessage({ type: 'furtuna-preview-ready' }, location.origin);
})();
