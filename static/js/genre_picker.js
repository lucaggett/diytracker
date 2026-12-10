// The free-entry pickers of the event form (event_form.js: genres and tags)
// and the queue's edit rows (queue.js: genres): Choices.js over a
// <select multiple>, offering a catalog of names, plus free text.
//
// Enter picks the highlighted suggestion when it contains what was typed
// ("black me" -> Black Metal). Otherwise it adds the text as typed: the
// server files an unknown genre as unlisted, for an admin to sort out, and
// creates an unknown tag.
// Choices' own addChoices option isn't used because it lets Enter add the
// typed text even when a suggestion matches.
//
// Choices searches with Fuse, which by default matches loosely and only
// near the start, and doesn't fold accents ("zur" finds Turnerwiese, not
// Zürich). Pickers with long lists (acts, venues) search a tighter way,
// over each choice's label and an accent-free copy of it.
window.foldAccents = text => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
window.searchableChoice = (value, label) => ({
    value, label, customProperties: { folded: window.foldAccents(label) },
});
window.TIGHT_SEARCH = {
    searchFields: ['label', 'customProperties.folded'],
    fuseOptions: { includeScore: true, threshold: 0.3, ignoreLocation: true },
};

// opts: { placeholder, noResultsText, strictEnter, split, tightSearch }
//   strictEnter: Enter takes a suggestion only when it is exactly what was
//                typed or was picked with the arrow keys (band names: "Mono"
//                must not become "Monolord").
//   split:       text -> [pieces], to add a typed list as several items.
//   tightSearch: search as TIGHT_SEARCH above.
window.makeFreePicker = function (select, catalog, opts) {
    const picker = new Choices(select, {
        removeItemButton: true,
        shouldSort: false,
        searchResultLimit: 20,
        allowHTML: false,
        duplicateItemsAllowed: false,
        placeholderValue: opts.placeholder,
        noResultsText: opts.noResultsText,
        ...(opts.tightSearch ? window.TIGHT_SEARCH : {}),
    });
    // Every value the picker holds, by lowercase: the <select>'s own options
    // (already selected), the catalog, and whatever gets typed in. Choices
    // ignores a second choice with a value it has, so a typed name that is
    // one of these must be selected, not added again.
    const values = new Map();
    Array.from(select.options).forEach(o => values.set(o.value.toLowerCase(), o.value));
    const fresh = catalog.filter(g => !values.has(g.toLowerCase()));
    fresh.forEach(g => values.set(g.toLowerCase(), g));
    picker.setChoices(
        fresh.map(g => window.searchableChoice(g, g)),
        'value', 'label', false
    );

    const input = picker.input.element;
    // Whether the highlighted suggestion was reached with the arrow keys.
    let navigated = false;
    input.addEventListener('keydown', e => {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') navigated = true;
    });
    input.addEventListener('input', () => { navigated = false; });

    // Adds the typed text as items, unless it is already in. Returns
    // whether there was any.
    picker.addTyped = function () {
        const typed = input.value.trim();
        if (!typed) return false;
        const pieces = opts.split ? opts.split(typed) : [typed];
        const chosen = new Set(picker.getValue(true).map(v => v.toLowerCase()));
        pieces.forEach(piece => {
            const key = piece.toLowerCase();
            if (chosen.has(key)) return;
            chosen.add(key);
            if (values.has(key)) {
                picker.setChoiceByValue(values.get(key));
            } else {
                values.set(key, piece);
                picker.setChoices(
                    [{ ...window.searchableChoice(piece, piece), selected: true }],
                    'value', 'label', false
                );
            }
        });
        picker.clearInput();
        picker.hideDropdown();
        navigated = false;
        return true;
    };

    // Choices handles Enter in the capture phase on its own container, so
    // this listens (capturing) one level up, to decide before it does.
    picker.containerOuter.element.parentElement.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' || e.target !== input) return;
        const typed = input.value.trim();
        if (!typed) return;
        const highlighted = picker.dropdown.element.querySelector(
            '.choices__item--selectable.is-highlighted[data-choice]'
        );
        const label = highlighted ? highlighted.textContent.trim().toLowerCase() : '';
        const takesSuggestion = opts.strictEnter
            ? label && (navigated || label === typed.toLowerCase())
            : label && label.includes(typed.toLowerCase());
        if (takesSuggestion) return; // Choices picks it
        e.preventDefault();
        e.stopPropagation();
        picker.addTyped();
    }, true);
    return picker;
};

window.makeGenrePicker = function (select, catalog, msg) {
    return window.makeFreePicker(select, catalog, {
        placeholder: msg.genrePlaceholder,
        noResultsText: msg.pressEnterToAdd,
    });
};
