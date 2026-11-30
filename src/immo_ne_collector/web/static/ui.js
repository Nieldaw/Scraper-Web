/* Interface commune (le thème et les infobulles sont dans base.html, avant tout cache).
 *
 * - Toasts [data-toast] : fermeture par la croix, ou toute seule après 6 s.
 * - Photos img[data-fallback] introuvables : remplacées par un message, sans attribut onerror.
 */
(function () {
  "use strict";

  function closeToast(toast) { if (toast && toast.parentNode) toast.parentNode.removeChild(toast); }

  function initToasts(root) {
    (root || document).querySelectorAll("[data-toast]").forEach(function (toast) {
      if (toast.dataset.toastReady) return;
      toast.dataset.toastReady = "1";
      var timer = window.setTimeout(function () { closeToast(toast); }, 6000);
      toast.addEventListener("mouseenter", function () { window.clearTimeout(timer); });
    });
  }

  document.addEventListener("click", function (event) {
    var btn = event.target.closest && event.target.closest("[data-toast-close]");
    if (btn) closeToast(btn.closest("[data-toast]"));
  });

  // L'évènement « error » d'une image ne remonte pas : écoute en phase de capture.
  function fallback(img) {
    var box = document.createElement("div");
    box.className = "flex h-full items-center justify-center text-xs text-muted";
    box.textContent = img.dataset.fallback;
    img.replaceWith(box);
  }
  document.addEventListener("error", function (event) {
    var img = event.target;
    if (img && img.tagName === "IMG" && img.dataset.fallback) fallback(img);
  }, true);
  // Images déjà en échec avant le chargement de ce script.
  function scanBroken(root) {
    (root || document).querySelectorAll("img[data-fallback]").forEach(function (img) {
      if (img.complete && img.naturalWidth === 0 && img.getAttribute("src")) fallback(img);
    });
  }

  function init() { initToasts(); scanBroken(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
  document.addEventListener("htmx:afterSwap", function (e) { initToasts(e.target); });
})();
