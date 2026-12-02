"""The orbit maths of Orbit Desk.

Everything that needs SGP4 lives here: where a satellite is, whether it is in
sunlight, and the numbers that describe its orbit. The functions work on whole
lists of times at once (numpy), which is much faster than looping one by one.
"""
import math

import numpy as np

EARTH_RADIUS = 6378.137          # km
MU = 398600.4418                 # Earth's gravity constant (km^3/s^2)
J2 = 1.08263e-3                  # Earth is a bit squashed, this says how much
FLATTENING = 1 / 298.257223563   # the same squashing, as a fraction
POINTS_PER_ORBIT = 120           # path points per orbit (the page assumes this number too)
ORBITS_BEHIND = 1                # the path starts 1 orbit in the past...
ORBITS_AHEAD = 6                 # ...and ends 6 orbits in the future


class Satellite:
    """One satellite: its name, the SGP4 object and the numbers describing its orbit."""

    def __init__(self, name, satrec, epoch_ms):
        self.name = name
        self.satrec = satrec
        self.epoch = epoch_ms              # when the data was made (ms since 1970, UTC)
        self.orbit = describe_orbit(satrec)

    def summary(self):
        """What the web page needs to know (the page never sees the TLE itself)."""
        return {"name": self.name, "epoch": self.epoch, "orbit": self.orbit}


def orbit_type(a, inclination, eccentricity, perigee_alt):
    if 42000 < a < 42300 and inclination < 10 and eccentricity < 0.01:
        return "Geostationary (stays above one spot)"
    if eccentricity > 0.25:
        return "Very oval orbit (HEO)"
    if perigee_alt < 2000:
        if 96 < inclination < 102:
            return "Low Earth orbit, follows the sun"
        return "Low Earth orbit (close to Earth)"
    return "Medium Earth orbit"


def describe_orbit(satrec):
    """The orbit numbers shown on the page. The names match what app.js expects."""
    revs_per_day = satrec.no_kozai * 1440 / (2 * math.pi)   # satrec stores radians per minute
    n = revs_per_day * 2 * math.pi / 86400                   # radians per second
    a = (MU / n ** 2) ** (1 / 3)                             # average distance from Earth's center
    e = satrec.ecco
    inclination = math.degrees(satrec.inclo)
    period = 2 * math.pi / n
    p = a * (1 - e * e)
    perigee = a * (1 - e) - EARTH_RADIUS
    apogee = a * (1 + e) - EARTH_RADIUS

    # The orbit slowly turns because Earth is squashed (the "J2" effect).
    drift = -1.5 * J2 * (EARTH_RADIUS / p) ** 2 * n * math.cos(satrec.inclo)
    earth_spin = 7.2921159e-5   # radians per second
    return {
        "type": orbit_type(a, inclination, e, perigee),
        "inclination": inclination,
        "raan": math.degrees(satrec.nodeo),
        "eccentricity": e,
        "argPerigee": math.degrees(satrec.argpo),
        "meanAnomaly": math.degrees(satrec.mo),
        "revsPerDay": revs_per_day,
        "periodSeconds": period,
        "semiMajorAxis": a,
        "perigeeAlt": perigee,
        "apogeeAlt": apogee,
        # how far west the path moves on the map each orbit, in degrees
        "shift": math.degrees((earth_spin - drift) * period),
    }


# ------------------------------------------------------------
# time, sun and coordinates
# ------------------------------------------------------------
def split_julian(times_ms):
    """ms since 1970 -> the two-part Julian date that SGP4 wants."""
    days = np.asarray(times_ms, dtype=float) / 86400000.0
    whole = np.floor(days)
    return 2440587.5 + whole, days - whole


def earth_angle(jd, fr):
    """How far Earth has turned (radians). Needed to go from space coordinates to lat / lon."""
    days = (jd - 2451545.0) + fr
    return np.radians((280.46061837 + 360.98564736629 * days) % 360)


def sun_direction(times_ms):
    """Unit vector pointing at the sun (rough, but good enough for shadows)."""
    days = np.asarray(times_ms, dtype=float) / 86400000.0 + 2440587.5 - 2451545.0
    g = np.radians(357.529 + 0.98560028 * days)
    lon = np.radians(280.459 + 0.98564736 * days) + np.radians(1.915) * np.sin(g) + np.radians(0.02) * np.sin(2 * g)
    tilt = np.radians(23.439 - 4e-7 * days)                 # tilt of Earth's axis
    return np.stack([np.cos(lon), np.cos(tilt) * np.sin(lon), np.sin(tilt) * np.sin(lon)], axis=-1)


