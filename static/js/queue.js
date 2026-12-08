// Autofill for the queue's "Approve with changes" rows
// (templates/event_queue.html). The page sets window.QUEUE_CONFIG first.
//   - Genre: the same picker as the event form (static/js/genre_picker.js),
//     offering the catalog's listed genres. It is set up when a row is first opened, so a
//     long queue doesn't build one picker per row up front.
//   - Venue: the name field suggests known venues; picking one fills city,
//     postal code, canton and street, so approval matches that venue.
document.addEventListener('DOMContentLoaded', function () {
    const cfg = window.QUEUE_CONFIG || {};
    const msg = cfg.messages || {};

    let genresRequest = null;
    function catalogGenres() {
        if (!genresRequest) {
            genresRequest = fetch(cfg.genresUrl)
                .then(r => r.json())
                .then(data => data.genres)
                .catch(() => []);
        }
        return genresRequest;
    }

    function setUpGenrePicker(select) {
        if (select.dataset.pickerReady) return;
        select.dataset.pickerReady = '1';
        catalogGenres().then(genres => window.makeGenrePicker(select, genres, msg));
    }

    document.querySelectorAll('[data-toggle-edit]').forEach(function (btn) {
        btn.addEventListener('click', function () {
            const row = document.getElementById(btn.dataset.toggleEdit);
            row.querySelectorAll('select[data-genre-picker]').forEach(setUpGenrePicker);
        });
    });

    // Venue suggestions, loaded once on first focus of any venue field.
    const datalist = document.getElementById('queue-venues');
    let venues = null;
    function loadVenues() {
        if (venues) return;
        venues = [];
        fetch(cfg.venuesUrl)
            .then(r => r.json())
            .then(data => {
                venues = data.venues;
                const seen = new Set();
                venues.forEach(v => {
                    const key = v.name + '\u0000' + v.city;
                    if (seen.has(key)) return;
                    seen.add(key);
                    const option = document.createElement('option');
                    option.value = v.name;
                    option.label = v.city || '';
                    datalist.appendChild(option);
                });
            })
            .catch(() => {});
    }

    function fill(form, name, value) {
        const field = form.elements[name];
        if (field && value) field.value = value;
    }

    document.querySelectorAll('[data-venue-autofill]').forEach(function (input) {
        input.addEventListener('focus', loadVenues);
        input.addEventListener('change', function () {
            if (!venues) return;
            const name = input.value.trim().toLowerCase();
            const matches = venues.filter(v => (v.name || '').trim().toLowerCase() === name);
            if (!matches.length) return;
            // Several venues share the name: prefer the one in the city typed.
            const city = (input.form.elements.override_city.value || '').trim().toLowerCase();
            const venue = matches.length === 1
                ? matches[0]
                : matches.find(v => (v.city || '').trim().toLowerCase() === city);
            if (!venue) return;
            input.value = venue.name;
            fill(input.form, 'override_city', venue.city);
            fill(input.form, 'override_postal_code', venue.plz);
            fill(input.form, 'override_region', venue.canton);
            fill(input.form, 'override_street_address', venue.address);
        });
    });
});
