/* SupplySage AI — layout helpers for mobile.css and premium.css. Adds classes,
   labels and decorative icons only: no words, numbers or data are changed.

   On phones, tables with 4 or more columns turn into cards, except in the
   sections listed in KEEP_TABLES. To bring a section's table back, add it
   there, for example: /^\/(simulation|forecasting|suppliers)\// */
(function () {
  "use strict";

  var KEEP_TABLES = /^\/(simulation|forecasting)\//;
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
      var word = (btn.title.match(/^view|^edit|^delete/i) || [])[0];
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
    if (KEEP_TABLES.test(window.location.pathname)) return;
    document.querySelectorAll(".app-content table.data-table").forEach(function (table) {
      if (!table.tHead || !table.tBodies.length) return;
      var heads = Array.from(table.tHead.rows[0].cells).map(text);
      if (heads.length >= 4) toCards(table, heads);
    });
  }

  // Marks tables that are wider than the screen, so mobile.css can fix the
  // first column and fade the right edge while there is more to see.
  function initWideTables() {
    document.querySelectorAll(".app-content .table-responsive").forEach(function (box) {
      if (box.querySelector(".table-cards")) return;
      box.querySelectorAll("tbody td").forEach(function (cell) {
        if (text(cell).length > 40 && !cell.querySelector(".btn")) cell.classList.add("cell-long");
      });
      function update() {
        var hidden = box.scrollWidth - box.clientWidth;
        box.classList.toggle("is-wide", hidden > 2);
        box.classList.toggle("is-scrolled", box.scrollLeft > 2);
        box.classList.toggle("has-more", hidden - box.scrollLeft > 6);
      }
      update();
      box.addEventListener("scroll", update, { passive: true });
      window.addEventListener("resize", update);
      window.addEventListener("load", update);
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
      // On phones the filters open as a sheet from the bottom of the screen
      function setOpen(open) {
        var bar = form.closest(".filter-bar");
        bar.style.minHeight = open ? bar.offsetHeight + "px" : "";
        form.classList.toggle("filters-open", open);
        document.body.classList.toggle("filter-sheet-open", open);
        btn.setAttribute("aria-expanded", open ? "true" : "false");
      }
      btn.addEventListener("click", function () {
        setOpen(!form.classList.contains("filters-open"));
      });
      document.addEventListener("click", function (e) {
        if (!form.classList.contains("filters-open") || form.contains(e.target)) return;
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
      }, true);
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && form.classList.contains("filters-open")) {
          setOpen(false);
          btn.focus();
        }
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

  // Draws a small bar under stock numbers that are already in a table.
  // Half full means the stock is exactly at its reorder level.
  function initStockBars() {
    document.querySelectorAll(".app-content table.data-table").forEach(function (table) {
      if (!table.tHead || !table.tBodies.length) return;
      var heads = Array.from(table.tHead.rows[0].cells).map(text);
      var both = heads.indexOf("Stock / Reorder");
      var stockAt = both > -1 ? both : heads.indexOf("Current Stock");
      var levelAt = both > -1 ? both : heads.indexOf("Reorder Level");
      if (stockAt < 0 || levelAt < 0) return;
      Array.from(table.tBodies[0].rows).forEach(function (row) {
        if (row.cells.length !== heads.length) return;
        var nums = (text(row.cells[stockAt]) + (both > -1 ? "" : " / " + text(row.cells[levelAt])))
          .replace(/,/g, "").match(/\d+(\.\d+)?/g);
        if (!nums || nums.length < 2 || !Number(nums[1])) return;
        var cell = row.cells[stockAt];
        var ratio = nums[0] / nums[1];
        cell.classList.add("stock-bar", ratio <= 1 ? "bar-danger" : ratio < 1.5 ? "bar-warning" : "bar-success");
        cell.style.setProperty("--fill", Math.min(100, ratio * 50) + "%");
      });
    });
  }

  // Gives the charts the app's colours, fonts and rounded bars, in the light
  // or the dark theme. The data and the chart types stay the same.
  var CHART_COLORS = {
    light: {
      "#1d4ed8": "#087B49", // demand, stock, forecast
      "#0f172a": "#23382D", // recorded history
      "#dc2626": "#D9484D", // high risk
      "#d97706": "#E09A2B", // warning
      "#059669": "#2C9A66", // healthy
      "#94a3b8": "#82958A",
      "#64748b": "#5B6B62"
    },
    dark: {
      "#1d4ed8": "#54D99B",
      "#0f172a": "#DCEAE2",
      "#dc2626": "#F07A7F",
      "#d97706": "#EAAA4A",
      "#059669": "#3FB883",
      "#94a3b8": "#8AA396",
      "#64748b": "#A1B4A8"
    }
  };
  var CHART_LOOK = {
    light: { text: "#5B6B62", grid: "#DCE7E0", card: "#FFFFFF", tip: "#102A20", tipText: "#FFFFFF", tipLine: "#102A20", fade: "8, 123, 73", onAmber: "#17251D", onSlice: "#FFFFFF", series: ["#0B8A54", "#3B7DE0", "#8F6FE0", "#E09A2B", "#17A2A2", "#D9484D"] },
    dark: { text: "#A1B4A8", grid: "#2F463A", card: "#192922", tip: "#F1F7F3", tipText: "#101C19", tipLine: "#F1F7F3", fade: "84, 217, 155", onAmber: "#101C19", onSlice: "#101C19", series: ["#54D99B", "#6AA2F5", "#AB91F2", "#EAAA4A", "#4CC9C9", "#F07A7F"] }
  };

  function theme() {
    return document.documentElement.getAttribute("data-bs-theme") === "dark" ? "dark" : "light";
  }

  // The colours the server sent, kept so the theme can change again and again
  function original(el) {
    if (!el.ssColors) {
      el.ssColors = {
        traces: el.data.map(function (t) {
          var m = t.marker || {};
          return { line: t.line && t.line.color, marker: m.color, slices: m.colors, area: t.fill === "tozeroy" };
        }),
        shapes: (el.layout.shapes || []).map(function (s) { return s.line && s.line.color; })
      };
    }
    return el.ssColors;
  }

  function styleChart(el) {
    var mode = theme();
    var look = CHART_LOOK[mode];
    var was = original(el);
    function brand(c) {
      return CHART_COLORS[mode][String(c).toLowerCase()] || c;
    }
    el.data.forEach(function (trace, i) {
      var from = was.traces[i];
      var up = {};
      if (trace.type === "bar") {
        up["marker.cornerradius"] = 8;
        // one colour in the data (stock by category): each bar gets its own colour
        up["marker.color"] = Array.isArray(from.marker)
          ? [from.marker.map(brand)]
          : [trace.x.map(function (_, n) { return look.series[n % look.series.length]; })];
      } else if (trace.type === "pie") {
        up["marker.colors"] = [from.slices.map(brand)];
        up["marker.line.width"] = 3;
        up["marker.line.color"] = look.card;
        up.hole = 0.68;
        up["textfont.color"] = [from.slices.map(function (c) {
          return String(c).toLowerCase() === "#d97706" ? look.onAmber : look.onSlice;
        })];
      } else if (trace.type === "scatter") {
        if (from.line) up["line.color"] = brand(from.line);
        if (typeof from.marker === "string") up["marker.color"] = brand(from.marker);
        if (from.area) {
          up.mode = "lines";
          up["line.width"] = 2.6;
          up["line.shape"] = "spline";
          up["line.smoothing"] = 0.55;
          up.fillgradient = [{
            type: "vertical",
            colorscale: [[0, "rgba(" + look.fade + ", 0)"], [1, "rgba(" + look.fade + ", 0.28)"]]
          }];
        }
      }
      if (Object.keys(up).length) window.Plotly.restyle(el, up, [i]);
    });
    var layout = {
      "font.family": "Inter, sans-serif",
      "font.color": look.text,
      "hoverlabel.bgcolor": look.tip,
      "hoverlabel.bordercolor": look.tipLine,
      "hoverlabel.font.color": look.tipText,
      "hoverlabel.font.family": "Inter, sans-serif"
    };
    was.shapes.forEach(function (color, i) {
      if (color) layout["shapes[" + i + "].line.color"] = brand(color);
    });
    if (el.layout.xaxis) layout["xaxis.showgrid"] = false;
    if (el.layout.yaxis) {
      layout["yaxis.gridcolor"] = look.grid;
      layout["yaxis.zerolinecolor"] = look.grid;
      layout["yaxis.griddash"] = "dot";
    }
    window.Plotly.relayout(el, layout);
  }

  function styleCharts() {
    document.querySelectorAll(".js-plotly-plot").forEach(function (el) {
      try {
        if (window.Plotly) styleChart(el);
      } catch (_) {
        // keep the chart as the server drew it
      }
      el.classList.add("chart-ready"); // shows the chart
    });
  }

  // Decorative icon in the corner of each number card, picked by its label.
  var CARD_ICONS = [
    [/high risk|high severity|delayed/i, "bi-shield-exclamation", "red"],
    [/medium risk|draft|require/i, "bi-exclamation-triangle", "amber"],
    [/low risk|received|delivered|acknowledged/i, "bi-check2-circle", "teal"],
    [/spend/i, "bi-cash-coin", "dark"],
    [/value|cost/i, "bi-cash-coin", "teal"],
    [/immediate/i, "bi-lightning-charge", "navy"],
    [/unread/i, "bi-envelope", "blue"],
    [/alert/i, "bi-bell", "navy"],
    [/transit|shipment/i, "bi-truck", "blue"],
    [/active \/ open/i, "bi-send", "blue"],
    [/pos$/i, "bi-file-earmark-text", "navy"],
    [/method/i, "bi-cpu", "blue"],
    [/forecast total/i, "bi-calendar3", "navy"],
    [/avg/i, "bi-graph-up-arrow", "teal"],
    [/cover/i, "bi-hourglass-split", "blue"],
    [/reorder/i, "bi-arrow-repeat", "amber"],
    [/./, "bi-box-seam", "blue"]
  ];

  function initCards() {
    document.querySelectorAll(".app-content .kpi-card").forEach(function (card) {
      var value = card.querySelector(".kpi-value");
      if (value && text(value) === "0") card.classList.add("is-zero");
      var label = card.querySelector(":scope > .kpi-label");
      if (!label) return;
      var hit = CARD_ICONS.find(function (row) { return row[0].test(text(label)); });
      var box = document.createElement("span");
      box.className = "kpi-icon kpi-icon-auto tone-" + hit[2];
      box.setAttribute("aria-hidden", "true");
      box.innerHTML = '<i class="bi ' + hit[1] + '"></i>';
      card.classList.add("has-icon");
      if (hit[2] === "dark") card.classList.add("kpi-dark");
      card.appendChild(box);
    });
  }

  // Replenishment table on laptops: highlight the quantity to order.
  function initRecQty() {
    document.querySelectorAll(".app-content table.data-table").forEach(function (table) {
      if (!table.tHead || !table.tBodies.length) return;
      var at = Array.from(table.tHead.rows[0].cells).map(text).indexOf("Rec. Qty");
      if (at < 0) return;
      Array.from(table.tBodies[0].rows).forEach(function (row) {
        var cell = row.cells[at];
        if (!cell || !Number(text(cell).replace(/,/g, ""))) return;
        var pill = document.createElement("span");
        pill.className = "rec-pill";
        while (cell.firstChild) pill.appendChild(cell.firstChild);
        cell.appendChild(pill);
      });
    });
  }

  // Page buttons sit in the header on laptops and under the title on phones.
  // The dashboard's Add Product stays in the header on every screen.
  function placePageActions() {
    var box = document.getElementById("pageActions");
    var under = document.getElementById("pageHeadActions");
    var header = document.querySelector(".header-tools");
    if (!box || !under || !header || box.querySelector(".stays-in-header")) return;
    var small = window.matchMedia("(max-width: 991.98px)");
    function place() {
      if (small.matches) under.appendChild(box);
      else header.insertBefore(box, header.querySelector(".header-account"));
    }
    place();
    small.addEventListener("change", place);
  }

  placePageActions();
  initTables();
  initWideTables();
  initStockBars();
  initCards();
  initRecQty();
  initFilters();
  styleCharts();
  window.addEventListener("load", function () {
    if (document.querySelector(".js-plotly-plot:not(.chart-ready)")) styleCharts();
  });
  document.addEventListener("ss-theme-change", styleCharts);
  window.addEventListener("load", freeChartScroll);
})();
