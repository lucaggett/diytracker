// The scraper builder around the venue's page. The page itself (picker.js)
// only reports which selectors a click could mean.
(() => {
  const root = document.getElementById("builder");
  const frame = document.getElementById("page");
  const hint = document.getElementById("hint");
  const summary = document.getElementById("summary");
  const table = document.getElementById("rows");
  const save = document.getElementById("save");
  const openDetail = document.getElementById("detail");
  const backToList = document.getElementById("list");
  const rows = Object.fromEntries(
    [...root.querySelectorAll(".pick")].map((el) => [el.dataset.field, el]),
  );
  const feeds = [...root.querySelectorAll("[data-feed-kind]")];

  const saved = JSON.parse(root.dataset.saved);
  const state = {
    kind: saved.kind || "html",
    feed_url: saved.feed_url,
    config: { item: saved.config.item || "", fields: { ...saved.config.fields }, detail: { ...saved.config.detail }, block: { ...saved.config.block } },
  };
  // jsonld has no address of its own; the button knows the page's.
  if (state.kind === "jsonld") {
    state.feed_url = feeds.find((b) => b.dataset.feedKind === "jsonld")?.dataset.feedUrl;
  }
  let mode = state.config.item ? null : "item";
  let view = null; // the link of the event whose own page is in the frame
  const levels = {}; // field -> {levels, at}: what wider/narrower step through

  const get = (field) => (field === "item" ? state.config.item || undefined : state.config.fields[field] ?? state.config.detail[field]);
  const shown = () => (view ? "detail" : "fields");
  // A field is read from the list or from the event's page, never both.
  const place = (field) => ["fields", "detail"].find((p) => field in state.config[p]);
  const set = (field, selector, where = place(field) || shown()) => {
    if (field === "item") state.config.item = selector || "";
    else {
      delete state.config.fields[field];
      delete state.config.detail[field];
      if (selector !== undefined) state.config[where][field] = selector;
    }
    state.kind = "html";
  };

  const HINTS = {
    item: "Click any event.",
    outside: "Click inside a blue frame.",
    event: "Choose a detail, then click it.",
    done: "",
  };
  const label = (field) => rows[field].querySelector("[data-do=pick]").textContent.replace(" *", "").toLowerCase();

  function show(scroll) {
    for (const [field, el] of Object.entries(rows)) {
      const [pick, input, wider, narrower, clear, note] = el.children;
      const value = get(field);
      const steps = levels[field];
      pick.setAttribute("aria-pressed", String(mode === field));
      pick.disabled = view ? !("onDetail" in el.dataset) : field !== "item" && !state.config.item;
      note.hidden = place(field) !== "detail";
      if (document.activeElement !== input) input.value = value ?? "";
      input.placeholder = value === "" ? (place(field) === "detail" ? "the whole page" : "the whole block") : "not set";
      input.disabled = field !== "item" && !state.config.item;
      wider.disabled = !steps || steps.at >= steps.levels.length - 1;
      narrower.disabled = !steps || steps.at <= 0;
      clear.disabled = value === undefined;
    }
    for (const b of feeds) {
      b.setAttribute("aria-pressed", String(b.dataset.feedKind === state.kind && b.dataset.feedUrl === state.feed_url));
    }
    openDetail.disabled = !state.config.item;
    openDetail.textContent = view ? "Open another event's page" : "Open an event's page";
    backToList.hidden = !view;
    hint.textContent = HINTS[mode] ||
      (mode ? `Click the ${label(mode)} ${view ? "on this page" : "in a blue frame"}.` : view ? HINTS.event : HINTS.done);
    // To the picker, an event's own page is a list with one block: its body.
    const config = view ? { item: "body", fields: state.config.detail } : state.config;
    // "*": the sandboxed frame has no origin to name. Nothing here is secret.
    frame.contentWindow.postMessage({ mode, config, scroll: scroll && !view }, "*");
    preview();
  }

  async function post(url, body) {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": root.dataset.csrf },
      body: JSON.stringify(body),
    });
    const type = response.headers.get("Content-Type") || "";
    if (type.includes("json")) return response.json();
    return { error: response.status === 429 ? "Too many requests. Wait a minute." : "That did not work. Reload the page and try again." };
  }

  let timer;
  let request = 0;
  function preview() {
    clearTimeout(timer);
    save.disabled = true;
    if (state.kind === "html" && !Object.keys(state.config.fields).length) {
      summary.textContent = state.config.item ? "Choose the title and the date." : "";
      table.hidden = true;
      return;
    }
    const current = ++request;
    timer = setTimeout(async () => {
      const result = await post(root.dataset.preview, state).catch(() => ({ error: "No connection." }));
      if (current === request) draw(result);
    }, 250);
  }

  function draw(result) {
    table.hidden = Boolean(result.error) || !result.rows.length;
    if (result.error) {
      summary.textContent = result.error;
      return;
    }
    const { skipped, blocked, good, upcoming } = result;
    summary.textContent =
      `${good} events, ${upcoming} upcoming` +
      (blocked ? `, ${blocked} blocked` : "") +
      (skipped ? `, ${skipped} without title or date` : "") +
      (Object.keys(state.config.detail).length && state.kind === "html" ? ". Details only for pages opened here." : ".");
    save.disabled = !(good || blocked);
    const columns = ["title", "date", "time", "end_date", "link", "price", "performers", "description"]
      .filter((c) => ["title", "date"].includes(c) || result.rows.some((r) => r[c]));
    const cell = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
    const head = document.createElement("tr");
    head.append(...columns.map((c) => cell("th", c.replace("_", " "))));
    table.tHead.replaceChildren(head);
    table.tBodies[0].replaceChildren(...result.rows.map((row) => {
      const tr = document.createElement("tr");
      tr.append(...columns.map((c) => {
        const missing = !row[c] && ["title", "date"].includes(c);
        const td = cell("td", missing ? "not found" : row[c]);
        if (missing) td.className = "error";
        return td;
      }));
      return tr;
    }));
  }

  // After the event block, lead on to title and date.
  const next = () => ["item", "title", "date"].find((f) => get(f) === undefined) || null;

  addEventListener("message", (e) => {
    if (e.source !== frame.contentWindow) return;
    if (e.data.ready) return show(true);
    if (e.data.outside) {
      hint.textContent = HINTS.outside;
      return;
    }
    const { field, levels: found, start } = e.data;
    if (!(field in rows) || !Array.isArray(found) || !found.length) return;
    levels[field] = { levels: found.map(String), at: start };
    set(field, levels[field].levels[start], shown());
    mode = view ? null : next();
    show();
  });

  for (const [field, el] of Object.entries(rows)) {
    el.addEventListener("click", (e) => {
      const action = e.target.dataset.do;
      const steps = levels[field];
      if (action === "pick") mode = mode === field ? null : field;
      else if (action === "clear") {
        set(field, undefined);
        delete levels[field];
      } else if (action === "wider" || action === "narrower") {
        steps.at += action === "wider" ? 1 : -1;
        set(field, steps.levels[steps.at]);
      } else return;
      show();
    });
    el.querySelector("input").addEventListener("input", (e) => {
      delete levels[field];
      set(field, e.target.value.trim() || undefined);
      show();
    });
    const block = el.querySelector("[data-block]");
    if (!block) continue;
    block.value = (state.config.block[field] || []).join(", ");
    block.addEventListener("input", () => {
      state.config.block[field] = block.value.split(",").map((t) => t.trim()).filter(Boolean);
      preview();
    });
  }

  for (const b of feeds) {
    b.addEventListener("click", () => {
      state.kind = b.dataset.feedKind;
      state.feed_url = b.dataset.feedUrl;
      mode = null;
      show();
    });
  }

  function display(link) {
    view = link;
    mode = link ? null : next();
    for (const field of Object.keys(levels)) delete levels[field];
    frame.src = root.dataset.page + (link ? `?event=${encodeURIComponent(link)}` : "");
    show();
  }

  openDetail.addEventListener("click", async () => {
    if (get("link") === undefined) set("link", "", "fields"); // the block's first link
    openDetail.disabled = true;
    hint.textContent = "Opening the event's page.";
    const result = await post(root.dataset.detail, { config: state.config }).catch(() => ({ error: "No connection." }));
    openDetail.disabled = false;
    if (result.error) {
      hint.textContent = result.error;
      return;
    }
    display(result.link);
    if (result.empty) hint.textContent = "Almost no text here. Content loaded by JavaScript can't be read.";
  });
  backToList.addEventListener("click", () => display(null));

  save.addEventListener("click", async () => {
    save.disabled = true;
    const result = await post(root.dataset.save, state).catch(() => ({ error: "No connection." }));
    if (result.next) location.href = result.next;
    else {
      summary.textContent = result.error;
      save.disabled = false;
    }
  });
  show();
})();
