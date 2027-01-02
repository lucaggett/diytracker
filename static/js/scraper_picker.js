// Runs inside the venue's page, in the builder's sandboxed frame. It turns
// clicks into selectors and highlights matches; builder.js does the rest.
(() => {
  let mode = null; // "item" or a field name
  let config = { item: "", fields: {} };

  const style = document.createElement("style");
  style.textContent = `
    * { cursor: crosshair !important; }
    [data-bt-item] { outline: 2px solid #1a73e8 !important; outline-offset: 2px; }
    [data-bt-field] { outline: 2px dashed #d93025 !important; background: rgba(217,48,37,.15) !important; }
    [data-bt-hover] { outline: 3px solid #f9ab00 !important; }`;
  document.head.append(style);

  const all = (selector, root = document) => {
    try {
      return selector ? [...root.querySelectorAll(selector)] : [];
    } catch {
      return [];
    }
  };
  const one = (selector, root) => (selector === "" ? root : all(selector, root)[0]);

  // Ways to name an element, most specific first.
  const names = (el) => {
    const tag = el.localName;
    const classes = [...el.classList].map((c) => "." + CSS.escape(c));
    const own = [...new Set([tag + classes.join(""), ...classes.map((c) => tag + c)])];
    const parent = el.parentElement;
    if (!parent || parent === document.documentElement) return own;
    const above = parent.localName + [...parent.classList].map((c) => "." + CSS.escape(c)).join("");
    return [...own.filter((s) => s !== tag), `${above} > ${tag}`, tag];
  };

  // For every element from the clicked one up to <body>: the selector that
  // covers most of its siblings, so "event odd" also finds "event even".
  const itemLevels = (target) => {
    const levels = [];
    for (let el = target; el && el !== document.body; el = el.parentElement) {
      let best = null;
      for (const selector of names(el)) {
        // A bare tag name matches all over the page.
        if (selector === el.localName) continue;
        const siblings = [...el.parentElement.children].filter((s) => s.matches(selector)).length;
        if (!best || siblings > best.siblings) best = { selector, siblings };
      }
      if (best) levels.push(best);
    }
    // An event block is what repeats most often side by side.
    let start = 0;
    levels.forEach((l, i) => {
      if (l.siblings >= levels[start].siblings) start = i;
    });
    return { levels: levels.map((l) => l.selector), start };
  };

  const position = (el, item) => {
    const steps = [];
    for (; el !== item; el = el.parentElement) {
      const same = [...el.parentElement.children].filter((s) => s.localName === el.localName);
      steps.unshift(`${el.localName}:nth-of-type(${same.indexOf(el) + 1})`);
    }
    return ":scope > " + steps.join(" > ");
  };

  // For every element from the clicked one up to the event block: the
  // selector that finds it here and something in most other blocks.
  const fieldLevels = (target, item) => {
    const items = all(config.item);
    const levels = [];
    for (let el = target; el !== item; el = el.parentElement) {
      let best = null;
      for (const selector of [...names(el), position(el, item)]) {
        if (one(selector, item) !== el) continue;
        const hits = items.filter((i) => one(selector, i)).length;
        if (!best || hits > best.hits) best = { selector, hits };
      }
      levels.push(best.selector);
    }
    levels.push("");
    return { levels, start: mode.endsWith("date") ? dateLevel(target, item) : 0 };
  };

  // Sites often split a date into <span>18</span><span>Dec</span>, so a click
  // hits a piece of it. Start at the smallest element with a machine-readable
  // date or with a number and a month (or two numbers).
  const dateLevel = (target, item) => {
    let level = 0;
    for (let el = target; ; el = el.parentElement, level++) {
      const text = el.innerText.replace(/\d{1,2}:\d{2}/g, "");
      if (el.dateTime || /\d\D+\d|\d\W*[^\W\d]{3}|(?<![^\W\d])(?!mon|tue|wed|thu|fri|sat|sun|lun|mar\b|mer|gio|jeu|ven|sam|dim|dom)[^\W\d]{3,}\W*\d/i.test(text)) return level;
      if (el === item) return 0;
    }
  };

  // Lists that fold out on a click: the text is in the page, only hidden. Show
  // it, as clicks select here. Scrapers read it either way.
  const unfolded = new WeakSet();
  const unfold = (item) => {
    if (item === document.body || unfolded.has(item)) return;
    unfolded.add(item);
    for (const el of [item, ...item.querySelectorAll("*")]) {
      if (el.localName === "details") el.open = true;
      if (el.localName === "style" || !(el.textContent.trim() || el.querySelector("img"))) continue;
      const now = getComputedStyle(el);
      const force = (name, value) => el.style.setProperty(name, value, "important");
      if (now.display === "none") force("display", "block");
      if (now.visibility !== "visible") force("visibility", "visible");
      if (now.opacity === "0") force("opacity", "1");
      if (now.overflowY !== "visible" && el.clientHeight === 0) {
        force("height", "auto");
        force("max-height", "none");
      }
    }
  };

  const highlight = () => {
    for (const name of ["data-bt-item", "data-bt-field"]) {
      for (const el of all(`[${name}]`)) el.removeAttribute(name);
    }
    const items = all(config.item);
    for (const item of items) {
      unfold(item);
      item.setAttribute("data-bt-item", "");
      for (const selector of Object.values(config.fields)) {
        if (selector) one(selector, item)?.setAttribute("data-bt-field", "");
      }
    }
    return items;
  };

  addEventListener("message", (e) => {
    if (e.source !== parent) return;
    ({ mode, config } = e.data);
    const items = highlight();
    if (e.data.scroll) items[0]?.scrollIntoView({ block: "center" });
  });

  // Capture phase and all of them: the page must not react to anything.
  for (const type of ["mousedown", "mouseup", "auxclick", "dblclick", "submit"]) {
    addEventListener(type, (e) => e.preventDefault(), true);
  }
  addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const target = e.target;
    if (!mode || target === document.body || target === document.documentElement) return;
    if (mode === "item") {
      parent.postMessage({ field: "item", ...itemLevels(target) }, "*");
      return;
    }
    const item = all(config.item).find((i) => i.contains(target));
    parent.postMessage(item ? { field: mode, ...fieldLevels(target, item) } : { outside: true }, "*");
  }, true);

  let hovered;
  addEventListener("mouseover", (e) => {
    hovered?.removeAttribute("data-bt-hover");
    hovered = e.target;
    hovered.setAttribute("data-bt-hover", "");
  }, true);

  parent.postMessage({ ready: true }, "*");
})();
