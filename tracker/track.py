"""Dec 23, 2026 arrivals. Reads public aircraft positions and keeps them on the `live` branch for the app.
Stops once both planes are down, or at 5 AM Chicago on Dec 24."""
import datetime as dt, glob, json, math, os, subprocess, time, urllib.request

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
        state["at"] = int(now); state["src"] = log
        try: save(state)
        except Exception as e: print("save failed", e, flush=True)
        print(json.dumps(state), log, flush=True)
        if all(s["phase"] == "landed" for s in fl.values()): break
        early = now < min(f["after"] for f in FLIGHTS.values())
        gap = 300 if early else SLOT
        time.sleep(gap - time.time() % gap)

if __name__ == "__main__": main()
