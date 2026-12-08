// Behaviour shared by every page, bound with listeners on the document instead
// of inline on…= attributes: the Content-Security-Policy forbids those
// (services/security.py). Loaded with `defer` by both base layouts.
//
//   data-confirm="Question?"   on a <form>: ask before it submits.
//                              on a button or link: ask before the click acts.
//   data-select-on-click       on an <input>: select its text when clicked.
//   data-copy="text"           on a button: copy the text to the clipboard,
//                              show ✓ briefly, then data-copied-label (or the
//                              button's own text) again.
(function () {
  'use strict';

  document.addEventListener('submit', function (e) {
    var form = e.target;
    var question = form.getAttribute && form.getAttribute('data-confirm');
    if (question && !window.confirm(question)) {
      e.preventDefault();
    }
  });

  document.addEventListener('click', function (e) {
    var target = e.target instanceof Element ? e.target : null;
    if (!target) return;

    var confirmable = target.closest('[data-confirm]:not(form)');
    if (confirmable && !window.confirm(confirmable.getAttribute('data-confirm'))) {
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }

    var selectable = target.closest('[data-select-on-click]');
    if (selectable && typeof selectable.select === 'function') {
      selectable.select();
    }

    var copier = target.closest('[data-copy]');
    if (copier && navigator.clipboard) {
      var label = copier.getAttribute('data-copied-label') || copier.textContent;
      navigator.clipboard.writeText(copier.getAttribute('data-copy')).then(function () {
        copier.textContent = '✓';
        setTimeout(function () { copier.textContent = label; }, 1500);
      });
    }
  });
})();