def to_ground(pos, vel, jd, fr, times_ms):
    """Space coordinates (km) -> latitude, longitude, height, speed and sunlit.

    pos and vel have shape (..., 3). The answers have the same shape without the 3.
    """
    with np.errstate(invalid="ignore"):                      # failed satellites give NaN, that is ok
        angle = earth_angle(jd, fr)
        x = pos[..., 0] * np.cos(angle) + pos[..., 1] * np.sin(angle)    # turn with the Earth
        y = -pos[..., 0] * np.sin(angle) + pos[..., 1] * np.cos(angle)
        z = pos[..., 2]
        lon = np.degrees(np.arctan2(y, x))

        # latitude and height: each round of this loop gets closer to the answer
        e2 = FLATTENING * (2 - FLATTENING)
        p = np.hypot(x, y)
        lat = np.arctan2(z, p * (1 - e2))
        for _ in range(5):
            n = EARTH_RADIUS / np.sqrt(1 - e2 * np.sin(lat) ** 2)
            height = p * np.cos(lat) + z * np.sin(lat) - EARTH_RADIUS * np.sqrt(1 - e2 * np.sin(lat) ** 2)
            lat = np.arctan2(z, p * (1 - e2 * n / (n + height)))
        height = p * np.cos(lat) + z * np.sin(lat) - EARTH_RADIUS * np.sqrt(1 - e2 * np.sin(lat) ** 2)

        # sunlit = on the sunny side of Earth, or far enough from the shadow's center line
        # (the shadow is a plain cylinder, the real one is slightly cone shaped)
        sun = sun_direction(times_ms)
        toward_sun = np.sum(pos * sun, axis=-1)
        sideways = np.linalg.norm(pos - toward_sun[..., None] * sun, axis=-1)
        sunlit = (toward_sun > 0) | (sideways > EARTH_RADIUS)

    return {"lat": np.degrees(lat), "lon": lon, "alt": height,
            "speed": np.linalg.norm(vel, axis=-1), "sunlit": sunlit}


def rounded(values, decimals):
    """numpy numbers -> a plain list for JSON. Impossible numbers (NaN) become null."""
    return [round(v, decimals) if math.isfinite(v) else None for v in values.tolist()]


# ------------------------------------------------------------
# what the web page asks for
# ------------------------------------------------------------
def track(sat, center_ms):
    """The path of one satellite: 1 orbit behind and 6 ahead of center_ms, as columns of numbers."""
    step = sat.orbit["periodSeconds"] / POINTS_PER_ORBIT * 1000      # ms between points
    start = math.floor(center_ms / step) * step                       # snapping to the step stops the line wobbling
    first = -POINTS_PER_ORBIT * ORBITS_BEHIND
    last = POINTS_PER_ORBIT * ORBITS_AHEAD
    times = start + np.arange(first, last + 1) * step

    jd, fr = split_julian(times)
    _, pos, vel = sat.satrec.sgp4_array(jd, fr)
    ground = to_ground(pos, vel, jd, fr, times)

    ok = np.isfinite(ground["lat"])                                   # drop moments SGP4 could not calculate
    return {
        "t": times[ok].astype(np.int64).tolist(),
        "lat": rounded(ground["lat"][ok], 3),
        "lon": rounded(ground["lon"][ok], 3),
        "alt": rounded(ground["alt"][ok], 1),
        "speed": rounded(ground["speed"][ok], 3),
        "sunlit": ground["sunlit"][ok].astype(int).tolist(),
    }


def positions(satrec_array, time_ms):
    """Where every satellite of a set is at time_ms, plus how far it moves in the next 10 seconds.

    The page uses the movement to keep the dots going between two answers from us.
    """
    times = np.array([time_ms, time_ms + 10000.0])
    jd, fr = split_julian(times)
    _, pos, vel = satrec_array.sgp4(jd, fr)                           # shape: (satellites, 2 times, 3)
    g = to_ground(pos, vel, jd, fr, times)

    dlat = g["lat"][:, 1] - g["lat"][:, 0]
    dlon = (g["lon"][:, 1] - g["lon"][:, 0] + 540) % 360 - 180       # the short way round the globe
    return {
        "lat": rounded(g["lat"][:, 0], 3),
        "lon": rounded(g["lon"][:, 0], 3),
        "alt": rounded(g["alt"][:, 0], 1),
        "dlat": rounded(dlat, 4),
        "dlon": rounded(dlon, 4),
    }
