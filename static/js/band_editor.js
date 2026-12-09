// Live preview for the band page editor (templates/band_edit.html).
// The preview is the real band zone partial; this keeps it in step with the
// form: theme colors as --band-* properties, the other theme choices as the
// same data-attributes the public CSS keys on, the bio, picked images (read
// as data: URLs, which the CSP allows), and the block list. It also runs
// the block list itself: add, remove, arrows and drag to reorder. Nothing
// here is trusted: the server validates the whole form again on save.
document.addEventListener('DOMContentLoaded', function () {
    const cfg = window.BAND_EDITOR_CONFIG || {};
    const form = document.getElementById('band-editor');
    const zone = document.getElementById('band-zone');
    const list = document.getElementById('block-list');
    if (!form || !zone || !list) return;
    const blocksBox = zone.querySelector('[data-band-blocks]');
    const platforms = cfg.platforms || [];

    // --- Theme --------------------------------------------------------------

    const COLOR_VARS = { bg: '--band-bg', text: '--band-text', accent: '--band-accent' };
    const ATTRS = {
        display_font: 'display', body_font: 'body', texture: 'texture',
        buttons: 'buttons', align: 'align',
    };

    function luminance(hex) {
        const c = [1, 3, 5].map(function (i) {
            const v = parseInt(hex.slice(i, i + 2), 16) / 255;
            return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
        });
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    }
    function contrast(a, b) {
        const la = luminance(a), lb = luminance(b);
        return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
    }
    function themeInput(name) {
        return form.querySelector('[data-theme="' + name + '"]');
    }

    const meter = document.getElementById('contrast-meter');
    function updateContrast() {
        const ratio = contrast(themeInput('bg').value, themeInput('text').value);
        const ok = ratio >= (cfg.minContrast || 4.5);
        meter.textContent = meter.dataset[ok ? 'ok' : 'bad'].replace('{ratio}', ratio.toFixed(1));
        meter.classList.toggle('text-bleed', !ok);
        meter.classList.toggle('font-bold', !ok);
    }

    function applyTheme(input) {
        const name = input.dataset.theme;
        if (COLOR_VARS[name]) {
            zone.style.setProperty(COLOR_VARS[name], input.value);
            const code = form.querySelector('[data-hex-for="' + name + '"]');
            if (code) code.textContent = input.value;
            if (name === 'accent') {
                const ink = contrast(input.value, '#0a0a0a') >= contrast(input.value, '#ffffff');
                zone.style.setProperty('--band-on-accent', ink ? '#0a0a0a' : '#ffffff');
            }
            updateContrast();
        } else if (ATTRS[name]) {
            zone.dataset[ATTRS[name]] = input.value;
        }
    }
    form.querySelectorAll('[data-theme]').forEach(function (input) {
        input.addEventListener('input', function () { applyTheme(input); });
        input.addEventListener('change', function () { applyTheme(input); });
    });
    updateContrast();

    document.querySelectorAll('.theme-preset').forEach(function (button) {
        button.addEventListener('click', function () {
            const preset = JSON.parse(button.dataset.preset);
            Object.keys(preset).forEach(function (name) {
                const input = themeInput(name);
                if (!input) return;
                input.value = preset[name];
                applyTheme(input);
            });
            markDirty();
        });
    });

    // --- Bio and images -------------------------------------------------------

    const bioInput = form.querySelector('[data-bio]');
    const bioOut = zone.querySelector('[data-band-bio]');
    if (bioInput && bioOut) {
        bioInput.addEventListener('input', function () {
            bioOut.textContent = bioInput.value;
            bioOut.hidden = !bioInput.value.trim();
        });
    }

    const IMAGES = { logo: '[data-band-logo]', header: '[data-band-header]' };
    Object.keys(IMAGES).forEach(function (key) {
        const input = form.querySelector('[data-image="' + key + '"]');
        const img = zone.querySelector(IMAGES[key]);
        const remove = form.querySelector('[data-remove="' + key + '"]');
        if (!input || !img) return;
        const original = img.getAttribute('src');
        input.addEventListener('change', function () {
            const file = input.files && input.files[0];
            if (!file || !file.type.startsWith('image/')) return;
            const reader = new FileReader();
            reader.onload = function () {
                img.src = reader.result;
                img.hidden = false;
                if (remove) remove.checked = false;
            };
            reader.readAsDataURL(file);
        });
        if (remove) {
            remove.addEventListener('change', function () {
                if (remove.checked) {
                    img.hidden = true;
                } else if (original) {
                    img.src = original;
                    img.hidden = false;
                }
            });
        }
    });

    // --- Blocks: the preview --------------------------------------------------

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }
    function hostOf(url) {
        try { return new URL(url).hostname.toLowerCase(); } catch (_e) { return ''; }
    }
    function platformOf(url) {
        const host = hostOf(url);
        for (const [suffix, name] of platforms) {
            if (host === suffix || host.endsWith('.' + suffix)) return name;
        }
        return null;
    }
    function providerOf(raw) {
        const text = raw.toLowerCase();
        if (text.includes('bandcamp.com')) return 'Bandcamp';
        if (text.includes('spotify.com')) return 'Spotify';
        if (text.includes('youtu')) return 'Youtube';
        if (text.includes('soundcloud.com')) return 'Soundcloud';
        return null;
    }

    function rowValues(row) {
        return {
            kind: row.dataset.kind,
            label: (row.querySelector('[name="block_label"]').value || '').trim(),
            url: (row.querySelector('[name="block_url"]').value || '').trim(),
        };
    }

    function renderBlocks() {
        blocksBox.querySelectorAll(':scope > :not(.band-next)').forEach(function (n) { n.remove(); });
        list.querySelectorAll('.block-row').forEach(function (row) {
            const b = rowValues(row);
            if (b.kind === 'divider') {
                blocksBox.append(el('hr', 'band-divider'));
            } else if (b.kind === 'heading') {
                if (b.label) blocksBox.append(el('h2', 'band-heading', b.label));
            } else if (b.kind === 'link') {
                if (!b.url && !b.label) return;
                const platform = platformOf(b.url);
                const text = b.label || platform || b.url.replace(/^https?:\/\//, '').replace(/\/$/, '');
                const a = el('a', 'band-btn');
                a.href = '#';
                a.append(el('span', 'band-btn-text', text));
                if (platform && platform !== text) a.append(el('span', 'band-platform', platform));
                blocksBox.append(a);
            } else if (b.kind === 'embed') {
                const provider = providerOf(b.url);
                if (!provider) return;
                const box = el('div', 'band-embed');
                const button = el('button', 'band-btn band-embed-load');
                button.type = 'button';
                button.append(el('span', 'band-btn-text', '▶ ' + (b.label || cfg.play)));
                button.append(el('span', 'band-platform', provider));
                box.append(button);
                blocksBox.append(box);
            }
        });
    }

    // --- Blocks: the editor list ----------------------------------------------

    function addRow(kind) {
        const max = parseInt(list.dataset.max, 10) || 40;
        if (list.children.length >= max) return;
        const template = document.getElementById('block-template-' + kind);
        if (!template) return;
        const row = template.content.firstElementChild.cloneNode(true);
        list.append(row);
        const first = row.querySelector('input:not([type="hidden"])');
        if (first) first.focus();
        renderBlocks();
        markDirty();
    }
    document.querySelectorAll('.add-block').forEach(function (button) {
        button.addEventListener('click', function () { addRow(button.dataset.kind); });
    });

    list.addEventListener('click', function (event) {
        const row = event.target.closest('.block-row');
        if (!row) return;
        if (event.target.closest('.block-remove')) {
            row.remove();
        } else if (event.target.closest('.block-up') && row.previousElementSibling) {
            row.previousElementSibling.before(row);
        } else if (event.target.closest('.block-down') && row.nextElementSibling) {
            row.nextElementSibling.after(row);
        } else {
            return;
        }
        renderBlocks();
        markDirty();
    });
    list.addEventListener('input', renderBlocks);

    // Drag to reorder. Rows are only draggable by their handle, so text in
    // the inputs can still be selected with the mouse.
    let dragged = null;
    list.addEventListener('mousedown', function (event) {
        const row = event.target.closest('.block-row');
        if (row) row.draggable = !!event.target.closest('.drag-handle');
    });
    list.addEventListener('dragstart', function (event) {
        dragged = event.target.closest('.block-row');
        if (!dragged) return;
        event.dataTransfer.effectAllowed = 'move';
        dragged.classList.add('opacity-50');
    });
    list.addEventListener('dragover', function (event) {
        if (!dragged) return;
        event.preventDefault();
        const over = event.target.closest('.block-row');
        if (!over || over === dragged) return;
        const box = over.getBoundingClientRect();
        if (event.clientY < box.top + box.height / 2) over.before(dragged);
        else over.after(dragged);
    });
    list.addEventListener('dragend', function () {
        if (!dragged) return;
        dragged.classList.remove('opacity-50');
        dragged = null;
        renderBlocks();
        markDirty();
    });

    // --- Unsaved changes --------------------------------------------------------

    const note = document.getElementById('unsaved-note');
    let dirty = false;
    function markDirty() {
        dirty = true;
        if (note) note.hidden = false;
    }
    form.addEventListener('input', markDirty);
    form.addEventListener('change', markDirty);
    form.addEventListener('submit', function () { dirty = false; });
    window.addEventListener('beforeunload', function (event) {
        if (!dirty) return;
        event.preventDefault();
        event.returnValue = cfg.confirmLeave || '';
    });

    renderBlocks();
});
