// Assistant (bulle + panneau latéral, sur toutes les pages) : POST /api/chat, puis affichage de la
// réponse, de la requête SQL et du tableau. La conversation survit à la navigation (sessionStorage).
// Tout le contenu venant du serveur est inséré via textContent (jamais innerHTML).
(function () {
  var log, form, input, send, fab, panel;
  var KEY = "immo_chat_v1", OPEN_KEY = "immo_chat_open", MAX_SAVED = 40;
  var saved = [];
  var BASE = "chat-msg w-fit max-w-[85%] rounded-xl px-4 py-3 text-sm leading-relaxed ";
  var USER = BASE + "ml-auto bg-accent text-accent-fg";
  var BOT = BASE + "border border-border bg-surface-2 text-fg";

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function scrollDown() { log.scrollTop = log.scrollHeight; }
  function cell(v) {
    if (v === null || v === undefined) return "–";
    return typeof v === "number" ? v.toLocaleString("fr-CH") : String(v);
  }

  function persist(item) {
    saved.push(item);
    if (saved.length > MAX_SAVED) saved = saved.slice(-MAX_SAVED);
    try { sessionStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) { /* stockage plein ou privé */ }
  }

  function addUser(text, restore) {
    var m = el("div", USER);
    m.appendChild(el("p", "whitespace-pre-wrap break-words", text));
    log.appendChild(m); scrollDown();
    if (!restore) persist({ role: "user", text: text });
  }

  function table(columns, rows) {
    var wrap = el("div", "mt-3 overflow-x-auto rounded-lg border border-border bg-surface");
    var t = el("table", "min-w-full text-left text-xs");
    var head = el("tr");
    columns.forEach(function (c) { head.appendChild(el("th", "whitespace-nowrap border-b border-border px-3 py-2 font-medium text-muted", c)); });
    t.appendChild(el("thead")).appendChild(head);
    var body = el("tbody");
    rows.forEach(function (r) {
      var tr = el("tr", "border-b border-border last:border-0");
      r.forEach(function (v) {
        tr.appendChild(el("td", "whitespace-nowrap px-3 py-2 " + (typeof v === "number" ? "text-right tabular-nums" : ""), cell(v)));
      });
      body.appendChild(tr);
    });
    t.appendChild(body); wrap.appendChild(t);
    return wrap;
  }

  function addBot(data, restore) {
    if (data.error) { addError(data.answer); if (!restore) persist({ role: "bot", data: data }); return; }
    var m = el("div", BOT);
    if (data.mock) m.appendChild(el("span", "mb-2 inline-block rounded-full border border-warning/20 bg-warning/10 px-2 py-0.5 text-xs text-warning", "Mode démo"));
    m.appendChild(el("p", "whitespace-pre-wrap break-words", data.answer));
    if (data.sql) {
      var d = el("details", "mt-3");
      d.appendChild(el("summary", "cursor-pointer text-xs text-muted hover:text-fg", "Requête SQL"));
      d.appendChild(el("pre", "mt-2 overflow-x-auto rounded-lg bg-surface p-3 text-xs", data.sql));
      m.appendChild(d);
    }
    if (data.columns && data.columns.length) {
      if (data.rows.length) m.appendChild(table(data.columns, data.rows));
      else m.appendChild(el("p", "mt-3 text-xs text-muted", "Aucun résultat."));
      m.appendChild(el("p", "mt-2 text-xs text-muted", data.rows.length + " ligne" + (data.rows.length > 1 ? "s" : "") + (data.truncated ? " (résultat tronqué)" : "")));
    }
    log.appendChild(m); scrollDown();
    if (!restore) persist({ role: "bot", data: data });
  }

  function addError(text) {
    var m = el("div", BOT + " border-danger/30 text-danger", text);
    m.setAttribute("role", "alert");
    log.appendChild(m); scrollDown();
  }

  function ask(question) {
    addUser(question);
    var wait = el("div", BOT + " text-muted", "L'assistant réfléchit…");
    log.appendChild(wait); scrollDown();
    send.disabled = true;
    fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: question }),
    })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) { addBot(data); })
      .catch(function () { addError("La réponse n'a pas pu être obtenue. Réessayez dans un instant."); })
      .finally(function () { wait.remove(); send.disabled = false; input.focus(); });
  }

  function submit() {
    var q = input.value.trim();
    if (!q || send.disabled) return;
    input.value = ""; resize();
    ask(q);
  }
  function resize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 160) + "px"; }

  var coarsePointer = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;

  function setOpen(open, focus) {
    panel.classList.toggle("is-open", open);
    fab.setAttribute("aria-expanded", open ? "true" : "false");
    fab.setAttribute("aria-label", open ? "Fermer l'assistant" : "Ouvrir l'assistant");
    try { sessionStorage.setItem(OPEN_KEY, open ? "1" : "0"); } catch (e) { /* ignoré */ }
    // Sur écran tactile, pas de focus automatique : il ferait surgir le clavier sur tout le panneau.
    if (open) { scrollDown(); if (focus && !coarsePointer) input.focus(); }
    else if (focus) fab.focus();
  }

  function clearConversation() {
    saved = [];
    try { sessionStorage.removeItem(KEY); } catch (e) { /* ignoré */ }
    var welcome = document.getElementById("chat-welcome");
    while (welcome.nextSibling) welcome.nextSibling.remove();
    input.focus();
  }

  function restore() {
    try { saved = JSON.parse(sessionStorage.getItem(KEY) || "[]"); } catch (e) { saved = []; }
    var items = saved.slice();
    items.forEach(function (it) {
      if (it.role === "user") addUser(it.text, true); else addBot(it.data, true);
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    log = document.getElementById("chat-log");
    form = document.getElementById("chat-form");
    input = document.getElementById("chat-input");
    send = form.querySelector("#chat-send");
    fab = document.getElementById("chat-fab");
    panel = document.getElementById("chat-panel");
    restore();

    fab.addEventListener("click", function () { setOpen(!panel.classList.contains("is-open"), true); });
    document.getElementById("chat-close").addEventListener("click", function () { setOpen(false, true); });
    document.getElementById("chat-clear").addEventListener("click", clearConversation);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && panel.classList.contains("is-open")) setOpen(false, true);
    });
    form.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
    input.addEventListener("input", resize);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
    });
    document.querySelectorAll("[data-chat-suggestion]").forEach(function (b) {
      b.addEventListener("click", function () { if (!send.disabled) ask(b.textContent); });
    });

    var wasOpen = false;
    try { wasOpen = sessionStorage.getItem(OPEN_KEY) === "1"; } catch (e) { /* ignoré */ }
    if (wasOpen || location.hash === "#chat") setOpen(true, false);
  });
})();
