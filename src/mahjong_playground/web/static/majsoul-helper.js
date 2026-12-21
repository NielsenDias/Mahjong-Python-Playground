// Mahjong Soul helper (website design, "Import by game ID"). Runs as a bookmarklet inside
// a logged-in Mahjong Soul web client: asks the client for one game record, decodes it with
// the client's own protobuf wrapper, and saves it as JSON for the Playground's Analyze tab.
// Nothing is sent anywhere except the record request to Mahjong Soul's own server.
void (async () => {
  const say = (m) => { console.log("[Playground]", m); alert("Mahjong Playground: " + m); };
  if (typeof app === "undefined" || !app.NetAgent || typeof net === "undefined") {
    say("open this on a Mahjong Soul game tab (logged in), then click the bookmark again.");
    return;
  }
  let link = new URLSearchParams(location.search).get("paipu");
  if (!link) link = prompt("Paste the Mahjong Soul replay link or ID:");
  if (!link) return;
  const m = String(link).match(/paipu=([^&#\s]+)/);
  const uuid = decodeURIComponent(m ? m[1] : String(link).trim()).split("_")[0];
  const res = await new Promise((ok) => app.NetAgent.sendReq2Lobby("Lobby", "fetchGameRecord",
    { game_uuid: uuid, client_version_string: GameMgr.Inst.getClientVersion() },
    (err, r) => ok(err || !r || r.error ? { error: err || (r && r.error) || "no answer" } : r)));
  if (res.error) {
    say("Mahjong Soul refused the record (" + JSON.stringify(res.error) + "). Links shared with "
      + "hidden names may not work; try opening the replay from your own game history.");
    return;
  }
  let bytes = res.data;
  if ((!bytes || !bytes.length) && res.data_url) {
    bytes = new Uint8Array(await (await fetch(res.data_url)).arrayBuffer());
  }
  const detail = net.MessageWrapper.decodeMessage(bytes);
  const decode = (b) => { const x = net.MessageWrapper.decodeMessage(b); return { name: (x.$type && x.$type.name) || x.constructor.name, data: x }; };
  const rounds = (detail.actions && detail.actions.length)
    ? detail.actions.filter((a) => a.result && a.result.length).map((a) => decode(a.result))
    : (detail.records || []).map(decode);
  const out = { format: "majsoul-record", uuid, head: res.head, version: detail.version, rounds };
  const text = JSON.stringify(out, (k, v) => {
    if (v && typeof v === "object" && typeof v.toNumber === "function") return v.toNumber();
    if (v instanceof Uint8Array) return undefined;
    return v;
  });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  a.download = "majsoul-" + uuid + ".json";
  document.body.appendChild(a); a.click(); a.remove();
  try { await navigator.clipboard.writeText(text); } catch (e) { /* download is enough */ }
  say("saved majsoul-" + uuid + ".json (" + rounds.length + " records). Paste it into Analyze.");
})();
