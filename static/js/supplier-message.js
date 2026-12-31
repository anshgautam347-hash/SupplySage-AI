/* Supplier Message page: read the message, show its effect on stock, then make the order and the reply. */
(function () {
  "use strict";
  var wrap = document.getElementById("smWrap");
  if (!wrap) return;
  var $ = function (id) { return document.getElementById(id); };
  var csrf = document.querySelector("#smForm input[name='csrfmiddlewaretoken']").value;
  var photo = null, found = null, lang = "en", latest = 0;

  var WORDS = {
    en: {
      supplier: "Supplier", event: "What happened", days: "Days late", percent: "Price change %",
      delay: "Goods will be late", cannot_supply: "Goods will not come", price_change: "Price is changing", other: "Something else",
      hint: "Check these details. If you change one, the plan updates.",
      basic: "The AI service is not answering, so this was read in a simpler way. Please check these details.",
      stock: "{n} in stock", lasts: "lasts about {d} days", nodemand: "no daily sales recorded",
      short: "units short if you wait", planned: "units short with this plan", still: "units short until it arrives",
      wait: "If you wait", plan: "With this plan", today: "Today", dayN: "Day {n}",
      backup: "Ask {s} for {q} units", usual: "Order {q} units from {s}", price: "Next order: {q} units from {s}",
      arrives: "Arrives in {d} days, {v}.", arrivesLate: "Arrives in {d} days with the delay, {v}.",
      order: "Create order", ordering: "Creating...", ordered: "Draft {n} created", open: "Open order", write: "Write message", writing: "Writing...",
      copy: "Copy", copied: "Copied", whatsapp: "Open in WhatsApp", email: "Open in email", language: "Language",
      own: "The AI service is not answering, so this is a ready-made message.",
      safe: "No problem: ", safeOne: "{name} ({d} days left)", safeNo: "{name}", nobackup: "No other supplier for this kind of product is saved. Add one on the Suppliers page.",
      oldnew: "{a} now, {b} after the change", extra: "more on your next order", less: "less on your next order",
      failed: "That did not work. Please try again.", offline: "Could not reach SupplySage. Check your internet and try again."
    },
    mr: {
      supplier: "पुरवठादार", event: "काय झाले", days: "किती दिवस उशीर", percent: "किंमत बदल %",
      delay: "माल उशिरा येईल", cannot_supply: "माल येणार नाही", price_change: "किंमत बदलत आहे", other: "दुसरे काही",
      hint: "ही माहिती तपासा. काही बदलल्यास योजना लगेच बदलेल.",
      basic: "AI सेवा उत्तर देत नाही, म्हणून हा मेसेज सोप्या पद्धतीने वाचला आहे. कृपया माहिती तपासा.",
      stock: "{n} नग शिल्लक", lasts: "सुमारे {d} दिवस पुरेल", nodemand: "रोजच्या विक्रीची नोंद नाही",
      short: "नग कमी पडतील, थांबल्यास", planned: "नग कमी पडतील, या योजनेने", still: "नग कमी पडतील, माल येईपर्यंत",
      wait: "थांबल्यास", plan: "या योजनेने", today: "आज", dayN: "दिवस {n}",
      backup: "{s} कडे {q} नग मागा", usual: "{s} कडून {q} नग ऑर्डर करा", price: "पुढची ऑर्डर: {s} कडून {q} नग",
      arrives: "{d} दिवसांत येईल, {v}.", arrivesLate: "उशिरासह {d} दिवसांत येईल, {v}.",
      order: "ऑर्डर तयार करा", ordering: "तयार होत आहे...", ordered: "ड्राफ्ट {n} तयार", open: "ऑर्डर उघडा", write: "मेसेज लिहा", writing: "लिहित आहे...",
      copy: "कॉपी करा", copied: "कॉपी झाले", whatsapp: "WhatsApp मध्ये उघडा", email: "ईमेलमध्ये उघडा", language: "भाषा",
      own: "AI सेवा उत्तर देत नाही, म्हणून हा तयार मेसेज आहे.",
      safe: "अडचण नाही: ", safeOne: "{name} ({d} दिवस पुरेल)", safeNo: "{name}", nobackup: "या प्रकारच्या उत्पादनासाठी दुसरा पुरवठादार सेव्ह केलेला नाही. Suppliers पेजवर एक जोडा.",
      oldnew: "आता {a}, बदलानंतर {b}", extra: "पुढच्या ऑर्डरला जास्त", less: "पुढच्या ऑर्डरला कमी",
      failed: "हे झाले नाही. पुन्हा प्रयत्न करा.", offline: "SupplySage शी संपर्क झाला नाही. इंटरनेट तपासा आणि पुन्हा प्रयत्न करा."
    }
  };

  function t(key, values) {
    return WORDS[lang][key].replace(/\{(\w+)\}/g, function (_, k) { return values && values[k] !== undefined ? values[k] : ""; });
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function count(n) { return Number(n || 0).toLocaleString(); }
  function money(n) { return "$" + Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }

  function post(url, body) {
    var form = body instanceof FormData, headers = { "X-CSRFToken": csrf };
    if (!form) headers["Content-Type"] = "application/json";
    return fetch(url, { method: "POST", headers: headers, body: form ? body : JSON.stringify(body) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) throw new Error(data.error || t("failed"));
        return data;
      });
    }, function () { throw new Error(t("offline")); });
  }

  function problem(text) { $("smError").textContent = text || ""; $("smError").hidden = !text; }

  /* ---------- photo ---------- */

  // Phone photos are large, so send a smaller copy that is still easy to read.
  function usePhoto(file) {
    if (!file || !/^image\//.test(file.type)) return;
    problem("");
    var url = URL.createObjectURL(file), image = new Image();
    image.onload = function () {
      var scale = Math.min(1, 1600 / Math.max(image.width, image.height)), canvas = document.createElement("canvas");
      canvas.width = Math.round(image.width * scale);
      canvas.height = Math.round(image.height * scale);
      var ink = canvas.getContext("2d");
      ink.fillStyle = "#fff";
      ink.fillRect(0, 0, canvas.width, canvas.height);
      ink.drawImage(image, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      canvas.toBlob(function (blob) {
        photo = blob;
        $("smPhoto").querySelector("img").src = canvas.toDataURL("image/jpeg", .6);
        $("smPhoto").hidden = false;
      }, "image/jpeg", .88);
    };
    image.onerror = function () { problem("That photo could not be opened. Please try a JPG or PNG."); };
    image.src = url;
  }
  function dropPhoto() { photo = null; $("smPhoto").hidden = true; $("smFile").value = ""; }

  $("smFile").addEventListener("change", function () { usePhoto(this.files[0]); });
  $("smPick").addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("smFile").click(); } });
  $("smPhoto").querySelector("button").addEventListener("click", dropPhoto);
  $("smText").addEventListener("paste", function (e) {
    var file = Array.prototype.find.call(e.clipboardData.files || [], function (f) { return /^image\//.test(f.type); });
    if (file) { e.preventDefault(); usePhoto(file); }
  });
  document.querySelectorAll("[data-example]").forEach(function (b) {
    b.addEventListener("click", function () { dropPhoto(); $("smText").value = b.dataset.example; $("smText").focus(); });
  });

  /* ---------- reading ---------- */

  $("smForm").addEventListener("submit", function (event) {
    event.preventDefault();
    var body = new FormData(), go = $("smGo");
    body.append("text", $("smText").value.trim());
    if (photo) body.append("photo", photo, "message.jpg");
    if (!photo && !$("smText").value.trim()) return problem("Paste a message or add a photo first.");
    problem("");
    go.disabled = true;
    go.textContent = "Reading...";
    var ticket = ++latest;
    post(wrap.dataset.read, body).then(function (data) {
      if (ticket !== latest) return;
      found = data.found;
      lang = found.language === "mr" ? "mr" : "en";
      showDetails();
      showResult(data.result);
      $("smSays").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    }).catch(function (e) { problem(e.message); }).then(function () {
      go.disabled = false;
      go.textContent = "Read the message";
    });
  });

  function showDetails() {
    $("smSays").hidden = false;
    $("smSays").lang = $("smItems").lang = lang;
    document.querySelectorAll("[data-t]").forEach(function (n) { n.textContent = t(n.dataset.t); });
    Array.prototype.forEach.call($("smEvent").options, function (o) { o.textContent = t(o.value); });
    $("smQuote").textContent = found.quote ? "\u201c" + found.quote + "\u201d" : "";
    $("smQuote").hidden = !found.quote;
    $("smSupplier").value = found.supplier_id || "";
    $("smEvent").value = found.event;
    $("smAmount").value = (found.event === "price_change" ? found.percent : found.days) || "";
    $("smHint").textContent = found.by_ai ? t("hint") : t("basic");
    amountBox();
  }
  function amountBox() {
    var event = $("smEvent").value;
    $("smAmountBox").hidden = event !== "delay" && event !== "price_change";
    $("smAmountLabel").textContent = t(event === "price_change" ? "percent" : "days");
    $("smAmount").min = event === "price_change" ? -90 : 1;
    $("smAmount").max = event === "price_change" ? 500 : 120;
    $("smAmount").step = event === "price_change" ? "any" : 1;
  }

  // A correction runs only the calculation again, not the AI.
  var waiting = null;
  function corrected() {
    clearTimeout(waiting);
    waiting = setTimeout(function () {
      var ticket = ++latest;
      found.event = $("smEvent").value;
      found.supplier_id = Number($("smSupplier").value) || null;
      found.days = found.event === "delay" ? $("smAmount").value : null;
      found.percent = found.event === "price_change" ? $("smAmount").value : null;
      $("smItems").classList.add("sm-busy");
      post(wrap.dataset.plan, found).then(function (data) { if (ticket === latest) showResult(data.result); })
        .catch(function (e) { problem(e.message); }).then(function () { $("smItems").classList.remove("sm-busy"); });
    }, 350);
  }
  $("smSupplier").addEventListener("change", function () { found.skus = []; corrected(); });
  $("smEvent").addEventListener("change", function () { $("smAmount").value = ""; amountBox(); corrected(); });
  $("smAmount").addEventListener("input", corrected);

  /* ---------- result ---------- */

  function showResult(result) {
    $("smHeadline").textContent = result.headline;
    var box = $("smItems"), safe = [];
    box.textContent = "";
    if (result.ask) ({ supplier: $("smSupplier"), days: $("smAmount"), percent: $("smAmount") })[result.ask].focus({ preventScroll: true });
    result.items.forEach(function (item) {
      if (item.status === "safe") safe.push(t(item.days_left === null ? "safeNo" : "safeOne", { name: item.name, d: item.days_left }));
      else box.appendChild(card(item));
    });
    if (safe.length) {
      var panel = el("section", "panel"), body = el("div", "panel-body");
      body.appendChild(el("p", "sm-safe", t("safe") + safe.join(", ")));
      panel.appendChild(body);
      box.appendChild(panel);
    }
  }

  function strip(days) {
    var row = el("div", "sm-strip"), ok = days.split("1").length - 1;
    row.setAttribute("role", "img");
    row.setAttribute("aria-label", ok + " / " + days.length);
    days.split("").forEach(function (d) { row.appendChild(el("i", d === "1" ? "ok" : "")); });
    return row;
  }

  function card(item) {
    var panel = el("section", "panel"), body = el("div", "panel-body"), head = el("div", "sm-item-head");
    head.appendChild(el("h3", "sm-name", item.name));
    head.appendChild(el("span", "sm-stock", t("stock", { n: count(item.stock) }) + ", " +
      (item.days_left === null ? t("nodemand") : t("lasts", { d: item.days_left }))));
    body.appendChild(head);

    var change = el("div", "sm-change");
    function figure(value, cls, label) {
      var pair = el("div", "sm-figure");
      pair.appendChild(el("b", cls, value));
      pair.appendChild(el("span", "", label));
      change.appendChild(pair);
    }
    if (item.status === "price") {
      figure(money(Math.abs(item.extra_cost)), item.extra_cost > 0 ? "bad" : "good", t(item.extra_cost > 0 ? "extra" : "less"));
      change.appendChild(el("span", "", t("oldnew", { a: money(item.old_price), b: money(item.new_price) })));
    } else if (item.short_now !== undefined) {
      figure(count(item.short_now), "bad", t("short"));
      if (item.short_planned < item.short_now) {
        change.appendChild(el("i", "bi bi-arrow-right"));
        figure(count(item.short_planned), "good", t("planned"));
      }
    } else if (item.short_planned !== undefined) {
      figure(count(item.short_planned), item.short_planned ? "bad" : "good", t("still"));
    }
    if (change.childNodes.length) body.appendChild(change);

    if (item.strip_planned) {
      var strips = el("div", "sm-strips"), better = item.strip_now && item.strip_now !== item.strip_planned;
      if (item.strip_now) { strips.appendChild(el("span", "", t("wait"))); strips.appendChild(strip(item.strip_now)); }
      if (better || !item.strip_now) { strips.appendChild(el("span", "", t("plan"))); strips.appendChild(strip(item.strip_planned)); }
      var axis = el("div", "sm-axis");
      axis.appendChild(el("span", "", t("today")));
      axis.appendChild(el("span", "", t("dayN", { n: item.strip_planned.length })));
      strips.appendChild(axis);
      body.appendChild(strips);
    }
    if (item.no_backup) body.appendChild(el("p", "sm-safe mt-3", t("nobackup")));
    // With no faster supplier the first step says how to use the usual one, so show it.
    if (item.steps && !(item.orders[0] && item.orders[0].kind === "backup")) body.appendChild(el("p", "sm-safe", item.steps[0]));
    item.orders.forEach(function (order) { body.appendChild(orderRow(item, order)); });
    panel.appendChild(body);
    return panel;
  }

  function orderRow(item, order) {
    var box = el("div", "sm-order"), main = el("div", "sm-order-main"), text = el("div", "sm-order-text"), actions = el("div", "sm-row");
    text.appendChild(el("strong", "", t(order.kind, { s: order.supplier_name, q: count(order.quantity) })));
    text.appendChild(el("small", "", t(order.kind === "usual" ? "arrivesLate" : "arrives", { d: order.arrives_in_days, v: money(order.value) }) +
      (order.kind === "backup" && item.why ? " " + item.why : "")));
    var details = { product_id: item.product_id, supplier_id: order.supplier_id, quantity: order.quantity, days: order.arrives_in_days, kind: order.kind };

    if (order.kind !== "price") {
      var create = el("button", "btn btn-primary-ss btn-sm", t("order"));
      create.type = "button";
      create.addEventListener("click", function () {
        create.disabled = true;
        create.textContent = t("ordering");
        details.quote = found.quote;
        post(wrap.dataset.order, details).then(function (data) {
          var link = el("a", "btn btn-outline-secondary btn-sm", t("open"));
          link.href = data.url;
          var done = el("span", "status-badge status-success", t("ordered", { n: data.number }));
          done.setAttribute("role", "status");
          create.replaceWith(done, link);
        }).catch(function (e) { create.disabled = false; create.textContent = t("order"); alertRow(box, e.message); });
      });
      actions.appendChild(create);
    }
    var write = el("button", "btn btn-outline-secondary btn-sm", t("write"));
    write.type = "button";
    write.addEventListener("click", function () { write.hidden = true; replyBox(box, details); });
    actions.appendChild(write);
    main.appendChild(text);
    main.appendChild(actions);
    box.appendChild(main);
    return box;
  }

  function alertRow(box, text) {
    var old = box.querySelector(".sm-error");
    if (old) old.remove();
    if (text) { var p = el("p", "sm-error", text); p.setAttribute("role", "alert"); box.appendChild(p); }
  }

  function replyBox(box, details) {
    var reply = el("div", "sm-reply"), area = el("textarea", "form-control"), row = el("div", "sm-row"), note = el("p", "sm-hint m-0"), contact = {}, turn = 0;
    var pick = el("select", "form-select form-select-sm");
    pick.setAttribute("aria-label", t("language"));
    [["en", "English"], ["mr", "मराठी"], ["hi", "हिन्दी"]].forEach(function (l) { var o = el("option", "", l[1]); o.value = l[0]; pick.appendChild(o); });
    // Answer the sender in their own language. A backup supplier may use another one, so it can be changed.
    pick.value = found.language;
    area.setAttribute("aria-label", t("write"));

    function button(key, icon, action) {
      var b = el("button", "btn btn-outline-secondary btn-sm");
      b.type = "button";
      b.appendChild(el("i", "bi " + icon + " me-1"));
      b.appendChild(el("span", "", t(key)));
      b.addEventListener("click", function () { action(b.lastChild); });
      return b;
    }
    row.appendChild(pick);
    row.appendChild(button("copy", "bi-copy", function (label) {
      var done = function () { label.textContent = t("copied"); setTimeout(function () { label.textContent = t("copy"); }, 1800); };
      if (navigator.clipboard) navigator.clipboard.writeText(area.value).then(done, function () { area.select(); });
      else { area.select(); document.execCommand("copy"); done(); }
    }));
    row.appendChild(button("whatsapp", "bi-whatsapp", function () {
      window.open("https://wa.me/" + (contact.phone || "") + "?text=" + encodeURIComponent(area.value), "_blank", "noopener");
    }));
    row.appendChild(button("email", "bi-envelope", function () {
      location.href = "mailto:" + encodeURIComponent(contact.email || "").replace("%40", "@") + "?body=" + encodeURIComponent(area.value);
    }));
    [area, row, note].forEach(function (n) { reply.appendChild(n); });
    box.appendChild(reply);

    function draft() {
      var mine = ++turn;
      reply.classList.add("sm-busy");
      area.value = t("writing");
      note.textContent = "";
      details.language = pick.value;
      post(wrap.dataset.write, details).then(function (data) {
        if (mine !== turn) return;
        contact = data;
        area.value = data.text;
        area.lang = pick.value;
        note.textContent = data.by_ai ? "" : t("own");
      }).catch(function (e) { if (mine === turn) { area.value = ""; alertRow(box, e.message); } })
        .then(function () { if (mine === turn) reply.classList.remove("sm-busy"); });
    }
    pick.addEventListener("change", draft);
    draft();
  }
})();
