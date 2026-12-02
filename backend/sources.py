"""Getting satellite data: downloading it, reading it and checking it.

Data comes as TLE text (3 lines per satellite) or as OMM JSON (the newer format,
needed for satellites numbered 100000 and up). Anything can also be pasted.
"""
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from sgp4 import omm
from sgp4.api import Satrec

from orbits import Satellite

CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php"
BACKUP_SITE = "https://tle.ivanstanojevic.eu/api/tle/"
CACHE_SECONDS = 2 * 60 * 60   # CelesTrak updates every 2 hours and asks us not to ask more often
_cache = {}                   # url -> (time we got it, text)


class DataError(Exception):
    """Something the user can fix: wrong name, no internet, bad data..."""


# ------------------------------------------------------------
# reading TLE and OMM data
# ------------------------------------------------------------
def checksum(line):
    """Each TLE line ends with a check digit. We work it out ourselves to catch typos."""
    total = 0
    for ch in line[:68]:
        if ch.isdigit():
            total += int(ch)
        elif ch == "-":
            total += 1
    return total % 10


def epoch_from_tle(line1):
    short = int(line1[18:20])   # only 2 digits: 57-99 means 19xx and 00-56 means 20xx
    year = 2000 + short if short < 57 else 1900 + short
    start = datetime(year, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
    return start + (float(line1[20:32]) - 1) * 86400000


def epoch_from_omm(text):
    text = re.sub(r"(\.\d{6})\d+", r"\1", text.rstrip("Z"))   # at most 6 decimals
    fmt = "%Y-%m-%dT%H:%M:%S.%f" if "." in text else "%Y-%m-%dT%H:%M:%S"
    return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc).timestamp() * 1000


def make_satellite(name, line1, line2):
    return Satellite(name, Satrec.twoline2rv(line1, line2), epoch_from_tle(line1))


def parse_tles(text):
    """Finds every TLE in the text. Returns (satellites, how many had errors)."""
    lines = [line.strip() for line in text.splitlines()]   # pasted text is often indented
    found, bad = [], 0
    for i in range(len(lines) - 1):
        line1, line2 = lines[i], lines[i + 1]
        # a TLE = a line starting with "1 " followed by a line starting with "2 "
        if not (re.match(r"1 \d{5}", line1) and re.match(r"2 \d{5}", line2)):
            continue
        if (len(line1) < 69 or len(line2) < 69
                or line1[68] != str(checksum(line1)) or line2[68] != str(checksum(line2))):
            bad += 1
            continue

        name = "NORAD " + line1[2:7]                      # the name is the line above, if there is one
        if i > 0 and not re.match(r"[12] ", lines[i - 1]):
            name = re.sub(r"^0 ", "", lines[i - 1])
        try:
            found.append(make_satellite(name, line1, line2))
        except Exception:
            bad += 1
    return found, bad


def parse_omm(records):
    found, bad = [], 0
    for record in records:
        try:
            satrec = Satrec()
            omm.initialize(satrec, record)
            name = record.get("OBJECT_NAME") or "NORAD " + str(record["NORAD_CAT_ID"])
            found.append(Satellite(name, satrec, epoch_from_omm(str(record["EPOCH"]))))
        except Exception:
            bad += 1
    return found, bad


def parse_any(text):
    """The text is either OMM JSON (starts with [ or {) or normal TLEs."""
    if re.match(r"\s*[\[{]", text):
        try:
            data = json.loads(text)
        except ValueError:
            return [], 1
        return parse_omm(data if isinstance(data, list) else [data])
    return parse_tles(text)


# ------------------------------------------------------------
# downloading
# ------------------------------------------------------------
def fetch_text(url):
    """Downloads a web page. Answers are remembered for 2 hours so we don't spam CelesTrak."""
    cached = _cache.get(url)
    if cached and time.time() - cached[0] < CACHE_SECONDS:
        return cached[1]
    request = urllib.request.Request(url, headers={"User-Agent": "OrbitDesk/1.0"})
    with urllib.request.urlopen(request, timeout=10) as response:
        text = response.read().decode("utf-8", "replace")
    if len(_cache) > 200:
        _cache.clear()
    _cache[url] = (time.time(), text)
    return text


