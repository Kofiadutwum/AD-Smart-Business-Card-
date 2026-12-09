/* phone-country.js — a country choice beside a phone box (card numbers and WhatsApp).
 *
 * The box keeps working on its own without this script. With it, a country list sits before the box and the
 * person types the local number; the full number (+ country code, no leading 0) goes to the server under the
 * box's original name, so the server checks it exactly as before. Typing a number that starts with + or 00
 * picks the country by itself. Country names come from the browser, so they follow the page's language. */
(function () {
  "use strict";

  /* [country, dial code, other area codes that belong to the same country]. Several NANP islands share +1,
   * so they carry their area code. Listed first wins when a code is shared (US before Canada, Russia before Kazakhstan). */
  var COUNTRIES = [
    ["AD", "376"], ["AE", "971"], ["AF", "93"], ["AG", "1268"], ["AI", "1264"], ["AL", "355"], ["AM", "374"],
    ["AO", "244"], ["AR", "54"], ["AS", "1684"], ["AT", "43"], ["AU", "61"], ["AW", "297"], ["AZ", "994"],
    ["BA", "387"], ["BB", "1246"], ["BD", "880"], ["BE", "32"], ["BF", "226"], ["BG", "359"], ["BH", "973"],
    ["BI", "257"], ["BJ", "229"], ["BM", "1441"], ["BN", "673"], ["BO", "591"], ["BR", "55"], ["BS", "1242"],
    ["BT", "975"], ["BW", "267"], ["BY", "375"], ["BZ", "501"], ["US", "1"], ["CA", "1"], ["CD", "243"],
    ["CF", "236"], ["CG", "242"], ["CH", "41"], ["CI", "225"], ["CK", "682"], ["CL", "56"], ["CM", "237"],
    ["CN", "86"], ["CO", "57"], ["CR", "506"], ["CU", "53"], ["CV", "238"], ["CW", "599"], ["CY", "357"],
    ["CZ", "420"], ["DE", "49"], ["DJ", "253"], ["DK", "45"], ["DM", "1767"], ["DO", "1809", ["1829", "1849"]],
    ["DZ", "213"], ["EC", "593"], ["EE", "372"], ["EG", "20"], ["ER", "291"], ["ES", "34"], ["ET", "251"],
    ["FI", "358"], ["FJ", "679"], ["FK", "500"], ["FM", "691"], ["FO", "298"], ["FR", "33"], ["GA", "241"],
    ["GB", "44"], ["GD", "1473"], ["GE", "995"], ["GF", "594"], ["GH", "233"], ["GI", "350"], ["GL", "299"],
    ["GM", "220"], ["GN", "224"], ["GP", "590"], ["GQ", "240"], ["GR", "30"], ["GT", "502"], ["GU", "1671"],
    ["GW", "245"], ["GY", "592"], ["HK", "852"], ["HN", "504"], ["HR", "385"], ["HT", "509"], ["HU", "36"],
    ["ID", "62"], ["IE", "353"], ["IL", "972"], ["IN", "91"], ["IQ", "964"], ["IR", "98"], ["IS", "354"],
    ["IT", "39"], ["JM", "1876", ["1658"]], ["JO", "962"], ["JP", "81"], ["KE", "254"], ["KG", "996"],
    ["KH", "855"], ["KI", "686"], ["KM", "269"], ["KN", "1869"], ["KP", "850"], ["KR", "82"], ["KW", "965"],
    ["KY", "1345"], ["LA", "856"], ["LB", "961"], ["LC", "1758"], ["LI", "423"], ["LK", "94"], ["LR", "231"],
    ["LS", "266"], ["LT", "370"], ["LU", "352"], ["LV", "371"], ["LY", "218"], ["MA", "212"], ["MC", "377"],
    ["MD", "373"], ["ME", "382"], ["MG", "261"], ["MH", "692"], ["MK", "389"], ["ML", "223"], ["MM", "95"],
    ["MN", "976"], ["MO", "853"], ["MP", "1670"], ["MQ", "596"], ["MR", "222"], ["MS", "1664"], ["MT", "356"],
    ["MU", "230"], ["MV", "960"], ["MW", "265"], ["MX", "52"], ["MY", "60"], ["MZ", "258"], ["NA", "264"],
    ["NC", "687"], ["NE", "227"], ["NF", "672"], ["NG", "234"], ["NI", "505"], ["NL", "31"], ["NO", "47"],
    ["NP", "977"], ["NR", "674"], ["NU", "683"], ["NZ", "64"], ["OM", "968"], ["PA", "507"], ["PE", "51"],
    ["PF", "689"], ["PG", "675"], ["PH", "63"], ["PK", "92"], ["PL", "48"], ["PM", "508"], ["PR", "1787", ["1939"]],
    ["PS", "970"], ["PT", "351"], ["PW", "680"], ["PY", "595"], ["QA", "974"], ["RE", "262"], ["RO", "40"],
    ["RS", "381"], ["RU", "7"], ["KZ", "7"], ["RW", "250"], ["SA", "966"], ["SB", "677"], ["SC", "248"],
    ["SD", "249"], ["SE", "46"], ["SG", "65"], ["SH", "290"], ["SI", "386"], ["SK", "421"], ["SL", "232"],
    ["SM", "378"], ["SN", "221"], ["SO", "252"], ["SR", "597"], ["SS", "211"], ["ST", "239"], ["SV", "503"],
    ["SX", "1721"], ["SY", "963"], ["SZ", "268"], ["TC", "1649"], ["TD", "235"], ["TG", "228"], ["TH", "66"],
    ["TJ", "992"], ["TK", "690"], ["TL", "670"], ["TM", "993"], ["TN", "216"], ["TO", "676"], ["TR", "90"],
    ["TT", "1868"], ["TV", "688"], ["TW", "886"], ["TZ", "255"], ["UA", "380"], ["UG", "256"], ["UY", "598"],
    ["UZ", "998"], ["VC", "1784"], ["VE", "58"], ["VG", "1284"], ["VI", "1340"], ["VN", "84"], ["VU", "678"],
    ["WF", "681"], ["WS", "685"], ["YE", "967"], ["ZA", "27"], ["ZM", "260"], ["ZW", "263"]
  ];
  var HOME = "GH";
  var KEEPS_ZERO = { IT: true }; // Italian numbers keep their 0; everywhere else a leading 0 is only the local dialling prefix

  function byCode(iso) {
    for (var i = 0; i < COUNTRIES.length; i++) if (COUNTRIES[i][0] === iso) return COUNTRIES[i];
    return null;
  }

  /* "+18765551234" -> { iso: "JM", national: "5551234" }; the longest matching code wins. */
  function parse(full) {
    var digits = String(full || "").replace(/\D/g, "");
    var best = null, bestLength = 0;
    COUNTRIES.forEach(function (row) {
      [row[1]].concat(row[2] || []).forEach(function (code) {
        if (digits.indexOf(code) === 0 && code.length > bestLength) { best = row; bestLength = code.length; }
      });
    });
    return best ? { iso: best[0], national: digits.slice(bestLength) } : null;
  }

  /* The country's code and what was typed -> "+<code><number>", or "" when nothing was typed. */
  function compose(iso, typed) {
    var row = byCode(iso) || byCode(HOME);
    var digits = String(typed || "").replace(/\D/g, "");
    if (!digits) return "";
    if (/^\s*(\+|00)/.test(typed)) return "+" + digits.replace(/^(00)/, ""); // already international
    if (row[1].length === 4 && row[1].charAt(0) === "1") { // an island with its own area code: allow 876 555 1234 and 1 876 555 1234
      if (digits.indexOf(row[1]) === 0 && digits.length >= 11) return "+" + digits;
      if (digits.indexOf(row[1].slice(1)) === 0 && digits.length >= 10) return "+1" + digits;
    }
    if (digits.charAt(0) === "0" && !KEEPS_ZERO[row[0]]) digits = digits.slice(1);
    return "+" + row[1] + digits;
  }

  var api = { parse: parse, compose: compose, countries: COUNTRIES };
  if (typeof window !== "undefined") { window.ADSmart = window.ADSmart || {}; window.ADSmart.phoneCountry = api; }
  if (typeof document === "undefined" || !document.querySelectorAll) return;

  function label(row, names) {
    var dial = row[1].length === 4 && row[1].charAt(0) === "1" ? "1 " + row[1].slice(1) : row[1];
    return "+" + dial + " " + (names ? names.of(row[0]) : row[0]); // the code leads, so a narrow box cuts the name, never the code
  }

  function options(select) {
    var language = document.documentElement.lang || "en", names = null;
    try { names = new Intl.DisplayNames([language], { type: "region" }); } catch (e) {}
    var rows = COUNTRIES.map(function (row) { return { row: row, name: names ? names.of(row[0]) : row[0], text: label(row, names) }; });
    rows.sort(function (a, b) {
      if (a.row[0] === HOME || b.row[0] === HOME) return a.row[0] === HOME ? -1 : 1; // the home country leads the list
      return a.name.localeCompare(b.name, language);
    });
    rows.forEach(function (item) {
      var option = document.createElement("option");
      option.value = item.row[0];
      option.textContent = item.text;
      select.appendChild(option);
    });
  }

  function enhance(box) {
    var name = box.getAttribute("name");
    if (!name || box.dataset.phoneReady) return;
    box.dataset.phoneReady = "1";

    var full = document.createElement("input"); // what the server receives, under the box's own name
    full.type = "hidden";
    full.name = name;
    box.removeAttribute("name");

    var select = document.createElement("select");
    select.setAttribute("aria-label", (window.ADSmart && window.ADSmart.t) ? window.ADSmart.t("country", "Country") : "Country");
    select.autocomplete = "off";
    options(select);

    var wrap = document.createElement("div");
    wrap.className = "phone-country";
    box.parentNode.insertBefore(wrap, box);
    wrap.appendChild(select);
    wrap.appendChild(box);
    wrap.appendChild(full);

    var placeholder = box.getAttribute("placeholder") || "";

    function show(iso, national) {
      select.value = iso;
      box.value = iso === HOME && national ? "0" + national : national;
      box.setAttribute("placeholder", iso === HOME ? placeholder : "");
    }
    function update(fromSelect) {
      var typed = box.value;
      if (!fromSelect && /^\s*(\+|00)/.test(typed)) { // a full international number picks its own country
        var found = parse(compose(select.value, typed));
        if (found) { show(found.iso, found.national); typed = box.value; }
      }
      full.value = compose(select.value, typed);
    }

    var start = box.value;
    var found = /^\s*\+/.test(start) ? parse(start) : null;
    if (found) show(found.iso, found.national); else show(HOME, "");
    if (!found) box.value = start; // a number typed the old way stays as it was typed
    update(true);

    box.addEventListener("input", function () { update(false); });
    box.addEventListener("change", function () { update(false); });
    select.addEventListener("change", function () { update(true); });
  }

  function start() {
    Array.prototype.forEach.call(document.querySelectorAll("input[data-phone-country]"), enhance);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
