/* marketplace.js — each shop's rows of products on /shops get their left and right arrows.
   Without this script the rows still scroll by touch, trackpad or keyboard (the page works either way). */
(function () {
  "use strict";
  var layout = document.querySelector("[data-shops]");
  if (!layout) return;

  // Each row of products scrolls on its own. An arrow shows only while there is more to see in that direction;
  // one tap moves a screenful. Without this script the row still scrolls by touch, trackpad or keyboard.
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  layout.querySelectorAll("[data-row]").forEach(function (row) {
    var track = row.querySelector("[data-row-track]");
    var prev = row.querySelector("[data-row-prev]");
    var next = row.querySelector("[data-row-next]");
    function update() {
      var rest = track.scrollWidth - track.clientWidth - track.scrollLeft;
      prev.hidden = track.scrollLeft < 2;
      next.hidden = rest < 2;
    }
    function go(direction) {
      track.scrollBy({ left: direction * track.clientWidth, behavior: calm.matches ? "auto" : "smooth" });
    }
    prev.addEventListener("click", function () { go(-1); });
    next.addEventListener("click", function () { go(1); });
    track.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    update();
  });
})();
