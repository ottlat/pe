import fs from "node:fs/promises";
import { gzipSync } from "node:zlib";

const DIRECTV_URL = "https://www.directv.com.pe/guia/guia.aspx/GetProgramming";
const LIMA_OFFSET = "-05:00";
const DAY_MS = 86400000;

function directvSlug(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ".");
}

function parseDirectvLocal(value) {
  const match = String(value ?? "").match(/^(\d{1,2})\/(\d{1,2})\/(\d{4}) (\d{1,2}):(\d{2}):(\d{2}) (AM|PM)$/i);
  if (!match) return NaN;
  let [, month, day, year, hour, minute, second, meridiem] = match;
  hour = Number(hour) % 12 + (meridiem.toUpperCase() === "PM" ? 12 : 0);
  const iso = `${year}-${String(month).padStart(2,"0")}-${String(day).padStart(2,"0")}T${String(hour).padStart(2,"0")}:${minute}:${second}${LIMA_OFFSET}`;
  const timestamp = Date.parse(iso);
  return Number.isFinite(timestamp) ? timestamp : NaN;
}

function xmltvStamp(timestamp) {
  const d = new Date(timestamp);
  const p = n => String(n).padStart(2, "0");
  return `${d.getUTCFullYear()}${p(d.getUTCMonth()+1)}${p(d.getUTCDate())}${p(d.getUTCHours())}${p(d.getUTCMinutes())}${p(d.getUTCSeconds())} +0000`;
}

async function directvJson(day, time = 0) {
  const guideUrl = "https://www.directv.com.pe/guia/guia.aspx";
  const commonHeaders = {
    accept: "*/*",
    "accept-language": "es-419,es;q=0.9",
    "cache-control": "no-cache",
    connection: "keep-alive",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
  };

  // Igual que iptv-org: abrir primero la guía para recibir las cookies de sesión.
  const page = await fetch(guideUrl, {
    method: "GET",
    headers: {
      ...commonHeaders,
      accept: "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
      "accept-encoding": "gzip, deflate, br",
      host: "www.directv.com.pe",
      pragma: "no-cache",
      referer: "https://www.google.com/",
      "sec-fetch-dest": "document",
      "sec-fetch-mode": "navigate",
      "sec-fetch-site": "same-origin",
      "sec-fetch-user": "?1",
      "sec-gpc": "1",
      "sec-ch-ua": '"Not;A=Brand";v="99", "Chromium";v="139", "Google Chrome";v="139"',
      "sec-ch-ua-mobile": "?0",
      "sec-ch-ua-platform": '"Windows"',
      "upgrade-insecure-requests": "1"
    },
    signal: AbortSignal.timeout(45000)
  });
  if (!page.ok) throw new Error(`GET guía: HTTP ${page.status} ${page.statusText}`);
  const setCookies = typeof page.headers.getSetCookie === "function"
    ? page.headers.getSetCookie()
    : [page.headers.get("set-cookie")].filter(Boolean);
  const cookie = setCookies.map(value => value.split(";")[0]).filter(Boolean).join("; ");
  await page.body?.cancel();

  const payload = {
    filterParam: {
      day: day.getUTCDate(),
      month: day.getUTCMonth() + 1,
      year: day.getUTCFullYear(),
      time,
      minute: 0,
      offSetValue: 0,
      homeScreenFilter: "",
      filtersScreenFilters: [""],
      isHd: ""
    }
  };
  const response = await fetch(DIRECTV_URL, {
    method: "POST",
    headers: {
      ...commonHeaders,
      accept: "*/*",
      "content-type": "application/json; charset=UTF-8",
      cookie,
      origin: "https://www.directv.com.pe",
      referer: guideUrl,
      "x-requested-with": "XMLHttpRequest",
      "sec-fetch-dest": "empty",
      "sec-fetch-mode": "cors",
      "sec-fetch-site": "same-origin",
      "sec-gpc": "1",
      "sec-ch-ua": '"Not;A=Brand";v="99", "Chromium";v="139", "Google Chrome";v="139"',
      "sec-ch-ua-mobile": "?0",
      "sec-ch-ua-platform": '"Windows"',
      "uzlc": "true"
    },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(45000)
  });
  if (!response.ok) throw new Error(`POST programación: HTTP ${response.status} ${response.statusText}`);
  const contentType = response.headers.get("content-type") || "";
  const body = await response.text();
  if (!contentType.includes("json")) {
    throw new Error(`DIRECTV respondió ${contentType || "sin Content-Type"} en vez de JSON (HTTP ${response.status}); cuerpo: ${body.slice(0, 140).replace(/\\s+/g, " ")}`);
  }
  let data;
  try {
    data = JSON.parse(body);
  } catch {
    throw new Error("DIRECTV devolvió una respuesta JSON inválida.");
  }
  if (!Array.isArray(data?.d) || !data.d.length) {
    throw new Error(`Respuesta JSON sin canales. Parámetros: ${JSON.stringify(payload.filterParam)}. cookies de sesión: ${setCookies.length}. Respuesta: ${JSON.stringify(data).slice(0, 500)}`);
  }
  return data.d;
}

