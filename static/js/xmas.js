/* Christmas look, landing page: the snowman waits behind the closing band and rises once when it scrolls into view.
 * Without scripting, or under reduced motion, it simply stays up (see static/css/xmas.css). */
(function () {
  var perch = document.querySelector(".xmas-perch");
  if (!perch || !("IntersectionObserver" in window) || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  perch.classList.add("is-wait");
  new IntersectionObserver(function (seen, watcher) {
    if (!seen[0].isIntersecting) return;
    perch.classList.remove("is-wait");
    watcher.disconnect();
  }, { threshold: 0.6 }).observe(perch);
})();
