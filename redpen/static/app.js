"use strict";

const INK = "#b71c1c";
const BASE_WIDTH = 4.2; // in page pixels (the pages are 200 ppi)
const ERASE_RADIUS = 18;

const $ = (sel, el = document) => el.querySelector(sel);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  node.append(...children);
  return node;
}

async function api(path, options = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...options });
  const body = await res.json().catch(() => ({}));
  if (res.status === 401) {
    location.reload(); // shows the pairing page
    throw new Error("This tablet is not paired.");
  }
  if (!res.ok) throw new Error(body.error || `Request failed (${res.status}).`);
  return body;
}

function ago(seconds) {
  const s = Math.max(0, Date.now() / 1000 - seconds);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(seconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/* Inbox ----------------------------------------------------------- */

function inbox() {
  const status = $("#status");
  const box = $("#docs");

  function row(doc) {
    const reviewed = doc.status === "reviewed";
    const meta = reviewed
      ? `From ${doc.from} · ${plural(doc.pages, "page")} · sent back ${ago(doc.reviewed_at)}`
      : `From ${doc.from} · ${plural(doc.pages, "page")} · arrived ${ago(doc.created)}`;
    return el("a", { class: `doc ${reviewed ? "reviewed" : "pending"}`, href: `/d/${doc.id}` },
      el("span", { class: "dot" }),
      el("div", { class: "body" }, el("div", { class: "name" }, doc.title), el("div", { class: "meta" }, meta)),
      el("span", { class: "badge" }, reviewed ? "Sent back" : "To review"));
  }

  function render(docs) {
    const pending = docs.filter((d) => d.status !== "reviewed");
    const done = docs.filter((d) => d.status === "reviewed");
    const parts = [];
    if (!docs.length) {
      const empty = el("div", { class: "empty" },
        el("strong", {}, "Nothing to review"),
        "When your agent runs ", el("code", {}, "redpen send plan.md"), ", it appears here.");
      parts.push(empty);
    }
    if (pending.length) parts.push(el("h2", {}, "To review"), el("div", { class: "list" }, ...pending.map(row)));
    if (done.length) parts.push(el("h2", {}, "Sent back"), el("div", { class: "list" }, ...done.slice(0, 20).map(row)));
    box.replaceChildren(...parts);
    status.className = "status";
    status.textContent = pending.length
      ? `${plural(pending.length, "document")} waiting for you.`
      : "You're all caught up.";
  }

  async function refresh() {
    try {
      render((await api("/api/docs")).docs);
    } catch (e) {
      status.className = "status offline";
      status.textContent = "Can't reach your computer. Is redpen serve still running?";
    }
  }

  refresh();
  setInterval(refresh, 3000);
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refresh());
}

/* Document -------------------------------------------------------- */

async function documentView() {
  const id = decodeURIComponent(location.pathname.split("/")[2] || "");
  const main = $("#pages");
  let doc;
  try {
    doc = await api(`/api/docs/${encodeURIComponent(id)}`);
  } catch (e) {
    main.append(notice(e.message, true));
    return;
  }
  document.title = `${doc.title} · redpen`;
  $("#title").textContent = doc.title;

  if (doc.status === "reviewed") {
    const marked = doc.ink_pages.length
      ? `Your marks on ${plural(doc.ink_pages.length, "page")} went back to your agent on ${doc.from} ${ago(doc.reviewed_at)}.`
      : `You approved this as written, ${ago(doc.reviewed_at)}.`;
    main.append(notice(marked));
    for (let n = 1; n <= doc.pages; n++) {
      const img = el("img", { src: `/api/docs/${doc.id}/review/${n}.png`, alt: `Page ${n}`, draggable: "false" });
      main.append(el("div", { class: "page" }, img));
    }
    return;
  }

  const editor = new Editor(doc, main);
  editor.start();
}

function notice(text, error = false) {
  const icon = error
    ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5v.01"/></svg>'
    : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.8 2.8L16.5 9.5"/></svg>';
  const box = el("div", { class: `notice${error ? " error" : ""}` });
  box.innerHTML = icon;
  box.append(el("span", {}, text));
  return box;
}

class Editor {
  constructor(doc, main) {
    this.doc = doc;
    this.main = main;
    this.pages = [];
    this.history = [];
    this.tool = "pen";
    this.active = null;
    this.sending = false;
    this.fingerDraws = localStorage.getItem("redpen:finger") === "1";
    this.saveKey = `redpen:ink:${doc.id}`;
  }

  start() {
    $("#tools").hidden = false;
    $("#pen").onclick = () => this.setTool("pen");
    $("#eraser").onclick = () => this.setTool("eraser");
    $("#undo").onclick = () => this.undo();
    $("#finger").onclick = () => this.setFinger(!this.fingerDraws);
    $("#done").onclick = () => this.send();
    this.setFinger(this.fingerDraws);

    const saved = this.loadSaved();
    for (let n = 1; n <= this.doc.pages; n++) this.addPage(n, saved[n] || []);

    window.addEventListener("beforeunload", (e) => {
      if (this.hasInk() && !this.sending) e.preventDefault();
    });
  }

  addPage(n, strokes) {
    const img = el("img", { alt: `Page ${n}`, draggable: "false" });
    const canvas = el("canvas", { "aria-label": `Write on page ${n}` });
    const wrap = el("div", { class: "page" }, img, canvas);
    const page = { n, img, canvas, wrap, ctx: canvas.getContext("2d"), strokes, ready: false };
    this.pages.push(page);
    this.main.append(wrap);

    img.onload = () => {
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      wrap.style.aspectRatio = `${img.naturalWidth} / ${img.naturalHeight}`;
      page.ready = true;
      this.redraw(page);
    };
    img.src = `/api/docs/${this.doc.id}/pages/${n}.png`;

    canvas.addEventListener("pointerdown", (e) => this.down(e, page));
    canvas.addEventListener("pointermove", (e) => this.move(e));
    canvas.addEventListener("pointerup", (e) => this.up(e));
    canvas.addEventListener("pointercancel", (e) => this.up(e));
    canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  }

  setTool(tool) {
    this.tool = tool;
    $("#pen").setAttribute("aria-pressed", String(tool === "pen"));
    $("#eraser").setAttribute("aria-pressed", String(tool === "eraser"));
    for (const p of this.pages) p.wrap.classList.toggle("erasing", tool === "eraser");
  }

  setFinger(on) {
    this.fingerDraws = on;
    localStorage.setItem("redpen:finger", on ? "1" : "0");
    $("#finger").setAttribute("aria-pressed", String(on));
  }

  // Pointer input. A pen or mouse always writes; a finger scrolls
  // unless "Finger draws" is on. One pointer at a time: a palm that
  // lands while the pen writes is ignored, and a pen that lands while
  // a palm rests takes over from it.

  point(e, page) {
    const r = page.canvas.getBoundingClientRect();
    const pressure = e.pointerType === "pen" && e.pressure > 0 ? e.pressure : 0.5;
    return {
      x: Math.round(((e.clientX - r.left) * page.canvas.width) / r.width * 10) / 10,
      y: Math.round(((e.clientY - r.top) * page.canvas.height) / r.height * 10) / 10,
      p: Math.round(pressure * 100) / 100,
    };
  }

  down(e, page) {
    if (!page.ready || this.sending) return;
    if (this.active) {
      if (e.pointerType !== "pen" || this.active.type !== "touch") return;
      this.dropActive();
    }
    e.preventDefault();
    page.canvas.setPointerCapture(e.pointerId);
    const type = e.pointerType;
    if (type === "touch" && !this.fingerDraws) {
      this.active = { id: e.pointerId, type, scroll: true, y: e.clientY };
      return;
    }
    const pt = this.point(e, page);
    if (this.tool === "eraser") {
      this.active = { id: e.pointerId, type, page, erased: [] };
      this.eraseAt(this.active, pt);
      return;
    }
    const stroke = { pts: [pt] };
    page.strokes.push(stroke);
    this.active = { id: e.pointerId, type, page, stroke };
    this.drawDot(page.ctx, pt);
  }

  move(e) {
    const a = this.active;
    if (!a || e.pointerId !== a.id) return;
    e.preventDefault();
    if (a.scroll) {
      window.scrollBy(0, a.y - e.clientY);
      a.y = e.clientY;
      return;
    }
    const events = (e.getCoalescedEvents && e.getCoalescedEvents().length) ? e.getCoalescedEvents() : [e];
    for (const ev of events) {
      const pt = this.point(ev, a.page);
      if (a.erased) {
        this.eraseAt(a, pt);
      } else {
        const prev = a.stroke.pts[a.stroke.pts.length - 1];
        if (prev.x === pt.x && prev.y === pt.y) continue;
        a.stroke.pts.push(pt);
        this.drawSegment(a.page.ctx, prev, pt);
      }
    }
  }

  up(e) {
    const a = this.active;
    if (!a || e.pointerId !== a.id) return;
    this.active = null;
    if (a.stroke) {
      this.history.push({ kind: "add", page: a.page, stroke: a.stroke });
      this.changed();
    } else if (a.erased && a.erased.length) {
      this.history.push({ kind: "erase", page: a.page, erased: a.erased });
      this.changed();
    }
  }

  // The touch in progress was a palm: forget it, and any ink it drew.
  dropActive() {
    const a = this.active;
    this.active = null;
    if (a.stroke) {
      const i = a.page.strokes.indexOf(a.stroke);
      if (i >= 0) a.page.strokes.splice(i, 1);
      this.redraw(a.page);
    } else if (a.erased) {
      this.restore(a.page, a.erased);
    }
  }

  // Drawing.

  width(p) { return BASE_WIDTH * (0.45 + 0.9 * p); }

  drawDot(ctx, pt) {
    ctx.fillStyle = INK;
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, this.width(pt.p) / 2, 0, Math.PI * 2);
    ctx.fill();
  }

  drawSegment(ctx, a, b) {
    ctx.strokeStyle = INK;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = this.width((a.p + b.p) / 2);
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
  }

  redraw(page) {
    if (!page.ready) return;
    page.ctx.clearRect(0, 0, page.canvas.width, page.canvas.height);
    for (const s of page.strokes) {
      this.drawDot(page.ctx, s.pts[0]);
      for (let i = 1; i < s.pts.length; i++) this.drawSegment(page.ctx, s.pts[i - 1], s.pts[i]);
    }
  }

  // One eraser gesture is one step to undo.
  eraseAt(gesture, pt) {
    const page = gesture.page;
    const near = (s) => s.pts.some((q, i) => {
      const prev = i ? s.pts[i - 1] : q;
      return distToSegment(pt, prev, q) <= ERASE_RADIUS;
    });
    let erased = false;
    for (let i = page.strokes.length - 1; i >= 0; i--) {
      if (near(page.strokes[i])) {
        const [stroke] = page.strokes.splice(i, 1);
        gesture.erased.push({ stroke, index: i });
        erased = true;
      }
    }
    if (erased) this.redraw(page);
  }

  restore(page, erased) {
    for (let k = erased.length - 1; k >= 0; k--) page.strokes.splice(erased[k].index, 0, erased[k].stroke);
    this.redraw(page);
  }

  undo() {
    const h = this.history.pop();
    if (!h) return;
    if (h.kind === "add") {
      const i = h.page.strokes.indexOf(h.stroke);
      if (i >= 0) h.page.strokes.splice(i, 1);
      this.redraw(h.page);
    } else {
      this.restore(h.page, h.erased);
    }
    this.changed();
  }

  hasInk() { return this.pages.some((p) => p.strokes.length); }

  // Ink survives a reload until it is sent.

  changed() {
    $("#undo").disabled = this.history.length === 0;
    const data = {};
    for (const p of this.pages) if (p.strokes.length) data[p.n] = p.strokes;
    try {
      if (Object.keys(data).length) localStorage.setItem(this.saveKey, JSON.stringify(data));
      else localStorage.removeItem(this.saveKey);
    } catch (e) { /* storage full: the ink stays on screen */ }
  }

  loadSaved() {
    try { return JSON.parse(localStorage.getItem(this.saveKey)) || {}; } catch (e) { return {}; }
  }

  // Done: flatten each page with its ink and send them all back.

  async send() {
    if (this.sending || this.pages.some((p) => !p.ready)) return;
    const ink = this.pages.filter((p) => p.strokes.length).map((p) => p.n);
    const question = ink.length
      ? `Send your marks on ${plural(ink.length, "page")} back to your agent on ${this.doc.from}?`
      : "You haven't marked anything. Approve this document as written?";
    if (!confirm(question)) return;

    this.sending = true;
    const done = $("#done");
    done.disabled = true;
    done.querySelector(".label").textContent = "Sending…";
    try {
      // One page at a time: iOS limits how much canvas memory a page may hold.
      const pages = [];
      for (const p of this.pages) pages.push({ n: p.n, png: await flatten(p) });
      await api(`/api/docs/${this.doc.id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pages, ink }),
      });
      localStorage.removeItem(this.saveKey);
      location.reload();
    } catch (e) {
      this.sending = false;
      done.disabled = false;
      done.querySelector(".label").textContent = "Done";
      alert(`Couldn't send: ${e.message}`);
    }
  }
}

function distToSegment(p, a, b) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const len = dx * dx + dy * dy;
  const t = len ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len)) : 0;
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}

async function flatten(page) {
  const c = document.createElement("canvas");
  c.width = page.canvas.width;
  c.height = page.canvas.height;
  const ctx = c.getContext("2d");
  if (!ctx) throw new Error("This browser is out of memory for pages. Close other tabs and try again.");
  ctx.drawImage(page.img, 0, 0);
  ctx.drawImage(page.canvas, 0, 0);
  const blob = await new Promise((resolve) => c.toBlob(resolve, "image/png"));
  c.width = c.height = 0; // frees the canvas memory now, not at garbage collection
  if (!blob) throw new Error("This browser couldn't save the page.");
  const url = await new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
  return url.slice(url.indexOf(",") + 1);
}

/* Start ----------------------------------------------------------- */

if (document.body.dataset.view === "inbox") inbox();
else if (document.body.dataset.view === "doc") documentView();
