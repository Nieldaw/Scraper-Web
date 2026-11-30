/* Page Propriétés : sélection multiple des cartes et barre d'action groupée.
 *
 * Les cases des cartes appartiennent au formulaire #bulk (attribut form="bulk"), placé hors de la
 * grille : la grille peut être rechargée par HTMX (filtres, pagination) sans casser le formulaire.
 * La sélection porte sur la page affichée ; elle est vidée quand la grille change.
 */
(function () {
  "use strict";
  var form = document.getElementById("bulk");
  if (!form) return;
  var count = form.querySelector("[data-bulk-count]");
  var back = form.querySelector("[data-bulk-back]");
  var wait = form.querySelector("[data-bulk-wait]");

  function boxes() { return document.querySelectorAll('input[name="ids"][form="bulk"]'); }

  function update() {
    var all = boxes();
    var n = 0;
    all.forEach(function (box) { if (box.checked) n += 1; });
    count.textContent = String(n);
    form.hidden = n === 0;
    var page = document.querySelector("[data-select-page]");
    if (page) {
      page.checked = n > 0 && n === all.length;
      page.indeterminate = n > 0 && n < all.length;
    }
  }

  document.addEventListener("change", function (event) {
    var target = event.target;
    if (target.matches && target.matches("[data-select-page]")) {
      boxes().forEach(function (box) { box.checked = target.checked; });
    }
    if (target.matches && target.matches('[data-select-page], input[name="ids"]')) update();
  });

  form.querySelector("[data-bulk-clear]").addEventListener("click", function () {
    boxes().forEach(function (box) { box.checked = false; });
    update();
  });

  form.addEventListener("submit", function (event) {
    // Retour sur la même liste : filtres actuels de l'adresse (mise à jour par HTMX).
    back.value = window.location.search.replace(/^\?/, "");
    var submitter = event.submitter;
    if (submitter && submitter.hasAttribute("data-bulk-refresh")) wait.hidden = false;
    form.classList.add("is-busy");
  });

  document.body.addEventListener("htmx:afterSwap", update);
  update();
})();
