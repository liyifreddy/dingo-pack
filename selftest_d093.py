#!/usr/bin/env python3
"""开-093: act on what 开-091 could only report.

  - A Windows drive that dropped out under WSL ("No such device"; never a hung one) is remounted by
    the watch itself when mounts.auto_remount is on: as root without a password (wsl.exe -u root),
    proved by a read, at most remount_max tries per mount within remount_window s; `who` says
    "dropped out at .., remounted automatically at ..", or the command to run by hand.
  - A pile-up in D (evidence_min or more processes behind the oldest one): once per pile-up, the
    kernel stack / wchan of the oldest and of one queued, sysrq-w and the dmesg tail are kept under
    <state>/evidence/; without root, the command to run by hand.
  - Heavy read / write on a network / 9p mount: listed in `who`, an event past mntio_alert_after.
  Fakes only: mounts, /proc and wsl.exe. Nothing is unmounted, nothing is put in D, no real root.
  python3 selftest_d093.py [path/to/bin/dingo-pack]
"""
import json, os, stat, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-d093-")
FAKEBIN = os.path.join(BASE, "bin")
os.makedirs(FAKEBIN)
CALLS = os.path.join(BASE, "wsl-calls.jsonl")
MODE = os.path.join(BASE, "wsl-mode")
GONE = os.path.join(BASE, "gone")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:700]}]", flush=True)


# A fake wsl.exe: logs its argv; MODE says what it does. "fix" clears the fake "No such device" list
# (a remount that works), "noop" succeeds and changes nothing, "fail" exits 1, "evidence" prints
# canned root output for the evidence sections.
with open(os.path.join(FAKEBIN, "wsl.exe"), "w") as f:
    f.write(f"""#!{sys.executable}
import json, sys
with open({CALLS!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
mode = open({MODE!r}).read().strip()
inner = sys.argv[-1]
if mode == "fail":
    sys.stderr.write("mount: permission denied\\n"); sys.exit(1)
if mode == "fix" and "umount -l" in inner:
    open({GONE!r}, "w").close()
if mode == "evidence":
    import re
    for p in re.findall(r"'=== stack (\\d+)'", inner):
        print(f"=== stack {{p}}"); print("[<0>] rwsem_down_write_slowpath+0x1f0/0x4a0"); print("[<0>] __do_sys_brk+0x5a/0x3a0")
        print(f"=== wchan {{p}}"); print("rwsem_down_write_slowpath")
    print("=== tasks"); print("--- /proc/77/task/78 python3 S"); print("[<0>] p9_client_rpc+0x1/0x2")
    print("=== dmesg"); print("[Wed Nov 25 18:02:00 2026] sysrq: Show Blocked State")
""")
os.chmod(os.path.join(FAKEBIN, "wsl.exe"), 0o755)


def mode(m):
    with open(MODE, "w") as f:
        f.write(m)


