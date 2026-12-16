#!/usr/bin/env python3
"""Evidence from a lone memory-lock wait, alarms that survive a watch restart, doctor that sees
hooks put by hand into a project's settings.

  - One process alone in D on rwsem_down_write_slowpath for watch.evidence_single_wait_secs: the same
    root-only evidence as a pile-up, at most once per evidence_single_every s (off in the code default).
  - A restarted watch takes "since" for a process already in D from the last watch (watch/dsince.json),
    so an old wait alarms at once instead of after another stuck_secs.
  - doctor: hooks in <project>/.claude/settings*.json of a project listed in ~/.claude.json count,
    run from any directory.
  Fakes only (a fake /proc and wsl.exe, as selftest_d093). Few processes: about 20 in all.
  python3 selftest_lone_lock_alarms.py [path/to/bin/dingo-pack]
"""
import json, os, stat, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-lone-lock-alarms-")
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
             DINGO_CLAUDE_HOME=os.path.join(home, "claude"), WSL_DISTRO_NAME="Ubuntu",
             PATH=FAKEBIN + os.pathsep + e.get("PATH", ""), DINGO_FAKE_WSL="1", DINGO_FAKE_WSLCONFIG="",
             DINGO_PROBE_TIMEOUT_S="1", DINGO_SCOPE_TAG="lone-lock-alarms-none")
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


PROC = os.path.join(BASE, "proc")
os.makedirs(os.path.join(PROC, "self"))
mk(PROC, 170, "cron", "S", 1, ["/usr/sbin/cron", "-f"])
mk(PROC, 49764, "sh", "S", 170, ["/bin/sh", "-c", "x"])
mk(PROC, 49765, "python3", "D", 49764, start=500)            # alone, wchan rwsem_down_write_slowpath
denv = dict(DINGO_FAKE_PROC=PROC, DINGO_SCOPE_TAG="", DINGO_FAKE_MOUNTS=os.path.join(BASE, "nomounts"))
SW = {"evidence": True, "evidence_single_wait_secs": 1, "stuck_secs": 3600}

# ---------------------------------------------------------------- 1. a lone write-lock wait -> evidence
mode("evidence")
open(CALLS, "w").close()
h1 = os.path.join(BASE, "h1")
e1 = env(h1, {"watch": SW}, **denv)
r = run(e1, "watch", "--scans", "2", "--interval", "1.5")
cs = calls()
inner = cs[0][-1] if cs else ""
check("one process alone in a write-lock wait past evidence_single_wait_secs: one root call with its stack "
      "and the stacks of all tasks in the lock path", len(cs) == 1 and f"{PROC}/49765/stack" in inner
      and f"for t in {PROC}/[0-9]*/task/[0-9]*" in inner, (cs, r.stderr[-400:]))
last = rjson(os.path.join(h1, "state", "evidence", "last.json"))
info = rjson(os.path.join(last.get("path") or BASE, "info.json"))
check("info.json says single-wait, root 49765, n_d 1",
      info.get("kind") == "single-wait" and info.get("root_proc", {}).get("pid") == 49765 and info.get("n_d") == 1, info)
ev = [x for x in events(h1) if x.get("kind") == "kernel-stuck-evidence"]
check("event names the lone wait", ev and "alone waits" in ev[0]["msg"] and ev[0].get("evidence_kind") == "single-wait" and ev[0].get("kind") == "single-wait"
      or (ev and "alone waits" in ev[0]["msg"] and ev[0].get("evidence_kind") == "single-wait"), events(h1)[-2:])
run(e1, "watch", "--scans", "2", "--interval", "1.5")
check("again within evidence_single_every (a new watch too): no second root call", len(calls()) == 1, calls())
sj = os.path.join(h1, "state", "evidence", "single.json")
with open(sj, "w") as f:
    json.dump({"t": time.time() - 4000}, f)
run(e1, "watch", "--scans", "2", "--interval", "1.5")
check("past evidence_single_every: taken again", len(calls()) == 2, calls())

# off by default; a lone wait that is not a write lock; below the seconds
open(CALLS, "w").close()
run(env(os.path.join(BASE, "h2"), {"watch": {"evidence": True, "stuck_secs": 3600}}, **denv),
    "watch", "--scans", "2", "--interval", "1.5")
