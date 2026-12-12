/* cropper.js — a crop box for the pictures an owner picks on the business page editor.

   A file box marked data-crop="16:9", data-crop="4:5" or data-crop="free" opens a box over the chosen picture.
   Drag the box to move it, pull a corner to resize it. "Use this crop" swaps the file in the box for the cropped
   copy, so the form posts exactly what the owner saw. A picture the browser cannot open (HEIC in Chrome) is left
   alone: the server cuts the same shape from the middle. Needs <dialog>, canvas and DataTransfer; without them the
   box is a plain file box. */
(function () {
  "use strict";

  var MAX_SIDE = 2000; // the longest side of the cropped copy, in pixels
  var MIN_BOX = 48;    // the smallest the box can be, in screen pixels
  var STEP = 4;        // arrow keys move the box this far (four times as far with Shift)

  try { new DataTransfer(); } catch (e) { return; }
  if (!window.HTMLDialogElement || !document.createElement("canvas").getContext) return;

  function T(key, fallback) { return window.ADSmart && window.ADSmart.t ? window.ADSmart.t(key, fallback) : fallback; }
  function clamp(n, low, high) { return Math.min(Math.max(n, low), high); }

  var dialog, img, box, useBtn, wholeBtn, hint;
  var job = null; // the picture being cropped: { input, file, url, ratio, W, H, r: {x, y, w, h} }

  function build() {
    dialog = document.createElement("dialog");
    dialog.className = "crop";
    dialog.setAttribute("aria-labelledby", "crop-title");
    dialog.innerHTML =
      '<h2 class="crop__title" id="crop-title"></h2>' +
      '<p class="crop__hint"></p>' +
      '<div class="crop__frame"><div class="crop__stage"><img alt="" draggable="false">' +
      '<div class="crop__box" tabindex="0" role="group"></div></div></div>' +
      '<div class="crop__actions"><button type="button" class="btn" data-cancel></button>' +
      '<button type="button" class="btn" data-whole></button>' +
      '<button type="button" class="btn btn--primary" data-use></button></div>';
    document.body.appendChild(dialog);
    img = dialog.querySelector("img");
    box = dialog.querySelector(".crop__box");
    hint = dialog.querySelector(".crop__hint");
    useBtn = dialog.querySelector("[data-use]");
    wholeBtn = dialog.querySelector("[data-whole]");
    dialog.querySelector(".crop__title").textContent = T("crop_title", "Fit your picture");
    dialog.querySelector("[data-cancel]").textContent = T("crop_cancel", "Cancel");
    wholeBtn.textContent = T("crop_whole", "Use the whole picture");
    useBtn.textContent = T("crop_use", "Use this crop");
    box.setAttribute("aria-label", T("crop_box", "Crop box"));

    dialog.querySelector("[data-cancel]").addEventListener("click", cancel);
    dialog.addEventListener("cancel", function (event) { event.preventDefault(); cancel(); }); // Esc
    wholeBtn.addEventListener("click", function () { finish(false); });
    useBtn.addEventListener("click", function () { finish(true); });
    box.addEventListener("pointerdown", press);
    box.addEventListener("keydown", key);
    window.addEventListener("resize", function () { if (job && dialog.open) measure(); });
  }

  /* --- the box ------------------------------------------------------------ */

  function draw() {
    var r = job.r;
    box.style.left = r.x + "px";
    box.style.top = r.y + "px";
    box.style.width = r.w + "px";
    box.style.height = r.h + "px";
  }

  function handles() {
    box.querySelectorAll(".crop__handle").forEach(function (h) { h.remove(); });
    (job.ratio ? ["nw", "ne", "sw", "se"] : ["nw", "n", "ne", "e", "se", "s", "sw", "w"]).forEach(function (name) {
      var h = document.createElement("i");
      h.className = "crop__handle crop__handle--" + name;
      h.dataset.h = name;
      box.appendChild(h);
    });
  }

  /* The box starts as the biggest shape that fits the picture, in the middle. */
  function start() {
    var W = job.W, H = job.H, w = W, h = H;
    if (job.ratio) {
      if (W / H > job.ratio) w = H * job.ratio; else h = W / job.ratio;
    }
    job.r = { x: (W - w) / 2, y: (H - h) / 2, w: w, h: h };
    handles();
    draw();
  }

  /* The picture's size on screen. On a window resize the box keeps its place on the picture. */
  function measure() {
    var W = img.clientWidth, H = img.clientHeight;
    if (!W || !H) return;
    if (job.r && job.W) {
      var k = W / job.W;
      ["x", "y", "w", "h"].forEach(function (n) { job.r[n] *= k; });
      job.W = W; job.H = H;
      draw();
    } else {
      job.W = W; job.H = H;
      start();
    }
  }

  function point(event) {
    var at = img.getBoundingClientRect();
    return { x: clamp(event.clientX - at.left, 0, job.W), y: clamp(event.clientY - at.top, 0, job.H) };
  }

  function press(event) {
    if (!job || event.button > 0) return;
    event.preventDefault();
    var handle = event.target.dataset && event.target.dataset.h;
    var from = point(event), was = { x: job.r.x, y: job.r.y, w: job.r.w, h: job.r.h };
    box.focus({ preventScroll: true });
    box.setPointerCapture(event.pointerId);

    function move(e) {
      var p = point(e);
      if (!handle) {
        job.r.x = clamp(was.x + p.x - from.x, 0, job.W - was.w);
        job.r.y = clamp(was.y + p.y - from.y, 0, job.H - was.h);
      } else if (job.ratio) {
        resizeFixed(handle, p, was);
      } else {
        resizeFree(handle, p, was);
      }
      draw();
    }
    function up() {
      box.removeEventListener("pointermove", move);
      box.removeEventListener("pointerup", up);
      box.removeEventListener("pointercancel", up);
    }
    box.addEventListener("pointermove", move);
    box.addEventListener("pointerup", up);
    box.addEventListener("pointercancel", up);
  }

  /* A corner is pulled while the opposite corner stays put and the shape stays the same. */
  function resizeFixed(handle, p, was) {
    var east = handle.indexOf("e") >= 0, south = handle.indexOf("s") >= 0;
    var ax = east ? was.x : was.x + was.w, ay = south ? was.y : was.y + was.h; // the corner that stays
    var roomW = east ? job.W - ax : ax, roomH = south ? job.H - ay : ay;
    var w = Math.max(Math.abs(p.x - ax), Math.abs(p.y - ay) * job.ratio);
    w = clamp(w, MIN_BOX, Math.max(MIN_BOX, Math.min(roomW, roomH * job.ratio)));
    var h = w / job.ratio;
    job.r = { x: east ? ax : ax - w, y: south ? ay : ay - h, w: w, h: h };
  }

  /* Each edge named in the handle follows the pointer on its own. */
  function resizeFree(handle, p, was) {
    var left = was.x, top = was.y, right = was.x + was.w, bottom = was.y + was.h;
    if (handle.indexOf("w") >= 0) left = clamp(p.x, 0, right - MIN_BOX);
    if (handle.indexOf("e") >= 0) right = clamp(p.x, left + MIN_BOX, job.W);
    if (handle.indexOf("n") >= 0) top = clamp(p.y, 0, bottom - MIN_BOX);
    if (handle.indexOf("s") >= 0) bottom = clamp(p.y, top + MIN_BOX, job.H);
    job.r = { x: left, y: top, w: right - left, h: bottom - top };
  }

  /* Arrow keys move the box, + and - make it bigger or smaller (from its middle). */
  function key(event) {
    if (!job) return;
    var step = event.shiftKey ? STEP * 4 : STEP, r = job.r, grow = 0;
    if (event.key === "ArrowLeft") r.x -= step;
    else if (event.key === "ArrowRight") r.x += step;
    else if (event.key === "ArrowUp") r.y -= step;
    else if (event.key === "ArrowDown") r.y += step;
    else if (event.key === "+" || event.key === "=") grow = 1.06;
    else if (event.key === "-" || event.key === "_") grow = 1 / 1.06;
    else return;
    event.preventDefault();
    if (grow) {
      var cx = r.x + r.w / 2, cy = r.y + r.h / 2;
      var w = clamp(r.w * grow, MIN_BOX, job.W), h = job.ratio ? w / job.ratio : clamp(r.h * grow, MIN_BOX, job.H);
      if (h > job.H) { h = job.H; w = job.ratio ? h * job.ratio : w; }
      r.w = w; r.h = h; r.x = cx - w / 2; r.y = cy - h / 2;
    }
    r.x = clamp(r.x, 0, job.W - r.w);
    r.y = clamp(r.y, 0, job.H - r.h);
    draw();
  }

  /* --- opening and closing ------------------------------------------------ */

  function thumb(input, blob) {
    var holder = input.parentNode.querySelector(".crop__thumb");
    if (!blob) { if (holder) { URL.revokeObjectURL(holder.src); holder.remove(); } return; }
    if (!holder) {
      holder = document.createElement("img");
      holder.className = "crop__thumb";
      holder.alt = "";
      input.insertAdjacentElement("afterend", holder);
    } else {
      URL.revokeObjectURL(holder.src);
    }
    holder.src = URL.createObjectURL(blob);
    holder.style.aspectRatio = input.dataset.crop === "free" ? "" : input.dataset.crop.replace(":", " / ");
  }

  function close() {
    if (dialog.open) dialog.close();
    if (job) URL.revokeObjectURL(job.url);
    img.removeAttribute("src");
    job = null;
  }

  function cancel() {
    if (!job) return;
    job.input.value = ""; // nothing chosen: the owner can pick another picture
    thumb(job.input, null);
    close();
  }

  /* Cut the chosen part out at the picture's own size and put it in the file box. */
  function finish(crop) {
    var input = job.input, r = job.r, scale = img.naturalWidth / job.W;
    var whole = !crop || (r.w >= job.W * 0.995 && r.h >= job.H * 0.995);
    if (whole) { // the original is posted untouched
      thumb(input, job.file);
      close();
      return;
    }
    var cw = r.w * scale, ch = r.h * scale, shrink = Math.min(1, MAX_SIDE / Math.max(cw, ch));
    var canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(cw * shrink));
    canvas.height = Math.max(1, Math.round(ch * shrink));
    canvas.getContext("2d").drawImage(img, r.x * scale, r.y * scale, cw, ch, 0, 0, canvas.width, canvas.height);
    var original = job.file.name.replace(/\.[^.]+$/, "") || "picture";
    canvas.toBlob(function (blob) {
      if (!blob) { close(); return; } // could not cut it here: the server will
      var ext = blob.type === "image/webp" ? ".webp" : blob.type === "image/png" ? ".png" : ".jpg";
      var cut = new File([blob], original + ext, { type: blob.type });
      var list = new DataTransfer();
      list.items.add(cut);
      input.files = list.files; // no "change" event fires for this, so there is no loop
      thumb(input, cut);
      close();
    }, "image/webp", 0.9);
  }

  function open(input, file) {
    if (!dialog) build();
    var shape = input.dataset.crop, ratio = 0;
    if (shape && shape !== "free") {
      var parts = shape.split(":");
      ratio = parseFloat(parts[0]) / parseFloat(parts[1]);
    }
    job = { input: input, file: file, url: URL.createObjectURL(file), ratio: ratio, W: 0, H: 0, r: null };
    hint.textContent = ratio
      ? T("crop_hint_fixed", "Drag the box to choose what shows. Pull a corner to make it bigger or smaller.")
      : T("crop_hint_free", "Drag the box, and pull its corners and sides, to keep only the part you want.");
    wholeBtn.hidden = !!ratio;
    img.onload = function () {
      if (!dialog.open) dialog.showModal();
      measure();
      box.focus({ preventScroll: true });
    };
    img.onerror = function () { // a type this browser cannot show: keep the file, the server fits it
      thumb(input, null);
      close();
    };
    img.src = job.url;
  }

  document.addEventListener("change", function (event) {
    var input = event.target;
    if (!input.matches || !input.matches('input[type="file"][data-crop]')) return;
    var file = input.files && input.files[0];
    if (!file) { thumb(input, null); return; }
    if (job) close();
    open(input, file);
  });
})();
