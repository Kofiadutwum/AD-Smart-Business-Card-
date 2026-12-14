/* shop2.js: movement and small behaviours for the redesigned shop page (templates/cards/business_v2.html).
 * Everything here is an extra: without it the page still reads and scrolls (strip scrolls by hand, rows are one colour, all content shows). */
(function () {
  "use strict";
  var root = document.querySelector(".shop2");
  if (!root) return;
  var still = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  root.classList.add("s2-js");

  function debounce(fn, ms) {
    var timer;
    return function () { clearTimeout(timer); timer = setTimeout(fn, ms); };
  }

  /* ---- scroll reveal, with a short stagger inside lists ---- */
  root.querySelectorAll("[data-stagger]").forEach(function (list) {
    list.querySelectorAll(".s2-reveal").forEach(function (el, i) { el.style.setProperty("--d", Math.min(i, 8) * 0.12 + "s"); });
  });
  var reveals = root.querySelectorAll(".s2-reveal");
  if (!("IntersectionObserver" in window) || still) {
    reveals.forEach(function (el) { el.classList.add("is-in"); });
  } else {
    var seen = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-in");
        seen.unobserve(entry.target);
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -6% 0px" });
    reveals.forEach(function (el) { seen.observe(el); });
  }

  /* ---- the cover picture drifts a little slower than the page ---- */
  var pic = root.querySelector("[data-parallax]");
  if (pic && !still) {
    var waiting = false;
    window.addEventListener("scroll", function () {
      if (waiting) return;
      waiting = true;
      requestAnimationFrame(function () {
        waiting = false;
        var y = Math.min(window.scrollY, pic.offsetHeight);
        pic.style.setProperty("--py", (y * 0.22).toFixed(1) + "px");
      });
    }, { passive: true });
  }

  /* ---- strips that loop without a seam: the gallery line and the two rows of customer words ---- */
  var strips = root.querySelectorAll("[data-marquee], [data-lane]");
  function runStrip(box) {
    var track = box.querySelector("ul");
    track.querySelectorAll("[data-clone]").forEach(function (el) { el.remove(); });
    track.style.removeProperty("--s2-run");
    if (still) return;
    var firsts = Array.prototype.slice.call(track.children);
    var one = track.scrollWidth;
    if (!firsts.length || !one) return;
    // each half must be wider than the window, so repeat the cards until it is
    var copies = Math.max(1, Math.ceil(box.clientWidth / one));
    var half = [];
    for (var c = 0; c < copies; c++) half = half.concat(firsts);
    var frag = document.createDocumentFragment();
    // the first half is the originals plus extra copies, the second half repeats it exactly
    for (var h = 0; h < 2; h++) {
      for (var i = h ? 0 : firsts.length; i < half.length; i++) {
        var clone = half[i].cloneNode(true);
        clone.setAttribute("data-clone", "");
        clone.setAttribute("aria-hidden", "true");
        clone.querySelectorAll("button").forEach(function (b) { b.tabIndex = -1; });
        frag.appendChild(clone);
      }
    }
    track.appendChild(frag);
    var width = track.scrollWidth / 2;
    track.style.setProperty("--s2-run", (width / (box.hasAttribute("data-lane") ? 34 : 42)).toFixed(1) + "s");
  }
  function runStrips() { strips.forEach(runStrip); }
  if (strips.length) {
    runStrips();
    window.addEventListener("load", runStrips);
    window.addEventListener("resize", debounce(runStrips, 250));
  }

  /* ---- products: every row of the grid takes the other colour ---- */
  var grid = root.querySelector("[data-rows]");
  function stripe() {
    var row = -1, top = null;
    grid.querySelectorAll(".biz-item").forEach(function (item) {
      if (item.hidden) return;
      var y = item.offsetTop;
      if (top === null || Math.abs(y - top) > 2) { row++; top = y; }
      var want = row % 2 ? "b" : "a";
      if (item.getAttribute("data-row") !== want) item.setAttribute("data-row", want);
    });
  }
  if (grid) {
    stripe();
    if ("ResizeObserver" in window) new ResizeObserver(stripe).observe(grid);
    else window.addEventListener("resize", debounce(stripe, 150));
    // the search box and category chips hide items; start over from the first one still showing
    new MutationObserver(stripe).observe(grid, { subtree: true, attributes: true, attributeFilter: ["hidden"] });
    window.addEventListener("load", stripe);
  }

  /* ---- services: arrows and keys move the row one card at a time ---- */
  var car = root.querySelector("[data-carousel]");
  if (car) {
    var rail = car.querySelector("[data-car-track]");
    var prev = car.querySelector("[data-prev]");
    var next = car.querySelector("[data-next]");
    var sync = function () {
      var room = rail.scrollWidth - rail.clientWidth;
      var fits = room <= 2;
      prev.hidden = fits || rail.scrollLeft <= 2;
      next.hidden = fits || rail.scrollLeft >= room - 2;
    };
    var step = function (dir) {
      var card = rail.firstElementChild;
      if (!card) return;
      var gap = parseFloat(getComputedStyle(rail).columnGap) || 0;
      next.classList.add("is-used");
      rail.scrollBy({ left: dir * (card.offsetWidth + gap), behavior: still ? "auto" : "smooth" });
    };
    prev.addEventListener("click", function () { step(-1); });
    next.addEventListener("click", function () { step(1); });
    rail.addEventListener("scroll", debounce(sync, 40), { passive: true });
    rail.addEventListener("keydown", function (e) {
      if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    });
    window.addEventListener("resize", debounce(sync, 150));
    sync();
  }

  /* ---- every picture: filter by Products / Events ---- */
  var kinds = root.querySelector("[data-kinds]");
  var pics = root.querySelector("[data-gal-grid]");
  if (kinds && pics) {
    kinds.addEventListener("click", function (e) {
      var chip = e.target.closest("[data-kind]");
      if (!chip) return;
      kinds.querySelectorAll("[data-kind]").forEach(function (c) { c.setAttribute("aria-pressed", c === chip ? "true" : "false"); });
      var want = chip.getAttribute("data-kind");
      pics.querySelectorAll("li").forEach(function (li) { li.hidden = !!want && li.getAttribute("data-kind") !== want; });
    });
  }

  /* ---- the big picture view, shared by the strip and the grid ---- */
  var box = root.querySelector("[data-lb]");
  if (box && pics) {
    var shots = Array.prototype.map.call(pics.querySelectorAll("[data-gal]"), function (b) {
      var img = b.querySelector("img");
      return { src: img.getAttribute("data-full") || img.currentSrc || img.src, cap: img.alt };
    });
    var big = box.querySelector("[data-lb-img]");
    var cap = box.querySelector("[data-lb-cap]");
    var count = box.querySelector("[data-lb-count]");
    var at = 0;
    var show = function (n) {
      at = (n + shots.length) % shots.length;
      big.src = shots[at].src;
      big.alt = shots[at].cap;
      cap.textContent = shots[at].cap;
      count.textContent = (at + 1) + " / " + shots.length;
    };
    var open = function (n) {
      show(n);
      if (typeof box.showModal === "function") { if (!box.open) box.showModal(); }
      else box.setAttribute("open", "");
    };
    var shut = function () { if (typeof box.close === "function") box.close(); else box.removeAttribute("open"); };
    root.addEventListener("click", function (e) {
      var b = e.target.closest("[data-gal]");
      if (b) open(parseInt(b.getAttribute("data-gal"), 10) || 0);
    });
    box.querySelector("[data-lb-close]").addEventListener("click", shut);
    box.querySelector("[data-lb-prev]").addEventListener("click", function () { show(at - 1); });
    box.querySelector("[data-lb-next]").addEventListener("click", function () { show(at + 1); });
    box.addEventListener("click", function (e) { if (e.target === box) shut(); });
    box.addEventListener("keydown", function (e) {
      if (e.key === "ArrowRight") show(at + 1);
      else if (e.key === "ArrowLeft") show(at - 1);
    });
    var from = null;
    box.addEventListener("touchstart", function (e) { from = e.touches[0].clientX; }, { passive: true });
    box.addEventListener("touchend", function (e) {
      if (from === null) return;
      var dx = e.changedTouches[0].clientX - from;
      from = null;
      if (Math.abs(dx) > 50) show(at + (dx < 0 ? 1 : -1));
    }, { passive: true });
  }
})();
