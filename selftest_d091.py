#!/usr/bin/env python3
"""开-091: what 11-21 .. 11-24 showed was missing.

  - A Windows drive that dropped out under WSL (mount line still there, reads say "No such device"):
    `who` says so on its first line and `doctor` on its first check, each with the remount command
    built from the mount's own options.
  - Processes piling up in D: each kernel-stuck event names the parents of the stuck process, and
    the summary event / status.json / who name who started them (shells skipped), with the
    starter's command line - read once, never for a process in D.
  - A status.json / guard.json left by the previous boot (the machine slept, WSL went with it)
    is said to be from before the restart, not "STUCK" / "STALE".
  python3 selftest_d091.py [path/to/bin/dingo-pack]
"""
import json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-d091-")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:700]}]", flush=True)


def env(**kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_")}
    e.update(DINGO_HOME=os.path.join(BASE, "state"), DINGO_CONFIG=os.path.join(BASE, "config.json"),
             DINGO_CLAUDE_HOME=os.path.join(BASE, "claude"), WSL_DISTRO_NAME="Ubuntu-24.04")
    e.update(kw)
    return e


def run(*args, timeout=60, **kw):
    return subprocess.run([sys.executable, TOOL, *args], env=env(**kw), capture_output=True, text=True,
                          timeout=timeout)


# ---------------------------------------------------------------- 1. a dropped drive
G = os.path.join(BASE, "mnt-g")
C = os.path.join(BASE, "mnt-c")
os.makedirs(G)
os.makedirs(C)
MOUNTS = os.path.join(BASE, "mounts")
with open(MOUNTS, "w") as f:
    f.write(f"C:\\134 {C} 9p rw,dirsync,noatime,aname=drvfs;path=C:\\;uid=1002;gid=1002;symlinkroot=/mnt/,"
            f"mmap,access=client,msize=65536,trans=fd,rfd=5,wfd=5 0 0\n")
    f.write(f"G:\\134 {G} 9p rw,dirsync,noatime,aname=drvfs;path=G:\\;uid=1002;gid=1002;symlinkroot=/mnt/,"
            f"mmap,access=client,msize=65536,trans=fd,rfd=5,wfd=5 0 0\n")
    f.write("/dev/sdb / ext4 rw 0 0\n")
WANT = (f"wsl.exe -d Ubuntu-24.04 -u root -- sh -c 'umount -l {G}; mount -t drvfs \"G:\\\\\" {G} "
        f"-o dirsync,noatime,uid=1002,gid=1002'")
menv = dict(DINGO_FAKE_MOUNTS=MOUNTS, DINGO_FAKE_ENODEV=G, DINGO_FAKE_WSL="1", DINGO_FAKE_WSLCONFIG="",
            DINGO_PROBE_TIMEOUT_S="1")

r = run("doctor", "--json", "--no-git", **menv)
try:
    checks = json.loads(r.stdout)["checks"]
except ValueError:
    checks = []
first = checks[0] if checks else {}
check("doctor: the first check is the mounts, and the dropped drive is bad with 'No such device'",
      first.get("name") == "mounts" and r.returncode == 1
      and any(c["name"] == "mounts" and c["level"] == "bad" and G in c["message"] and "No such device" in c["message"]
              for c in checks[:2]), checks[:3])
bad = [c for c in checks if c["name"] == "mounts" and c["level"] == "bad"]
check("doctor: the hint is the exact remount command from the mount's own options (as used 11-22)",
      bad and bad[0]["hint"] == "remount it: " + WANT, (bad[0]["hint"] if bad else None, WANT))
check("doctor: the drive that answers stays ok",
      any(c["name"] == "mounts" and c["level"] == "ok" and C in c["message"] for c in checks), checks[:3])

r = run("who", **menv)
lines = r.stdout.splitlines()
check("who: the first line says the drive dropped out and how to remount it",
      lines and lines[0].startswith(f"MOUNT {G} (9p): No such device") and lines[0].endswith("Remount: " + WANT)
      and not any(l.startswith(f"MOUNT {C}") for l in lines), (r.returncode, lines[:2], r.stderr[-300:]))
r = run("who", "--json", **menv)
try:
    mj = {m[0]: m[2] for m in json.loads(r.stdout)["mounts"]}
except (ValueError, KeyError, IndexError):
    mj = {}
check("who --json: mounts carries the state of each (gone / ok)", mj == {G: "gone", C: "ok"}, (mj, r.stdout[:200]))
r = run("who", DINGO_FAKE_MOUNTS=MOUNTS, DINGO_PROBE_TIMEOUT_S="1")
check("who: nothing about mounts when they all answer",
      not any(l.startswith("MOUNT") for l in r.stdout.splitlines()), r.stdout[:300])

# ---------------------------------------------------------------- 2. who started the D pile-up
PROC = os.path.join(BASE, "proc")
os.makedirs(os.path.join(PROC, "self"))


def mk(pid, comm, state, ppid, cmd=None):
    d = os.path.join(PROC, str(pid))
    os.makedirs(os.path.join(d, "fd"))
    f = [state, str(ppid), str(pid), str(pid), "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0",
         "20", "0", "1", "0", "1000", "2000000", "40"]
    with open(os.path.join(d, "stat"), "w") as fh:
        fh.write(f"{pid} ({comm}) " + " ".join(f) + "\n")
    for name in ("cmdline", "environ", "smaps_rollup", "status", "statm"):
        p = os.path.join(d, name)
        if state == "D":
            os.mkfifo(p)                      # reading it would hang, as on a real D process
        else:
            with open(p, "wb") as fh:
                fh.write(b"\0".join(x.encode() for x in (cmd or [])) + (b"\0" if cmd else b""))
    with open(os.path.join(d, "syscall"), "w") as fh:
        fh.write("0 0x4 0x0\n" if comm == "ps" else "12 0x1dfe000\n")
    with open(os.path.join(d, "wchan"), "w") as fh:
        fh.write("rwsem_down_write_slowpath\n" if comm != "ps" else "0\n")


mk(343, "SessionLeader", "S", 1)
mk(344, "Relay(345)", "S", 343)
mk(356, "MainThread", "S", 344, ["/home/x/.vscode-server/bin/abc/node", "out/server-main.js"])
mk(430, "MainThread", "S", 356, ["/home/x/.vscode-server/bin/abc/node", "out/bootstrap-fork", "--type=ptyHost"])
mk(170, "cron", "S", 1, ["/usr/sbin/cron", "-f"])
mk(49763, "cron", "S", 170, ["/usr/sbin/cron", "-f"])
mk(49764, "sh", "S", 49763, ["/bin/sh", "-c", "dingo-pack watch guard --once"])
mk(49765, "python3", "D", 49764)                          # the one holding everybody up
for i in range(6):                                         # VS Code's terminal host: sh -c ps -ax ...
    mk(50000 + 2 * i, "sh", "S", 430, ["/bin/sh", "-c", "/usr/bin/ps -ax -o pid=,ppid=,pcpu=,pmem=,command="])
    mk(50001 + 2 * i, "ps", "D", 50000 + 2 * i)
for i in range(3):                                         # orphans: their shell was killed
    mk(51000 + i, "ps", "D", 344)
ev_path = os.path.join(BASE, "state", "watch", "events.jsonl")
r = run("watch", "--once", DINGO_FAKE_PROC=PROC, DINGO_SCOPE_TAG="", DINGO_WATCH_STUCK_SECS="0", timeout=60)
evs = []
try:
    with open(ev_path) as f:
        evs = [json.loads(x) for x in f if x.strip()]
except OSError:
    pass
ks = [e for e in evs if e.get("kind") == "kernel-stuck"]
one = [e for e in ks if e.get("pid")]
check("watch: each stuck process's event names its parents (stat only)",
      len(one) == 3 and all(e.get("chain") and f"Its parents: {e['chain']}" in e.get("msg", "") for e in one)
      and all(e["chain"] in ("Relay(345)(344) <- SessionLeader(343)",
                             f"sh({e['pid'] - 1}) <- MainThread(430) <- MainThread(356) <- Relay(345)(344)",
                             "sh(49764) <- cron(49763) <- cron(170)") for e in one),
      (r.returncode, r.stderr[-300:], [(e.get("pid"), e.get("chain")) for e in ks]))
try:
    with open(os.path.join(BASE, "state", "watch", "status.json")) as f:
        bl = {b["pid"]: b.get("chain") for b in json.load(f).get("blocked") or []}
except (OSError, ValueError):
    bl = {}
check("watch: status.json's blocked rows carry the chain (the cron-started python under sh <- cron)",
      bl.get(49765) == "sh(49764) <- cron(49763) <- cron(170)", bl)
grp = [e for e in ks if e.get("starters")]
st_ = (grp[0].get("starters") if grp else {}) or {}
check("watch: the pile-up event counts who started them, shells skipped "
      "(VS Code terminal host 6, orphans under the WSL relay 3, cron 1)",
      st_ == {"MainThread(430) <- MainThread(356)": 6, "Relay(345)(344) <- SessionLeader(343)": 3,
              "cron(49763) <- cron(170)": 1}, (st_, [e.get("msg", "")[:200] for e in ks]))
msg = grp[0].get("msg", "") if grp else ""
check("watch: ... and the message shows the starter's command line",
      "Started by: MainThread(430) <- MainThread(356) [/home/x/.vscode-server/bin/abc/node out/bootstrap-fork "
      "--type=ptyHost] 6" in msg, msg[:500])
try:
    with open(os.path.join(BASE, "state", "watch", "status.json")) as f:
        sj = json.load(f)
except (OSError, ValueError):
    sj = {}
check("watch: status.json carries the starters too",
      (sj.get("blocked_starters") or {}).get("MainThread(430) <- MainThread(356)", {}).get("n") == 6,
      sj.get("blocked_starters"))
fifo_open = []
for pid in [49765] + [50001 + 2 * i for i in range(6)] + [51000 + i for i in range(3)]:
    for n in ("cmdline", "environ", "smaps_rollup", "status", "statm"):
        try:
            fd = os.open(os.path.join(PROC, str(pid), n), os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            fifo_open.append((pid, n))
        except OSError:
            pass
check("watch: no memory file of a D process was opened (no reader left on any FIFO)", not fifo_open, fifo_open)

# ---------------------------------------------------------------- 3. status from before this boot
wd = os.path.join(BASE, "state2", "watch")
os.makedirs(wd)
t_old = time.time() - 7 * 3600
with open(os.path.join(wd, "status.json"), "w") as f:
    json.dump({"t": t_old, "pid": 791, "interval": 2, "level": "ok"}, f)
with open(os.path.join(wd, "guard.json"), "w") as f:
    json.dump({"t": t_old, "pid": 99, "starts": 1, "every": 60, "ok": True, "detail": "watch is scanning"}, f)
benv = dict(DINGO_HOME=os.path.join(BASE, "state2"), DINGO_FAKE_BTIME=str(time.time() - 600),
            DINGO_FAKE_MOUNTS=os.path.join(BASE, "nomounts"))
r = run("who", **benv)
out = r.stdout
check("who: a watch status from before this boot says its last scan was before this machine started, not STUCK",
      "watch: not running - start it" in out and "was before this machine started at" in out and "not stuck" in out
      and "STUCK" not in out, out[-600:])
check("who: a guard heartbeat from before this boot is not called STALE",
      "guard: last check" in out and "before this machine started" in out and "STALE" not in out, out[-600:])
benv["DINGO_FAKE_BTIME"] = str(t_old - 3600)              # same boot: the old wording stays
r = run("who", **benv)
check("who: within the same boot an old guard heartbeat is still STALE",
      "guard: STALE" in r.stdout, r.stdout[-400:])

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
