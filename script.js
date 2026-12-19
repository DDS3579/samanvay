/* ==========================================================================
   SAMANVAY — presentation controller
   Vanilla JS. No build step, no dependencies, works from file://
   Sections:
     1. Stage scaling
     2. Slide navigation + chrome
     3. Keyboard / swipe / hash
     4. Speaker notes, timer, overview, help, blackout
     5. Live urgency model        (slide 15)
     6. Live allocator            (slide 16)
     7. Safety gateway console    (slide 12)
     8. Benchmark chart           (slide 18)
     9. Small live details        (hero + dashboard)
   ========================================================================== */

(function () {
  "use strict";

  var STAGE_W = 1920;
  var STAGE_H = 1080;
  var TIMER_TOTAL = 10 * 60;

  var stage = document.getElementById("stage");
  var slides = Array.prototype.slice.call(document.querySelectorAll(".slide"));
  var total = slides.length;

  var progressFill = document.getElementById("progressFill");
  var sectionPill = document.getElementById("sectionPill");
  var slideCounter = document.getElementById("slideCounter");
  var prevBtn = document.getElementById("prevBtn");
  var nextBtn = document.getElementById("nextBtn");
  var sectionTrack = document.getElementById("sectionTrack");

  var notesBtn = document.getElementById("notesBtn");
  var timerBtn = document.getElementById("timerBtn");
  var overviewBtn = document.getElementById("overviewBtn");
  var fullscreenBtn = document.getElementById("fullscreenBtn");

  var notesDrawer = document.getElementById("notesDrawer");
  var notesTime = document.getElementById("notesTime");
  var notesTitle = document.getElementById("notesTitle");
  var notesBody = document.getElementById("notesBody");

  var timerWidget = document.getElementById("timerWidget");
  var timerDisplay = document.getElementById("timerDisplay");
  var timerToggle = document.getElementById("timerToggle");
  var timerReset = document.getElementById("timerReset");

  var overviewModal = document.getElementById("overviewModal");
  var overviewGrid = document.getElementById("overviewGrid");
  var overviewClose = document.getElementById("overviewClose");

  var helpModal = document.getElementById("helpModal");
  var helpClose = document.getElementById("helpClose");

  var blackout = document.getElementById("blackout");
  var toastEl = document.getElementById("toast");

  var current = 0;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var liveInterval = null;

  /* ======================================================================
     1. Stage scaling — 1920x1080 letterboxed into any screen
     ====================================================================== */

  function scaleStage() {
    if (!stage) return;
    var scale = Math.min(window.innerWidth / STAGE_W, window.innerHeight / STAGE_H);
    stage.style.transform = "scale(" + scale + ")";
  }

  window.addEventListener("resize", scaleStage);
  window.addEventListener("orientationchange", scaleStage);
  document.addEventListener("fullscreenchange", scaleStage);
  scaleStage();

  /* ======================================================================
     2. Navigation
     ====================================================================== */

  // First slide index of each official section (zero-based)
  var SECTIONS = [
    { label: "Intro", target: 2 },
    { label: "Device", target: 6 },
    { label: "Tech", target: 13 },
    { label: "Future", target: 18 }
  ];

  function pad2(n) {
    return (n < 10 ? "0" : "") + n;
  }

  function buildSectionTrack() {
    if (!sectionTrack) return;
    sectionTrack.innerHTML = "";
    SECTIONS.forEach(function (section) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "section-track__item";
      btn.dataset.target = String(section.target);
      btn.innerHTML = "<i></i>" + section.label;
      btn.addEventListener("click", function () {
        goTo(section.target);
      });
      sectionTrack.appendChild(btn);
    });
  }

  function updateSectionTrack(index) {
    if (!sectionTrack) return;
    var items = sectionTrack.querySelectorAll(".section-track__item");
    var activeSection = 0;
    SECTIONS.forEach(function (s, i) {
      if (index >= s.target) activeSection = i;
    });

    Array.prototype.forEach.call(items, function (item, i) {
      item.classList.toggle("is-current", i === activeSection);
      item.classList.toggle("is-done", i < activeSection);
      item.setAttribute("aria-current", i === activeSection ? "true" : "false");
    });
  }

  function goTo(index, opts) {
    if (!total) return;
    opts = opts || {};
    var next = Math.max(0, Math.min(total - 1, index));
    current = next;

    slides.forEach(function (slide, i) {
      var on = i === next;
      slide.classList.toggle("is-active", on);
      slide.setAttribute("aria-hidden", on ? "false" : "true");
    });

    var slide = slides[next];

    if (sectionPill) sectionPill.textContent = slide.dataset.section || "Samanvay";
    if (stage) stage.dataset.accent = slide.dataset.accent || "teal";

    if (slideCounter) {
      slideCounter.innerHTML = "<b>" + pad2(next + 1) + "</b> / " + pad2(total);
    }

    if (progressFill) {
      progressFill.style.width = ((next + 1) / total) * 100 + "%";
    }

    if (prevBtn) prevBtn.disabled = next === 0;
    if (nextBtn) nextBtn.disabled = next === total - 1;

    updateSectionTrack(next);
    updateNotes(slide);
    syncHash(next);

    if (!opts.silent) onEnter(next);

    // Keep dark overlay / modals usable with the new slide behind them
    if (overviewModal && overviewModal.classList.contains("is-open")) {
      updateOverviewCurrent(next);
    }
  }

  function nextSlide() {
    if (current < total - 1) goTo(current + 1);
  }
  function prevSlide() {
    if (current > 0) goTo(current - 1);
  }

  if (prevBtn) prevBtn.addEventListener("click", prevSlide);
  if (nextBtn) nextBtn.addEventListener("click", nextSlide);

  // Route cards jump to their section
  document.querySelectorAll("[data-goto]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var target = parseInt(btn.dataset.goto, 10);
      if (!isNaN(target)) goTo(target);
    });
  });

  /* ======================================================================
     3. Hash, keyboard, swipe
     ====================================================================== */

  function syncHash(index) {
    var hash = "#slide-" + (index + 1);
    if (window.location.hash === hash) return;
    try {
      history.replaceState(null, "", hash);
    } catch (err) {
      /* file:// in some browsers blocks history — navigation still works */
    }
  }

  function indexFromHash() {
    var match = window.location.hash.match(/^#slide-(\d+)$/i);
    if (!match) return 0;
    var n = parseInt(match[1], 10);
    if (isNaN(n)) return 0;
    return Math.max(0, Math.min(total - 1, n - 1));
  }

  window.addEventListener("hashchange", function () {
    var index = indexFromHash();
    if (index !== current) goTo(index);
  });

  function anyOverlayOpen() {
    return (
      (overviewModal && overviewModal.classList.contains("is-open")) ||
      (helpModal && helpModal.classList.contains("is-open"))
    );
  }

  function closeOverlays() {
    closeOverview();
    closeHelp();
  }

  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;

    var tag = (e.target && e.target.tagName ? e.target.tagName : "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable) return;

    if (e.key === "Escape") {
      if (blackout && blackout.classList.contains("is-on")) {
        e.preventDefault();
        blackout.classList.remove("is-on");
        return;
      }
      if (anyOverlayOpen()) {
        e.preventDefault();
        closeOverlays();
        return;
      }
      if (document.body.classList.contains("notes-open")) {
        e.preventDefault();
        toggleNotes(false);
        return;
      }
    }

    switch (e.key) {
      case "ArrowRight":
      case "ArrowDown":
      case "PageDown":
      case " ":
        e.preventDefault();
        nextSlide();
        break;

      case "ArrowLeft":
      case "ArrowUp":
      case "PageUp":
        e.preventDefault();
        prevSlide();
        break;

      case "Home":
        e.preventDefault();
        goTo(0);
        break;

      case "End":
        e.preventDefault();
        goTo(total - 1);
        break;

      case "o":
      case "O":
        e.preventDefault();
        toggleOverview();
        break;

      case "n":
      case "N":
        e.preventDefault();
        toggleNotes();
        break;

      case "t":
      case "T":
        e.preventDefault();
        toggleTimerWidget();
        break;

      case "f":
      case "F":
        e.preventDefault();
        toggleFullscreen();
        break;

      case "b":
      case "B":
        e.preventDefault();
        if (blackout) blackout.classList.toggle("is-on");
        break;

      case "?":
      case "h":
      case "H":
        e.preventDefault();
        toggleHelp();
        break;

      default:
        break;
    }
  });

  // Pointer swipe
  var swipeX = 0;
  var swipeY = 0;
  var swiping = false;

  function ignoreSwipe(target) {
    if (!target || !target.closest) return false;
    return Boolean(
      target.closest(
        "button, a, input, select, textarea, summary, label, .overlay, .notes-drawer, .timer, .topbar, .nav, .footer, .console, .alloc-controls, .bench, .chart-card"
      )
    );
  }

  if (stage) {
    stage.addEventListener("pointerdown", function (e) {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      if (ignoreSwipe(e.target)) return;
      swipeX = e.clientX;
      swipeY = e.clientY;
      swiping = true;
    });

    stage.addEventListener("pointerup", function (e) {
      if (!swiping) return;
      swiping = false;
      var dx = e.clientX - swipeX;
      var dy = e.clientY - swipeY;
      if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.3) {
        if (dx < 0) nextSlide();
        else prevSlide();
      }
    });

    stage.addEventListener("pointercancel", function () {
      swiping = false;
    });
  }

  /* ======================================================================
     4. Notes, timer, overview, help, fullscreen, blackout, toast
     ====================================================================== */

  function updateNotes(slide) {
    if (!notesBody) return;
    var note = slide.querySelector(".notes-src");
    var say = note ? note.textContent.trim() : "No notes for this slide.";
    notesTime.textContent = note && note.dataset.time ? note.dataset.time : "";
    notesTitle.textContent = slide.dataset.title || "";
    notesBody.textContent = say;
  }

  function toggleNotes(force) {
    var open = typeof force === "boolean" ? force : !document.body.classList.contains("notes-open");
    document.body.classList.toggle("notes-open", open);
    if (notesDrawer) notesDrawer.setAttribute("aria-hidden", open ? "false" : "true");
    if (notesBtn) notesBtn.setAttribute("aria-pressed", open ? "true" : "false");
  }

  if (notesBtn) {
    notesBtn.addEventListener("click", function () {
      toggleNotes();
    });
  }

  // Presenter timer
  var remaining = TIMER_TOTAL;
  var timerHandle = null;

  function renderTimer() {
    var m = Math.floor(remaining / 60);
    var s = remaining % 60;
    timerDisplay.textContent = pad2(m) + ":" + pad2(s);
    timerDisplay.classList.toggle("is-warning", remaining <= 60);
  }

  function stopTimer() {
    if (timerHandle) {
      clearInterval(timerHandle);
      timerHandle = null;
    }
    timerToggle.textContent = "Start";
  }

  function startTimer() {
    if (timerHandle) return;
    if (remaining <= 0) remaining = TIMER_TOTAL;
    timerToggle.textContent = "Pause";
    timerHandle = setInterval(function () {
      remaining -= 1;
      renderTimer();
      if (remaining <= 0) {
        stopTimer();
        showToast("Time is up — move to the close.");
      }
    }, 1000);
  }

  if (timerToggle) {
    timerToggle.addEventListener("click", function () {
      if (timerHandle) stopTimer();
      else startTimer();
    });
  }

  if (timerReset) {
    timerReset.addEventListener("click", function () {
      stopTimer();
      remaining = TIMER_TOTAL;
      renderTimer();
    });
  }

  function toggleTimerWidget() {
    if (!timerWidget) return;
    var open = timerWidget.classList.toggle("is-open");
    timerWidget.setAttribute("aria-hidden", open ? "false" : "true");
    if (timerBtn) timerBtn.setAttribute("aria-pressed", open ? "true" : "false");
  }

  if (timerBtn) timerBtn.addEventListener("click", toggleTimerWidget);

  // Overview
  function buildOverview() {
    if (!overviewGrid) return;
    overviewGrid.innerHTML = "";
    slides.forEach(function (slide, i) {
      var item = document.createElement("button");
      item.type = "button";
      item.className = "ov-item";

      var num = document.createElement("span");
      num.className = "ov-item__num";
      num.textContent = pad2(i + 1) + " · " + (slide.dataset.section || "");

      var title = document.createElement("span");
      title.className = "ov-item__title";
      title.textContent = slide.dataset.title || ("Slide " + (i + 1));

      item.appendChild(num);
      item.appendChild(title);

      item.addEventListener("click", function () {
        goTo(i);
        closeOverview();
      });

      overviewGrid.appendChild(item);
    });
  }

  function updateOverviewCurrent(index) {
    if (!overviewGrid) return;
    var items = overviewGrid.querySelectorAll(".ov-item");
    Array.prototype.forEach.call(items, function (item, i) {
      item.classList.toggle("is-current", i === index);
      item.setAttribute("aria-current", i === index ? "true" : "false");
    });
  }

  var lastFocused = null;

  function openOverview() {
    if (!overviewModal) return;
    lastFocused = document.activeElement;
    overviewModal.classList.add("is-open");
    overviewModal.setAttribute("aria-hidden", "false");
    if (overviewBtn) overviewBtn.setAttribute("aria-pressed", "true");
    updateOverviewCurrent(current);
    if (overviewClose) overviewClose.focus();
  }

  function closeOverview() {
    if (!overviewModal) return;
    overviewModal.classList.remove("is-open");
    overviewModal.setAttribute("aria-hidden", "true");
    if (overviewBtn) overviewBtn.setAttribute("aria-pressed", "false");
    if (lastFocused && lastFocused.focus) lastFocused.focus();
  }

  function toggleOverview() {
    if (!overviewModal) return;
    if (overviewModal.classList.contains("is-open")) closeOverview();
    else openOverview();
  }

  if (overviewBtn) overviewBtn.addEventListener("click", toggleOverview);
  if (overviewClose) overviewClose.addEventListener("click", closeOverview);

  // Help
  function openHelp() {
    if (!helpModal) return;
    helpModal.classList.add("is-open");
    helpModal.setAttribute("aria-hidden", "false");
    if (helpClose) helpClose.focus();
  }
  function closeHelp() {
    if (!helpModal) return;
    helpModal.classList.remove("is-open");
    helpModal.setAttribute("aria-hidden", "true");
  }
  function toggleHelp() {
    if (!helpModal) return;
    if (helpModal.classList.contains("is-open")) closeHelp();
    else openHelp();
  }
  if (helpClose) helpClose.addEventListener("click", closeHelp);

  // Fullscreen
  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      var req = document.documentElement.requestFullscreen;
      if (req) {
        req.call(document.documentElement).catch(function () {});
      }
    } else if (document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
  }
  if (fullscreenBtn) fullscreenBtn.addEventListener("click", toggleFullscreen);

  // Blackout: tap to wake
  if (blackout) {
    blackout.addEventListener("click", function () {
      blackout.classList.remove("is-on");
    });
  }

  // Toast
  var toastHandle = null;
  function showToast(message) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.add("is-on");
    if (toastHandle) clearTimeout(toastHandle);
    toastHandle = setTimeout(function () {
      toastEl.classList.remove("is-on");
    }, 2400);
  }

  /* ======================================================================
     5. Urgency model — slide 15
     U = 0.40G + 0.30R + 0.20S + 0.10H   (rain discount applied last)
     ====================================================================== */

  var u = {
    G: document.getElementById("uG"),
    T: document.getElementById("uT"),
    S: document.getElementById("uS"),
    H: document.getElementById("uH"),
    rain: document.getElementById("uRain"),
    out: document.getElementById("uOut"),
    band: document.getElementById("uBand"),
    note: document.getElementById("uNote"),
    vals: {
      G: document.getElementById("uGVal"),
      T: document.getElementById("uTVal"),
      S: document.getElementById("uSVal"),
      H: document.getElementById("uHVal")
    },
    bars: {
      G: document.getElementById("uBarG"),
      R: document.getElementById("uBarR"),
      S: document.getElementById("uBarS"),
      H: document.getElementById("uBarH")
    },
    terms: {
      G: document.getElementById("uValG"),
      R: document.getElementById("uValR"),
      S: document.getElementById("uValS"),
      H: document.getElementById("uValH")
    }
  };

  function clamp01(v) {
    return Math.max(0, Math.min(1, v));
  }

  function fillTrack(input) {
    if (!input) return;
    var min = parseFloat(input.min) || 0;
    var max = parseFloat(input.max) || 100;
    var pct = ((parseFloat(input.value) - min) / (max - min)) * 100;
    input.style.setProperty("--fill", pct + "%");
  }

  function urgencyBand(value) {
    if (value >= 0.9) return { label: "CRITICAL", color: "#ff7488", bg: "rgba(255,116,136,0.12)" };
    if (value >= 0.7) return { label: "HIGH", color: "#f6b74c", bg: "rgba(246,183,76,0.12)" };
    if (value >= 0.4) return { label: "MODERATE", color: "#37e2c3", bg: "rgba(55,226,195,0.12)" };
    return { label: "LOW", color: "#8aaba8", bg: "rgba(138,171,168,0.1)" };
  }

  function computeUrgency() {
    if (!u.G) return;

    var G = parseFloat(u.G.value) / 100;
    var hours = parseFloat(u.T.value);
    var R = clamp01(1 - hours / 12);
    var S = parseFloat(u.S.value) / 100;
    var H = parseFloat(u.H.value) / 24;
    var rain = u.rain && u.rain.classList.contains("is-on");

    var terms = { G: 0.4 * G, R: 0.3 * R, S: 0.2 * S, H: 0.1 * H };
    var total = terms.G + terms.R + terms.S + terms.H;
    if (rain) total *= 0.5;

    u.vals.G.textContent = Math.round(G * 100) + "%";
    u.vals.T.textContent = hours + " h";
    u.vals.S.textContent = S.toFixed(2);
    u.vals.H.textContent = Math.round(H * 24) + " h";

    u.out.textContent = total.toFixed(2);

    var band = urgencyBand(total);
    u.band.textContent = band.label;
    u.band.style.color = band.color;
    u.band.style.borderColor = band.color;
    u.band.style.background = band.bg;

    ["G", "R", "S", "H"].forEach(function (key) {
      var fraction = key === "G" ? G : key === "R" ? R : key === "S" ? S : H;
      if (u.bars[key]) u.bars[key].style.width = Math.round(fraction * 100) + "%";
      if (u.terms[key]) u.terms[key].textContent = terms[key].toFixed(2);
    });

    if (u.note) {
      u.note.textContent = rain
        ? "Rain discount applied: urgency halved while soil stays above wilt + 10. The water is saved for a drier hour."
        : "Weights are policy configuration, not magic constants. The pack file sets them; the arbiter applies them deterministically.";
    }

    [u.G, u.T, u.S, u.H].forEach(fillTrack);
  }

  if (u.G) {
    [u.G, u.T, u.S, u.H].forEach(function (input) {
      input.addEventListener("input", computeUrgency);
    });
    if (u.rain) {
      u.rain.addEventListener("click", function () {
        var on = u.rain.classList.toggle("is-on");
        u.rain.setAttribute("aria-pressed", on ? "true" : "false");
        computeUrgency();
      });
    }
    computeUrgency();
  }

  /* ======================================================================
     6. Allocator — slide 16
     Budget above the 15% floor; priority-greedy by urgency.
     ====================================================================== */

  var alloc = {
    tank: document.getElementById("aTank"),
    tankVal: document.getElementById("aTankVal"),
    modeChip: document.getElementById("aModeChip"),
    moistA: document.getElementById("aMoistA"),
    moistB: document.getElementById("aMoistB"),
    moistAVal: document.getElementById("aMoistAVal"),
    moistBVal: document.getElementById("aMoistBVal"),
    UA: document.getElementById("aUA"),
    UB: document.getElementById("aUB"),
    awardA: document.getElementById("aAwardA"),
    awardB: document.getElementById("aAwardB"),
    secA: document.getElementById("aSecA"),
    secB: document.getElementById("aSecB"),
    whyA: document.getElementById("aWhyA"),
    whyB: document.getElementById("aWhyB"),
    barA: document.getElementById("aBarA"),
    barB: document.getElementById("aBarB"),
    cardA: document.getElementById("aCardA"),
    cardB: document.getElementById("aCardB"),
    usable: document.getElementById("bUsable"),
    given: document.getElementById("bGiven"),
    left: document.getElementById("bLeft"),
    meter: document.getElementById("bMeter"),
    log: document.getElementById("allocLog"),
    run: document.getElementById("allocRun"),
    reset: document.getElementById("allocReset")
  };

  var ALLOC_DEFAULTS = { tank: 18, a: 23, b: 44 };
  var TARGET = 60;
  var WILT = 25;
  var CAPACITY_L = 50;
  var FLOOR_PCT = 15;
  var MAX_DOSE_L = 60 * 0.06;
  var MIN_DOSE_L = 1.0;

  function urgencyFor(moisture) {
    var G = clamp01((TARGET - moisture) / (TARGET - WILT));
    var ttcHours = Math.max(0, (moisture - WILT) / 1.2); // simple demo drying rate
    var R = clamp01(1 - ttcHours / 12);
    var S = 0.5;
    var H = 0.5;
    return { G: G, R: R, S: S, H: H, U: 0.4 * G + 0.3 * R + 0.2 * S + 0.1 * H };
  }

  function logLines(lines) {
    if (!alloc.log) return;
    alloc.log.innerHTML = lines
      .map(function (line) {
        return line.indexOf("//") === 0 ? '<span class="dim">' + line + "</span>" : line;
      })
      .join("<br />");
  }

  function allocPreview() {
    if (!alloc.tank) return;

    var tank = parseFloat(alloc.tank.value);
    var levelL = (tank / 100) * CAPACITY_L;
    var usable = Math.max(0, levelL - (FLOOR_PCT / 100) * CAPACITY_L);
    var drought = tank <= 30;

    alloc.tankVal.textContent = tank + "% · " + levelL.toFixed(1) + " L";
    alloc.modeChip.textContent = drought ? "DROUGHT MODE" : "NORMAL MODE";
    alloc.modeChip.classList.toggle("is-on", drought);

    var a = parseFloat(alloc.moistA.value);
    var b = parseFloat(alloc.moistB.value);
    alloc.moistAVal.textContent = a + "%";
    alloc.moistBVal.textContent = b + "%";

    var ua = urgencyFor(a);
    var ub = urgencyFor(b);
    alloc.UA.textContent = ua.U.toFixed(2);
    alloc.UB.textContent = ub.U.toFixed(2);

    alloc.usable.textContent = usable.toFixed(1) + " L";
    alloc.given.textContent = "0.0 L";
    alloc.left.textContent = levelL.toFixed(1) + " L";
    alloc.meter.style.width = "100%";

    [alloc.awardA, alloc.awardB].forEach(function (el) {
      if (el) el.textContent = "0.0";
    });
    [alloc.secA, alloc.secB].forEach(function (el) {
      if (el) el.textContent = "waiting for cycle";
    });
    if (alloc.whyA) alloc.whyA.textContent = "—";
    if (alloc.whyB) alloc.whyB.textContent = "—";
    if (alloc.barA) alloc.barA.style.width = "0%";
    if (alloc.barB) alloc.barB.style.width = "0%";
    if (alloc.cardA) alloc.cardA.classList.remove("is-served");
    if (alloc.cardB) alloc.cardB.classList.remove("is-served");

    fillTrack(alloc.tank);
    fillTrack(alloc.moistA);
    fillTrack(alloc.moistB);
  }

  function runAllocation() {
    if (!alloc.tank) return;

    var tank = parseFloat(alloc.tank.value);
    var levelL = (tank / 100) * CAPACITY_L;
    var usable = Math.max(0, levelL - (FLOOR_PCT / 100) * CAPACITY_L);
    var drought = tank <= 30;

    var a = parseFloat(alloc.moistA.value);
    var b = parseFloat(alloc.moistB.value);
    var ua = urgencyFor(a);
    var ub = urgencyFor(b);

    var farms = [
      { id: "farm_a", moisture: a, u: ua.U, award: 0, card: alloc.cardA, awardEl: alloc.awardA, secEl: alloc.secA, whyEl: alloc.whyA, barEl: alloc.barA },
      { id: "farm_b", moisture: b, u: ub.U, award: 0, card: alloc.cardB, awardEl: alloc.awardB, secEl: alloc.secB, whyEl: alloc.whyB, barEl: alloc.barB }
    ];

    var lines = [];
    lines.push("&gt; cycle 0042 · tank " + tank + "% · " + (drought ? "drought" : "normal") + " mode");
    lines.push("&gt; usable above 15% floor: " + usable.toFixed(1) + " L");

    if (levelL < (FLOOR_PCT / 100) * CAPACITY_L) {
      lines.push('<span class="no">S1 FAIL: tank below 15% floor</span>');
      lines.push('<span class="no">verdict: 0 commands · floor protected</span>');
      logLines(lines);
      alloc.given.textContent = "0.0 L";
      alloc.left.textContent = levelL.toFixed(1) + " L";
      [alloc.awardA, alloc.awardB].forEach(function (el) { if (el) el.textContent = "0.0"; });
      [alloc.secA, alloc.secB].forEach(function (el) { if (el) el.textContent = "blocked · S1"; });
      return;
    }

    var eligible = farms.filter(function (f) {
      return drought ? f.moisture <= WILT : f.moisture < TARGET;
    });

    var blocked = farms.filter(function (f) {
      return eligible.indexOf(f) === -1;
    });

    blocked.forEach(function (f) {
      lines.push('<span class="dim">hold ' + f.id + ": " + f.moisture + "% · " +
        (drought ? "not below critical 25%" : "already at target") + "</span>");
    });

    if (!eligible.length) {
      lines.push('<span class="warn">0 eligible consumers — rationing holds</span>');
      lines.push('<span class="warn">verdict: 0 commands · reservoir protected</span>');
      logLines(lines);
      alloc.given.textContent = "0.0 L";
      alloc.left.textContent = levelL.toFixed(1) + " L";
      [alloc.secA, alloc.secB].forEach(function (el) { if (el) el.textContent = "held · no critical farm"; });
      return;
    }

    eligible.sort(function (x, y) {
      if (y.u !== x.u) return y.u - x.u;
      return x.id < y.id ? -1 : 1;
    });

    var budget = usable;
    var delivered = 0;

    eligible.forEach(function (f) {
      var demandL = (TARGET - f.moisture) / 2.0;
      var dose = Math.min(MAX_DOSE_L, demandL, budget);

      if (dose < MIN_DOSE_L) {
        f.award = 0;
        lines.push('<span class="dim">' + f.id + " skipped: " + dose.toFixed(2) + " L below min dose 1 L</span>");
      } else {
        f.award = Math.round(dose * 10) / 10;
        budget -= dose;
        delivered += dose;
      }

      var seconds = Math.round(f.award / 0.06);
      if (f.awardEl) f.awardEl.textContent = f.award.toFixed(1);
      if (f.secEl) f.secEl.textContent = seconds + " s pump · U " + f.u.toFixed(2);
      if (f.whyEl) {
        f.whyEl.textContent = f.award > 0
          ? "G " + (clamp01((TARGET - f.moisture) / (TARGET - WILT))).toFixed(2) + " · awarded by priority"
          : "below minimum dose — held";
      }
      if (f.barEl) {
        f.barEl.style.width = Math.round((f.award / MAX_DOSE_L) * 100) + "%";
        f.barEl.style.background = f.award > 0 ? "var(--acc)" : "rgba(255,255,255,.2)";
      }
      if (f.card) f.card.classList.toggle("is-served", f.award > 0);

      if (f.award > 0) {
        lines.push('<span class="ok">' + f.id + " ← " + f.award.toFixed(1) + " L · " + seconds + " s · S1–S8 pass</span>");
      }
    });

    alloc.given.textContent = delivered.toFixed(1) + " L";
    alloc.left.textContent = (levelL - delivered).toFixed(1) + " L";
    alloc.meter.style.width = Math.max(0, 100 - (delivered / Math.max(usable, 0.001)) * 100) + "%";
    alloc.meter.style.background = drought ? "var(--amber)" : "var(--acc)";

    lines.push("&gt; budget left " + budget.toFixed(1) + " L · floor " + ((FLOOR_PCT / 100) * CAPACITY_L).toFixed(1) + " L protected");
    lines.push('<span class="ok">verdict: ' + (delivered > 0 ? "1–2 timed commands · 0 rejected" : "0 commands") + "</span>");
    logLines(lines);
  }

  if (alloc.tank) {
    [alloc.tank, alloc.moistA, alloc.moistB].forEach(function (input) {
      input.addEventListener("input", allocPreview);
    });
    if (alloc.run) alloc.run.addEventListener("click", runAllocation);
    if (alloc.reset) {
      alloc.reset.addEventListener("click", function () {
        alloc.tank.value = ALLOC_DEFAULTS.tank;
        alloc.moistA.value = ALLOC_DEFAULTS.a;
        alloc.moistB.value = ALLOC_DEFAULTS.b;
        allocPreview();
        logLines(["// press “Run cycle”", "// allocator: priority by urgency", "// tie-break: farm id, deterministic"]);
      });
    }
    allocPreview();
  }

  /* ======================================================================
     7. Safety console — slide 12
     ====================================================================== */

  var safety = {
    toggles: document.querySelectorAll("#safetyToggles .toggle"),
    verdict: document.getElementById("safetyVerdict"),
    verdictText: document.getElementById("safetyVerdictText"),
    verdictSub: document.getElementById("safetyVerdictSub"),
    run: document.getElementById("safetyRun"),
    reset: document.getElementById("safetyReset"),
    log: document.getElementById("safetyLog")
  };

  var faults = { tank: false, soak: false, kill: false, node: false, soil: false, stale: false };
  var ruleEls = {};

  Array.prototype.forEach.call(document.querySelectorAll(".rule[data-rule]"), function (el) {
    ruleEls[el.dataset.rule] = el;
  });

  function ruleState() {
    return {
      S1: { pass: !faults.tank, value: faults.tank ? "12%" : "62%", why: "reservoir above 15% floor" },
      S2: { pass: true, value: "30 s", why: "duration ≤ 60 s" },
      S3: { pass: !faults.soak, value: faults.soak ? "4 min" : "42 min", why: "soak gap ≥ 20 min" },
      S4: { pass: true, value: "1", why: "≤ 2 concurrent pumps" },
      S5: { pass: !faults.soil, value: faults.soil ? "92%" : "41%", why: "below 85% saturation" },
      S6: { pass: !faults.stale, value: faults.stale ? "stale" : "ok", why: "fresh, in-range data" },
      S7: { pass: !faults.kill, value: faults.kill ? "ON" : "off", why: "kill switch must be off" },
      S8: { pass: !faults.node, value: faults.node ? "offline" : "yes", why: "node online + heartbeat" }
    };
  }

  function evaluateSafety(log) {
    var state = ruleState();
    var firstFail = null;

    Object.keys(state).forEach(function (key) {
      var el = ruleEls[key];
      var s = state[key];
      if (!el) return;
      el.classList.toggle("is-pass", s.pass);
      el.classList.toggle("is-fail", !s.pass);
      var v = el.querySelector(".rule__v");
      if (v) v.textContent = s.value;
      if (!s.pass && !firstFail) firstFail = key;
    });

    var ok = !firstFail;
    if (safety.verdict) safety.verdict.classList.toggle("is-blocked", !ok);
    if (safety.verdictText) safety.verdictText.textContent = ok ? "APPROVED" : "REJECTED · " + firstFail;
    if (safety.verdictSub) {
      safety.verdictSub.textContent = ok
        ? "30 s · pump A · 1 concurrent"
        : state[firstFail].why + " not met";
    }

    if (log) {
      var lines = [];
      lines.push("&gt; cmd c-000142 · farm_a · pump on · 30 s");
      Object.keys(state).forEach(function (key) {
        var s = state[key];
        lines.push(
          (s.pass ? '<span class="ok">' : '<span class="no">') +
            key + " " + s.value + (s.pass ? " · pass" : " · FAIL") + "</span>"
        );
      });
      lines.push(
        ok
          ? '<span class="ok">verdict: approved · published to MQTT</span>'
          : '<span class="no">verdict: rejected · no command sent</span>'
      );
      safety.log.innerHTML = lines.join("<br />");
    }
  }

  Array.prototype.forEach.call(safety.toggles, function (btn) {
    btn.addEventListener("click", function () {
      var key = btn.dataset.fault;
      faults[key] = !faults[key];
      btn.classList.toggle("is-on", faults[key]);
      btn.setAttribute("aria-pressed", faults[key] ? "true" : "false");
      evaluateSafety(false);
    });
  });

  if (safety.run) {
    safety.run.addEventListener("click", function () {
      evaluateSafety(true);
    });
  }

  if (safety.reset) {
    safety.reset.addEventListener("click", function () {
      Object.keys(faults).forEach(function (k) { faults[k] = false; });
      Array.prototype.forEach.call(safety.toggles, function (btn) {
        btn.classList.remove("is-on");
        btn.setAttribute("aria-pressed", "false");
      });
      evaluateSafety(false);
      if (safety.log) {
        safety.log.innerHTML =
          "&gt; gateway idle · 8 rules armed<br />" +
          '<span class="ok">last command: approved · 30 s · pump_a</span>';
      }
      showToast("Safety gateway reset — all clear");
    });
  }

  if (safety.log) {
    safety.log.innerHTML =
      "&gt; gateway idle · 8 rules armed<br />" +
      '<span class="ok">last command: approved · 30 s · pump_a</span>';
  }
  evaluateSafety(false);

  /* ======================================================================
     8. Benchmark — slide 18
     Source: repo docs/evidence/benchmarks (SIMULATED, 100 runs)
     ====================================================================== */

  var BENCH = {
    overall: {
      label: "All scenarios",
      stress: [47.82, 49.90, 47.82, 37.22],
      water: [174.81, 162.86, 174.81, 149.23],
      fair: 0.94,
      note: "Mean per run across all five scenarios. Lower is better."
    },
    normal_week: {
      label: "Normal week",
      stress: [105.10, 116.55, 105.10, 51.70],
      water: [317.20, 321.12, 317.20, 299.02],
      fair: 1.00,
      note: "A full week of ordinary demand — the strongest crop-stress result."
    },
    heatwave: {
      label: "Heatwave",
      stress: [0, 0, 0, 0],
      water: [224.30, 172.80, 224.30, 152.90],
      fair: 1.00,
      note: "No crop-stress episodes in any policy; water use is the differentiator."
    },
    rain_forecast: {
      label: "Rain forecast",
      stress: [0, 0, 0, 0],
      water: [171.01, 172.80, 171.01, 151.52],
      fair: 1.00,
      note: "Rain expected inside 24 h. Samanvay holds water; baselines water on schedule."
    },
    sensor_failure: {
      label: "Sensor failure",
      stress: [1.02, 0.00, 1.02, 1.44],
      water: [161.52, 147.60, 161.52, 142.72],
      fair: 0.76,
      note: "Honest trade-off: Samanvay used less water but logged slightly more stress."
    },
    drought: {
      label: "Drought",
      stress: [132.96, 132.96, 132.96, 132.96],
      water: [0, 0, 0, 0],
      fair: 0,
      note: "Null result: every policy delivered 0 L and scored identically. Reported, not hidden."
    }
  };

  // Order: baselines first, ours last
  var POLICIES = [
    { name: "Fixed timer", key: 1 },
    { name: "Equal split", key: 0 },
    { name: "Threshold only", key: 2 },
    { name: "Samanvay", key: 3, ours: true }
  ];

  var benchState = { scenario: "overall", metric: "stress" };
  var benchBars = document.getElementById("benchBars");
  var benchNote = document.getElementById("benchNote");
  var benchDelta = document.getElementById("benchDelta");
  var benchDeltaLabel = document.getElementById("benchDeltaLabel");
  var benchDelta2 = document.getElementById("benchDelta2");
  var benchDeltaLabel2 = document.getElementById("benchDeltaLabel2");
  var benchFair = document.getElementById("benchFair");

  function deltaText(ours, base) {
    if (base === 0) {
      if (ours === 0) return { text: "0%", worse: false };
      return { text: "n/a", worse: true };
    }
    var pct = ((ours - base) / base) * 100;
    var rounded = Math.round(pct);
    return {
      text: (rounded > 0 ? "+" : rounded < 0 ? "−" : "±") + Math.abs(rounded) + "%",
      worse: pct > 0.5
    };
  }

  function renderBench() {
    if (!benchBars) return;

    var data = BENCH[benchState.scenario];
    var values = data[benchState.metric];
    var max = Math.max.apply(null, values.concat([1]));
    var unit = benchState.metric === "stress" ? "h" : "L";

    benchBars.innerHTML = "";
    POLICIES.forEach(function (policy) {
      var value = values[policy.key];
      var row = document.createElement("div");
      row.className = "bar-row" + (policy.ours ? " is-ours" : "");

      var label = document.createElement("span");
      label.className = "bar-row__l";
      label.textContent = policy.name;

      var track = document.createElement("span");
      track.className = "bar-row__track";
      var fill = document.createElement("span");
      fill.className = "bar-row__fill";
      fill.style.width = "0%";
      track.appendChild(fill);

      var val = document.createElement("span");
      val.className = "bar-row__v";
      val.textContent = value.toFixed(1) + " " + unit;

      row.appendChild(label);
      row.appendChild(track);
      row.appendChild(val);
      benchBars.appendChild(row);

      requestAnimationFrame(function () {
        fill.style.width = (value / max) * 100 + "%";
      });
    });

    if (benchNote) benchNote.textContent = data.note + " Source: docs/evidence · SIMULATED.";

    var dStress = deltaText(data.stress[3], data.stress[1]);
    var dWater = deltaText(data.water[3], data.water[1]);

    if (benchDelta) {
      benchDelta.textContent = dStress.text;
      benchDelta.parentElement.classList.toggle("delta--warn", dStress.worse || data.stress[1] === 0);
    }
    if (benchDeltaLabel) {
      benchDeltaLabel.textContent = data.stress[1] === 0
        ? "crop-stress · no baseline signal in this scenario"
        : "crop-stress vs fixed timer · " + data.label.toLowerCase();
    }

    if (benchDelta2) {
      benchDelta2.textContent = dWater.text;
      benchDelta2.parentElement.classList.toggle("delta--warn", dWater.worse || data.water[1] === 0);
    }
    if (benchDeltaLabel2) {
      benchDeltaLabel2.textContent = data.water[1] === 0
        ? "water used · null result (0 L for every policy)"
        : "water used vs fixed timer · " + data.label.toLowerCase();
    }

    if (benchFair) {
      benchFair.textContent = data.fair ? data.fair.toFixed(2) : "n/a";
    }
  }

  document.querySelectorAll("#benchScenarios .tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      document.querySelectorAll("#benchScenarios .tab").forEach(function (t) {
        t.classList.toggle("is-active", t === tab);
      });
      benchState.scenario = tab.dataset.scenario;
      renderBench();
    });
  });

  document.querySelectorAll("#benchMetric .tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      document.querySelectorAll("#benchMetric .tab").forEach(function (t) {
        t.classList.toggle("is-active", t === tab);
      });
      benchState.metric = tab.dataset.metric;
      renderBench();
    });
  });

  renderBench();

  /* ======================================================================
     9. Small live details — hero countdown + dashboard drift
     ====================================================================== */

  function startLive() {
    stopLive();
    if (reduceMotion) return;
    var heroCount = document.querySelector(".field-card__foot b");
    var dashA = document.getElementById("dashA");
    var dashB = document.getElementById("dashB");
    var tick = 0;

    liveInterval = setInterval(function () {
      tick += 1;
      if (current === 0 && heroCount) {
        var secs = 4 - (tick % 4);
        heroCount.textContent = secs + " s";
      }
      if (current === 12) {
        var a = 38 + Math.round(Math.sin(tick / 2.2) * 1.4);
        var b = 47 + Math.round(Math.cos(tick / 2.8) * 1.2);
        if (dashA) dashA.innerHTML = a + "<small>%</small>";
        if (dashB) dashB.innerHTML = b + "<small>%</small>";
      }
    }, 2400);
  }

  function stopLive() {
    if (liveInterval) {
      clearInterval(liveInterval);
      liveInterval = null;
    }
  }

  var allocPlayed = false;

  function onEnter(index) {
    if (index === 0 || index === 12) startLive();
    else stopLive();

    // First visit to the allocator: show a completed cycle so the slide reads
    // as a live system, not an empty form. Reset lets the presenter replay it.
    if (index === 15 && !allocPlayed) {
      allocPlayed = true;
      runAllocation();
    }
  }

  /* ======================================================================
     Boot
     ====================================================================== */

  buildSectionTrack();
  buildOverview();
  goTo(indexFromHash(), { silent: true });
  onEnter(current);
  renderTimer();

  // First-visit hint for the presenter (dismisses itself)
  setTimeout(function () {
    showToast("Shortcuts: → next · O overview · N notes · T timer · ? help");
  }, 900);
})();