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
// opts: { placeholder, noResultsText }
window.makeFreePicker = function (select, catalog, opts) {
    const picker = new Choices(select, {
        removeItemButton: true,
        shouldSort: false,
        searchResultLimit: 20,
        allowHTML: false,
        duplicateItemsAllowed: false,
        placeholderValue: opts.placeholder,
        noResultsText: opts.noResultsText,
    });
    // The <select>'s own options are the current genres (already selected).
    const current = new Set(Array.from(select.options).map(o => o.value.toLowerCase()));
    picker.setChoices(
        catalog
            .filter(g => !current.has(g.toLowerCase()))
            .map(g => ({ value: g, label: g })),
        'value', 'label', false
    );

    const input = picker.input.element;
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
        if (label && label.includes(typed.toLowerCase())) return; // Choices picks it
        e.preventDefault();
        e.stopPropagation();
        const chosen = picker.getValue(true).map(v => v.toLowerCase());
        if (!chosen.includes(typed.toLowerCase())) {
            picker.setChoices([{ value: typed, label: typed, selected: true }], 'value', 'label', false);
        }
        picker.clearInput();
        picker.hideDropdown();
    }, true);
    return picker;
};

window.makeGenrePicker = function (select, catalog, msg) {
    return window.makeFreePicker(select, catalog, {
        placeholder: msg.genrePlaceholder,
        noResultsText: msg.pressEnterToAdd,
    });
};