def download(query):
    """query is like {"CATNR": "25544"}. Tries CelesTrak as TLE, CelesTrak as OMM, then a backup site.

    Returns (satellites, how many had errors, where it came from).
    """
    base = CELESTRAK + "?" + urllib.parse.urlencode(query) + "&FORMAT="

    try:                                                    # 1. normal TLE
        text = fetch_text(base + "TLE")
        if re.search(r"^1 \d", text, re.M):
            return (*parse_tles(text), "CelesTrak")
    except Exception:
        pass                                                # didn't work, try the next one

    try:                                                    # 2. OMM (satellite numbers 100000+ have no TLE)
        records = json.loads(fetch_text(base + "JSON"))
        if isinstance(records, list) and records:
            return (*parse_omm(records), "CelesTrak (OMM format)")
    except Exception:
        pass

    try:                                                    # 3. backup website (only a number or a name)
        if "CATNR" in query:
            url = BACKUP_SITE + urllib.parse.quote(query["CATNR"])
        elif "NAME" in query:
            url = BACKUP_SITE + "?" + urllib.parse.urlencode({"search": query["NAME"]})
        else:
            raise KeyError("the backup site can't do this kind of search")
        data = json.loads(fetch_text(url))
        members = data.get("member", [data])
        text = "\n".join(f"{m['name']}\n{m['line1']}\n{m['line2']}" for m in members)
        return (*parse_tles(text), "tle.ivanstanojevic.eu (backup)")
    except Exception:
        raise DataError("Nothing found. Check the name or number, or paste TLE data from celestrak.org instead.")


def search(text):
    """The big box on the page: pasted data, a NORAD number, a launch ID or a name."""
    text = text.strip()
    if re.search(r"^\s*1 \d{5}", text, re.M) or re.match(r"\s*[\[{]", text):
        return (*parse_any(text), "pasted data")            # no internet needed
    if re.fullmatch(r"\d{1,9}", text):
        return download({"CATNR": text})                    # only digits = NORAD number
    if re.fullmatch(r"\d{4}-\d{3}[A-Za-z]{0,3}", text):
        return download({"INTDES": text.upper()})           # like 1998-067A = launch ID
    if len(text) > 100:
        raise DataError("That is too long for a name.")
    return download({"NAME": text})                         # anything else = a name


# ------------------------------------------------------------
# built-in examples
# ------------------------------------------------------------
def demo_satellite(index, name, inclination, raan, eccentricity, arg_perigee, mean_anomaly, revs_per_day):
    """Makes a fake TLE (epoch = now) so the examples always have fresh data."""
    now = datetime.now(timezone.utc)
    day = (now - datetime(now.year, 1, 1, tzinfo=timezone.utc)).total_seconds() / 86400 + 1
    number = 99001 + index
    line1 = f"1 {number}U 00000A   {now.year % 100:02d}{day:012.8f}  .00000000  00000-0  00000-0 0  999"
    line2 = (f"2 {number} {inclination:8.4f} {raan:8.4f} {round(eccentricity * 1e7):07d} "
             f"{arg_perigee:8.4f} {mean_anomaly:8.4f} {revs_per_day:11.8f}00001")
    line1 += str(checksum(line1))
    line2 += str(checksum(line2))
    return make_satellite(name, line1, line2)


def demo_satellites():
    # a real ISS TLE from 2019 (we recalculate the last digit with checksum())
    iss1 = "1 25544U 98067A   19343.69339541  .00001764  00000-0  38792-4 0  999"
    iss2 = "2 25544  51.6439 211.2001 0007417  17.6667  85.6398 15.5010347219919"
    return [
        demo_satellite(0, "DEMO LEO", 53, 40, 0.0005, 90, 0, 15.2),
        demo_satellite(1, "DEMO SSO", 98.6, 120, 0.001, 90, 0, 14.6),
        demo_satellite(2, "DEMO MOLNIYA", 63.4, 200, 0.74, 270, 0, 2.006),
        demo_satellite(3, "DEMO GPS-LIKE", 55, 280, 0.005, 0, 120, 2.0057),
        demo_satellite(4, "DEMO GEO", 0.05, 0, 0.0002, 0, 255, 1.0027),
        make_satellite("ISS (2019 TLE)", iss1[:68] + str(checksum(iss1)), iss2[:68] + str(checksum(iss2))),
    ]
