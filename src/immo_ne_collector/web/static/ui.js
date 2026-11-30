/* Interface commune : bouton Mode clair / sombre, et infobulles Tippy.js.
 *
 * Thème : <html data-theme="light"> ou rien (sombre, défaut). Le choix est gardé dans localStorage
 * (« immo-theme ») ; un script en tête de base.html l'applique avant l'affichage.
 *
 * Infobulles : tout élément portant un attribut data-tip non vide reçoit une infobulle Tippy.js,
 * y compris le contenu rechargé par HTMX (délégation sur <body>). Si Tippy n'est pas chargé
 * (hors ligne), l'infobulle CSS de secours de style.css reste active.
 */
(function () {
  "use strict";
  var THEME_KEY = "immo-theme";
  var root = document.documentElement;

  function storeTheme(value) {
    try { localStorage.setItem(THEME_KEY, value); } catch (e) { /* navigation privée : non mémorisé */ }
  }

  function isLight() { return root.dataset.theme === "light"; }

  function refreshButtons() {
    var light = isLight();
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(light));
      var ico = btn.querySelector(".theme-ico");
      var label = btn.querySelector(".theme-label");
      // Le bouton annonce le thème vers lequel on bascule.
      if (ico) ico.textContent = light ? "☾" : "☀";
      if (label) label.textContent = light ? "Mode sombre" : "Mode clair";
      btn.setAttribute("aria-label", light ? "Passer en mode sombre" : "Passer en mode clair");
    });
  }

  function toggleTheme() {
    if (isLight()) {
      delete root.dataset.theme;
      storeTheme("dark");
    } else {
      root.dataset.theme = "light";
      storeTheme("light");
    }
    refreshButtons();
  }

  function initTooltips() {
    if (typeof window.tippy !== "function" || typeof window.tippy.delegate !== "function") return;
    window.tippy.delegate(document.body, {
      target: "[data-tip]:not([data-tip=''])",
      content: function (ref) { return ref.getAttribute("data-tip"); },
      theme: "immo",
      maxWidth: 300,
      delay: [150, 0],
      appendTo: function () { return document.body; },
      // Accessible au clavier : focus + survol ; toucher sur mobile.
      trigger: "mouseenter focus",
      touch: ["hold", 400],
    });
    root.classList.add("tippy-ready");
  }

  function init() {
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      btn.addEventListener("click", toggleTheme);
    });
    refreshButtons();
    initTooltips();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
