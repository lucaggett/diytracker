// Keeps the scroll position across a form POST that redirects back to the
// same page (the review queue and its duplicates list): approving or deleting
// a row far down a long queue would otherwise land the admin at the top again.
//
// The position is noted when a POST form on the page submits, and restored on
// the next load of the same path in this tab. It is used once and ignored
// after ten minutes, so opening the page later starts at the top as usual.
(function () {
    var KEY = 'keepScroll:' + location.pathname;
    var MAX_AGE_MS = 10 * 60 * 1000;

    function storage() {
        try {
            return window.sessionStorage;
        } catch (e) {
            return null; // storage blocked: the page just starts at the top
        }
    }

    var store = storage();
    if (!store) return;

    var saved = null;
    try {
        saved = JSON.parse(store.getItem(KEY));
    } catch (e) {
        saved = null;
    }
    store.removeItem(KEY);

    if (saved && Date.now() - saved.at < MAX_AGE_MS) {
        var restore = function () {
            window.scrollTo(0, saved.y);
        };
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', restore);
        } else {
            restore();
        }
    }

    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (!form || (form.method || '').toLowerCase() !== 'post') return;
        try {
            store.setItem(KEY, JSON.stringify({ y: window.scrollY, at: Date.now() }));
        } catch (err) {
            return;
        }
        // Another handler (the data-confirm question in site.js) may still
        // cancel the submit; then nothing reloads and the note must go.
        setTimeout(function () {
            if (e.defaultPrevented) store.removeItem(KEY);
        }, 0);
    });
})();