async function collectDirectv() {
  const fixture = process.env.DIRECTV_FIXTURE;
  let sourceChannels;
  if (fixture) {
    const data = JSON.parse(await fs.readFile(fixture, "utf8"));
    sourceChannels = data?.d;
    if (!Array.isArray(sourceChannels)) throw new Error("El fixture no contiene el arreglo d.");
  } else {
    const now = new Date();
    const peruNow = new Date(now.getTime() - 5 * 3600000);
    const baseDay = new Date(Date.UTC(peruNow.getUTCFullYear(), peruNow.getUTCMonth(), peruNow.getUTCDate()));
    const byContentId = new Map();
    for (let offset = 0; offset < 3; offset++) {
      const day = new Date(baseDay.getTime() + offset * DAY_MS);
      const daily = await directvJson(day, offset === 0 ? peruNow.getUTCHours() : 0);
      for (const channel of daily) {
        const key = String(channel?.ContentChannelID ?? "").trim();
        if (!key) continue;
        if (!byContentId.has(key)) byContentId.set(key, { ...channel, ProgramList: [] });
        const target = byContentId.get(key);
        const seen = new Set(target.ProgramList.map(p => [p.startTimeString,p.endTimeString,p.title].join("|")));
        for (const p of channel.ProgramList ?? []) {
          const signature = [p.startTimeString,p.endTimeString,p.title].join("|");
          if (!seen.has(signature)) {
            target.ProgramList.push(p);
            seen.add(signature);
          }
        }
      }
    }
    sourceChannels = [...byContentId.values()];
  }

  if (sourceChannels.length < 50) throw new Error(`Solo se recibieron ${sourceChannels.length} canales.`);
  const usedIds = new Set();
  const channels = [];
  const programmes = [];
  for (const source of sourceChannels) {
    const contentId = String(source?.ContentChannelID ?? "").trim();
    const name = String(source?.ChannelName || source?.ChannelFullName || "").trim();
    if (!contentId || !name) continue;
    const base = "directv.pe." + directvSlug(name).replace(/^\.|\.$/g, "");
    let id = base;
    if (usedIds.has(id)) {
      const number = String(source?.ChannelNumber ?? "").trim();
      id = number ? `${base}.${directvSlug(number)}` : `${base}.${directvSlug(contentId)}`;
    }
    let suffix = 2;
    const uniqueBase = id;
    while (usedIds.has(id)) id = `${uniqueBase}.${suffix++}`;
    usedIds.add(id);
    channels.push({ id, name, number: source?.ChannelNumber ?? "", icon: source?.ImageUrl ?? "" });

    const seenPrograms = new Set();
    for (const item of source.ProgramList ?? []) {
      const startMs = parseDirectvLocal(item?.startTimeString);
      const stopMs = parseDirectvLocal(item?.endTimeString);
      const title = String(item?.title ?? "").replace(/\s+/g, " ").trim();
      if (!title || !Number.isFinite(startMs) || !Number.isFinite(stopMs) || stopMs <= startMs || stopMs - startMs > 12 * 3600000) continue;
      const signature = [startMs, stopMs, title].join("|");
      if (seenPrograms.has(signature)) continue;
      seenPrograms.add(signature);
      programmes.push({
        channel: id,
        start: xmltvStamp(startMs),
        stop: xmltvStamp(stopMs),
        title,
        desc: String(item?.description ?? "").replace(/\s+/g, " ").trim()
      });
    }
  }
  if (channels.length < 50 || programmes.length < 500) {
    throw new Error(`Extracción insuficiente: ${channels.length} canales y ${programmes.length} programas válidos.`);
  }
  return { channels, programmes };
}

function escXml(value) {
  return String(value ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&apos;");
}

export { collectDirectv, escXml };
