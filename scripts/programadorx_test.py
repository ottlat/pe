#!/usr/bin/env python3
"""Prueba aislada de la fuente XMLTV ProgramadorX. No modifica la guía de producción."""
import collections
import datetime as dt
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

URL = "https://epg.programadorx.cl/mdiaz/gratis.xml"
REQ = urllib.request.Request(URL, headers={
    "User-Agent": "ottlat-pe-epg-source-test/1.0",
    "Accept": "application/xml,text/xml,*/*",
})
try:
    with urllib.request.urlopen(REQ, timeout=90) as response:
        status = response.status
        content_type = response.headers.get("Content-Type", "")
        data = response.read()
except Exception as exc:
    print(json.dumps({"ok": False, "url": URL, "error": str(exc)}, ensure_ascii=False))
    sys.exit(1)

try:
    root = ET.fromstring(data)
except ET.ParseError as exc:
    print(json.dumps({
        "ok": False, "url": URL, "http_status": status,
        "content_type": content_type, "bytes": len(data),
        "error": "La respuesta no es XML válido: " + str(exc),
        "preview": data[:300].decode("utf-8", "replace")
    }, ensure_ascii=False))
    sys.exit(1)

if root.tag != "tv":
    print(json.dumps({"ok": False, "error": "La raíz XML no es <tv>", "root": root.tag}, ensure_ascii=False))
    sys.exit(1)

channels = {}
duplicate_channel_ids = []
for ch in root.findall("channel"):
    cid = ch.get("id")
    names = [x.text.strip() for x in ch.findall("display-name") if x.text and x.text.strip()]
    if not cid:
        continue
    if cid in channels:
        duplicate_channel_ids.append(cid)
    else:
        channels[cid] = names[0] if names else ""

programme_count = 0
missing_channel = 0
invalid_time = 0
duplicates = 0
seen = set()
starts, stops = [], []
offsets = collections.Counter()
programmes_by_channel = collections.Counter()
for p in root.findall("programme"):
    programme_count += 1
    cid = p.get("channel", "")
    if cid not in channels:
        missing_channel += 1
    start, stop = p.get("start", ""), p.get("stop", "")
    try:
        def parse_stamp(value):
            m = re.fullmatch(r"(\d{14})\s*([+-]\d{4})", value)
            if not m:
                raise ValueError("formato")
            stamp, zone = m.groups()
            date = dt.datetime.strptime(stamp, "%Y%m%d%H%M%S")
            sign = 1 if zone[0] == "+" else -1
            minutes = sign * (int(zone[1:3]) * 60 + int(zone[3:5]))
            return date.replace(tzinfo=dt.timezone(dt.timedelta(minutes=minutes)))
        a, b = parse_stamp(start), parse_stamp(stop)
        if b <= a:
            invalid_time += 1
            continue
        starts.append(a.astimezone(dt.timezone.utc))
        stops.append(b.astimezone(dt.timezone.utc))
        offsets[start[-5:]] += 1
        key = (cid, start, stop, (p.findtext("title") or "").strip())
        if key in seen:
            duplicates += 1
        seen.add(key)
        programmes_by_channel[cid] += 1
    except Exception:
        invalid_time += 1

now = dt.datetime.now(dt.timezone.utc)
report = {
    "ok": bool(channels and programme_count and not invalid_time),
    "url": URL,
    "http_status": status,
    "content_type": content_type,
    "bytes": len(data),
    "root": root.tag,
    "generator": root.get("generator-info-name"),
    "channels": len(channels),
    "programmes": programme_count,
    "duplicate_channel_ids": len(duplicate_channel_ids),
    "duplicate_programmes": duplicates,
    "programmes_without_channel": missing_channel,
    "invalid_programmes_or_times": invalid_time,
    "time_offsets": dict(offsets),
    "first_programme_utc": min(starts).isoformat() if starts else None,
    "last_programme_utc": max(stops).isoformat() if stops else None,
    "hours_from_now_to_last_programme": round((max(stops)-now).total_seconds()/3600, 2) if stops else None,
    "channels_with_programmes": len(programmes_by_channel),
    "sample_channels": [{"id": k, "name": v, "programmes": programmes_by_channel[k]}
                        for k, v in list(channels.items())[:40]],
}
print(json.dumps(report, ensure_ascii=False, indent=2))
if not report["ok"]:
    sys.exit(1)
