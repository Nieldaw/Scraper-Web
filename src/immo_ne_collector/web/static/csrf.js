// Jeton CSRF (web/security.py) : lu dans <meta name="csrf-token">, envoyé dans l'en-tête
// X-CSRF-Token par HTMX et par fetch() vers l'application. Les formulaires classiques ont
// déjà le champ caché {{ csrf_input() }} ; ce script le rajoute à un formulaire POST qui
// l'aurait oublié (ex. formulaire créé en JavaScript).
(function () {
  "use strict";
  function token() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }
  var SAFE = { GET: true, HEAD: true, OPTIONS: true };

  document.addEventListener("htmx:configRequest", function (event) {
    if (!SAFE[(event.detail.verb || "get").toUpperCase()]) event.detail.headers["X-CSRF-Token"] = token();
  });

  if (window.fetch) {
    var nativeFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
      init = init || {};
      var method = (init.method || (input && input.method) || "GET").toUpperCase();
      var url = new URL(typeof input === "string" ? input : input.url, window.location.href);
      if (!SAFE[method] && url.origin === window.location.origin) {
        var headers = new Headers(init.headers || (input && input.headers) || {});
        if (!headers.has("X-CSRF-Token")) headers.set("X-CSRF-Token", token());
        init = Object.assign({}, init, { headers: headers });
      }
      return nativeFetch(input, init);
    };
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement) || (form.method || "").toLowerCase() !== "post") return;
    if (form.querySelector('input[name="csrf_token"]')) return;
    var input = document.createElement("input");
    input.type = "hidden";
    input.name = "csrf_token";
    input.value = token();
    form.appendChild(input);
  }, true);
})();
