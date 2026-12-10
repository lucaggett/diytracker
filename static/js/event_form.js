// Shared behaviour for the event form (templates/_partials/event_form.html),
// used by both the submit and the admin edit page. The page sets
// window.EVENT_FORM_CONFIG before including this script:
//   preselectedVenueId: venue id to preselect (edit page), or null
//   preselectedGenres:  genre tokens already on the event (edit page)
//   preselectedTags:    tag names already on the event (edit page)
//   messages:           translated strings (see the partial)
//   bandsUrl:           the acts picker's band names (/api/band_names)
// Field ids are the WTForms defaults from EventForm (id == field name).
document.addEventListener('DOMContentLoaded', function () {
    const cfg = window.EVENT_FORM_CONFIG || {};
    const msg = cfg.messages || {};
    const preselectedGenres = cfg.preselectedGenres || [];

    // Genre picker (static/js/genre_picker.js), the catalog from /get_genres.
    const genreSelect = document.getElementById('genre');
    // The event's own genres (edit page) start selected, unlisted ones too.
    preselectedGenres.forEach(g => {
        if (!Array.from(genreSelect.options).some(o => o.value === g)) {
            genreSelect.add(new Option(g, g, true, true));
        }
    });
    fetch('/get_genres')
        .then(r => r.json())
        .then(data => window.makeGenrePicker(genreSelect, data.genres, msg))
        .catch(() => window.makeGenrePicker(genreSelect, [], msg));

    // Tag picker: the same free entry, the catalog from /get_tags. A typed
    // name that isn't a tag yet becomes one when the form is saved.
    const tagSelect = document.getElementById('tags');
    (cfg.preselectedTags || []).forEach(t => {
        if (!Array.from(tagSelect.options).some(o => o.value === t)) {
            tagSelect.add(new Option(t, t, true, true));
        }
    });
    const tagOpts = { placeholder: msg.tagPlaceholder, noResultsText: msg.pressEnterToAdd };
    fetch('/get_tags')
        .then(r => r.json())
        .then(data => window.makeFreePicker(tagSelect, data.tags, tagOpts))
        .catch(() => window.makeFreePicker(tagSelect, [], tagOpts));

    // Acts picker: one item per act, suggesting the known bands. The acts
    // textarea stays the field that posts (and works without JS); it is
    // hidden and rewritten one act per line whenever the picker changes,
    // and its input event keeps the band picker (band_picker.js) live.
    const actsArea = document.getElementById('acts');
    if (actsArea) {
        // A line-up's acts: split at newlines and at commas outside brackets,
        // as services/acts.split_lineup does ("Foo (Grind, DE), Bar").
        const splitActs = text => {
            const out = [];
            text.split('\n').forEach(line => {
                let depth = 0;
                let piece = '';
                for (const ch of line) {
                    if ('([{'.includes(ch)) depth++;
                    if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
                    if (ch === ',' && depth === 0) { out.push(piece); piece = ''; } else piece += ch;
                }
                out.push(piece);
            });
            return out.map(a => a.trim()).filter(Boolean);
        };

        const actsSelect = document.createElement('select');
        actsSelect.multiple = true;
        actsSelect.setAttribute('aria-label', document.querySelector('label[for="acts"]')?.textContent.trim() || 'Acts');
        splitActs(actsArea.value).forEach(a => actsSelect.add(new Option(a, a, true, true)));
        actsArea.after(actsSelect);
        actsArea.hidden = true;

        const actOpts = {
            placeholder: msg.actPlaceholder,
            noResultsText: msg.pressEnterToAdd,
            strictEnter: true,
            split: splitActs,
            tightSearch: true,
        };
        let actsPicker = null;
        const syncActs = () => {
            // Untouched, the stored line-up is posted exactly as it was.
            actsArea.value = actsPicker.getValue(true).join('\n');
            actsArea.dispatchEvent(new Event('input', { bubbles: true }));
        };
        const startActs = catalog => {
            actsPicker = window.makeFreePicker(actsSelect, catalog, actOpts);
            actsSelect.addEventListener('addItem', syncActs);
            actsSelect.addEventListener('removeItem', syncActs);
        };
        fetch(cfg.bandsUrl, { headers: { Accept: 'application/json' } })
            .then(r => (r.ok ? r.json() : { bands: [] }))
            .then(data => startActs(data.bands || []))
            .catch(() => startActs([]));

        // An act typed but not yet entered still counts when the form is sent.
        actsArea.form.addEventListener('submit', () => {
            if (actsPicker && actsPicker.addTyped()) syncActs();
        });
    }

    // Flatpickr for the date, end-date and doors-time fields
    flatpickr('#date', {
        altInput: true,
        altFormat: 'F j, Y',
        dateFormat: 'Y-m-d'
    });
    flatpickr('#end_date', {
        altInput: true,
        altFormat: 'F j, Y',
        dateFormat: 'Y-m-d'
    });
    flatpickr('#doors', {
        enableTime: true,
        noCalendar: true,
        dateFormat: 'H:i',
        time_24hr: true
    });

    // Festival toggle: update end-date label
    const festivalCheckbox = document.getElementById('is_festival');
    const endDateLabel = document.getElementById('end-date-label');
    festivalCheckbox.addEventListener('change', function () {
        if (festivalCheckbox.checked) {
            endDateLabel.innerHTML = msg.endDate + ' <span class="normal-case text-bleed">' + msg.requiredForFestivals + '</span>';
        } else {
            endDateLabel.innerHTML = msg.endDate + ' <span class="normal-case text-smudge">' + msg.optional + '</span>';
        }
    });

    // Flyer preview
    const flyerInput = document.getElementById('flyer');
    const flyerPreview = document.getElementById('flyer-preview');
    flyerInput.addEventListener('change', function (event) {
        flyerPreview.innerHTML = '';
        const file = event.target.files[0];
        if (file && (file.type === 'image/jpeg' || file.type === 'image/png')) {
            const reader = new FileReader();
            reader.onload = function (e) {
                const img = document.createElement('img');
                img.src = e.target.result;
                img.alt = msg.flyerPreviewAlt;
                img.classList.add('max-w-xs', 'mt-2', 'border-2', 'border-ink');
                flyerPreview.appendChild(img);
            };
            reader.readAsDataURL(file);
        } else {
            flyerPreview.innerHTML = '<p class="text-bleed text-xs font-mono">' + msg.uploadJpgPng + '</p>';
        }
    });

    // Venue picker: Choices over the nameless <select>, searchable by name
    // and city. It drives the hidden venue_id input (rendered by
    // form.hidden_tag()), which is what the route reads.
    let venues = [];
    const venueIdInput = document.getElementById('venue_id');
    const venueSelect = document.getElementById('venue-select');
    const venueFieldIds = ['venue_name', 'venue_address', 'venue_city', 'venue_plz', 'venue_canton', 'venue_coords'];
    const venuePicker = new Choices(venueSelect, {
        searchEnabled: true,
        shouldSort: false,
        searchResultLimit: 20,
        allowHTML: false,
        itemSelectText: '',
        searchPlaceholderValue: msg.venuePlaceholder,
        noResultsText: msg.venueNoResults,
        ...window.TIGHT_SEARCH,
    });

    function applyVenue(selectedValue) {
        venueIdInput.value = selectedValue;
        if (selectedValue === 'new') {
            venueFieldIds.forEach(id => document.getElementById(id).value = '');
            venueFieldIds.forEach(id => document.getElementById(id).readOnly = false);
            return;
        }
        const selectedVenue = venues.find(v => String(v.id) === String(selectedValue));
        if (selectedVenue) {
            document.getElementById('venue_name').value = selectedVenue.name || '';
            document.getElementById('venue_address').value = selectedVenue.address || '';
            document.getElementById('venue_city').value = selectedVenue.city || '';
            document.getElementById('venue_plz').value = selectedVenue.plz || '';
            document.getElementById('venue_canton').value = selectedVenue.canton || '';
            document.getElementById('venue_coords').value = selectedVenue.coords || '';
            venueFieldIds.forEach(id => document.getElementById(id).readOnly = true);
        }
    }

    fetch('/get_venues')
        .then(r => r.json())
        .then(data => {
            venues = data.venues;
            venuePicker.setChoices(
                venues.map(v => window.searchableChoice(String(v.id), `${v.name} - ${v.city}`)),
                'value', 'label', false
            );
            if (cfg.preselectedVenueId && venues.some(v => String(v.id) === String(cfg.preselectedVenueId))) {
                venuePicker.setChoiceByValue(String(cfg.preselectedVenueId));
                applyVenue(String(cfg.preselectedVenueId));
            }
        })
        .catch(err => console.error('Error fetching venues:', err));

    venueSelect.addEventListener('change', () => applyVenue(venuePicker.getValue(true)));
});
