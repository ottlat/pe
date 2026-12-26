#!/usr/bin/env python3
"""Extrae la programación de GatoTV y devuelve datos JSON para el generador XMLTV."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

BASE_URL = "https://www.gatotv.com"
GUIDE_URL = f"{BASE_URL}/guia_tv/completa"
TZ = ZoneInfo("America/Lima")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ottlat-pe-epg/1.0; +https://github.com/ottlat/pe)",
    "Accept-Language": "es-PE,es;q=0.9,en;q=0.8",
}
COUNTRY_TIMEZONES = {
    "chile": "America/Santiago",
    "mexico": "America/Mexico_City",
    "méxico": "America/Mexico_City",
    "colombia": "America/Bogota",
    "peru": "America/Lima",
    "perú": "America/Lima",
    "ecuador": "America/Guayaquil",
    "panama": "America/Panama",
    "panamá": "America/Panama",
    "venezuela": "America/Caracas",
    "bolivia": "America/La_Paz",
    "argentina": "America/Argentina/Buenos_Aires",
    "uruguay": "America/Montevideo",
    "paraguay": "America/Asuncion",
    "brasil": "America/Sao_Paulo",
    "brazil": "America/Sao_Paulo",
    "costa rica": "America/Costa_Rica",
    "guatemala": "America/Guatemala",
    "honduras": "America/Tegucigalpa",
    "nicaragua": "America/Managua",
    "el salvador": "America/El_Salvador",
    "cuba": "America/Havana",
    "puerto rico": "America/Puerto_Rico",
    "republica dominicana": "America/Santo_Domingo",
    "república dominicana": "America/Santo_Domingo",
    "espana": "Europe/Madrid",
    "españa": "Europe/Madrid",
}
MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5,
    "junio": 6, "julio": 7, "agosto": 8, "septiembre": 9,
    "octubre": 10, "noviembre": 11, "diciembre": 12,
}
BLOCK_TAGS = {"br", "p", "div", "tr", "td", "th", "li", "h1", "h2", "h3", "section"}


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts = []
        self.links = []
        self.current_link = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in BLOCK_TAGS:
            self.text_parts.append(" ")
        if tag == "a" and "/canal/" in str(attrs.get("href", "")):
            self.current_link = {
                "href": attrs.get("href", ""),
                "title": attrs.get("title", ""),
                "text": [],
            }

    def handle_endtag(self, tag):
        if tag in BLOCK_TAGS:
            self.text_parts.append(" ")
        if tag == "a" and self.current_link is not None:
            self.current_link["text"] = " ".join(self.current_link["text"])
            self.links.append(self.current_link)
            self.current_link = None

    def handle_data(self, data):
        value = re.sub(r"\s+", " ", data).strip()
        if not value:
            return
        self.text_parts.append(value)
        if self.current_link is not None:
            self.current_link["text"].append(value)

    @property
    def text(self):
        return re.sub(r"\s+", " ", " ".join(self.text_parts)).strip()


def fetch_page(url: str) -> PageParser:
    last_error = None
    for attempt in range(3):
        try:
            request = Request(url, headers=HEADERS)
            with urlopen(request, timeout=45) as response:
                raw = response.read()
                charset = response.headers.get_content_charset() or "utf-8"
            parser = PageParser()
            parser.raw_html = raw.decode(charset, errors="replace")
            parser.feed(parser.raw_html)
            return parser
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"No se pudo consultar {url}: {last_error}")


class ScheduleParser(HTMLParser):
    """Lee las filas EPG y sus atributos time[datetime], como iptv-org."""
    ROW_CLASSES = {"tbl_EPG_row", "tbl_EPG_rowAlternate", "tbl_EPG_row_selected"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.td_index = 0
        self.title_depth = 0
        self.title_parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr" and set((attrs.get("class") or "").split()) & self.ROW_CLASSES:
            self.row = {"times": [], "title": ""}
            self.td_index = 0
            self.title_depth = 0
            self.title_parts = []
        elif self.row is not None and tag == "td":
            self.td_index += 1
        elif self.row is not None and tag == "time" and self.td_index in (1, 2):
            value = attrs.get("datetime")
            if value:
                self.row["times"].append(value.strip())
        elif self.row is not None and tag == "span" and self.td_index in (3, 4):
            self.title_depth += 1

    def handle_data(self, data):
        if self.row is not None and self.title_depth:
            self.title_parts.append(data)

    def handle_endtag(self, tag):
        if self.row is None:
            return
        if tag == "span" and self.title_depth:
            self.title_depth -= 1
        elif tag == "tr":
            self.row["title"] = re.sub(r"\s+", " ", " ".join(self.title_parts)).strip()
            if len(self.row["times"]) >= 2:
                self.rows.append(self.row)
            self.row = None


def parse_schedule_rows(html: str):
    parser = ScheduleParser()
    parser.feed(html)
    return parser.rows


def parse_date(text: str) -> date | None:
    match = re.search(
        r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+de\s+(\d{4})",
        text,
        re.I,
    )
    if not match:
        return None
    month = MONTHS.get(match.group(2).lower())
    if not month:
        return None
    try:
        return date(int(match.group(3)), month, int(match.group(1)))
    except ValueError:
        return None


def slug(value: str) -> str:
    value = unicodedata.normalize("NFD", value)
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def timezone_for_channel(name: str) -> timezone:
    # GatoTV publica la parrilla en hora fija EST (UTC-5), según el
    # extractor de referencia de iptv-org. No depende del país del canal.
    return timezone(timedelta(hours=-5), name="EST")

def convert_clock(value: str, meridiem: str | None) -> tuple[int, int] | None:
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    if not match:
        return None
    hour, minute = map(int, match.groups())
    if minute > 59:
        return None
    if meridiem:
        if hour < 1 or hour > 12:
            return None
        hour = hour % 12 + (12 if meridiem.upper() == "PM" else 0)
    elif hour > 23:
        return None
    return hour, minute


def channel_programmes(url: str, day: date, source_tz: timezone):
    try:
        page = fetch_page(url)
    except Exception as exc:
        return [], str(exc)

    date_heading = re.search(r"Horarios para el\s+.{0,35}?(\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4})", page.text, re.I)
    if date_heading:
        actual_day = parse_date(date_heading.group(1))
        if actual_day and actual_day != day:
            return [], f"Fecha distinta en {url}: se esperaba {day}, la página muestra {actual_day}"

    rows = parse_schedule_rows(page.raw_html)
    if not rows:
        return [], f"No se encontraron filas EPG con atributos datetime en {url}"

    # GatoTV usa la zona fija EST en los atributos datetime, como iptv-org.
    found = []
    for index, row in enumerate(rows):
        start_clock = convert_clock(row["times"][0], None)
        stop_clock = convert_clock(row["times"][1], None)
        title = row["title"]
        if not start_clock or not stop_clock or not title or len(title) > 300:
            continue

        # Cada fila pertenece al día solicitado. Si cruza medianoche,
        # solo la hora de finalización pasa al día siguiente; no se debe
        # adelantar la fecha base de las filas posteriores de esta página.
        start = datetime(day.year, day.month, day.day,
                         *start_clock, tzinfo=source_tz)
        stop = datetime(day.year, day.month, day.day,
                        *stop_clock, tzinfo=source_tz)
        if stop < start:
            stop += timedelta(days=1)
        if stop - start > timedelta(hours=12):
            continue

        found.append({
            "start": int(start.astimezone(timezone.utc).timestamp()),
            "stop": int(stop.astimezone(timezone.utc).timestamp()),
            "title": title,
            "sourceDay": day.isoformat(),
            "sourceStart": row["times"][0],
            "sourceStop": row["times"][1],
        })

    unique = []
    seen = set()
    for item in found:
        key = (item["start"], item["stop"], item["title"].casefold())
        if key not in seen:
            seen.add(key)
            unique.append(item)
    if not unique:
        return [], f"Sin horarios válidos en {url}"
    return unique, None


def main():
    guide = fetch_page(GUIDE_URL)
    guide_day = parse_date(guide.text)
    if not guide_day:
        raise RuntimeError("No se pudo identificar la fecha de la guía completa de GatoTV.")

    # El catálogo completo se obtiene desde /canales_de_tv, igual que iptv-org.
    channel_index = fetch_page(f"{BASE_URL}/canales_de_tv")
    channels = []
    seen_urls = set()
    for link in channel_index.links:
        href = link["href"].strip()
        if not href:
            continue
        url = href if href.startswith("http") else BASE_URL + (href if href.startswith("/") else "/" + href)
        url = re.sub(r"/\d{4}-\d{2}-\d{2}/?$", "", url).rstrip("/")
        name = re.sub(r"\s+", " ", (link["title"] or link["text"])).strip()
        if not name or url in seen_urls:
            continue
        seen_urls.add(url)
        channels.append((name, url))

    if not channels:
        raise RuntimeError("La guía completa no devolvió enlaces de canales.")

    limit = int(os.getenv("GATOTV_LIMIT", "0") or "0")
    if limit > 0:
        channels = channels[:limit]
    day_count = max(1, min(3, int(os.getenv("GATOTV_DAYS", "3") or "3")))
    days = [guide_day + timedelta(days=i) for i in range(day_count)]
    print(f"GatoTV: {len(channels)} canales; {day_count} día(s), desde {guide_day}.", file=sys.stderr)

    tasks = {}
    results = {}
    errors = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for name, base_url in channels:
            source_tz = timezone_for_channel(name)
            for day in days:
                url = f"{base_url}/{day.isoformat()}"
                future = pool.submit(channel_programmes, url, day, source_tz)
                tasks[future] = (name, base_url, day)
        for future in as_completed(tasks):
            name, base_url, day = tasks[future]
            try:
                programmes, error = future.result()
            except Exception as exc:
                programmes, error = [], str(exc)
            results.setdefault((name, base_url), {})[day] = programmes
            if error:
                errors.append(error)

    daily_channels = {}
    daily_programmes = {}
    for day in days:
        active = sum(1 for _, base_url in channels if results.get((next((n for n, u in channels if u == base_url), ""), base_url), {}).get(day))
        count = sum(
            len(programmes)
            for (name, base_url), by_day in results.items()
            for programmes in [by_day.get(day, [])]
        )
        daily_channels[str(day)] = active
        daily_programmes[str(day)] = count
        print(f"GatoTV {day}: {active} canales, {count} programas.", file=sys.stderr)
        if active < min(10, len(channels)) or count < 30:
            details = "; ".join(errors[:5])
            raise RuntimeError(f"Extracción insuficiente para {day}: {active} canales y {count} programas. {details}")

    used_ids = set()
    output_channels = []
    output_programmes = []
    for name, base_url in channels:
        by_day = results.get((name, base_url), {})
        items = [p for day in days for p in by_day.get(day, [])]
        if not items:
            continue
        base_id = "gatotv." + (slug(name) or "canal")
        channel_id = base_id
        suffix = 2
        while channel_id in used_ids:
            channel_id = f"{base_id}.{suffix}"
            suffix += 1
        used_ids.add(channel_id)
        output_channels.append({"id": channel_id, "name": name})
        for item in items:
            output_programmes.append({
                "channel": channel_id,
                "start": item["start"],
                "stop": item["stop"],
                "title": item["title"],
                "desc": "",
                "sourceDay": item.get("sourceDay"),
                "sourceStart": item.get("sourceStart"),
                "sourceStop": item.get("sourceStop"),
            })

    if len(output_channels) < min(10, len(channels)) or len(output_programmes) < 30:
        raise RuntimeError(f"Resultado final insuficiente: {len(output_channels)} canales y {len(output_programmes)} programas.")

    print(json.dumps({
        "channels": output_channels,
        "programmes": output_programmes,
        "report": {
            "guideDate": str(guide_day),
            "days": [str(day) for day in days],
            "channels": len(output_channels),
            "programmes": len(output_programmes),
            "errors": len(errors),
            "dailyChannels": daily_channels,
            "dailyProgrammes": daily_programmes,
        },
    }, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"GatoTV: {exc}", file=sys.stderr)
        raise
