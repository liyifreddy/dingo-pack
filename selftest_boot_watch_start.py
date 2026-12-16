#!/usr/bin/env python3
"""After a reboot the watch comes back by itself, and status / the guard / stop tell
"has not run since this boot" (old pid, old heartbeat) from "running but really stuck".

12-15 09:24: the cron guard started a watch a minute after boot; it was 30 s into its first scan when
'watch status' said "STUCK? running (pid 1905) ... last scan 565 min ago" - 1905 being the previous boot's
watch, read from status.json - and the watch was stopped and started again by hand for nothing.

Cases, each in its own state directory (DINGO_HOME), never the machine's own watch:
  A  old status.json (previous boot's pid, now reused by another process) + old heartbeat + new boot,
     a stand-in holding the watch lock 30 s into its first scan: "starting", not STUCK; the guard leaves
     it; 'watch stop' signals the lock holder, never the reused pid
  B  the same old status.json with nobody holding the lock: "not running", not STUCK; stop signals nobody
  C  really stuck: the lock holder's own last scan is 15 min old, or its first scan never finished
  D  a real watch whose first scan is slow, started by 'watch guard --once' right after a "boot":
     the guard counts it as started (not a failure), status says "starting", the next guard run does not
     replace it, and it is "running" once the scan is in
  python3 selftest_boot_watch_start.py [path/to/bin/dingo-pack]
"""
import json, os, re, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-bootstart-")
PY = sys.executable
SCOPE = f"bootstart-{os.getpid()}"
res = []
kids = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:900]}]", flush=True)


