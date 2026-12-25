// Local input and review-log compatibility with SplitLens's Python reader.
const SplitInput = (() => {
  "use strict";
  const space = /[\p{White_Space}\u001c-\u001f]/u;
  const invalidUnicode = /[\ud800-\udfff]/u;
  const fail = message => { throw new Error(message); };

  function trim(value) {
    let a = 0, b = value.length;
    while (a < b && space.test(value[a])) a++;
    while (b > a && space.test(value[b - 1])) b--;
    return value.slice(a, b);
  }

  function normalize(text) {
    // Full Unicode folding uses uppercase then lowercase per scalar (no
    // contextual final sigma), except dotless i, sharp S and Cherokee.
    const folded = trim(text.normalize("NFKC"))
      .replace(/[\p{White_Space}\u001c-\u001f]+/gu, " ")
      .replace(/[^\x00-\x7f]/gu, c => {
        if (c === "ı") return c;
        if (c === "ẞ") return "ss";
        if (/\p{Script=Cherokee}/u.test(c)) return c.toUpperCase();
        return c.toUpperCase().toLowerCase();
      });
    return folded.replace(/[A-Z]/g, c => c.toLowerCase());
  }

  function stamp(value) {
    const error = "Use YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS[.ffffff] with Z or ±HH:MM.";
    const match = typeof value === "string" &&
      /^(\d{4}-\d\d-\d\d)(?:T((?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d)(?:\.(\d{1,6}))?(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d))?$/.exec(value);
    if (!match) fail(error);
    const [, day, time = "00:00:00", fraction = "", offset = "Z"] = match;
    // Date.parse may silently roll an impossible day into the next month.
    const midnight = new Date(day + "T00:00:00Z");
    if (day.startsWith("0000") || !Number.isFinite(+midnight) ||
        midnight.toISOString().slice(0, 10) !== day) fail(error);
    const utc = new Date(day + "T" + time + offset);
    if (!(utc.getUTCFullYear() >= 1 && utc.getUTCFullYear() <= 9999)) fail(error);
    return utc.toISOString().slice(0, 19) + (+fraction ? "." + fraction.padEnd(6, "0") : "") + "Z";
  }

  function json(source) {
    let result;
    try { result = JSON.parse(source); }
    catch { fail("Invalid JSON."); }
    // Revisit valid tokens before accepting JSON.parse's last-key-wins result.
    // Inspect number literals too, so a rounded float cannot become a group ID.
    const objects = [];
    const tokens = /"(?:[^"\\]|\\.)*"([ \r\n\t]*:)?|[{}]|-?\d[\d.eE+-]*/g;
    for (const [token, colon] of source.matchAll(tokens)) {
      if (token === "{") objects.push(new Set());
      else if (token === "}") objects.pop();
      else if (token[0] === '"') {
        const value = JSON.parse(colon ? token.slice(0, -colon.length) : token);
        if (invalidUnicode.test(value)) fail("Invalid Unicode in JSON.");
        if (colon) {
          const keys = objects[objects.length - 1];
          if (keys.has(value)) fail("Duplicate JSON key.");
          keys.add(value);
        }
      } else if (!/^-?\d+$/.test(token) || !Number.isSafeInteger(Number(token))) {
        fail("JSON numbers must be safe integers. Quote larger identifiers.");
      }
    }
    return result;
  }

  function checkHeader(keys) {
    if (!keys.length || keys.length > 64 || new Set(keys).size !== keys.length ||
        keys.some(k => !trim(k) || k.length > 128)) {
      fail("Use 1–64 unique, nonempty field names of up to 128 characters.");
    }
  }

  function* csv(source) {
    let i = 0, header, record = 0;
    const newline = () => {
      if (source[i] === "\r") i++;
      if (source[i] === "\n") i++;
    };
    while (i < source.length) {
      if (header && /[\r\n]/.test(source[i])) { newline(); continue; }
      const fields = [];
      const malformed = "Malformed CSV quoting at record " + (record + 1) + ".";
      for (;;) {
        if (fields.length >= 64) fail("More than 64 CSV columns.");
        let field = "";
        if (source[i] === '"') {
          i++;
          for (;;) {
            const end = source.indexOf('"', i);
            if (end < 0) fail(malformed);
            field += source.slice(i, end);
            i = end + 1;
            if (source[i] !== '"') break;
            field += '"';
            if (field.length > 16384) fail("Field exceeds 16,384 characters.");
            i++;
          }
          if (i < source.length && !/[,\r\n]/.test(source[i])) fail(malformed);
        } else {
          const start = i;
          while (i < source.length && !/[,\r\n]/.test(source[i])) {
            if (source[i++] === '"') fail(malformed);
          }
          field = source.slice(start, i);
        }
        fields.push(field);
        if (source[i] !== ",") break;
        i++;
      }
      newline();
      if (!header) {
        checkHeader(fields);
        header = fields;
      } else {
        record++;
        if (fields.length !== header.length) fail("Wrong column count at CSV record " + record + ".");
        yield Object.fromEntries(header.map((key, index) => [key, fields[index]]));
      }
    }
  }

  function* jsonLines(source) {
    let number = 0;
    for (const [line] of source.matchAll(/[^\r\n]*(?:\r\n?|\n|$)/g)) {
      number++;
      if (!trim(line)) continue;
      try {
        const row = json(line);
        if (!row || typeof row !== "object" || Array.isArray(row)) fail("Expected an object.");
        checkHeader(Object.keys(row));
        yield row;
      } catch (error) { fail("Line " + number + ". " + error.message); }
    }
  }

  function parse(source, format) {
    if (format !== "csv" && format !== "jsonl") fail("Choose CSV or JSONL.");
    if (invalidUnicode.test(source)) fail("Invalid Unicode input.");
    source = source.replace(/^\ufeff/, "");
    const rows = [];
    for (const row of format === "csv" ? csv(source) : jsonLines(source)) {
      if (rows.length === 5000) fail("This browser accepts up to 5,000 records.");
      for (const value of Object.values(row)) {
        if (value === null) continue;
        if (typeof value === "object") fail("Use flat JSON objects.");
        if (typeof value === "string" && value.length > 16384) fail("Field exceeds 16,384 characters.");
      }
      rows.push(row);
    }
    if (!rows.length) fail("No data records found.");
    return rows;
  }

  function codePointOrder(a, b) {
    for (let i = 0; i < Math.min(a.length, b.length); i++) {
      const delta = a.codePointAt(i) - b.codePointAt(i);
      if (delta) return delta;
    }
    return a.length - b.length;
  }

  async function digest(rows) {
    if (!globalThis.crypto?.subtle) fail("Open locally or over HTTPS to fingerprint this file.");
    // Match partition._read, including sorted numeric-looking keys, ASCII
    // escaping per UTF-16 unit and one newline after the last record.
    let size = 0;
    const lines = rows.map(row => {
      const fields = Object.keys(row).sort(codePointOrder)
        .map(key => JSON.stringify(key) + ":" + JSON.stringify(row[key]));
      const line = ("{" + fields.join(",") + "}\n").replace(/[\x7f-\uffff]/g,
        c => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
      size += line.length;
      if (size > 16 * 1024 * 1024) fail("Expanded input exceeds 16 MiB. Try shorter field names.");
      return line;
    });
    const bytes = new TextEncoder().encode(lines.join(""));
    const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2, "0")).join("");
  }

  return { parse, digest, json, stamp, normalize, trim };
})();

if (typeof module !== "undefined") module.exports = SplitInput;
