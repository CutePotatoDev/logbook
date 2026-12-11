// OpenStreetMap tiles shared through the logbook server, so viewed areas work offline on every device.
// 1. Ask the logbook server for its saved copy; use it while it has not expired.
// 2. Otherwise the browser loads the tile from OSM (normal website use) and gives the server a copy.
// 3. If OSM cannot be reached, an out-of-date saved copy is used.
// The server never contacts OSM. Following the OSM tile usage policy, tiles are kept at least
// 7 days (longer if OSM's cache headers allow), fetched again once expired, never downloaded in advance.
const osmCache = (() => {
  const OSM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  const WEEK = 7 * 86400 * 1000;

  function expiry(res) {
    let keep = WEEK;
    const m = /max-age=(\d+)/.exec(res.headers.get("Cache-Control") || "");
    if (m) keep = Math.max(keep, +m[1] * 1000);
    else if (res.headers.get("Expires")) keep = Math.max(keep, Date.parse(res.headers.get("Expires")) - Date.now() || 0);
    return Date.now() + keep;
  }

  // ArrayBuffer of the PNG; throws when neither saved nor reachable
  async function get(z, x, y, signal) {
    const path = `/osm/${z}/${x}/${y}.png`;
    let saved = null;
    try {
      const r = await fetch(path, { signal });
      if (r.status === 200) {
        saved = await r.arrayBuffer();
        if (+r.headers.get("X-Tile-Expires") > Date.now()) return saved;
      }
    } catch (err) {
      if (signal?.aborted) throw err;
    }
    try {
      const res = await fetch(OSM.replace("{z}", z).replace("{x}", x).replace("{y}", y), { signal });
      if (!res.ok) throw new Error(`OSM ${res.status}`);
      const data = await res.arrayBuffer();
      queueUpload(path, data, expiry(res));
      return data;
    } catch (err) {
      if (saved) return saved;
      throw err;
    }
  }

  // Copies for the server are sent once the map is idle, two at a time, so they never
  // hold up tiles that are waiting to be shown (browsers allow ~6 requests per server at once).
  const uploads = [];
  let uploading = 0, uploadTimer = 0;
  function queueUpload(path, data, expires) {
    uploads.push({ path, data, expires });
    clearTimeout(uploadTimer);
    uploadTimer = setTimeout(sendUploads, 800);
  }
  function sendUploads() {
    while (uploading < 2 && uploads.length) {
      const u = uploads.shift();
      uploading++;
      fetch(u.path, { method: "PUT", body: u.data, headers: { "X-Tile-Expires": String(u.expires) } })
        .catch(() => {}).finally(() => { uploading--; sendUploads(); });
    }
  }

  async function stats() {
    const c = await fetch("/api/map-cache").then(r => r.json());
    return { tiles: c.tiles, bytes: c.bytes };
  }

  return { get, stats };
})();
