#!/usr/bin/env python3
"""The machine shutting down / going to sleep is not a dropped drive.

  - Every mount down in one round, the system mount too (the one holding .../System32 on PATH): one
    'shutdown-suspected' event, no remount tried, no remount-failed, nothing in remount.json.
  - Only an external drive down, the system mount answering: remounted as before.
  - System mount unknown: every one of 2+ mounts down at once counts as the same.
  - A new boot id: one 'previous-boot' event 'previous boot from .., went down around .. (last scan);
    every mount was down ...', a BOOT line in who and an info line in doctor; a remount record from the
    previous boot is not shown in who.
  Fakes only: mounts, boot id and wsl.exe.
  python3 selftest_shutdown_not_dropout.py [path/to/bin/dingo-pack]
"""
import json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-shutdown-not-dropout-")
FAKEBIN = os.path.join(BASE, "bin")
os.makedirs(FAKEBIN)
CALLS = os.path.join(BASE, "wsl-calls.jsonl")
GONE = os.path.join(BASE, "gone")
BOOT = os.path.join(BASE, "boot_id")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:700]}]", flush=True)


with open(os.path.join(FAKEBIN, "wsl.exe"), "w") as f:      # logs argv; a remount clears the gone list
    f.write(f"""#!{sys.executable}
import json, sys
with open({CALLS!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if "umount -l" in sys.argv[-1]:
    open({GONE!r}, "w").close()
""")
os.chmod(os.path.join(FAKEBIN, "wsl.exe"), 0o755)

C, G, F = (os.path.join(BASE, n) for n in ("mnt-c", "mnt-g", "mnt-f"))
SYS32 = os.path.join(C, "Windows", "System32")
os.makedirs(SYS32)
os.makedirs(G)
os.makedirs(F)
MOUNTS = os.path.join(BASE, "mounts")
with open(MOUNTS, "w") as f:
    for letter, mp in (("C", C), ("G", G), ("F", F)):
        f.write(f"{letter}:\\134 {mp} 9p rw,noatime,aname=drvfs;path={letter}:\\;uid=1000;gid=1000;"
                f"symlinkroot=/mnt/,trans=fd,rfd=5,wfd=5 0 0\n")


def gone(*mps):
    with open(GONE, "w") as f:
        f.write(os.pathsep.join(mps))


def boot(b):
    with open(BOOT, "w") as f:
        f.write(b + "\n")


