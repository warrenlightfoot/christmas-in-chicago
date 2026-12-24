"""Dec 23, 2026 arrivals. Reads public aircraft positions and keeps them on the `live` branch for the app.
Stops once both planes are down, or at 5 AM Chicago on Dec 24."""
import datetime as dt, glob, html, json, math, os, re, subprocess, time, urllib.request

END = dt.datetime(2026, 12, 24, 11, 0, tzinfo=dt.timezone.utc).timestamp()
STOP = time.time() + 5.5 * 3600      # one job's share; the second job carries on
ts = lambda s: dt.datetime.fromisoformat(s).timestamp()
FLIGHTS = {
    "SWA1433": {"from": (32.8471, -96.8518), "to": (41.7868, -87.7522), "after": ts("2026-12-24T00:30:00+00:00")},
    "FFT1415": {"from": (27.9755, -82.5332), "to": (41.9742, -87.9073), "after": ts("2026-12-24T01:15:00+00:00")},
}
APIS = ["https://api.adsb.lol/v2/callsign/{}", "https://opendata.adsb.fi/api/v2/callsign/{}"]
SLOT = 30

def miles(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))

def find(call, log):
    for u in APIS:
        host = u.split("/")[2]
        try:
            q = urllib.request.Request(u.format(call), headers={"User-Agent": "christmas-in-chicago family tracker"})
            with urllib.request.urlopen(q, timeout=8) as r:
                log[host] = r.status
                for a in json.load(r).get("ac") or []:
                    if (a.get("flight") or "").strip() == call and a.get("lat") is not None:
                        return a
        except Exception as e:
            log[host] = str(e)[:80]
    return None

# O'Hare arrivals board: the airline's own estimate while a flight is still on the ground. Read every 5 minutes.
BOARD = {"FFT1415": ("https://www.airport-ohare.com/flight-status.php?arrival=F91415", -5, -6)}   # UTC offsets: Tampa, Chicago

def parse_board(page, off_dep, off_arr):
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", page))))
    def at(word, off):
        for kind in ("Actual", "Estimated"):
            m = re.search(kind + r" " + word + r" Time:?\s*(\d{1,2}):(\d\d)\s*([ap])m", text, re.I)
            if m:
                h = int(m[1]) % 12 + (12 if m[3].lower() == "p" else 0)
                d = dt.datetime(2026, 12, 23, h, int(m[2]), tzinfo=dt.timezone(dt.timedelta(hours=off)))
                return int((d + dt.timedelta(days=h < 12)).timestamp())
    return {"dep": at("Departure", off_dep), "arr": at("Arrival", off_arr)}, text

def board(k, s, now, log):
    if k not in BOARD or s["phase"] in ("air", "landed") or now - s.get("boardat", 0) < 300: return
    s["boardat"] = int(now); url, a, b = BOARD[k]
    try:
        q = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (christmas-in-chicago family tracker)"})
        with urllib.request.urlopen(q, timeout=12) as r: e, text = parse_board(r.read().decode("utf8", "replace"), a, b)
        if e["dep"] and e["arr"]: s["est"] = {**e, "asof": int(now)}
        s["board"] = "ok" if e["dep"] and e["arr"] else "no times"
        if s["board"] != "ok": print("board text", text[:3000], flush=True)
    except Exception as x: s["board"] = str(x)[:80]

def update(s, f, a, now):
    """Fold one reading (or none) into a flight's state."""
    if s["phase"] == "landed":
        return
    if a:
        pos = (a["lat"], a["lon"]); left, gone = miles(pos, f["to"]), miles(pos, f["from"])
        ground = a.get("alt_baro") == "ground"; seen = int(now - (a.get("seen_pos") or a.get("seen") or 0))
        if ground and left < 6: s.update(phase="landed", landed=seen)
        elif ground: s["phase"] = "taxi" if gone < 6 else "diverted"
        else:
            if s["phase"] != "air": s["off"] = seen
            s["phase"] = "air"
        s.update(left=round(left, 1), gone=round(gone, 1), gs=round(a.get("gs") or 0), alt=0 if ground else a.get("alt_baro"), seen=seen)
    elif s["phase"] == "air" and s["left"] < 12 and now - s["seen"] > 240 and (s["alt"] or 9999) < 3500:
        s.update(phase="landed", landed=s["seen"] + 90)   # lost by receivers on short final

def save(state):
    slot = int(time.time() // SLOT); body = json.dumps(state, separators=(",", ":"))
    for name in ("flights.json", f"s{slot}.json"): open(f"live/{name}", "w").write(body)
    for p in glob.glob("live/s*.json"):
        if int(os.path.basename(p)[1:-5]) < slot - 20: os.remove(p)
    for c in (["add", "-A"], ["commit", "-q", "--amend", "-m", "live flights"], ["push", "-q", "-f", "origin", "live"]):
        subprocess.run(["git", *c], cwd="live", check=True)

def main():
    try: state = json.load(open("live/flights.json"))
    except Exception: state = {"flights": {}}
    fl = state["flights"]
    for k in FLIGHTS: fl.setdefault(k, {"phase": "sched"})
    while time.time() < min(STOP, END):
        now, log = time.time(), {}
        for k, f in FLIGHTS.items():
            a = find(k, log) if fl[k]["phase"] != "landed" else None
            if now >= f["after"]: update(fl[k], f, a, now)
            board(k, fl[k], now, log)
        state["at"] = int(now); state["src"] = log
        try: save(state)
        except Exception as e: print("save failed", e, flush=True)
        print(json.dumps(state), log, flush=True)
        if all(s["phase"] == "landed" for s in fl.values()): break
        early = now < min(f["after"] for f in FLIGHTS.values())
        gap = 300 if early else SLOT
        time.sleep(gap - time.time() % gap)

if __name__ == "__main__": main()
