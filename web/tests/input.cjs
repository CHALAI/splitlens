"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { parse, digest, json, stamp, normalize, trim } = require("../input.js");

// Reference fingerprints produced by SplitLens's Python row canonicalization.
test("logical CSV records preserve embedded CRLF and escaped quotes", async () => {
  const rows = parse('\ufeffday,group,text\r\n2025-04-20,"G, H","term ""A""\r\nnext line"\r\n\r\n2025-04-21,a,', "csv");
  assert.deepEqual(rows, [
    { day: "2025-04-20", group: "G, H", text: 'term "A"\r\nnext line' },
    { day: "2025-04-21", group: "a", text: "" },
  ]);
  assert.equal(await digest(rows), "7430fb411bbaa5db057fe8d67ba9ac36c4384985406cdf17bbb4a6e57c0395db");
  assert.deepEqual(parse('a\r""\rb\r', "csv"), [{ a: "" }, { a: "b" }]);
});

test("JSONL digest sorts keys by Unicode scalar, including integer-like keys", async () => {
  const source = '{"😀":"⚙️","\ue000":"\u007f","10":1,"2":2,"__proto__":null,"other":true,"title":"Été\\n🚃"}\r\n\n' +
    '{"1":false,"00":"\\t\\b\\ufeff"}';
  const rows = parse(source, "jsonl");
  assert.equal(rows[0].__proto__, null);
  assert.equal(await digest(rows), "5775e14bcdee24b2e3e0875beebc146a2292671e553699773cbe47317b72a4aa");
  assert.notEqual(await digest(rows), await digest(rows.reverse()));
});

test("quote, header, width and input limits fail closed", () => {
  for (const source of ["", "a,b", "x,x\n1,2", " ,b\n1,2", "\ncol\nx", "x,y\n1",
    'x\n"q', 'x\n"q"bad', 'x\nq"', "a\n" + "x".repeat(16385),
    "x".repeat(129) + "\na", "x\n" + "r\n".repeat(5001),
    Array.from({ length: 65 }, (_, i) => "x" + i).join(",") + "\na"]) {
    assert.throws(() => parse(source, "csv"));
  }
  assert.equal(parse("x\n" + "r\n".repeat(5000), "csv").length, 5000);
  assert.throws(() => parse("{}", "xml"));
});

test("review JSON rejects duplicate decoded keys and imprecise numbers", () => {
  const fixture = { choices: [{ id: 1, reason: 'e" : {a} 1.2' }, { id: 2, reason: "next" }] };
  assert.deepEqual(json(JSON.stringify(fixture, null, 2)), fixture);
  assert.throws(() => json('{"a":[{"id":1,"\\u0069d" \r\n : 2}]}'), /Duplicate/);
  for (const source of ["", "[]", "null", "{}", "bad", '{"a":[]}', '{"a":{}}',
    '{"a":"\\udfff"}', '{"a":1.0}', '{"a":1e2}', '{"a":9007199254740992}']) {
    assert.throws(() => parse(source, "jsonl"));
  }
});

test("UTC conversion preserves microseconds and rejects rollover or implicit zones", () => {
  assert.equal(stamp("2024-02-29"), "2024-02-29T00:00:00Z");
  assert.equal(stamp("2024-03-01T00:00:00.000001+00:30"), "2024-02-29T23:30:00.000001Z");
  assert.equal(stamp("2025-12-31T23:00:00.1-02:00"), "2026-01-01T01:00:00.100000Z");
  assert.equal(stamp("0001-01-01T00:00:00.000000Z"), "0001-01-01T00:00:00Z");
  for (const value of [null, 0, "0000-01-01", "2025-02-29", "2025-13-01",
    "2024-01-01T00:00:00", "2025-03-01T24:00:00Z", "2024-03-01T00:00:60Z",
    "2025-03-01T01:00:00.1234567Z", "2025-03-01T01:00:00+24:00",
    "0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-00:01"]) {
    assert.throws(() => stamp(value));
  }
});

test("exact text normalization and trimming mirror Python", () => {
  assert.equal(trim("\u001d\u0085 \ufeffX \n"), "\ufeffX");
  assert.equal(normalize("  ＣaFＥ\u0301\tStraße\u0085ẞ\u001cﬀ!"), "café strasse ss ff!");
  assert.equal(normalize("ΟΣ ς σ ı I İ ꭰ Ꭰ"), "οσ σ σ ı i i\u0307 Ꭰ Ꭰ");
  assert.equal(normalize("a\u200bb"), "a\u200bb");
});
