// Run with: node tests/phone-country.test.js   (the country list and the number-building rules in static/js/phone-country.js)
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const window = {};
vm.runInNewContext(fs.readFileSync(__dirname + "/../static/js/phone-country.js", "utf8"), { window });
const { parse, compose, countries } = window.ADSmart.phoneCountry;

// the country list: one row per country, a plain code, nothing doubled
const iso = countries.map((row) => row[0]);
assert.equal(new Set(iso).size, iso.length, "a country is listed twice");
countries.forEach(([code, dial]) => assert.match(dial, /^[1-9]\d{0,3}$/, code));

// typed with a country chosen
assert.equal(compose("GH", "024 412 3456"), "+233244123456");
assert.equal(compose("GH", "244123456"), "+233244123456");
assert.equal(compose("JM", "876 555 1234"), "+18765551234");
assert.equal(compose("JM", "1 876 555 1234"), "+18765551234");
assert.equal(compose("JM", "555 1234"), "+18765551234");
assert.equal(compose("US", "(212) 555-0123"), "+12125550123");
assert.equal(compose("GB", "07911 123456"), "+447911123456");
assert.equal(compose("IT", "06 698 12345"), "+390669812345"); // Italy keeps its 0
assert.equal(compose("NG", ""), "");
assert.equal(compose("NG", "  "), "");

// a full international number wins over the chosen country
assert.equal(compose("GH", "+44 7911 123456"), "+447911123456");
assert.equal(compose("GH", "0044 7911 123456"), "+447911123456");

// reading a stored number back
assert.deepEqual({ ...parse("+233244123456") }, { iso: "GH", national: "244123456" });
assert.deepEqual({ ...parse("+18765551234") }, { iso: "JM", national: "5551234" });
assert.deepEqual({ ...parse("+12125550123") }, { iso: "US", national: "2125550123" });
assert.deepEqual({ ...parse("+447911123456") }, { iso: "GB", national: "7911123456" });
assert.deepEqual({ ...parse("+18295550123") }, { iso: "DO", national: "5550123" });
assert.equal(parse("not a number"), null);

console.log("phone-country: all checks passed");
