// Click-to-load players on band pages (templates/_partials/band_zone.html).
// Nothing is requested from Bandcamp, Spotify, YouTube or SoundCloud until
// the visitor clicks: the button is swapped for the provider's iframe then.
// The server already rebuilt each player URL from recognised parts
// (services/bands.embed_src); the host check here is a second fence, and
// the CSP's frame-src is the third.
(function () {
    const ALLOWED = [
        'https://bandcamp.com/',
        'https://open.spotify.com/',
        'https://www.youtube-nocookie.com/',
        'https://w.soundcloud.com/',
    ];

    document.addEventListener('click', function (event) {
        const button = event.target.closest('.band-embed-load');
        if (!button) return;
        const box = button.closest('.band-embed');
        if (!box || box.closest('[data-preview]')) return;
        const src = box.dataset.src || '';
        if (!ALLOWED.some(function (prefix) { return src.startsWith(prefix); })) return;
        const frame = document.createElement('iframe');
        frame.src = src;
        frame.className = 'band-embed-frame';
        frame.dataset.provider = box.dataset.provider || '';
        if (box.dataset.height) frame.height = box.dataset.height;
        frame.title = button.textContent.trim();
        frame.allow = 'autoplay; encrypted-media; fullscreen; picture-in-picture';
        box.replaceChildren(frame);
    });
}());