def env_for(home, **kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_") and k not in ("CLAUDE_PID", "CLAUDECODE")}
    e.update(DINGO_HOME=home, DINGO_CONFIG=os.path.join(home, "config.json"),
             DINGO_CLAUDE_HOME=os.path.join(home, "claude"), DINGO_SCOPE_TAG=SCOPE,
             DINGO_FAKE_MOUNTS=os.path.join(BASE, "nomounts"))
    e.update({k: str(v) for k, v in kw.items()})
    return e


def run(env, *args, timeout=60):
    return subprocess.run([PY, TOOL] + list(args), env=env, capture_output=True, text=True, timeout=timeout, cwd=BASE)


def home(name):
    h = os.path.join(BASE, name)
    os.makedirs(os.path.join(h, "watch"), exist_ok=True)
    return h


def put(h, name, obj):
    with open(os.path.join(h, "watch", name), "w") as f:
        json.dump(obj, f)


def sweep_watches():
    """Stop every watch / respawn supervisor this test's state directories name (a guard run may have
    started one, and with a fake /proc 'watch stop' cannot see the real lock holder): SIGKILL the pids in
    their respawn.json / status.json / started.json whose command line is this tool's watch. Supervisors
    first, so none starts a new child."""
    import glob as _g
    pids = []
    for name in ("respawn.json", "status.json", "started.json"):
        for f in _g.glob(os.path.join(BASE, "*", "watch", name)):
            try:
                d = json.load(open(f))
            except (OSError, ValueError):
                continue
            pids += [int(d[k]) for k in ("pid", "child") if str(d.get(k) or "").isdigit()]
    for pid in dict.fromkeys(pids):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                cl = fh.read().split(b"\0")
        except OSError:
            continue
        if TOOL.encode() in cl and b"watch" in cl:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def sleeper():
    """an unrelated process: the 'reused pid' the old status.json names"""
    p = subprocess.Popen(["sleep", "600"])
    kids.append(p)
    return p


STAND_IN = os.path.join(BASE, "standin", "dingo-pack")
os.makedirs(os.path.dirname(STAND_IN))
with open(STAND_IN, "w") as f:      # argv looks like a watch (python3 .../dingo-pack watch ...), holds the lock
    f.write("import fcntl, json, os, sys, time\n"
            "f = open(sys.argv[2], 'a+'); fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "if sys.argv[3] != '-':\n"
            "    json.dump({'pid': os.getpid(), 't': time.time() - float(sys.argv[3])}, open(sys.argv[4], 'w'))\n"
            "print('ready', flush=True); time.sleep(600)\n")


def stand_in(h, started_ago=None, like_watch=True):
    """holds the watch lock like a watch in its first scan (a stand-in, not the real watch); with
    like_watch=False its command line is not a watch's"""
    args = [h and os.path.join(h, "watch", "lock"), "-" if started_ago is None else str(started_ago),
            os.path.join(h, "watch", "started.json")]
    if like_watch:
        cmd = [PY, STAND_IN, "watch"] + args
    else:
        cmd = [PY, "-c", "import runpy, sys; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0])", STAND_IN, "x"] + args
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    kids.append(p)
    return p


def wline(out):
    return next((x for x in out.splitlines() if x.startswith("watch:")), "")


def alive(p):
    return p.poll() is None


def real_btime():
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("btime"):
                return float(line.split()[1])


open(os.path.join(BASE, "nomounts"), "w").close()
now = time.time()
try:
    # ------------------------------------------------------------ A. old pid + old heartbeat + new boot
    h = home("a")
    old = sleeper()
    put(h, "status.json", {"pid": old.pid, "t": now - 565 * 60, "interval": 2, "level": "ok"})
    put(h, "guard.json", {"t": now - 565 * 60, "pid": 1, "starts": 0, "every": 60, "ok": True, "detail": "watch is scanning"})
    s = stand_in(h, started_ago=30)
    env = env_for(h, DINGO_FAKE_BTIME=now - 90)
    out = run(env, "watch", "status").stdout
    w = wline(out)
    check("A: a watch 30 s into its first scan after a boot is 'starting', named by the lock holder, not STUCK",
          w.startswith(f"watch: starting (pid {s.pid},") and "STUCK" not in out and "before this machine started" in w, out)
    check("A: the reused pid from the previous boot's status.json is not shown as the watch",
          f"(pid {old.pid}" not in w, w)
    j = json.loads(run(env, "watch", "status", "--json").stdout)
    check("A: status --json: pid = lock holder, status_pid = the old one, phase starting, not stuck",
          j.get("pid") == s.pid and j.get("status_pid") == old.pid and j.get("phase") == "starting"
          and j.get("stuck") is False and j.get("running") is True, j)
    r = run(env, "watch", "guard", "--once", "--every", "60")
    g = json.load(open(os.path.join(h, "watch", "guard.json")))
    check("A: the guard leaves a watch that is still in its first scan alone",
          r.returncode == 0 and "stopping" not in r.stderr and g.get("ok") is True and alive(s), (r.stderr, g))
    r = run(env, "watch", "stop")
    time.sleep(0.5)
    check("A: watch stop signals the lock holder, never the reused pid",
          f"stopped watch (pid {s.pid})" in r.stdout and not alive(s) and alive(old), (r.stdout, r.stderr))

    # A2: no started.json (a watch of an older version): its process start time counts, real boot time
    h = home("a2")
    bt = real_btime()
    put(h, "status.json", {"pid": old.pid, "t": bt - 100, "interval": 2, "level": "ok"})
    s = stand_in(h, started_ago=None)
    out = run(env_for(h), "watch", "status").stdout
    check("A2: without started.json the lock holder's own start time counts: 'starting', not STUCK",
          wline(out).startswith(f"watch: starting (pid {s.pid},") and "STUCK" not in out, out)
    s.kill()

    # ------------------------------------------------------------ B. nobody holds the lock
    h = home("b")
    put(h, "status.json", {"pid": old.pid, "t": now - 565 * 60, "interval": 2, "level": "ok"})
    out = run(env_for(h, DINGO_FAKE_BTIME=now - 90), "watch", "status").stdout
    check("B: old status, no lock, 90 s after boot: not running, it was off - not STUCK",
          wline(out).startswith("watch: not running") and "before this machine started" in out and "STUCK" not in out, out)
    out = run(env_for(h, DINGO_FAKE_BTIME=now - 3600), "watch", "status").stdout
    check("B: an hour after boot: 'not running since this machine started', asks about the guard / cron, not STUCK",
          "not running since this machine started" in wline(out) and "cron" in wline(out) and "STUCK" not in out, out)
    j = json.loads(run(env_for(h, DINGO_FAKE_BTIME=now - 90), "watch", "status", "--json").stdout)
    check("B: status --json: running false", j.get("running") is False, j)
    r = run(env_for(h, DINGO_FAKE_BTIME=now - 90), "watch", "stop")
    check("B: watch stop with no lock holder signals nobody (the reused pid lives)",
          "not running" in r.stdout and alive(old), r.stdout)

    # ------------------------------------------------------------ C. really stuck
    h = home("c")
    s = stand_in(h, started_ago=900, like_watch=False)
    put(h, "status.json", {"pid": s.pid, "t": now - 900, "interval": 2, "level": "ok"})
    env = env_for(h, DINGO_FAKE_BTIME=now - 30 * 86400)
    out = run(env, "watch", "status").stdout
    check("C: the lock holder's own last scan is 15 min old: STUCK, named by its pid",
          wline(out).startswith(f"watch: STUCK? running (pid {s.pid})") and "15.0 min" in wline(out), out)
    j = json.loads(run(env, "watch", "status", "--json").stdout)
    check("C: status --json: phase scanning, stuck", j.get("phase") == "scanning" and j.get("stuck") is True, j)
    r = run(env, "watch", "guard", "--once", "--every", "60")
    check("C: the guard sees it as stuck (it is not a dingo-pack watch, so it is left alone and said so)",
          "has not scanned for 15.0 min" in r.stderr and "not a dingo-pack" in r.stderr and alive(s), r.stderr)
    check("C: guard lines carry a time with the UTC offset",
          "watch guard" in r.stderr
          and all(re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2} dingo-pack watch guard: ", x)
                  for x in r.stderr.strip().splitlines() if "watch guard" in x), r.stderr)
    s.kill()
    # C1: the lock held by something that is not a watch and never wrote a scan: no start-up grace
    h = home("c1")
    s = stand_in(h, started_ago=None, like_watch=False)
    put(h, "status.json", {"pid": old.pid, "t": now - 900, "interval": 2, "level": "ok"})
    env = env_for(h, DINGO_FAKE_BTIME=now - 30 * 86400)
    out = run(env, "watch", "status").stdout
    j = json.loads(run(env, "watch", "status", "--json").stdout)
    check("C1: a lock holder that is not a watch gets no 'starting' grace: STUCK at once, named by its pid",
          wline(out).startswith(f"watch: STUCK? running (pid {s.pid})") and j.get("phase") == "foreign", (out, j))
    r = run(env, "watch", "guard", "--once", "--every", "60")
    check("C1: the guard reports it, does not count it as restored, and does not signal it",
          "not a dingo-pack" in r.stderr and alive(s) and alive(old), r.stderr)
    s.kill()
    h = home("c2")
    s = stand_in(h, started_ago=600)
    put(h, "status.json", {"pid": old.pid, "t": now - 800, "interval": 2, "level": "ok"})
    env = env_for(h, DINGO_FAKE_BTIME=now - 700)
    out = run(env, "watch", "status").stdout
    check("C2: started 10 min ago in this boot and no first scan: STUCK, says the first scan never finished",
          wline(out).startswith(f"watch: STUCK? pid {s.pid} holds the lock since") and "first scan" in wline(out), out)
    r = run(env, "watch", "guard", "--once", "--every", "60")
    check("C2: the guard calls it stuck too ('never finished its first scan')",
          "never finished its first scan" in r.stderr, r.stderr)
    s.kill()
    run(env, "watch", "stop")      # the guard above started a real watch in c2

    # ------------------------------------------------------------ D. a real watch, slow first scan, after a boot
    h = home("d")
    put(h, "status.json", {"pid": old.pid, "t": now - 565 * 60, "interval": 2, "level": "ok"})
    env = env_for(h, DINGO_FAKE_BTIME=now - 60, DINGO_WATCH_START_DELAY_S=12, DINGO_GUARD_WAIT_S=3)
    r = None
    try:
        r = run(env, "watch", "guard", "--once", "--every", "60", timeout=120)
        g = json.load(open(os.path.join(h, "watch", "guard.json")))
        check("D: the cron guard after a boot starts the watch and counts it as started while its first scan runs",
              r.returncode == 0 and g.get("ok") is True and g.get("starts") == 1
              and "first scan is still running" in (g.get("detail") or ""), (r.returncode, r.stderr[-400:], g))
        j = json.loads(run(env, "watch", "status", "--json").stdout)
        wpid = j.get("pid")
        out = run(env, "watch", "status").stdout
        check("D: status meanwhile: 'starting (pid <new watch>)', not STUCK, not 'could not restore'",
              wline(out).startswith(f"watch: starting (pid {wpid},") and wpid != old.pid and "STUCK" not in out
              and "could not restore" not in out, out)
        r = run(env, "watch", "guard", "--once", "--every", "60", timeout=120)
        j2 = json.loads(run(env, "watch", "status", "--json").stdout)
        check("D: the next guard run leaves the starting watch alone",
              "stopping" not in r.stderr and "starting it" not in r.stderr and j2.get("pid") == wpid, (r.stderr, j2))
        end = time.time() + 40
        out = ""
        while time.time() < end:
            out = run(env, "watch", "status").stdout
            if wline(out).startswith("watch: running"):
                break
            time.sleep(1)
        check("D: once its first scan is in, the same watch is 'running'",
              wline(out).startswith(f"watch: running (pid {wpid},"), out)
    finally:
        r = run(env, "watch", "stop")
        end = time.time() + 15
        while time.time() < end and json.loads(run(env, "watch", "status", "--json").stdout).get("running"):
            time.sleep(0.5)
    check("D: stopped and the lock is free; the reused pid from the old status.json is still alive",
          not json.loads(run(env, "watch", "status", "--json").stdout).get("running") and alive(old), r.stdout)
finally:
    for p in kids:
        if p.poll() is None:
            p.kill()
    sweep_watches()

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
