// ==UserScript==
// @name         Mahjong Playground: save Mahjong Soul replays
// @namespace    https://github.com/NielsenDias/Mahjong-Python-Playground
// @version      1.0
// @description  When you open a replay, saves the game record (with the full wall) as a file for the Mahjong Playground's Analyze tab.
// @match        https://mahjongsoul.game.yo-star.com/*
// @match        https://game.mahjongsoul.com/*
// @match        https://game.maj-soul.com/*
// @run-at       document-start
// @grant        GM_xmlhttpRequest
// @connect      *
// ==/UserScript==

// Mahjong Playground (#129). The Mahjong Soul web client no longer exposes its internals,
// so this script wraps the page's WebSocket from the start, notices the replay request
// (".lq.Lobby.fetchGameRecord") and keeps the game's answer exactly as received. It saves
// that answer, base64-encoded, as majsoul-<id>.json; the Playground decodes it in Python.
// Nothing is sent anywhere; only an older record's data file is downloaded from Mahjong
// Soul's own servers when the game points to one. Approach as in AsaChiri/majsoul-naga
// (MIT).
(function () {
  "use strict";
  const MARK = ".lq.Lobby.fetchGameRecord";
  const W = typeof unsafeWindow !== "undefined" ? unsafeWindow : window;
  const Orig = W.WebSocket;
  if (!Orig) return;
  let want = null;

  const b64 = (u8) => {
    let s = "";
    for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const bytes = (d) => (d instanceof ArrayBuffer ? new Uint8Array(d)
    : ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : null);
  // the exact method name, not fetchGameRecordList / fetchGameRecordsDetail / ...
  const isReplayRequest = (u8) => {
    outer: for (let i = 0; i + MARK.length <= u8.length; i++) {
      for (let j = 0; j < MARK.length; j++) if (u8[i + j] !== MARK.charCodeAt(j)) continue outer;
      const next = u8[i + MARK.length];
      return next === undefined || !/[A-Za-z0-9_]/.test(String.fromCharCode(next));
    }
    return false;
  };
  // the replay id from the request: Wrapper{1: name, 2: ReqGameRecord{1: game_uuid}}
  const reqUuid = (u8) => {
    const m = new TextDecoder("latin1").decode(u8).match(/\d{6}-[0-9a-f-]{36}/);
    return m ? m[0] : "";
  };
  // ResGameRecord field 5 (data_url) is a string starting with http
  const dataUrl = (u8) => {
    const m = new TextDecoder("latin1").decode(u8).match(/https?:\/\/[\x21-\x7e]+/);
    return m ? m[0] : "";
  };
  const get = (url) => new Promise((ok, fail) => {
    if (typeof GM_xmlhttpRequest === "undefined") { fetch(url).then((r) => r.arrayBuffer()).then((b) => ok(new Uint8Array(b)), fail); return; }
    GM_xmlhttpRequest({ method: "GET", url, responseType: "arraybuffer",
      onload: (r) => ok(new Uint8Array(r.response)), onerror: fail });
  });
  const save = (obj) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(obj)], { type: "application/json" }));
    a.download = "majsoul-" + (obj.uuid || "replay") + ".json";
    document.body.appendChild(a);
    a.click();
    a.remove();
  };
  const toast = (msg) => {
    const d = document.createElement("div");
    d.textContent = "Mahjong Playground: " + msg;
    d.style.cssText = "position:fixed;z-index:2147483647;left:12px;bottom:12px;padding:8px 12px;"
      + "background:#163;color:#fff;font:14px sans-serif;border-radius:6px";
    document.body.appendChild(d);
    setTimeout(() => d.remove(), 8000);
  };

  W.WebSocket = new Proxy(Orig, {
    construct(target, args) {
      const ws = new target(...args);
      const send = ws.send.bind(ws);
      ws.send = function (data) {
        try {
          const u8 = bytes(data);
          if (u8 && u8[0] === 2 && isReplayRequest(u8)) {
            want = { index: u8[1] | (u8[2] << 8), uuid: reqUuid(u8) };
          }
        } catch (_) { /* never break the game */ }
        return send(data);
      };
      ws.addEventListener("message", (ev) => {
        const handle = async (u8) => {
          if (!want || u8[0] !== 3 || (u8[1] | (u8[2] << 8)) !== want.index) return;
          const req = want;
          want = null;
          const out = { format: "majsoul-raw", version: 1, uuid: req.uuid, url: location.href,
            response: b64(u8.subarray(3)) };
          const url = dataUrl(u8.subarray(3));
          if (url && u8.length < 4096) {  // no inline data: the record lives in a file
            try { out.data = b64(await get(url)); } catch (e) { out.data_error = String(e); }
          }
          save(out);
          toast("saved majsoul-" + (req.uuid || "replay") + ".json. Drop it into the Analyze tab.");
        };
        if (ev.data instanceof ArrayBuffer) handle(new Uint8Array(ev.data));
        else if (ev.data instanceof Blob) ev.data.arrayBuffer().then((b) => handle(new Uint8Array(b)));
      });
      return ws;
    },
  });
})();