def env(home, sys32=True, **kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_")}
    os.makedirs(home, exist_ok=True)
    cpath = os.path.join(home, "config.json")
    with open(cpath, "w") as f:
        json.dump({"mounts": {"auto_remount": True}}, f)
    path = FAKEBIN + os.pathsep + (SYS32 + os.pathsep if sys32 else "") + e.get("PATH", "")
    e.update(DINGO_HOME=os.path.join(home, "state"), DINGO_CONFIG=cpath, DINGO_CLAUDE_HOME=os.path.join(home, "claude"),
             WSL_DISTRO_NAME="Ubuntu", PATH=path, DINGO_FAKE_WSL="1", DINGO_FAKE_WSLCONFIG="",
             DINGO_PROBE_TIMEOUT_S="1", DINGO_SCOPE_TAG="shutdown-not-dropout-none", DINGO_FAKE_MOUNTS=MOUNTS,
             DINGO_FAKE_ENODEV_FILE=GONE, DINGO_FAKE_BOOT_ID_FILE=BOOT)
    e.update(kw)
    return e


def run(e, *args):
    return subprocess.run([sys.executable, TOOL, *args], env=e, capture_output=True, text=True, timeout=90)


def calls():
    try:
        with open(CALLS) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def events(home):
    try:
        with open(os.path.join(home, "state", "watch", "events.jsonl")) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def rjson(p):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# 1. everything down, the system mount too -> shutdown, no remount
boot("boot-A")
h1 = os.path.join(BASE, "h1")
e1 = env(h1)
gone(C, G, F)
open(CALLS, "w").close()
r = run(e1, "watch", "--once")
kinds = [x.get("kind") for x in events(h1)]
check("all down (system mount too): no remount tried", calls() == [], (calls(), r.stderr[-300:]))
check("all down: one shutdown-suspected event, no remount-failed",
      kinds.count("shutdown-suspected") == 1 and "remount-failed" not in kinds, kinds)
check("all down: nothing written to remount.json", rjson(os.path.join(h1, "state", "remount.json")) == {},
      rjson(os.path.join(h1, "state", "remount.json")))
b = rjson(os.path.join(h1, "state", "boot.json"))
check("boot.json: this boot, last round all-down, system mount found from PATH (no letter assumed)",
      b.get("boot_id") == "boot-A" and b.get("last_round") == "all-down" and b.get("system_mount") == C, b)
run(e1, "watch", "--once")
check("all down again in the same boot: still one shutdown-suspected event",
      [x.get("kind") for x in events(h1)].count("shutdown-suspected") == 1, [x.get("kind") for x in events(h1)])

# 2. a new boot: previous-boot event, who / doctor say it plainly
boot("boot-B")
gone()
r = run(e1, "watch", "--once")
pv = [x for x in events(h1) if x.get("kind") == "previous-boot"]
check("new boot id: one previous-boot event, shutdown true, 'went down around' the last scan",
      len(pv) == 1 and pv[0].get("shutdown") is True and "went down around" in pv[0]["msg"]
      and "looks like a shutdown" in pv[0]["msg"], pv)
r = run(e1, "who")
check("who: a BOOT line about the previous boot, no MOUNT alarm",
      any(l.startswith("BOOT previous boot from") for l in r.stdout.splitlines())
      and not any(l.startswith("MOUNT") or "auto-remount of" in l for l in r.stdout.splitlines()), r.stdout[:600])
r = run(e1, "doctor", "--json")
try:
    d = json.loads(r.stdout)
    chk = d.get("checks") or []
except ValueError:
    chk = []
check("doctor: the previous boot is an info line, not bad",
      any(c.get("name") == "boot" and c.get("level") == "info" for c in chk)
      and not any(c.get("name") in ("boot", "mounts") and c.get("level") == "bad" for c in chk), r.stdout[:800])
run(e1, "watch", "--once")
check("same boot again: no second previous-boot event",
      [x.get("kind") for x in events(h1)].count("previous-boot") == 1, [x.get("kind") for x in events(h1)])

# 3. only an external drive down, system mount answering -> remount as before
h2 = os.path.join(BASE, "h2")
e2 = env(h2)
gone(G)
open(CALLS, "w").close()
run(e2, "watch", "--once")
kinds = [x.get("kind") for x in events(h2)]
check("only G down: remounted as before (one wsl.exe call, event remounted, no shutdown-suspected)",
      len(calls()) == 1 and "remounted" in kinds and "shutdown-suspected" not in kinds, (calls(), kinds))

# 4. system mount unknown: all of them at once is the same as a shutdown; two of three is not
h3 = os.path.join(BASE, "h3")
e3 = env(h3, sys32=False)
gone(C, G, F)
open(CALLS, "w").close()
run(e3, "watch", "--once")
check("system mount unknown, all three down: shutdown-suspected, no remount",
      calls() == [] and "shutdown-suspected" in [x.get("kind") for x in events(h3)], (calls(), events(h3)))
h4 = os.path.join(BASE, "h4")
e4 = env(h4, sys32=False)
gone(G, F)
open(CALLS, "w").close()
run(e4, "watch", "--once")
check("system mount unknown, two of three down: remounted as before",
      len(calls()) == 2 and "shutdown-suspected" not in [x.get("kind") for x in events(h4)], (calls(), events(h4)))

# 5. a remount record from before this boot is not shown in who
h5 = os.path.join(BASE, "h5")
e5 = env(h5, DINGO_FAKE_BTIME=str(time.time() - 60))
os.makedirs(os.path.join(h5, "state"), exist_ok=True)
with open(os.path.join(h5, "state", "remount.json"), "w") as f:
    json.dump({G: {"state": "failed", "n": 1, "why": "wsl.exe not found", "t": time.time() - 3600,
                   "down_since": time.time() - 3600}}, f)
gone(G)
r = run(e5, "who")
check("who: a failed remount from the previous boot is not shown",
      not any("auto-remount of" in l for l in r.stdout.splitlines()), r.stdout[:500])

print(f"{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
