// Live band picker for the submit page (templates/_partials/event_form.html).
// As the acts are typed, asks /api/lineup_match what each name is: a known
// band (it joins it) or a new one, which gets a select (new band, its
// origin, or "same as" a close spelling) and a free "same as…" field with
// the #known-bands autocomplete. The fields post as band__<slug> and
// band_other__<slug>, the same as the queue's (services/acts.py).
// The page sets window.BAND_PICKER_CONFIG = {url, fields, messages}.
document.addEventListener('DOMContentLoaded', function () {
    const cfg = window.BAND_PICKER_CONFIG;
    const box = document.getElementById('band-picker');
    const acts = document.getElementById('acts');
    if (!cfg || !box || !acts) return;
    const name = document.getElementById('name');
    const msg = cfg.messages;
    const origins = { local: msg.local, foreign: msg.foreign, not_a_band: msg.notABand };
    // What was picked, by field name: survives re-renders while typing, and
    // comes back from the server when the page is sent back for an answer.
    const kept = Object.assign({}, cfg.fields || {});

    function fill(template, values) {
        // Placeholders come as {name}: see BAND_PICKER_CONFIG on the page.
        return template.replace(/\{(\w+)\}/g, (_m, key) => values[key]);
    }

    function el(tag, attrs, text) {
        const node = document.createElement(tag);
        Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function knownRow(li, item) {
        li.append(el('span', { title: msg.known }, '✓ ' + item.name));
        const bits = [];
        if (item.match.slug !== item.slug) bits.push('→ ' + item.match.name);
        bits.push(fill(msg.shows, { num: item.match.shows }));
        if (origins[item.match.origin]) bits.push(origins[item.match.origin]);
        li.append(el('span', { class: 'text-smudge' }, bits.join(' · ')));
    }

    function newRow(li, item) {
        const flagged = item.suggestions.length > 0;
        li.append(el('span', {
            class: flagged ? 'text-bleed font-semibold' : '',
            title: msg.unknown,
        }, (flagged ? '? ' : '+ ') + item.name));

        const select = el('select', {
            name: 'band__' + item.slug,
            'aria-label': fill(msg.whatIs, { name: item.name }),
            class: 'border border-ink/40 bg-paper px-1 text-xs',
        });
        const fromTag = origins[item.tag_origin]
            ? ' (' + origins[item.tag_origin] + ', ' + msg.fromTag + ')' : '';
        select.add(new Option(msg.newBand + fromTag, 'new'));
        select.add(new Option(msg.newLocal, 'new:local'));
        select.add(new Option(msg.newForeign, 'new:foreign'));
        item.suggestions.forEach(s => {
            select.add(new Option(fill(msg.sameAs, { name: s.name, num: s.shows }), s.slug));
        });
        if (kept[select.name]) select.value = kept[select.name];
        if (!select.value) select.value = 'new';  // a kept pick that no longer applies
        li.append(select);

        const other = el('input', {
            type: 'text',
            name: 'band_other__' + item.slug,
            list: 'known-bands',
            autocomplete: 'off',
            maxlength: '120',
            placeholder: msg.orSameAs,
            'aria-label': msg.sameBandAs,
            class: 'border border-ink/40 bg-paper px-1 text-xs w-36',
        });
        other.value = kept[other.name] || '';
        li.append(other);
    }

    // Collapsed by default: one summary line ("Bands: 2 new · check"),
    // opened only by whoever wants to sort the names. Nothing in it is
    // required, and an admin can do it later on /admin/bands. It stays open
    // once opened, and starts open when the page comes back with picks.
    let open = Object.values(kept).some(v => v && v !== 'new');

    function render(items) {
        box.replaceChildren();
        box.hidden = items.length === 0;
        if (!items.length) return;
        const fresh = items.filter(item => item.kind !== 'known').length;
        const details = el('details');
        details.open = open;
        details.addEventListener('toggle', () => { open = details.open; });
        const summary = el('summary', {
            class: 'cursor-pointer uppercase tracking-widest text-smudge font-semibold',
        }, msg.bands + ': ' + (fresh ? fill(msg.newCount, { num: fresh }) : msg.allKnown));
        details.append(summary);
        const list = el('ul', { class: 'space-y-1 mt-1' });
        items.forEach(item => {
            const li = el('li', { class: 'flex flex-wrap items-center gap-2' });
            (item.kind === 'known' ? knownRow : newRow)(li, item);
            list.append(li);
        });
        details.append(list);
        box.append(details);
    }

    box.addEventListener('change', e => { if (e.target.name) kept[e.target.name] = e.target.value; });
    box.addEventListener('input', e => { if (e.target.name) kept[e.target.name] = e.target.value; });

    let timer = null;
    let latest = 0;
    function refresh() {
        clearTimeout(timer);
        timer = setTimeout(() => {
            const ticket = ++latest;
            const params = new URLSearchParams({ acts: acts.value, name: name ? name.value : '' });
            if (!acts.value.trim()) { render([]); return; }
            fetch(cfg.url + '?' + params, { headers: { Accept: 'application/json' } })
                .then(r => (r.ok ? r.json() : { acts: [] }))
                .then(data => { if (ticket === latest) render(data.acts || []); })
                .catch(() => {});  // the picker is optional: posting without it is fine
        }, 350);
    }
    acts.addEventListener('input', refresh);
    if (name) name.addEventListener('input', refresh);
    if (acts.value.trim()) refresh();
});
