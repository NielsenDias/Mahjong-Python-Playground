"use strict";

// Click-to-place tile editor for "Set up the first hand" (deferred from #63).
// The text inputs stay the source of truth: the palette only edits their text, and the
// placed-tile rows are redrawn from it. Uses tileEl() from app.js.
const Scenario = (() => {
  const SUITS = "mpsz";
  const RED_IDS = { 4: 16, 13: 52, 22: 88 }; // five type -> red copy id
  let fields = [];      // [{input, kind: "hand"|"draws"|"dora", box, count}]
  let target = null;

  /** "123m0p" -> [{t, red}] or null when the text is not valid tile notation. */
  function parse(text) {
    const out = [];
    let digits = [];
    for (const ch of text.replace(/\s+/g, "")) {
      if (ch >= "0" && ch <= "9") {
        digits.push(Number(ch));
        continue;
      }
      const s = SUITS.indexOf(ch);
      if (s < 0) return null;
      for (const d of digits) {
        if (d === 0 && s === 3) return null;
        if (d > (s === 3 ? 7 : 9)) return null;
        out.push({ t: s * 9 + (d === 0 ? 4 : d - 1), red: d === 0 });
      }
      digits = [];
    }
    return digits.length ? null : out;
  }

  /** [{t, red}] -> compact notation, keeping order and merging runs of one suit. */
  function format(tiles) {
    let text = "";
    let run = "";
    let suit = -1;
    for (const { t, red } of tiles) {
      const s = Math.floor(t / 9);
      if (s !== suit && run) {
        text += run + SUITS[suit];
        run = "";
      }
      suit = s;
      run += red ? "0" : String((t % 9) + 1);
    }
    return run ? text + run + SUITS[suit] : text;
  }

  const key = (x) => x.t * 2 + (x.red ? 1 : 0);
  const displayId = (x) => (x.red ? RED_IDS[x.t] : x.t * 4 + 1);

  /** Copies used across all fields: per type (red included) and per red five. */
  function usage() {
    const perType = new Array(34).fill(0);
    const reds = {};
    for (const f of fields) {
      for (const x of parse(f.input.value) || []) {
        perType[x.t]++;
        if (x.red) reds[x.t] = (reds[x.t] || 0) + 1;
      }
    }
    return { perType, reds };
  }

  function refresh() {
    const { perType, reds } = usage();
    for (const f of fields) {
      const tiles = parse(f.input.value);
      let bad = tiles === null;
      f.box.replaceChildren();
      (tiles || []).forEach((x, i) => {
        const el = tileEl(displayId(x), { button: true });
        el.title = "Remove " + tileName(displayId(x));
        el.addEventListener("click", (e) => {
          e.preventDefault();
          const list = parse(f.input.value) || [];
          list.splice(i, 1);
          f.input.value = format(list);
          setTarget(f);
          refresh();
        });
        f.box.appendChild(el);
      });
      if (tiles) {
        if (f.kind === "hand" && tiles.length > 13) bad = true;
        if (tiles.some((x) => perType[x.t] > 4 || (x.red && reds[x.t] > 1))) bad = true;
      }
      if (f.count) f.count.textContent = tiles ? `${tiles.length}/13` : "?/13";
      f.input.classList.toggle("sc-bad", bad);
      f.input.title = bad ? (tiles === null ? "Not valid tile notation" : "Too many tiles or copies") : "";
    }
    for (const el of document.querySelectorAll("#sc-palette .tile")) {
      const x = { t: Number(el.dataset.t), red: el.dataset.red === "1" };
      const full = perType[x.t] >= 4 || (x.red && reds[x.t] >= 1);
      el.classList.toggle("sc-full", full);
    }
  }

  function setTarget(f) {
    target = f;
    for (const g of fields) g.input.closest("label").classList.toggle("sc-target", g === f);
  }

  function place(x) {
    if (!target) return;
    const list = parse(target.input.value);
    if (list === null) return; // leave hand-typed text alone until it parses
    list.push(x);
    if (target.kind === "hand") list.sort((a, b) => key(a) - key(b));
    target.input.value = format(list);
    refresh();
  }

  function palette() {
    const box = document.createElement("div");
    box.id = "sc-palette";
    box.setAttribute("aria-label", "Tile palette");
    for (let s = 0; s < 4; s++) {
      const row = document.createElement("div");
      row.className = "sc-row";
      const n = s === 3 ? 7 : 9;
      for (let d = 0; d < n; d++) {
        const t = s * 9 + d;
        const opts = [{ t, red: false }];
        if (s < 3 && d === 4) opts.push({ t, red: true });
        for (const x of opts) {
          const el = tileEl(displayId(x), { button: true });
          el.dataset.t = String(x.t);
          el.dataset.red = x.red ? "1" : "0";
          el.title = "Add " + tileName(displayId(x));
          el.addEventListener("click", (e) => {
            e.preventDefault();
            place(x);
          });
          row.appendChild(el);
        }
      }
      box.appendChild(row);
    }
    const clear = document.createElement("button");
    clear.type = "button";
    clear.textContent = "Clear all";
    clear.addEventListener("click", () => {
      for (const f of fields) f.input.value = "";
      refresh();
    });
    box.appendChild(clear);
    return box;
  }

  /** Wire up the editor once the seat-hand inputs exist (called from buildForm). */
  function attach() {
    if (document.getElementById("sc-palette")) return;
    const ids = [["sc-0", "hand"], ["sc-1", "hand"], ["sc-2", "hand"], ["sc-3", "hand"],
      ["sc-draws", "draws"], ["sc-dora", "dora"]];
    fields = ids.map(([id, kind]) => {
      const input = document.getElementById(id);
      const label = input.closest("label");
      const box = document.createElement("div");
      box.className = "sc-tiles";
      label.after(box);
      let count = null;
      if (kind === "hand") {
        count = document.createElement("span");
        count.className = "sc-count";
        label.insertBefore(count, input);
      }
      return { input, kind, box, count };
    });
    for (const f of fields) {
      f.input.addEventListener("focus", () => setTarget(f));
      f.input.closest("label").addEventListener("click", () => setTarget(f));
      f.input.addEventListener("input", refresh);
    }
    const hint = document.querySelector("#scenario .hint");
    hint.after(palette());
    hint.insertAdjacentHTML("beforeend",
      " Or pick a field, then click tiles below to add them; click a placed tile to remove it.");
    setTarget(fields[0]);
    refresh();
  }

  return { attach, parse, format };
})();
