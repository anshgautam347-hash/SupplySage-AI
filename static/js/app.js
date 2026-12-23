/* SupplySage AI — Global UI interactions */
(function () {
  "use strict";

  const STORAGE_KEY = "supplysage_sidebar_collapsed";

  function applySavedSidebarState() {
    if (window.innerWidth >= 992 && localStorage.getItem(STORAGE_KEY) === "1") {
      document.body.classList.add("sidebar-collapsed");
    }
  }

  function resizePlotlyCharts() {
    if (typeof window.Plotly === "undefined") return;
    document.querySelectorAll(".js-plotly-plot").forEach(function (el) {
      try {
        window.Plotly.Plots.resize(el);
      } catch (_) {
        // Ignore uninitialized plots
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    applySavedSidebarState();

    const toggleBtn = document.getElementById("sidebarToggleBtn");
    if (toggleBtn) {
      toggleBtn.addEventListener("click", function () {
        document.body.classList.toggle("sidebar-collapsed");
        const isCollapsed = document.body.classList.contains("sidebar-collapsed");
        localStorage.setItem(STORAGE_KEY, isCollapsed ? "1" : "0");
        window.setTimeout(resizePlotlyCharts, 220);
      });
    }

    // Initialize Bootstrap tooltips if present
    if (typeof window.bootstrap !== "undefined" && window.bootstrap.Tooltip) {
      document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (el) {
        new window.bootstrap.Tooltip(el);
      });
    }

    // Ensure Plotly charts resize cleanly across viewport changes and tab switches
    window.addEventListener("resize", function () {
      window.setTimeout(resizePlotlyCharts, 100);
    });
  });
})();
