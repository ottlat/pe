#!/usr/bin/env python3
"""Extrae ProgramadorX XMLTV y conserva exactamente los channel id de origen."""
import datetime as dt
import json
import re
import urllib.request
import xml.etree.ElementTree as ET

URL = "https://epg.programadorx.cl/mdiaz/gratis.xml"
UA = "ottlat-pe-epg/1.0"

def xmltv_utc(value):
    match = re.fullmatch(r"(\d{14})\s*([+-])(\d{2})(\d{2})", value or "")
    if not match:
        raise ValueError("Formato de hora XMLTV no reconocido: " + str(value))
    raw, sign, hours, minutes = match.groups()
    offset = (int(hours) * 60 + int(minutes)) * (1 if sign == "+" else -1)
    source_tz = dt.timezone(dt.timedelta(minutes=offset))
    local = dt.datetime.strptime(raw, "%Y%m%d%H%M%S").replace(tzinfo=source_tz)
    utc = local.astimezone(dt.timezone.utc)
    return utc.strftime("%Y%m%d%H%M%S") + " +0000"

def main():
    request = urllib.request.Request(URL, headers={
        "User-Agent": UA,
        "Accept": "application/xml,text/xml,*/*"
    })
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError("ProgramadorX respondió HTTP " + str(response.status))
        root = ET.fromstring(response.read())
    if root.tag != "tv":
        raise RuntimeError("La raíz de ProgramadorX no es <tv>")

    channels = []
    ids = set()
    for node in root.findall("channel"):
        channel_id = node.get("id")
        names = [x.text.strip() for x in node.findall("display-name")
                 if x.text and x.text.strip()]
        if not channel_id or not names:
            raise RuntimeError("Canal sin id o display-name")
        if channel_id in ids:
            raise RuntimeError("ID de canal duplicado en ProgramadorX: " + channel_id)
        ids.add(channel_id)
        channel = {"id": channel_id, "name": names[0]}
        icon = node.find("icon")
        if icon is not None and icon.get("src"):
            channel["icon"] = icon.get("src")
        channels.append(channel)

    programmes = []
    invalid = 0
    missing = 0
    for node in root.findall("programme"):
        channel_id = node.get("channel", "")
        if channel_id not in ids:
            missing += 1
            continue
        try:
            start = xmltv_utc(node.get("start", ""))
            stop = xmltv_utc(node.get("stop", ""))
            a = dt.datetime.strptime(start, "%Y%m%d%H%M%S +0000")
            b = dt.datetime.strptime(stop, "%Y%m%d%H%M%S +0000")
            if b <= a:
                raise ValueError("duración no positiva")
        except Exception:
            invalid += 1
            continue
        title = (node.findtext("title") or "Sin título").strip()
        desc = (node.findtext("desc") or "").strip()
        programmes.append({
            "channel": channel_id, "start": start, "stop": stop,
            "title": title, "desc": desc
        })

    if not channels or not programmes:
        raise RuntimeError("ProgramadorX no devolvió canales o programas")
    if missing:
        raise RuntimeError("ProgramadorX tiene " + str(missing) + " programas que apuntan a canales inexistentes")
    if invalid:
        print("Aviso: se omitieron " + str(invalid) + " programas con horas o duraciones inválidas", file=__import__("sys").stderr)
    print(json.dumps({"channels": channels, "programmes": programmes}, ensure_ascii=False))

if __name__ == "__main__":
    main()
