// The review app's date rules give the same answers as the engine (tests/vectors/recheck.json).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { needsRecheck, validity } from "../../src/kpkit/review_web/dates.js";

const V = JSON.parse(readFileSync(new URL("../vectors/recheck.json", import.meta.url), "utf8"));

test("needsRecheck", () => {
  for (const c of V.needs_recheck) assert.equal(needsRecheck(c.review_by, c.today), c.expected, JSON.stringify(c));
});

test("validity", () => {
  for (const c of V.validity) assert.equal(validity(c.valid_from, c.valid_to, c.today), c.expected, JSON.stringify(c));
});
