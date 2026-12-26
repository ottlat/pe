#!/usr/bin/env python3
"""Auditoría aislada de XMLTV ProgramadorX; no modifica ni publica la guía."""
import collections, datetime as dt, json, re, unicodedata, urllib.request, xml.etree.ElementTree as ET
from pathlib import Path

SOURCE = "https://epg.programadorx.cl/mdiaz/gratis.xml"
PRODUCTION = "https://ottlat.github.io/pe/epg.xml"
UA = "ottlat-pe-epg-source-test/1.1"

def download(url, timeout=180):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/xml,text/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.status, response.headers.get("Content-Type", ""), response.read()

def stamp(value):
    m = re.fullmatch(r"(\d{14})\s*([+-]\d{4})", value or "")
    if not m: raise ValueError("timestamp XMLTV no reconocido")
    raw, zone = m.groups()
    d = dt.datetime.strptime(raw, "%Y%m%d%H%M%S")
    minutes = (1 if zone[0] == "+" else -1) * (int(zone[1:3])*60 + int(zone[3:5]))
    return d.replace(tzinfo=dt.timezone(dt.timedelta(minutes=minutes)))

def norm(value):
    value = unicodedata.normalize("NFD", value or "")
    value = "".join(c for c in value if unicodedata.category(c) != "Mn")
    value = re.sub(r"\b(CL|CO|PE|AR|MX|ARG|CHI|COL|PER|MEX)\b", " ", value.upper())
    return re.sub(r"[^A-Z0-9]", "", value)

def main():
    status, ctype, raw = download(SOURCE)
    root = ET.fromstring(raw)
    if root.tag != "tv": raise RuntimeError("La raíz XML no es <tv>")
    src_channels, dup_ids = {}, []
    for ch in root.findall("channel"):
        cid = ch.get("id")
        names = [x.text.strip() for x in ch.findall("display-name") if x.text and x.text.strip()]
        if not cid: continue
        if cid in src_channels: dup_ids.append(cid)
        else: src_channels[cid] = names[0] if names else ""
    invalid, invalid_count, missing, duplicate_programmes = [], 0, 0, 0
    offsets, counts, seen, starts, stops = collections.Counter(), collections.Counter(), set(), [], []
    for p in root.findall("programme"):
        cid, start, stop = p.get("channel", ""), p.get("start", ""), p.get("stop", "")
        if cid not in src_channels: missing += 1
        try:
            a, b = stamp(start), stamp(stop)
            if b <= a: raise ValueError("fin no posterior al inicio")
            starts.append(a.astimezone(dt.timezone.utc)); stops.append(b.astimezone(dt.timezone.utc))
            offsets[start[-5:]] += 1
            key = (cid, start, stop, (p.findtext("title") or "").strip())
            if key in seen: duplicate_programmes += 1
            seen.add(key); counts[cid] += 1
        except Exception as e:
            invalid_count += 1
            if len(invalid) < 20: invalid.append({"channel":cid,"start":start,"stop":stop,"title":p.findtext("title"),"error":str(e)})
    prod_status, _, prod_raw = download(PRODUCTION)
    prod_root = ET.fromstring(prod_raw)
    prod = {}
    for ch in prod_root.findall("channel"):
        names = [x.text.strip() for x in ch.findall("display-name") if x.text and x.text.strip()]
        prod[ch.get("id","")] = names[0] if names else ""
    prod_norm = collections.defaultdict(list)
    for cid, name in prod.items(): prod_norm[norm(name)].append({"id":cid,"name":name})
    exact_matches, unmatched = [], []
    for cid, name in src_channels.items():
        key = norm(name)
        if key and key in prod_norm: exact_matches.append({"source_id":cid,"name":name,"production":prod_norm[key]})
        else: unmatched.append({"id":cid,"name":name,"programmes":counts[cid]})
    prod_items = [(cid,name,norm(name)) for cid,name in prod.items()]
    candidates = []
    for item in unmatched:
        key = norm(item["name"])
        best = [{"id":pcid,"name":pname} for pcid,pname,pkey in prod_items if pkey and (key in pkey or pkey in key) and min(len(key),len(pkey)) >= 5]
        if best: candidates.append({"source":item,"possible_matches":best[:5]})
    now = dt.datetime.now(dt.timezone.utc)
    report = {
      "source":{"url":SOURCE,"http_status":status,"content_type":ctype,"bytes":len(raw),"generator":root.get("generator-info-name")},
      "production_comparison":{"url":PRODUCTION,"http_status":prod_status,"production_channels":len(prod),"exact_name_matches":len(exact_matches),"not_exactly_matched":len(unmatched)},
      "summary":{"channels":len(src_channels),"programmes":len(root.findall("programme")),"channels_with_programmes":sum(1 for cid in src_channels if counts[cid]),"programmes_without_channel":missing,"duplicate_channel_ids":len(dup_ids),"duplicate_programmes":duplicate_programmes,"invalid_programmes_or_times":invalid_count,"time_offsets":dict(offsets),"first_programme_utc":min(starts).isoformat() if starts else None,"last_programme_utc":max(stops).isoformat() if stops else None,"hours_from_now_to_last_programme":round((max(stops)-now).total_seconds()/3600,2) if stops else None},
      "exact_name_matches":exact_matches,"unmatched_channels":unmatched,"possible_name_matches_for_review":candidates,
      "invalid_programme_samples":invalid,
      "all_source_channels":[{"id":cid,"name":name,"programmes":counts[cid]} for cid,name in src_channels.items()]
    }
    Path("reports").mkdir(exist_ok=True)
    Path("reports/programadorx-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"source":report["source"],"production_comparison":report["production_comparison"],"summary":report["summary"],"invalid_samples":invalid[:5],"unmatched_preview":unmatched[:25]},ensure_ascii=False,indent=2))
    if not src_channels or not root.findall("programme") or missing or dup_ids or duplicate_programmes:
        raise RuntimeError("La estructura o las relaciones del XML presentan errores críticos; revisar el informe.")
if __name__ == "__main__":
    main()
