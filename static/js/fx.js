/* SupplySage AI — 3D background, tilt cards and animated numbers.
   Purely cosmetic; fails silently if WebGL or Three.js is unavailable. */
(function () {
  "use strict";

  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* 1. 3D particle network background (Three.js) */
  function initNetwork() {
    var canvas = document.getElementById("bg-canvas");
    if (true) return; // 3D orbit background turned off for a clean, simple look
    if (!canvas || !window.THREE || reduceMotion) return;
    if (window.innerWidth < 768) { canvas.style.display = "none"; return; } // save battery on phones
    try {
      var THREE = window.THREE;
      var renderer = new THREE.WebGLRenderer({ canvas: canvas, alpha: true, antialias: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      var scene = new THREE.Scene();
      var camera = new THREE.PerspectiveCamera(55, 1, 0.1, 100);
      camera.position.z = 9;

      var group = new THREE.Group();
      scene.add(group);

      var N = 140, R = 4.2, pts = [];
      var colors = [0x14b8a6, 0x6366f1, 0xec4899, 0xf59e0b];
      var pointGeo = new THREE.BufferGeometry();
      var pos = new Float32Array(N * 3), col = new Float32Array(N * 3);
      var tmp = new THREE.Color();
      for (var i = 0; i < N; i++) {
        var u = Math.random() * 2 - 1, t = Math.random() * Math.PI * 2;
        var s = Math.sqrt(1 - u * u) * R * (0.85 + Math.random() * 0.3);
        var p = new THREE.Vector3(s * Math.cos(t), u * R, s * Math.sin(t));
        pts.push(p);
        pos[i * 3] = p.x; pos[i * 3 + 1] = p.y; pos[i * 3 + 2] = p.z;
        tmp.setHex(colors[i % colors.length]);
        col[i * 3] = tmp.r; col[i * 3 + 1] = tmp.g; col[i * 3 + 2] = tmp.b;
      }
      pointGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      pointGeo.setAttribute("color", new THREE.BufferAttribute(col, 3));
      group.add(new THREE.Points(pointGeo, new THREE.PointsMaterial({
        size: 0.13, vertexColors: true, transparent: true, opacity: 0.95
      })));

      var linePos = [];
      for (var a = 0; a < N; a++) {
        for (var b = a + 1; b < N; b++) {
          if (pts[a].distanceTo(pts[b]) < 2.1) {
            linePos.push(pts[a].x, pts[a].y, pts[a].z, pts[b].x, pts[b].y, pts[b].z);
          }
        }
      }
      var lineGeo = new THREE.BufferGeometry();
      lineGeo.setAttribute("position", new THREE.Float32BufferAttribute(linePos, 3));
      group.add(new THREE.LineSegments(lineGeo, new THREE.LineBasicMaterial({
        color: 0x6366f1, transparent: true, opacity: 0.22
      })));

      var mx = 0, my = 0;
      window.addEventListener("pointermove", function (e) {
        mx = (e.clientX / window.innerWidth - 0.5);
        my = (e.clientY / window.innerHeight - 0.5);
      }, { passive: true });

      function resize() {
        var w = window.innerWidth, h = window.innerHeight;
        renderer.setSize(w, h, false);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
      }
      resize();
      window.addEventListener("resize", resize);

      var clock = new THREE.Clock();
      (function loop() {
        var dt = clock.getDelta();
        group.rotation.y += dt * 0.12;
        group.rotation.x += (my * 0.6 - group.rotation.x) * 0.04;
        group.rotation.y += (mx * 0.6 - group.rotation.y) * 0.002;
        camera.position.x += (mx * 1.2 - camera.position.x) * 0.03;
        camera.position.y += (-my * 1.2 - camera.position.y) * 0.03;
        camera.lookAt(0, 0, 0);
        renderer.render(scene, camera);
        requestAnimationFrame(loop);
      })();
    } catch (err) {
      canvas.style.display = "none";
    }
  }

  /* 2. 3D tilt on cards that follow the pointer */
  function initTilt() {
    if (reduceMotion || !window.matchMedia("(pointer: fine)").matches) return;
    var selector = ".kpi-card, .surface-card";
    document.addEventListener("pointermove", function (e) {
      var card = e.target.closest && e.target.closest(selector);
      document.querySelectorAll(selector).forEach(function (c) {
        if (c !== card) c.style.transform = "";
      });
      if (!card) return;
      var r = card.getBoundingClientRect();
      var x = (e.clientX - r.left) / r.width - 0.5;
      var y = (e.clientY - r.top) / r.height - 0.5;
      card.style.transform =
        "perspective(900px) rotateX(" + (-y * 6).toFixed(2) + "deg) rotateY(" + (x * 6).toFixed(2) + "deg) translateZ(0)";
    }, { passive: true });
    document.querySelectorAll(selector).forEach(function (c) {
      c.addEventListener("pointerleave", function () { c.style.transform = ""; });
    });
  }

  /* 3. Count-up animation for KPI numbers (keeps their text and format) */
  function initCountUp() {
    if (reduceMotion) return;
    document.querySelectorAll(".kpi-value").forEach(function (el) {
      var raw = el.textContent.trim();
      var m = raw.match(/^(\$?)([\d,]+)$/);
      if (!m) return;
      var prefix = m[1], target = parseInt(m[2].replace(/,/g, ""), 10);
      if (!isFinite(target) || target === 0) return;
      var start = null, dur = 900;
      function frame(ts) {
        if (start === null) start = ts;
        var p = Math.min((ts - start) / dur, 1);
        var eased = 1 - Math.pow(1 - p, 3);
        el.textContent = prefix + Math.round(target * eased).toLocaleString("en-US");
        if (p < 1) requestAnimationFrame(frame);
      }
      el.textContent = prefix + "0";
      requestAnimationFrame(frame);
    });
  }

  /* 4. Dark / light theme toggle (choice is remembered in localStorage) */
  function initTheme() {
    var btn = document.getElementById("theme-toggle");
    if (!btn) return;
    var root = document.documentElement;
    function sync() {
      var dark = root.getAttribute("data-theme") === "dark";
      btn.innerHTML = dark ? '<i class="bi bi-sun-fill"></i>' : '<i class="bi bi-moon-stars-fill"></i>';
      btn.setAttribute("aria-pressed", dark ? "true" : "false");
    }
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      root.setAttribute("data-bs-theme", next);
      try { localStorage.setItem("ss-theme", next); } catch (e) {}
      sync();
    });
    sync();
  }

  document.addEventListener("DOMContentLoaded", function () {
    initNetwork();
    initTilt();
    initCountUp();
    initTheme();
  });
})();
