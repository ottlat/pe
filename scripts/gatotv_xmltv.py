#!/usr/bin/env python3
"""Convierte la extracción JSON aislada de GatoTV a XMLTV y valida su estructura."""
import gzip
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

def stamp(value):
    return datetime.fromtimestamp(int(value), timezone.utc).strftime("%Y%m%d%H%M%S +0000")

def main():
    source = Path(sys.argv[1] if len(sys.argv) > 1 else "gatotv-data.json")
    data = json.loads(source.read_text(encoding="utf-8"))
    channels = data.get("channels", [])
    programmes = data.get("programmes", [])
    if not channels or not programmes:
        raise SystemExit("Validación fallida: no hay canales o programas.")
    ids = [c["id"] for c in channels]
    if len(ids) != len(set(ids)):
        raise SystemExit("Validación fallida: IDs de canal duplicados.")
    known = set(ids)
    seen = set()
    clean = []
    invalid_durations = []
    for p in programmes:
        if p.get("channel") not in known:
            raise SystemExit("Validación fallida: programa asociado a un canal inexistente.")
        start, stop = int(p["start"]), int(p["stop"])
        if stop <= start:
            invalid_durations.append({
                "channel": p.get("channel"),
                "start": start,
                "stop": stop,
                "title": p.get("title", "")
            })
            continue
        key = (p["channel"], start, stop, p.get("title", ""))
        if key not in seen:
            seen.add(key)
            clean.append(p)
    clean.sort(key=lambda p: (int(p["start"]), p["channel"]))
    overlap_count = 0
    overlap_channels = set()
    overlap_samples = []
    by_channel = defaultdict(list)
    for p in clean:
        by_channel[p["channel"]].append(p)
    for channel_id, items in by_channel.items():
        items.sort(key=lambda p: int(p["start"]))
        for i, first in enumerate(items):
            first_start, first_stop = int(first["start"]), int(first["stop"])
            for second in items[i + 1:]:
                second_start = int(second["start"])
                if second_start >= first_stop:
                    break
                second_stop = int(second["stop"])
                if second_start < first_stop and second_stop > first_start:
                    overlap_count += 1
                    overlap_channels.add(channel_id)
                    if len(overlap_samples) < 100:
                        overlap_samples.append({
                            "channel": channel_id,
                            "first": {
                                "start": stamp(first_start), "stop": stamp(first_stop),
                                "title": first.get("title", ""),
                                "sourceDay": first.get("sourceDay"),
                                "sourceStart": first.get("sourceStart"),
                                "sourceStop": first.get("sourceStop"),
                            },
                            "second": {
                                "start": stamp(second_start), "stop": stamp(second_stop),
                                "title": second.get("title", ""),
                                "sourceDay": second.get("sourceDay"),
                                "sourceStart": second.get("sourceStart"),
                                "sourceStop": second.get("sourceStop"),
                            },
                        })
    channel_xml = []
    for c in channels:
        channel_xml.append(
            f'  <channel id={quoteattr(c["id"])}>\n'
            f'    <display-name>{escape(c.get("name", c["id"]))}</display-name>\n'
            f'  </channel>'
        )
    programme_xml = []
    for p in clean:
        title = escape(p.get("title") or "Sin título")
        block = (
            f'  <programme start={quoteattr(stamp(p["start"]))} '
            f'stop={quoteattr(stamp(p["stop"]))} channel={quoteattr(p["channel"])}>\n'
            f'    <title lang="es">{title}</title>\n'
        )
        if p.get("desc"):
            block += f'    <desc lang="es">{escape(p["desc"])}</desc>\n'
        block += '  </programme>'
        programme_xml.append(block)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE tv SYSTEM "xmltv.dtd">\n'
        '<tv generator-info-name="ottlat/pe GatoTV test">\n'
        + "\n".join(channel_xml) + "\n"
        + "\n".join(programme_xml) + "\n</tv>\n"
    )
    out = Path("dist")
    out.mkdir(exist_ok=True)
    (out / "gatotv-test.xml").write_text(xml, encoding="utf-8")
    (out / "gatotv-test.xml.gz").write_bytes(gzip.compress(xml.encode("utf-8")))
    report = {
        "guideDate": data.get("report", {}).get("guideDate"),
        "days": data.get("report", {}).get("days", []),
        "channels": len(channels),
        "programmes": len(clean),
        "duplicatesRemoved": len(programmes) - len(clean) - len(invalid_durations),
        "invalidDurationsSkipped": len(invalid_durations),
        "invalidDurationSamples": invalid_durations[:10],
        "overlappingProgrammes": overlap_count,
        "channelsWithOverlaps": len(overlap_channels),
        "overlapSamples": overlap_samples,
        "extractorErrors": data.get("report", {}).get("errors"),
        "dailyChannels": data.get("report", {}).get("dailyChannels"),
        "dailyProgrammes": data.get("report", {}).get("dailyProgrammes"),
        "timezoneOutput": "UTC (+0000)",
    }
    (out / "gatotv-validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if overlap_count:
        print("Aviso: se detectaron solapamientos; requieren revisión de horarios.")

if __name__ == "__main__":
    main()