run(env(os.path.join(BASE, "h3"), {"watch": dict(SW, evidence_single_wait_secs=60)}, **denv),
    "watch", "--scans", "2", "--interval", "1.5")
check("single_wait off (code default), or the wait shorter than single_wait_secs: no root call", calls() == [], calls())
P2 = os.path.join(BASE, "proc2")
os.makedirs(os.path.join(P2, "self"))
mk(P2, 170, "cron", "S", 1, ["/usr/sbin/cron", "-f"])
mk(P2, 600, "ps", "D", 170, start=500)                      # wchan 0: a reader, not a write-lock wait
run(env(os.path.join(BASE, "h4"), {"watch": SW}, **dict(denv, DINGO_FAKE_PROC=P2)),
    "watch", "--scans", "2", "--interval", "1.5")
check("a lone D that is not a write-lock wait: no root call", calls() == [], calls())

# ---------------------------------------------------------------- 2. a restart keeps the time in D
mode("noop")
h5 = os.path.join(BASE, "h5")
e5 = env(h5, {"watch": {"stuck_secs": 50}}, **denv)
run(e5, "watch", "--once")
ds = rjson(os.path.join(h5, "state", "watch", "dsince.json"))
check("the watch keeps watch/dsince.json: pid:start -> t first seen in D", list(ds) == ["49765:500"], ds)
check("... first time seen, under stuck_secs: no kernel-stuck alarm",
      not [x for x in events(h5) if x.get("kind") == "kernel-stuck"], events(h5)[-2:])
with open(os.path.join(h5, "state", "watch", "dsince.json"), "w") as f:
    json.dump({"49765:500": time.time() - 120}, f)
run(e5, "watch", "--once")
st = [x for x in events(h5) if x.get("kind") == "kernel-stuck"]
check("a restarted watch counts from the last watch's time: alarms at once ('at least 12x s')",
      st and "at least 12" in st[0]["msg"], events(h5)[-2:])
with open(os.path.join(h5, "state", "watch", "dsince.json"), "w") as f:
    json.dump({"49765:999": time.time() - 120}, f)            # the pid names another process now
h6 = os.path.join(BASE, "h6")
os.makedirs(os.path.join(h6, "state", "watch"), exist_ok=True)
with open(os.path.join(h6, "state", "watch", "dsince.json"), "w") as f:
    json.dump({"49765:999": time.time() - 120}, f)
e6 = env(h6, {"watch": {"stuck_secs": 50}}, **denv)
run(e6, "watch", "--once")
check("an old record for the same pid with another start time is not used",
      not [x for x in events(h6) if x.get("kind") == "kernel-stuck"], events(h6)[-2:])

# ---------------------------------------------------------------- 3. doctor: hooks in a known project
h7 = os.path.join(BASE, "h7")
e7 = env(h7, {}, **denv)
e7.pop("DINGO_FAKE_PROC")
proj = os.path.join(BASE, "proj")
os.makedirs(os.path.join(proj, ".claude"))
os.makedirs(os.path.join(h7, "claude"))
elsewhere = os.path.join(BASE, "elsewhere")
os.makedirs(elsewhere)


def hooks_missing():
    r = subprocess.run([sys.executable, TOOL, "doctor", "--json", "--no-git"], env=e7, capture_output=True,
                       text=True, timeout=90, cwd=elsewhere)
    try:
        return any("/plugin install" in m["fix"] for m in json.loads(r.stdout)["missing"])
    except (ValueError, KeyError):
        return "unreadable " + r.stdout[-200:] + r.stderr[-200:]


with open(os.path.join(proj, ".claude", "settings.json"), "w") as f:
    json.dump({"hooks": {"PreToolUse": [{"hooks": [{"command": 'python3 "$HOME/.local/share/dingo-pack/hooks/hint.py"'}]}]}}, f)
check("hooks only in a project's settings, doctor run elsewhere, project unknown: missing", hooks_missing() is True)
with open(os.path.join(h7, "claude", ".claude.json"), "w") as f:
    json.dump({"projects": {proj: {}, "/nonexistent/x": {}}}, f)
check("... the project listed in .claude.json: the hooks count", hooks_missing() is False)

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
