/* SupplySage AI — phone layout helpers. Only adds classes and labels that
   mobile.css uses, so nothing changes on desktop.

   Tables turn into cards on phones only in the sections listed in
   CARD_SECTIONS. Everywhere else tables stay as they are. */
(function () {
  "use strict";

  var CARD_SECTIONS = /^\/(procurement|logistics)\//;
  var STATUS = /^(status|risk|severity|reliability)$/i;
  var NOT_TITLE = /time|date|created|^row$/i;
  var NOTES = /note|action/i;

  function text(el) {
    return el.textContent.replace(/\s+/g, " ").trim();
  }

  function labelIconButtons(cell) {
    cell.querySelectorAll(".btn[title]").forEach(function (btn) {
      if (text(btn)) return;
      btn.setAttribute("aria-label", btn.title);
      var word = (btn.title.match(/whatsapp|^view|^edit|^delete/i) || [])[0];
      if (!word) return;
      var label = document.createElement("span");
      label.className = "action-label";
      label.textContent = word;
      btn.appendChild(label);
    });
  }

  function toCards(table, heads) {
    table.classList.add("table-cards");
    // display:grid drops table meaning for screen readers, so state it again
    table.setAttribute("role", "table");
    Array.from(table.tBodies).forEach(function (body) {
      body.setAttribute("role", "rowgroup");
      Array.from(body.rows).forEach(function (row) {
        row.setAttribute("role", "row");
        var cells = Array.from(row.cells);
        var status = cells.find(function (c, i) {
          return STATUS.test(heads[i]) && c.querySelector(".status-badge");
        });
        var title = cells.find(function (c, i) {
          return c !== status && !NOT_TITLE.test(heads[i]);
        });
        if (status) row.classList.add("has-status");
        cells.forEach(function (cell, i) {
          cell.setAttribute("role", "cell");
          if (heads[i]) cell.setAttribute("data-label", heads[i]);
          var value = text(cell);
          var hasButtons = cell.querySelector(".btn");
          if (cell === title) cell.classList.add("card-title-cell");
          else if (cell === status) cell.classList.add("card-status-cell");
          else if (hasButtons) {
            cell.classList.add("card-actions-cell");
            labelIconButtons(cell);
          } else if (NOTES.test(heads[i]) && /^[—-]?$/.test(value)) {
            cell.classList.add("card-hidden-cell");
          } else if (value.length > 44) cell.classList.add("card-wide-cell");
        });
      });
    });
  }

  function initTables() {
    if (!CARD_SECTIONS.test(window.location.pathname)) return;
    document.querySelectorAll(".app-content table.data-table").forEach(function (table) {
      if (!table.tHead || !table.tBodies.length) return;
      var heads = Array.from(table.tHead.rows[0].cells).map(text);
      if (heads.length >= 4) toCards(table, heads);
    });
  }

  function initFilters() {
    document.querySelectorAll(".filter-bar form.row").forEach(function (form) {
      var extra = form.querySelectorAll(":scope > .col-6");
      var submit = form.querySelector('button[type="submit"]');
      if (extra.length < 2 || !submit) return;
      var used = Array.from(form.querySelectorAll(".col-6 select")).filter(function (s) {
        return s.selectedIndex > 0;
      }).length;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-outline-secondary btn-sm filter-toggle";
      btn.setAttribute("aria-expanded", "false");
      btn.innerHTML = '<i class="bi bi-sliders"></i><span></span>';
      btn.lastChild.textContent = used ? "Filters (" + used + ")" : "Filters";
      btn.addEventListener("click", function () {
        var open = form.classList.toggle("filters-open");
        btn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      submit.before(btn);
      form.classList.add("filters-ready");
    });
  }

  // Plotly charts swallow finger swipes, which stops the page from scrolling.
  function freeChartScroll() {
    if (!window.Plotly || !window.matchMedia("(pointer: coarse)").matches) return;
    document.querySelectorAll(".js-plotly-plot").forEach(function (el) {
      try {
        window.Plotly.relayout(el, { dragmode: false });
      } catch (_) {
        // chart not ready: leave it as it is
      }
    });
  }

  initTables();
  initFilters();
  window.addEventListener("load", freeChartScroll);
})();
