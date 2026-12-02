"""Orbit Desk server.

It serves the web page (../frontend) and answers its questions with JSON:
  GET  /api/demo                      built-in example satellites
  GET  /api/group/<name>              a CelesTrak group, like "stations"
  POST /api/search   {"text": ...}    pasted data, NORAD number, launch ID or name
  GET  /api/path/<set>/<number>?t=    path of one satellite around time t (ms)
  GET  /api/positions/<set>?t=        where all satellites of the set are at time t

Run it with:  python app.py   (then open http://127.0.0.1:5000)
"""
import math
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from flask import Flask, jsonify, request
from sgp4.api import SatrecArray

import orbits
import sources

MAX_SATS = 400    # more than this and the page gets slow
MAX_SETS = 30     # how many loaded satellite lists the server remembers

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
app = Flask(__name__, static_folder=str(FRONTEND), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024    # 2 MB is plenty for pasted TLEs

# Every loaded list of satellites is kept here, so the page only has to send a short id.
# This lives in memory, so run the server as ONE process (see README).
sets = OrderedDict()
lock = threading.Lock()


class UserError(Exception):
    def __init__(self, message, status=404):
        super().__init__(message)
        self.status = status


@app.errorhandler(UserError)
def show_user_error(error):
    return jsonify(error=str(error)), error.status


@app.errorhandler(sources.DataError)
def show_data_error(error):
    return jsonify(error=str(error)), 404


@app.errorhandler(413)
def too_big(error):
    return jsonify(error="That is too much data to paste or upload."), 413


def remember(sats):
    set_id = uuid.uuid4().hex[:10]
    with lock:
        sets[set_id] = {"sats": sats, "array": SatrecArray([s.satrec for s in sats])}
        while len(sets) > MAX_SETS:
            sets.popitem(last=False)          # forget the oldest
    return set_id


def get_set(set_id):
    entry = sets.get(set_id)
    if entry is None:
        raise UserError("Unknown satellite list. The server was probably restarted.")
    return entry


def get_time():
    t = request.args.get("t", default=time.time() * 1000, type=float)
    if not math.isfinite(t):
        raise UserError("Bad time.", 400)
    return t


def reply(result):
    """Stores the satellites and answers the page. result = (satellites, bad count, source)."""
    sats, bad, source = result
    if not sats:
        raise UserError("Could not find any satellite data in that." + (f" {bad} entries had errors." if bad else ""))
    kept = sats[:MAX_SATS]
    return jsonify(set=remember(kept), source=source, total=len(sats), bad=bad,
                   sats=[sat.summary() for sat in kept])


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.get("/api/demo")
def api_demo():
    return reply((sources.demo_satellites(), 0, "built-in examples (made-up orbits, plus one real ISS from 2019)"))


@app.get("/api/group/<name>")
def api_group(name):
    if not re.fullmatch(r"[a-z0-9-]{1,30}", name):
        raise UserError("Bad group name.", 400)
    return reply(sources.download({"GROUP": name}))


@app.post("/api/search")
def api_search():
    text = (request.get_json(silent=True) or {}).get("text", "")
    if not isinstance(text, str) or not text.strip():
        raise UserError("Nothing to search for.", 400)
    return reply(sources.search(text))


@app.get("/api/path/<set_id>/<int:index>")
def api_path(set_id, index):
    sats = get_set(set_id)["sats"]
    if index >= len(sats):
        raise UserError("No such satellite.")
    return jsonify(orbits.track(sats[index], get_time()))


@app.get("/api/positions/<set_id>")
def api_positions(set_id):
    return jsonify(orbits.positions(get_set(set_id)["array"], get_time()))


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)))
