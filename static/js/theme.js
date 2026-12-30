/* SupplySage AI — light and dark theme.
   First visit follows the device. After that, the button's choice is saved in
   this browser. theme_head.html applies the choice before the page is drawn. */
(function () {
  "use strict";

  var KEY = "ss-theme";
  var root = document.documentElement;
  var device = window.matchMedia("(prefers-color-scheme: dark)");
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  function saved() {
    try { return localStorage.getItem(KEY); } catch (_) { return null; }
  }

  function apply(theme) {
    root.setAttribute("data-bs-theme", theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "dark" ? "#101c19" : "#ffffff";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    });
    document.dispatchEvent(new CustomEvent("ss-theme-change"));
  }

  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-theme-toggle]");
    if (!btn) return;
    var next = root.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
    try { localStorage.setItem(KEY, next); } catch (_) {}
    if (document.startViewTransition && !calm.matches) {
      document.startViewTransition(function () { apply(next); });
    } else {
      apply(next);
    }
  });

  // No choice saved yet: keep following the device
  device.addEventListener("change", function () {
    if (!saved()) apply(device.matches ? "dark" : "light");
  });

  // Another tab changed the theme
  window.addEventListener("storage", function (e) {
    if (e.key === KEY && e.newValue) apply(e.newValue);
  });

  // The page came back from the browser's memory (Back button)
  window.addEventListener("pageshow", function (e) {
    if (e.persisted && saved()) apply(saved());
  });

  apply(root.getAttribute("data-bs-theme") || "light");
})();
