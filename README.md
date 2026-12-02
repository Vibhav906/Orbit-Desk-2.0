# Orbit Desk

A satellite tracker. **Python** does the orbit maths (SGP4) and downloads the data,
**HTML + CSS + JavaScript** draws the map, the 3D globe and the panels.

```
orbit-desk/
├── backend/
│   ├── app.py        the web server (Flask) and its JSON routes
│   ├── orbits.py     SGP4, sun / shadow, orbit numbers, the path
│   └── sources.py    downloading, reading and checking TLE / OMM data
├── frontend/
│   ├── index.html    the page
│   ├── style.css     the look
│   └── app.js        drawing, time controls, 3D globe (no libraries needed)
├── requirements.txt
└── Procfile          for hosting
```

## Run it on your computer

You need Python 3.9 or newer.

```
cd orbit-desk
python -m venv venv
venv\Scripts\activate          # Mac / Linux:  source venv/bin/activate
pip install -r requirements.txt
python backend/app.py
```

Open http://127.0.0.1:5000

## How the two halves talk

| Route | What it does |
|---|---|
| `GET /api/demo` | the built-in example satellites |
| `GET /api/group/<name>` | a CelesTrak group (stations, weather, gps-ops...) |
| `POST /api/search` | `{"text": ...}`: pasted TLE / OMM, a NORAD number, a launch ID or a name |
| `GET /api/path/<set>/<n>?t=` | the path of satellite n: 1 orbit behind, 6 ahead |
| `GET /api/positions/<set>?t=` | where every loaded satellite is at time t |

The server keeps each loaded list of satellites in memory and gives the page a short id,
so the page never sends TLEs back and forth. The page asks for a new path only when the
clock leaves the middle of the old one, and for all positions twice a second (the dots keep
moving between answers). Downloads from CelesTrak are remembered for 2 hours, because that is
how often CelesTrak updates and they ask not to be asked more often.

## Put it online so anyone can use it (free)

1. Put this folder on GitHub (a normal repository).
2. On https://render.com choose **New, then Web Service** and connect the repository.
3. Settings: **Build command** `pip install -r requirements.txt`,
   **Start command** `gunicorn --workers 1 --threads 4 --chdir backend app:app --bind 0.0.0.0:$PORT`.
4. Deploy. Render gives you a link like `https://orbit-desk.onrender.com`.

Keep `--workers 1`: the loaded satellite lists live in the memory of one process. (On the free
plan the site sleeps when nobody uses it and takes about a minute to wake up.)

## Notes

- Live loading (NORAD number, name, group) needs the server to have internet access.
  Pasting TLEs or uploading a file always works.
- The coastlines are a coarse hand-drawn outline, and the shadow is a simple cylinder.