def calls():
    try:
        with open(CALLS) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def env(home, cfg=None, **kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_")}
    cpath = os.path.join(home, "config.json")
    os.makedirs(home, exist_ok=True)
    with open(cpath, "w") as f:
        json.dump(cfg or {}, f)
    e.update(DINGO_HOME=os.path.join(home, "state"), DINGO_CONFIG=cpath,
             DINGO_CLAUDE_HOME=os.path.join(home, "claude"), WSL_DISTRO_NAME="Ubuntu-24.04",
             PATH=FAKEBIN + os.pathsep + e.get("PATH", ""), DINGO_FAKE_WSL="1", DINGO_FAKE_WSLCONFIG="",
             DINGO_PROBE_TIMEOUT_S="1", DINGO_SCOPE_TAG="d093-none")
    e.update(kw)
    return e


def run(e, *args, timeout=90):
    return subprocess.run([sys.executable, TOOL, *args], env=e, capture_output=True, text=True, timeout=timeout)


def events(home):
    try:
        with open(os.path.join(home, "state", "watch", "events.jsonl")) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def rjson(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- 1. dropped drive -> remounted
G = os.path.join(BASE, "mnt-g")
C = os.path.join(BASE, "mnt-c")
H = os.path.join(BASE, "mnt-h")        # a FIFO stands in for a hung mount
os.makedirs(G)
os.makedirs(C)
os.mkfifo(H)
MOUNTS = os.path.join(BASE, "mounts")
with open(MOUNTS, "w") as f:
    for letter, mp in (("C", C), ("G", G), ("H", H)):
        f.write(f"{letter}:\\134 {mp} 9p rw,dirsync,noatime,aname=drvfs;path={letter}:\\;uid=1002;gid=1002;"
                f"symlinkroot=/mnt/,mmap,access=client,msize=65536,trans=fd,rfd=5,wfd=5 0 0\n")
INNER_G = f'umount -l {G}; mount -t drvfs "G:\\\\" {G} -o dirsync,noatime,uid=1002,gid=1002'
ON = {"mounts": {"auto_remount": True}}


def gone(*mps):
    with open(GONE, "w") as f:
        f.write(os.pathsep.join(mps))


menv = dict(DINGO_FAKE_MOUNTS=MOUNTS, DINGO_FAKE_ENODEV_FILE=GONE)

# off by default: reported, not touched
h0 = os.path.join(BASE, "h0")
gone(G)
mode("fix")
open(CALLS, "w").close()
r = run(env(h0, {}, **menv), "watch", "--once")
check("auto_remount off (the code default): the watch does not touch a dropped drive", calls() == [],
      (calls(), r.stderr[-300:]))

h1 = os.path.join(BASE, "h1")
e1 = env(h1, ON, **menv)
r = run(e1, "watch", "--once")
cs = calls()
check("on: one call, as root through wsl.exe -e (no second shell) with no password, the remount line built from the mount's options",
      cs == [["-d", "Ubuntu-24.04", "-u", "root", "-e", "sh", "-c", INNER_G]], (cs, r.stderr[-400:]))
check("the hung mount (no answer) is not remounted, the healthy one neither",
      not any(H in " ".join(c) or C + ";" in " ".join(c) for c in cs), cs)
rec = rjson(os.path.join(h1, "state", "remount.json")).get(G, {})
check("remount.json: state ok, proved by a read, with the time it dropped and the time it came back",
      rec.get("state") == "ok" and rec.get("down_since") and rec.get("t") >= rec.get("down_since"), rec)
ev = [x for x in events(h1) if x.get("kind") == "remounted"]
check("an event 'remounted' names the mount", ev and ev[0].get("mount") == G and "remounted automatically" in ev[0]["msg"],
      events(h1)[-3:])
r = run(e1, "who")
lines = r.stdout.splitlines()
check("who: 'MOUNT <G> dropped out at .., remounted automatically at ..' and no No-such-device line any more",
      any(l.startswith(f"MOUNT {G} dropped out at ") and ", remounted automatically at " in l for l in lines)
      and not any(l.startswith(f"MOUNT {G} (9p): No such device") for l in lines), lines[:4])
check("who: the hung one still has its own line (left to a person)",
      any(l.startswith(f"MOUNT {H} (9p): does not answer") for l in lines), lines[:4])

# remount "works" but the drive still says No such device -> failed, then at most 3 tries per 10 min
h2 = os.path.join(BASE, "h2")
e2 = env(h2, ON, **menv)
gone(G)
mode("noop")
open(CALLS, "w").close()
run(e2, "watch", "--once")
rec = rjson(os.path.join(h2, "state", "remount.json")).get(G, {})
check("a remount that leaves the drive unreadable counts as failed (proved by the read, not the exit code)",
      rec.get("state") == "failed" and "still unreadable" in (rec.get("why") or ""), rec)
mode("fail")
for _ in range(3):
    run(e2, "watch", "--once")
rec = rjson(os.path.join(h2, "state", "remount.json")).get(G, {})
check("at most 3 tries within 10 minutes: 4 scans, 3 calls, then gave-up", len(calls()) == 3 and rec.get("state") == "gave-up",
      (len(calls()), rec))
fe = [x for x in events(h2) if x.get("kind") == "remount-failed"]
check("each failed try is an event with the command to run by hand",
      len(fe) == 3 and all("By hand: wsl.exe -d Ubuntu-24.04 -u root -- sh -c" in x["msg"] for x in fe)
      and "permission denied" in fe[-1]["msg"], [x.get("msg") for x in fe])
r = run(e2, "who")
lines = r.stdout.splitlines()
check("who: still the No-such-device line with Remount:, plus 'auto-remount ... gave-up (3 tries'",
      any(l.startswith(f"MOUNT {G} (9p): No such device") and "Remount: wsl.exe" in l for l in lines)
      and any(f"auto-remount of {G}: gave-up (3 tries" in l for l in lines), lines[:5])
# the window passes: tries again
rp = os.path.join(h2, "state", "remount.json")
rj = rjson(rp)
rj[G]["tries"] = [t - 700 for t in rj[G]["tries"]]
with open(rp, "w") as f:
    json.dump(rj, f)
run(e2, "watch", "--once")
check("after the 10-minute window it tries again", len(calls()) == 4, len(calls()))

# dry run: nothing run
h3 = os.path.join(BASE, "h3")
open(CALLS, "w").close()
mode("fix")
gone(G)
run(env(h3, ON, **menv), "watch", "--once", "--dry-run")
check("watch --dry-run does not remount", calls() == [], calls())

# no distro known and none remembered: no call, only the report
h4 = os.path.join(BASE, "h4")
e4 = env(h4, ON, **menv)
e4.pop("WSL_DISTRO_NAME")
run(e4, "watch", "--once")
rec = rjson(os.path.join(h4, "state", "remount.json")).get(G, {})
check("without a distro name (cron has none, none remembered) nothing is run and it says why",
      calls() == [] and rec.get("state") == "failed" and "distro" in (rec.get("why") or ""), (calls(), rec))
# a shell run remembers it; cron later uses it
run(env(h4, ON, **dict(menv, DINGO_AUTO_REMOUNT="0")), "who")
run(e4, "watch", "--once")
check("... once a shell has run dingo-pack, the remembered distro is used (as from cron)",
      calls() and calls()[-1][:2] == ["-d", "Ubuntu-24.04"], calls())

# ---------------------------------------------------------------- 2. D pile-up -> evidence once
PROC = os.path.join(BASE, "proc")
os.makedirs(os.path.join(PROC, "self"))


def mk(root, pid, comm, state, ppid, cmd=None, start=1000, cwd=None, io=None, fds=()):
    d = os.path.join(root, str(pid))
    os.makedirs(os.path.join(d, "fd"))
    f = [state, str(ppid), str(pid), str(pid), "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0",
         "20", "0", "1", "0", str(start), "2000000", "40"]
    with open(os.path.join(d, "stat"), "w") as fh:
        fh.write(f"{pid} ({comm}) " + " ".join(f) + "\n")
    for name in ("cmdline", "environ", "smaps_rollup", "status", "statm"):
        p = os.path.join(d, name)
        if state == "D":
            os.mkfifo(p)
        else:
            with open(p, "wb") as fh:
                fh.write(b"\0".join(x.encode() for x in (cmd or [])) + (b"\0" if cmd else b""))
    with open(os.path.join(d, "syscall"), "w") as fh:
        fh.write("0 0x4 0x0\n" if comm == "ps" else "12 0x1dfe000\n")
    with open(os.path.join(d, "wchan"), "w") as fh:
        fh.write("rwsem_down_write_slowpath\n" if comm != "ps" else "0\n")
    if cwd:
        os.symlink(cwd, os.path.join(d, "cwd"))
    if io is not None:
        set_io(root, pid, io)
    for i, target in enumerate(fds):
        os.symlink(target, os.path.join(d, "fd", str(i + 3)))


def set_io(root, pid, n):
    p = os.path.join(root, str(pid), "io")
    with open(p + ".new", "w") as fh:
        fh.write(f"rchar: {n}\nwchar: 0\nsyscr: 1\nsyscw: 0\nread_bytes: 0\nwrite_bytes: 0\n")
    os.replace(p + ".new", p)


mk(PROC, 170, "cron", "S", 1, ["/usr/sbin/cron", "-f"])
mk(PROC, 49764, "sh", "S", 170, ["/bin/sh", "-c", "x"])
mk(PROC, 49765, "python3", "D", 49764, start=500)            # the oldest: everybody waits behind it
mk(PROC, 430, "MainThread", "S", 1, ["node", "bootstrap-fork", "--type=ptyHost"])


def pile():                                                   # comes 1 s after the watch first saw 49765
    time.sleep(1.0)
    mk(PROC, 11783, "curl", "D", 49764, start=300)           # an older process, but in D later than 49765
    for i in range(24):
        mk(PROC, 50000 + i, "ps", "D", 430, start=2000 + i)
with open(os.path.join(PROC, "sysrq-trigger"), "w"):
    pass
denv = dict(DINGO_FAKE_PROC=PROC, DINGO_SCOPE_TAG="", DINGO_WATCH_STUCK_SECS="0",
            DINGO_FAKE_MOUNTS=os.path.join(BASE, "nomounts"))
h5 = os.path.join(BASE, "h5")
mode("evidence")
open(CALLS, "w").close()
e5 = env(h5, {"watch": {"evidence": True}}, **denv)
pt = threading.Thread(target=pile)
pt.start()
r = run(e5, "watch", "--scans", "2", "--interval", "2")
pt.join()
cs = calls()
inner = cs[0][-1] if cs else ""
check("24 in D behind one: one root call", len(cs) == 1 and cs[0][:6] == ["-d", "Ubuntu-24.04", "-u", "root", "-e", "sh"],
      (cs, r.stderr[-400:]))
check("... the root is the longest in D (49765), not the oldest process (curl 11783, in D later); stacks and wchan "
      "of the root, of the other non-ps one (curl) and of one queued (the newest ps, 50023), the stacks of all tasks in "
      "the lock / fault / 9p path, "
      "then sysrq-w and the last 300 lines of dmesg",
      f"{PROC}/49765/stack" in inner and f"{PROC}/49765/wchan" in inner and f"{PROC}/50023/stack" in inner
      and f"{PROC}/11783/stack" in inner
      and f"echo w > {PROC}/sysrq-trigger" in inner and f"if [ -e {PROC}/sysrq-trigger ]" in inner
      and f"for t in {PROC}/[0-9]*/task/[0-9]*" in inner and "tail -n 300" in inner, inner)
last = rjson(os.path.join(h5, "state", "evidence", "last.json"))
ed = last.get("path") or ""
files = sorted(os.listdir(ed)) if ed and os.path.isdir(ed) else []
check("evidence/<time>_49765/ holds the stacks, wchans, dmesg tail and info.json",
      os.path.basename(ed).endswith("_49765") and files == ["dmesg.txt", "info.json", "stack_11783.txt", "stack_49765.txt", "stack_50023.txt", "tasks.txt",
                                                             "wchan_11783.txt", "wchan_49765.txt", "wchan_50023.txt"]
      and "rwsem_down_write_slowpath" in open(os.path.join(ed, "stack_49765.txt")).read(), (ed, files))
info = rjson(os.path.join(ed, "info.json")) if ed else {}
check("info.json names the root, the queued one, the D count and who started them",
      info.get("root_proc", {}).get("pid") == 49765 and info.get("queued_proc", {}).get("pid") == 50023
      and info.get("n_d") == 26 and info.get("ok") is True
      and [x["pid"] for x in info.get("other_d") or []] == [11783], info)
ev = [x for x in events(h5) if x.get("kind") == "kernel-stuck-evidence"]
check("an event 'kernel-stuck-evidence' with the path", ev and ev[0].get("path") == ed and "evidence kept: " in ev[0]["msg"],
      events(h5)[-2:])
run(e5, "watch", "--once")
check("the same pile-up again (a new watch, as after a guard restart): no second root call", len(calls()) == 1, calls())
r = run(e5, "who")
check("who: 'evidence kept: <path>'", f"evidence kept: {ed}" in r.stdout, r.stdout[-800:])
fifo_open = []
for pid in [49765, 11783] + [50000 + i for i in range(24)]:
    for n in ("cmdline", "environ", "smaps_rollup", "status", "statm"):
        try:
            fd = os.open(os.path.join(PROC, str(pid), n), os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            fifo_open.append((pid, n))
        except OSError:
            pass
check("no memory file of a D process was opened", not fifo_open, fifo_open)

# without root: kept as 'not taken' with the command to run by hand, still only once
h6 = os.path.join(BASE, "h6")
mode("fail")
open(CALLS, "w").close()
e6 = env(h6, {"watch": {"evidence": True}}, **denv)
run(e6, "watch", "--once")
run(e6, "watch", "--once")
r = run(e6, "who")
check("no root: one try, who says 'evidence not taken (...); by hand: wsl.exe ... -u root ...'",
      len(calls()) == 1 and "evidence not taken (mount: permission denied); by hand: " in r.stdout
      and "-u root -e sh -c" in r.stdout, (len(calls()), r.stdout[-600:]))

# below evidence_min, or evidence off (the code default): nothing
h7 = os.path.join(BASE, "h7")
open(CALLS, "w").close()
run(env(h7, {"watch": {"evidence": True, "evidence_min": 30}}, **denv), "watch", "--once")
run(env(os.path.join(BASE, "h8"), {}, **denv), "watch", "--once")
check("24 behind it with evidence_min 30, and evidence off by default: no root call", calls() == [], calls())

# ---------------------------------------------------------------- 3. heavy I/O on a 9p mount
P2 = os.path.join(BASE, "proc2")
os.makedirs(os.path.join(P2, "self"))
HOME = os.path.join(BASE, "home")
os.makedirs(HOME)
with open(os.path.join(BASE, "mounts2"), "w") as f:
    f.write(f"G:\\134 {G} 9p rw,aname=drvfs;path=G:\\;uid=1002 0 0\n/dev/sdb / ext4 rw 0 0\n")
mk(P2, 7001, "mineru-kit", "S", 1, ["mineru-kit", "batch"], cwd=os.path.join(G, "Work", "papers"), io=0)
mk(P2, 7002, "bash", "S", 1, ["bash"], cwd=G, io=0)                                   # on G, quiet
mk(P2, 7003, "python3", "S", 1, ["python3", "train.py"], cwd=HOME, io=0)              # busy, but on ~/
mk(P2, 7004, "git", "S", 1, ["git", "status"], cwd=G, io=0,
   fds=[os.path.join(G, f"f{i}") for i in range(6)])                                 # many files open on G
stop = {"now": False}


def pump():                                   # 7001 and 7003 move ~20 MB/s (1200 MB/min)
    t0 = time.time()
    while not stop["now"]:
        n = int((time.time() - t0) * 20 * 1024 * 1024)
        set_io(P2, 7001, n)
        set_io(P2, 7003, n)
        time.sleep(0.1)


th = threading.Thread(target=pump, daemon=True)
th.start()
h9 = os.path.join(BASE, "h9")
e9 = env(h9, {}, DINGO_FAKE_PROC=P2, DINGO_SCOPE_TAG="", DINGO_FAKE_MOUNTS=os.path.join(BASE, "mounts2"),
         DINGO_WATCH_MNTIO_WINDOW="2", DINGO_WATCH_MNTIO_EVERY="0.5", DINGO_WATCH_MNTIO_FDS="5",
         DINGO_WATCH_MNTIO_ALERT_AFTER="0")
r = run(e9, "watch", "--scans", "4", "--interval", "1")
stop["now"] = True
sj = rjson(os.path.join(h9, "state", "watch", "status.json"))
mio = {x["pid"]: x for x in sj.get("mntio") or []}
check("heavy I/O: the process working on G at ~1200 MB/min is listed, with its mount",
      7001 in mio and mio[7001]["mount"] == G and 900 * 2 ** 20 < mio[7001]["rate"] < 1500 * 2 ** 20,
      (mio, r.stderr[-300:]))
check("... the one with 6 files open on G too (mntio_fds 5); the quiet one on G and the busy one on ~/ are not",
      7004 in mio and mio[7004]["fds"] == 6 and 7002 not in mio and 7003 not in mio, mio)
ev = [x for x in events(h9) if x.get("kind") == "mnt-heavy-io"]
check("past mntio_alert_after an event 'mnt-heavy-io', once per process", sorted(x["pid"] for x in ev) == [7001, 7004],
      [(x.get("pid"), x.get("msg")) for x in ev])
import fcntl
lk = open(os.path.join(h9, "state", "watch", "lock"), "a+")      # stands in for a running watch
fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
sjp = os.path.join(h9, "state", "watch", "status.json")
sj["t"] = time.time()
with open(sjp, "w") as f:
    json.dump(sj, f)
r = run(e9, "who")
fcntl.flock(lk, fcntl.LOCK_UN)
hl = [l for l in r.stdout.splitlines() if "heavy I/O on" in l]
check("who: 'heavy I/O on <G>: pid 7001 · mineru-kit · N MB/min ... - copy the work to ~/ and run it there'",
      hl and f"heavy I/O on {G}: pid 7001 · mineru-kit · " in hl[0] and "MB/min" in hl[0]
      and hl[0].endswith("copy the work to ~/ and run it there"), r.stdout[-800:])
r = run(env(os.path.join(BASE, "h10"), {"watch": {"mntio": False}}, DINGO_FAKE_PROC=P2, DINGO_SCOPE_TAG="",
            DINGO_FAKE_MOUNTS=os.path.join(BASE, "mounts2"), DINGO_WATCH_MNTIO_FDS="5"), "watch", "--once")
sj = rjson(os.path.join(BASE, "h10", "state", "watch", "status.json"))
check("watch.mntio false: nothing listed", not sj.get("mntio"), sj.get("mntio"))

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
