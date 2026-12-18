const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(__dirname + "/../extension/excerpt.js", "utf8");
const shareExcerpt = vm.runInNewContext(source + "\nshareExcerpt");

test("picks save their text, and screenshot crops are named", () => {
  const picks = [
    { kind: "selection", label: "selection (11 chars)", text: "hello world" },
    { kind: "element", label: "div.foo", text: "Invoice total" },
    { kind: "box", label: "box 300×200", screenshot_b64: "AAAA", text: "" },
  ];
  assert.equal(shareExcerpt(picks, "ignored"), "hello world\nInvoice total\nscreenshot crop");
});

test("falls back to the page selection, capped at 500 chars", () => {
  assert.equal(shareExcerpt([], "  picked  "), "picked");
  assert.equal(shareExcerpt(null, "x".repeat(900)).length, 500);
  assert.equal(shareExcerpt([], ""), "");
});
