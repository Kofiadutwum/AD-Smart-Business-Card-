/* storefront.js — the shop page: search, category chips, the big product view and the order cart.
   Nothing here is needed to read the page or to tap Buy: without JavaScript the grid and Buy still work.
   The cart lives only in this phone's localStorage. The shop hears of it when the shopper presses Send in WhatsApp. */
(function () {
  "use strict";

  var shop = document.querySelector(".shop");
  var grid = shop && shop.querySelector("[data-grid]");
  if (!grid) return;

  var items = Array.prototype.slice.call(grid.querySelectorAll(".biz-item"));

  // ---- search and category chips ------------------------------------------------

  function norm(text) {
    return String(text || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  }
  function words(text) {
    return norm(text).match(/[\p{L}\p{N}_]+/gu) || [];
  }

  // Optimal string alignment: a swapped pair of letters ("castel") counts as one slip, like a typo should.
  function slips(a, b) {
    var prev2 = null, prev = [], row, i, j, cost;
    for (j = 0; j <= b.length; j++) prev[j] = j;
    for (i = 1; i <= a.length; i++) {
      row = [i];
      for (j = 1; j <= b.length; j++) {
        cost = a.charAt(i - 1) === b.charAt(j - 1) ? 0 : 1;
        row[j] = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + cost);
        if (prev2 && i > 1 && j > 1 && a.charAt(i - 1) === b.charAt(j - 2) && a.charAt(i - 2) === b.charAt(j - 1)) {
          row[j] = Math.min(row[j], prev2[j - 2] + 1);
        }
      }
      prev2 = prev;
      prev = row;
    }
    return prev[b.length];
  }

  // shortcut: the same rule as the /shops search (a word of 4+ letters may be 25% off), but edit distance, not difflib.
  function hit(word, list) {
    var i;
    for (i = 0; i < list.length; i++) if (list[i].indexOf(word) !== -1) return true;
    if (word.length < 4) return false;
    for (i = 0; i < list.length; i++) {
      if (1 - slips(word, list[i]) / Math.max(word.length, list[i].length) >= 0.75) return true;
    }
    return false;
  }

  var index = items.map(function (li) { return words(li.getAttribute("data-search")); });
  var tools = shop.querySelector("[data-tools]");
  var input = shop.querySelector("[data-search]");
  var empty = shop.querySelector("[data-empty]");
  var query = [];
  var category = "";
  if (tools) tools.hidden = false;

  function filter() {
    var shown = 0;
    items.forEach(function (li, n) {
      var ok = (!category || li.getAttribute("data-cat") === category) &&
        query.every(function (word) { return hit(word, index[n]); });
      li.hidden = !ok;
      if (ok) shown++;
    });
    if (empty) empty.hidden = shown > 0;
  }

  if (input) {
    input.addEventListener("input", function () {
      query = words(input.value).slice(0, 8);
      filter();
    });
  }
  shop.addEventListener("click", function (event) {
    var chip = event.target.closest(".shop-chip");
    if (!chip) return;
    category = chip.getAttribute("data-cat");
    Array.prototype.forEach.call(chip.parentNode.children, function (other) {
      other.setAttribute("aria-pressed", other === chip ? "true" : "false");
    });
    filter();
  });

  // ---- the order cart -----------------------------------------------------------------

  var bar = document.querySelector("[data-cart]");
  var base = shop.getAttribute("data-cart-url");
  var cartKey = "shopcart:" + shop.getAttribute("data-cart-key");
  var cart = {};
  var send = bar && bar.querySelector("[data-cart-send]");

  function saveCart() {
    try { localStorage.setItem(cartKey, JSON.stringify(cart)); } catch (e) { /* private mode: the cart just lasts this visit */ }
  }

  // ---- sizes and colours: the size sets the price, the colour the picture; both go into Buy and the order line ----

  var BOXES = "[data-colours], [data-sizes]";

  function kindOf(box) { return box.hasAttribute("data-colours") ? "colours" : "sizes"; }

  function choice(li, kind, value) {
    return Array.prototype.filter.call(li.querySelectorAll("[data-" + kind + "] input"), function (input) { return input.value === value; })[0];
  }

  // A cart line is a product, plus "|size" and "\ncolour" once picked; neither name can hold a line break.
  function keyOf(li) {
    var size = li.getAttribute("data-size");
    var colour = li.getAttribute("data-colour");
    return li.getAttribute("data-product") + (size ? "|" + size : "") + (colour ? "\n" + colour : "");
  }

  function idOf(key) { return key.split("\n")[0].split("|")[0]; }
  function sizeOf(key) { return key.split("\n")[0].slice(idOf(key).length + 1); }
  function colourOf(key) { return key.split("\n")[1] || ""; }

  function buyHref(li) {
    var buy = li.querySelector(".biz-buy");
    if (!buy.hasAttribute("data-plain")) buy.setAttribute("data-plain", buy.getAttribute("href"));
    var size = li.getAttribute("data-size");
    var colour = li.getAttribute("data-colour");
    var href = (size && choice(li, "sizes", size).getAttribute("data-href")) || buy.getAttribute("data-plain");
    // a group invite takes no typed message, so only a link that has one gets the colour added
    if (colour && href.indexOf("text=") !== -1) href += encodeURIComponent("\n" + choice(li, "colours", colour).getAttribute("data-note"));
    return href;
  }

  function pick(li, kind, value) {
    var input = choice(li, kind, value);
    if (!input) return;
    input.checked = true;
    if (kind === "colours") {
      li.setAttribute("data-colour", value);
      li.querySelector("img").src = input.getAttribute("data-src"); // data-full stays the cover, for the big view
    } else {
      li.setAttribute("data-size", value);
      var price = li.querySelector(".biz-price");
      if (price) price.textContent = input.getAttribute("data-price");
    }
    var buy = li.querySelector(".biz-buy");
    if (buy) buy.href = buyHref(li);
    var slot = li.querySelector("[data-cart-slot]");
    if (slot && bar && base && send) {
      slot.setAttribute("data-id", keyOf(li));
      control(slot);
    }
  }

  items.forEach(function (li) {
    // the buttons only work with this script, so they only show with it
    Array.prototype.forEach.call(li.querySelectorAll(BOXES), function (box) { box.hidden = false; });
  });
  grid.addEventListener("change", function (event) {
    var box = event.target.closest(BOXES);
    if (box) pick(box.closest(".biz-item"), kindOf(box), event.target.value);
  });

  function message() {
    var lines = [shop.getAttribute("data-cart-intro")];
    items.forEach(function (li) {
      Object.keys(cart).forEach(function (key) {
        if (idOf(key) !== li.getAttribute("data-product")) return;
        // a sized line takes its name and price from that size's button, which carries the same attributes
        var from = sizeOf(key) ? choice(li, "sizes", sizeOf(key)) : li;
        var colour = colourOf(key);
        var name = from.getAttribute("data-title") + (colour ? ", " + choice(li, "colours", colour).getAttribute("data-note") : "");
        var price = from.getAttribute("data-price");
        lines.push(cart[key] + " × " + name + (price ? " (" + price + ")" : ""));
      });
    });
    lines.push(shop.getAttribute("data-page-url"));
    return lines.join("\n");
  }

  function button(className, act, label, aria) {
    var b = document.createElement("button");
    b.type = "button";
    if (className) b.className = className;
    b.setAttribute("data-act", act);
    b.textContent = label;
    if (aria) b.setAttribute("aria-label", aria);
    return b;
  }

  function control(slot) {
    var id = slot.getAttribute("data-id");
    var count = cart[id] || 0;
    var t = bar.dataset;
    slot.textContent = "";
    if (!count) {
      slot.appendChild(button("biz-add", "add", t.tAdd, ""));
      return;
    }
    var step = document.createElement("span");
    step.className = "biz-step";
    step.appendChild(button("", "less", "−", t.tLess));
    var out = document.createElement("output");
    out.textContent = count;
    step.appendChild(out);
    step.appendChild(button("", "more", "+", t.tMore));
    slot.appendChild(step);
  }

  function render() {
    var total = 0;
    Object.keys(cart).forEach(function (id) { total += cart[id]; });
    Array.prototype.forEach.call(shop.querySelectorAll("[data-cart-slot]"), control);
    bar.hidden = total === 0;
    document.body.classList.toggle("has-cart", total > 0);
    bar.querySelector("[data-cart-count]").textContent = total;
    // Only a chat link that takes a typed message can carry the order; the server has checked that it does.
    send.href = base.replace(/([?&]text=)[^&]*/, function (found, start) { return start + encodeURIComponent(message()); });
  }

  function setCount(id, count) {
    count = Math.max(0, Math.min(99, count));
    if (count) cart[id] = count; else delete cart[id];
    saveCart();
    render();
  }

  if (bar && base && send) {
    try {
      var saved = JSON.parse(localStorage.getItem(cartKey) || "{}");
      items.forEach(function (li) {
        var id = li.getAttribute("data-product");
        Object.keys(saved).forEach(function (key) {
          if (idOf(key) !== id || (sizeOf(key) && !choice(li, "sizes", sizeOf(key)))) return;
          if (colourOf(key) && !choice(li, "colours", colourOf(key))) return;
          var count = parseInt(saved[key], 10);
          if (count > 0) cart[key] = Math.min(count, 99);
        });
      });
    } catch (e) { cart = {}; }
    items.forEach(function (li) {
      var slot = li.querySelector("[data-cart-slot]");
      if (slot) slot.setAttribute("data-id", keyOf(li));
    });

    shop.addEventListener("click", function (event) {
      var act = event.target.closest("[data-act]");
      var slot = act && act.closest("[data-cart-slot]");
      if (!slot) return;
      var id = slot.getAttribute("data-id");
      var count = cart[id] || 0;
      setCount(id, act.getAttribute("data-act") === "less" ? count - 1 : count + 1);
    });
    bar.querySelector("[data-cart-clear]").addEventListener("click", function () {
      cart = {};
      saveCart();
      render();
    });
    send.addEventListener("click", function () {
      var url = shop.getAttribute("data-events-url");
      var ids = Object.keys(cart).map(idOf).filter(function (id, n, all) { return all.indexOf(id) === n; });
      if (url && window.shopBeacon) ids.forEach(function (id) { window.shopBeacon(url, "buy", id); });
    });
    render();
  }

  // ---- the big product view ---------------------------------------------------------------

  var dialog = shop.querySelector("[data-dialog]");
  if (!dialog || typeof dialog.showModal !== "function") return; // an old browser keeps the plain grid

  var pictures = [];
  var opened = null; // the product the big view is showing
  var shown = 0;
  var prev = dialog.querySelector("[data-d-prev]");
  var next = dialog.querySelector("[data-d-next]");
  var count = dialog.querySelector("[data-d-count]");

  function showPicture(n) {
    shown = (n + pictures.length) % pictures.length;
    dialog.querySelector("[data-d-img]").src = pictures[shown];
    var several = pictures.length > 1;
    prev.hidden = next.hidden = count.hidden = !several;
    count.textContent = (shown + 1) + " / " + pictures.length;
  }

  prev.addEventListener("click", function () { showPicture(shown - 1); });
  next.addEventListener("click", function () { showPicture(shown + 1); });
  dialog.addEventListener("keydown", function (event) {
    // on a size or colour button the arrow keys change the choice, as radio buttons do
    if (pictures.length < 2 || event.target.type === "radio" || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
    event.preventDefault();
    showPicture(shown + (event.key === "ArrowRight" ? 1 : -1));
  });
  var swipe = null;
  var pic = dialog.querySelector("[data-d-pic]");
  pic.addEventListener("pointerdown", function (event) {
    swipe = event.pointerType === "mouse" ? null : event.clientX;
  });
  pic.addEventListener("pointerup", function (event) {
    if (swipe === null || pictures.length < 2) return;
    var dx = event.clientX - swipe;
    swipe = null;
    if (Math.abs(dx) > 40) showPicture(shown + (dx < 0 ? 1 : -1));
  });

  function openItem(li) {
    var picture = li.querySelector("img");
    opened = li;
    var size = li.getAttribute("data-size");
    var price = (size ? choice(li, "sizes", size) : li).getAttribute("data-price");
    var text = li.querySelector(".biz-text");
    var body = dialog.querySelector("[data-d-text]");
    var actions = dialog.querySelector("[data-d-actions]");
    var buy = li.querySelector(".biz-buy");
    var slot = li.querySelector("[data-cart-slot]");

    var img = dialog.querySelector("[data-d-img]");
    img.alt = picture.alt;
    var more = [];
    try { more = JSON.parse(li.getAttribute("data-more") || "[]"); } catch (e) { /* one picture only */ }
    pictures = [picture.getAttribute("data-full") || picture.getAttribute("src")].concat(more);
    more.forEach(function (url) { new Image().src = url; }); // fetch the others now, so an arrow tap shows at once
    var colour = li.getAttribute("data-colour");
    showPicture(colour ? +choice(li, "colours", colour).getAttribute("data-n") : 0);
    dialog.querySelector("[data-d-title]").textContent = li.getAttribute("data-title");
    var priceEl = dialog.querySelector("[data-d-price]");
    priceEl.textContent = price;
    priceEl.hidden = !price;
    body.textContent = "";
    if (text) Array.prototype.forEach.call(text.childNodes, function (node) { body.appendChild(node.cloneNode(true)); });
    var choiceBox = dialog.querySelector("[data-d-sizes]");
    if (choiceBox) {
      choiceBox.textContent = "";
      Array.prototype.forEach.call(li.querySelectorAll(BOXES), function (box) {
        var boxCopy = box.cloneNode(true);
        // its own radio group, or ticking here would untick the one on the tile
        Array.prototype.forEach.call(boxCopy.querySelectorAll("input"), function (input) { input.name += "-view"; });
        choiceBox.appendChild(boxCopy);
      });
    }
    actions.textContent = "";
    if (buy) actions.appendChild(buy.cloneNode(true)); // the copy keeps data-buy, so shop.js counts its taps too
    if (slot && bar) {
      var copy = document.createElement("span");
      copy.className = "biz-cart";
      copy.setAttribute("data-cart-slot", "");
      copy.setAttribute("data-id", keyOf(li));
      actions.appendChild(copy);
      control(copy);
    }
    document.documentElement.classList.add("shop-dialog-open");
    dialog.showModal();
  }

  dialog.addEventListener("change", function (event) {
    var box = event.target.closest(BOXES);
    if (!opened || !box) return;
    var kind = kindOf(box);
    pick(opened, kind, event.target.value);
    var input = choice(opened, kind, event.target.value);
    if (kind === "colours") {
      showPicture(+input.getAttribute("data-n"));
    } else {
      var priceEl = dialog.querySelector("[data-d-price]");
      priceEl.textContent = input.getAttribute("data-price");
      priceEl.hidden = !priceEl.textContent;
    }
    var buy = dialog.querySelector(".biz-buy");
    if (buy) buy.href = buyHref(opened);
    var slot = dialog.querySelector("[data-cart-slot]");
    if (slot && bar) {
      slot.setAttribute("data-id", keyOf(opened));
      control(slot);
    }
  });

  grid.addEventListener("click", function (event) {
    var link = event.target.closest("[data-open]");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    openItem(link.closest(".biz-item"));
  });
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog || event.target.closest("[data-close]")) dialog.close();
  });
  dialog.addEventListener("close", function () {
    document.documentElement.classList.remove("shop-dialog-open");
  });

  // Arriving with ?p=<id> from the slider, /shops or a WhatsApp message: show that product.
  var picked = grid.querySelector(".biz-item--picked");
  if (picked) openItem(picked);
})();
