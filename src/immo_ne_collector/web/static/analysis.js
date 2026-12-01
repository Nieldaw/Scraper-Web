// Page /analysis : graphiques Chart.js alimentés par /api/analytics.
(function () {
  var MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
  var charts = {};
  var lastData = null;

  function cssColor(name, alpha) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim().split(/\s+/);
    return "rgb(" + v.join(" ") + (alpha === undefined ? "" : " / " + alpha) + ")";
  }
  function label(ym) {
    var p = ym.split("-");
    return MONTHS[parseInt(p[1], 10) - 1] + " " + p[0];
  }
  function chf(n) { return n.toLocaleString("fr-CH", { maximumFractionDigits: 0 }) + " CHF/m²"; }

  function renderPriceChart(data) {
    var canvas = document.getElementById("ppm2-chart");
    var status = document.getElementById("ppm2-status");
    var pts = data.price_per_m2.points;
    var known = pts.filter(function (p) { return p.avg_price_per_m2 !== null; }).length;
    status.textContent = known
      ? "Canton " + data.price_per_m2.canton + " · moyenne du prix au m² des biens vus pour la première fois chaque mois."
      : "Pas encore assez de biens avec prix et surface pour le canton " + data.price_per_m2.canton + ".";
    if (charts.ppm2) charts.ppm2.destroy();
    var text = cssColor("--text-muted"), grid = cssColor("--border");
    charts.ppm2 = new Chart(canvas, {
      type: "line",
      data: {
        labels: pts.map(function (p) { return label(p.month); }),
        datasets: [{
          label: "Prix moyen au m²",
          data: pts.map(function (p) { return p.avg_price_per_m2; }),
          borderColor: cssColor("--accent"),
          backgroundColor: cssColor("--accent", 0.15),
          pointBackgroundColor: cssColor("--accent"),
          fill: true, tension: 0.3, spanGaps: true,
        }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (c) {
                var n = pts[c.dataIndex].count;
                return chf(c.parsed.y) + " (" + n + " bien" + (n > 1 ? "s" : "") + ")";
              },
            },
          },
        },
        scales: {
          x: { ticks: { color: text }, grid: { color: grid } },
          y: { beginAtZero: false, ticks: { color: text, callback: function (v) { return v.toLocaleString("fr-CH"); } }, grid: { color: grid },
               title: { display: true, text: "CHF/m²", color: text } },
        },
      },
    });
  }

  function setStatus(id, text) { document.getElementById(id).textContent = text; }

  function renderCantonChart(data) {
    var items = data.new_by_canton.items;
    var total = items.reduce(function (a, i) { return a + i.count; }, 0);
    setStatus("canton-status", total
      ? total + " nouveau" + (total > 1 ? "x" : "") + " bien" + (total > 1 ? "s" : "") + " sur " + data.new_by_canton.months + " mois, tous cantons romands."
      : "Aucun nouveau bien sur la période.");
    if (charts.canton) charts.canton.destroy();
    var text = cssColor("--text-muted"), grid = cssColor("--border");
    charts.canton = new Chart(document.getElementById("canton-chart"), {
      type: "bar",
      data: {
        labels: items.map(function (i) { return i.canton; }),
        datasets: [{ label: "Nouveaux biens", data: items.map(function (i) { return i.count; }),
                     backgroundColor: cssColor("--accent", 0.8), borderRadius: 4 }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: text }, grid: { display: false } },
          y: { beginAtZero: true, ticks: { color: text, precision: 0 }, grid: { color: grid } },
        },
      },
    });
  }

  function renderTypeChart(data) {
    var t = data.types;
    var items = t.items.filter(function (i) { return i.count > 0; });
    setStatus("type-status", t.total ? t.total + " biens en base, tous cantons." : "Aucun bien en base.");
    if (charts.type) charts.type.destroy();
    var palette = ["--accent", "--success", "--warning", "--text-muted"];
    charts.type = new Chart(document.getElementById("type-chart"), {
      type: "pie",
      data: {
        labels: items.map(function (i) { return i.type; }),
        datasets: [{
          data: items.map(function (i) { return i.count; }),
          backgroundColor: items.map(function (i) {
            return cssColor(palette[Math.max(0, t.items.indexOf(i))]);
          }),
          borderColor: cssColor("--surface"), borderWidth: 2,
        }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { color: cssColor("--text-muted") } },
          tooltip: { callbacks: { label: function (c) {
            var pct = Math.round((100 * c.parsed) / t.total);
            return c.label + " : " + c.parsed + " (" + pct + " %)";
          } } },
        },
      },
    });
  }

  function renderAll(data) { renderPriceChart(data); renderCantonChart(data); renderTypeChart(data); }

  function load() {
    var canton = document.getElementById("analysis-canton").value;
    var status = document.getElementById("ppm2-status");
    fetch("/api/analytics?months=6&canton=" + encodeURIComponent(canton))
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) { lastData = data; renderAll(data); })
      .catch(function () {
        ["ppm2-status", "canton-status", "type-status"].forEach(function (id) {
          setStatus(id, "Impossible de charger les statistiques.");
        });
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (typeof Chart === "undefined") {
      ["ppm2-status", "canton-status", "type-status"].forEach(function (id) {
        setStatus(id, "Chart.js n'a pas pu être chargé (connexion ?).");
      });
      return;
    }
    document.getElementById("analysis-canton").addEventListener("change", load);
    // Les couleurs suivent le thème : on redessine à chaque bascule clair/sombre.
    new MutationObserver(function () { if (lastData) renderAll(lastData); })
      .observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    load();
  });
})();
