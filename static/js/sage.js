/* SupplySage AI — Sage, the AI Copilot robot. Decoration only.
   It watches the chat and reacts. It never sends, changes or stores a message,
   and the chat works the same if this file is missing.

   Moods come from what really happens in the chat:
     reading   you are typing          thinking  waiting for the answer
     happy     the answer arrived      alert     the answer has a red label
     oops      the answer is an error  sleep     nobody has moved for a while */
(function () {
  "use strict";

  var wrap = document.getElementById("scWrap");
  var art = document.getElementById("sageArt");
  if (!wrap || !art) return;

  var main = wrap.querySelector(".sc-main");
  var side = wrap.querySelector(".sc-side");
  var list = document.getElementById("scMessages");
  var input = document.getElementById("scInput");
  var mic = document.getElementById("scMicBtn");
  var badge = wrap.querySelector(".sc-header .sc-avatar");
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var W = 180, H = 200;

  /* ---------- Sage and its places ---------- */
  var stage = document.createElement("div");
  stage.className = "sg-stage";
  stage.setAttribute("aria-hidden", "true");
  side.appendChild(stage);

  var sage = document.createElement("div");
  sage.className = "sg";
  sage.setAttribute("aria-hidden", "true");
  sage.appendChild(art.content.cloneNode(true));
  wrap.appendChild(sage);
  wrap.classList.add("sg-on");

  function box(el) {
    if (!el) return null;
    var r = el.getBoundingClientRect();
    return r.width && r.height ? r : null;
  }

  // Empty chat: middle of the page. Chat started: beside the chat list on a
  // laptop, in the chat's header on a phone.
  function place(jump) {
    var home = wrap.getBoundingClientRect();
    var welcome = list.querySelector(".sc-welcome-avatar");
    var spot = box(welcome) || box(stage) || box(badge);
    stage.classList.toggle("is-empty", !!box(welcome)); // Sage is in the middle of the page
    var inHeader = spot && !box(welcome) && !box(stage);
    sage.classList.toggle("in-header", !!inHeader);
    badge.classList.toggle("sg-hidden", !!inHeader);
    sage.classList.toggle("no-move", !!jump);
    if (!spot) { sage.style.opacity = "0"; return; }
    var k = Math.min(spot.width / W, spot.height / H);
    var x = spot.left - home.left + (spot.width - W * k) / 2;
    var y = spot.top - home.top + (spot.height - H * k) / 2;
    sage.style.transform = "translate(" + x.toFixed(1) + "px," + y.toFixed(1) + "px) scale(" + k.toFixed(3) + ")";
    // scrolled out of the message area: fade away instead of covering the header
    var view = list.getBoundingClientRect();
    var out = box(welcome) && (spot.top < view.top - 24 || spot.bottom > view.bottom + 24);
    sage.style.opacity = out ? "0" : "1";
  }

  /* ---------- Moods ---------- */
  var mood = "", moodTimer = 0, sleepTimer = 0;

  function setMood(next, ms) {
    clearTimeout(moodTimer);
    if (next !== mood) {
      mood = next;
      sage.setAttribute("data-mood", next);
      wrap.setAttribute("data-sage", next);
    }
    if (ms) moodTimer = setTimeout(function () { setMood("idle"); }, ms);
  }

  function wake() {
    if (mood === "sleep") setMood("idle");
    clearTimeout(sleepTimer);
    sleepTimer = setTimeout(function () {
      if (mood === "idle") setMood("sleep");
    }, 45000);
  }

  function look(x, y) {
    var r = sage.getBoundingClientRect();
    if (!r.width) return;
    var dx = x - (r.left + r.width / 2), dy = y - (r.top + r.height / 2);
    var d = Math.max(1, Math.hypot(dx, dy)), pull = Math.min(1, d / 160);
    sage.style.setProperty("--ex", (dx / d * 9 * pull).toFixed(1) + "px");
    sage.style.setProperty("--ey", (dy / d * 7 * pull).toFixed(1) + "px");
  }

  /* ---------- Parcels that fly between Sage and the messages ---------- */
  function centre(el) {
    var r = el.getBoundingClientRect(), home = wrap.getBoundingClientRect();
    return { x: r.left - home.left + r.width / 2, y: r.top - home.top + Math.min(r.height / 2, 60) };
  }

  function parcel(from, to, done) {
    if (calm || !sage.animate || sage.style.opacity === "0") { if (done) done(); return; }
    var p = document.createElement("span");
    p.className = "sg-parcel";
    wrap.appendChild(p);
    var a = centre(from), b = centre(to), lift = Math.min(a.y, b.y) - 70;
    var frames = [];
    for (var i = 0; i <= 14; i++) {
      var t = i / 14, u = 1 - t;
      var x = u * u * a.x + 2 * u * t * (a.x + b.x) / 2 + t * t * b.x;
      var y = u * u * a.y + 2 * u * t * lift + t * t * b.y;
      frames.push({ transform: "translate(" + x + "px," + y + "px) rotate(" + (t * 300) + "deg) scale(" + (0.6 + Math.sin(t * Math.PI) * 0.7) + ")" });
    }
    var run = p.animate(frames, { duration: 620, easing: "cubic-bezier(.4,.1,.4,1)" });
    run.onfinish = run.oncancel = function () { p.remove(); if (done) done(); };
  }

  // An empty chat opens from the top, so Sage is seen first on small phones
  function showWelcome() {
    if (list.querySelector(".sc-row")) return;
    requestAnimationFrame(function () { list.scrollTop = 0; place(true); });
  }

  /* ---------- Follow the chat ---------- */
  var waiting = !!list.querySelector(".sc-typing");

  new MutationObserver(function () {
    var typing = list.querySelector(".sc-typing");
    var rows = list.querySelectorAll(".sc-row");
    place();
    showWelcome();
    if (typing && !waiting) {
      setMood("thinking");
      var mine = list.querySelectorAll(".sc-row.out");
      var sent = mine[mine.length - 1];
      if (sent) { sent.classList.add("sg-sent"); parcel(sent, sage); }
    } else if (!typing && waiting && rows.length) {
      var last = rows[rows.length - 1];
      var bubble = last.querySelector(".sc-bubble");
      if (bubble.classList.contains("err")) setMood("oops", 5000);
      else if (bubble.querySelector(".sc-pill.red")) setMood("alert", 7000);
      else setMood("happy", 5000);
      if (!calm) {
        last.classList.add("sg-arrive");
        parcel(sage, last);
      }
    }
    if (!typing && !rows.length && mood !== "reading") setMood("idle"); // chat cleared or a new one
    waiting = !!typing;
    wake();
  }).observe(list, { childList: true });

  input.addEventListener("input", function () {
    wake();
    if (waiting) return;
    if (input.value.trim()) setMood("reading", 2500);
    var r = input.getBoundingClientRect();
    look(r.left + Math.min(r.width, 20 + input.value.length * 7), r.top);
  });

  document.addEventListener("pointermove", function (e) {
    wake();
    if (mood !== "reading") look(e.clientX, e.clientY);
  }, { passive: true });

  // Say hello back
  sage.addEventListener("click", function () {
    wake();
    if (!waiting) setMood("happy", 2600);
    sage.classList.remove("sg-hop");
    void sage.offsetWidth;
    sage.classList.add("sg-hop");
  });

  if (mic) {
    new MutationObserver(function () {
      if (mic.classList.contains("listening")) setMood("listening");
      else if (mood === "listening") setMood("idle");
    }).observe(mic, { attributes: true, attributeFilter: ["class"] });
  }

  list.addEventListener("scroll", function () { place(true); }, { passive: true });
  window.addEventListener("resize", function () { place(true); });
  new MutationObserver(function () { place(true); }).observe(wrap, { attributes: true, attributeFilter: ["class"] });

  /* ---------- Delivery routes behind the messages ---------- */
  function routes() {
    var canvas = document.createElement("canvas");
    canvas.className = "sg-routes";
    canvas.setAttribute("aria-hidden", "true");
    main.insertBefore(canvas, main.firstChild);
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var w = 0, h = 0, stops = [], roads = [], vans = [], pace = 1, ink = "", before = 0;

    function rnd(a, b) { return a + Math.random() * (b - a); }

    function paint() { ink = getComputedStyle(wrap).getPropertyValue("--sg-ink").trim() || "8, 123, 73"; }

    function build() {
      var r = main.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (!r.width) return;
      w = r.width; h = r.height;
      canvas.width = w * dpr; canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      stops = []; roads = []; vans = [];
      var cell = w < 600 ? 120 : 170;
      for (var y = cell / 2; y < h + cell / 2; y += cell) {
        for (var x = cell / 2; x < w + cell / 2; x += cell) {
          stops.push({ x: x + rnd(-0.32, 0.32) * cell, y: y + rnd(-0.32, 0.32) * cell, r: rnd(2, 3.6) });
        }
      }
      stops.forEach(function (a, i) {
        stops.map(function (b, j) { return { j: j, d: Math.hypot(a.x - b.x, a.y - b.y) }; })
          .filter(function (n) { return n.j > i && n.d < cell * 1.45; })
          .sort(function (m, n) { return m.d - n.d; }).slice(0, 2)
          .forEach(function (n) {
            var b = stops[n.j];
            roads.push({ a: a, b: b, cx: (a.x + b.x) / 2 + rnd(-26, 26), cy: (a.y + b.y) / 2 + rnd(-26, 26), len: n.d });
          });
      });
      var many = Math.min(12, Math.round(roads.length / 3));
      for (var k = 0; k < many; k++) vans.push({ road: roads[Math.floor(Math.random() * roads.length)], t: Math.random(), hue: k % 3 });
      draw(0);
    }

    function draw(dt) {
      ctx.clearRect(0, 0, w, h);
      var busy = Math.min(1, (pace - 1) / 4);
      ctx.lineWidth = 1.3;
      ctx.setLineDash([2, 7]);
      ctx.lineCap = "round";
      ctx.strokeStyle = "rgba(" + ink + "," + (0.2 + busy * 0.3) + ")";
      ctx.beginPath();
      roads.forEach(function (r) { ctx.moveTo(r.a.x, r.a.y); ctx.quadraticCurveTo(r.cx, r.cy, r.b.x, r.b.y); });
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "rgba(" + ink + "," + (0.24 + busy * 0.36) + ")";
      stops.forEach(function (s) { ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 7); ctx.fill(); });
      vans.forEach(function (v) {
        v.t += dt * 26 * pace / v.road.len;
        if (v.t >= 1) {
          var end = v.road.b, next = roads.filter(function (r) { return r.a === end; });
          v.road = next.length ? next[Math.floor(Math.random() * next.length)] : roads[Math.floor(Math.random() * roads.length)];
          v.t = 0;
        }
        var t = v.t, u = 1 - t, r = v.road;
        var x = u * u * r.a.x + 2 * u * t * r.cx + t * t * r.b.x, y = u * u * r.a.y + 2 * u * t * r.cy + t * t * r.b.y;
        ctx.globalAlpha = (0.5 + busy * 0.45) * Math.min(1, t * 8, u * 8);
        ctx.fillStyle = ["#e9a93f", "#4b8ff0", "#2fbf82"][v.hue];
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(x - 5, y - 5, 10, 10, 2.5); else ctx.rect(x - 5, y - 5, 10, 10);
        ctx.fill();
        ctx.fillStyle = "rgba(255,255,255,.8)";
        ctx.fillRect(x - 1, y - 5, 2, 5);
        ctx.globalAlpha = 1;
      });
    }

    function tick(now) {
      requestAnimationFrame(tick);
      if (document.hidden || now - before < 32) return; // about 30 pictures a second
      var dt = Math.min(0.1, (now - before) / 1000);
      before = now;
      pace += ((mood === "thinking" ? 5 : 1) - pace) * Math.min(1, dt * 3);
      draw(dt);
    }

    paint();
    build();
    new ResizeObserver(function () {
      var r = main.getBoundingClientRect();
      if (Math.abs(r.width - w) > 2 || Math.abs(r.height - h) > 2) build();
    }).observe(main);
    document.addEventListener("ss-theme-change", function () { paint(); draw(0); });
    if (!calm) requestAnimationFrame(tick);
  }

  if (window.ResizeObserver) routes();
  setMood("idle");
  place(true);
  showWelcome();
  window.addEventListener("load", function () { place(true); });
  wake();
})();
