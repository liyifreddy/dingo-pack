#!/usr/bin/env python3
"""The watch itself stuck in the kernel; a watch that holds no directory; reads that would make the
watch a stuck reader itself.

  - guard: the watch on record holds the lock and is in D -> do not wait for it: move the lock aside,
    start a new watch (new session, cwd /), record the old one in watch/stuck.json, one line in the alert
    file, a watch-kernel-stuck event, root-only evidence of the old one from the guard; `who` says it on
    its first line. A D lock holder that is not the watch on record is not touched.
  - the started watch and its supervisor run in /, with the steady-heap allocator settings.
  - Yama ptrace_scope >= 1 and not root: /proc/<pid>/syscall of a process in D is never opened
    (the refusal is logged by reading the target's command line, which blocks behind it); scope 0: read.
  Fakes only: a fake /proc (D is a line in a file; the memory files of a D process are FIFOs, checked
  afterwards that nobody opened them) and a fake wsl.exe. No real process is put in D. About 30 processes.
  python3 selftest_watch_kernel_stuck.py [path/to/bin/dingo-pack]
"""
import json, os, signal, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-kstuck-")
FAKEBIN = os.path.join(BASE, "bin")
os.makedirs(FAKEBIN)
CALLS = os.path.join(BASE, "wsl-calls.jsonl")
res = []

def sweep_watches():
    """Stop every watch / respawn supervisor this test's state directories name (a guard run may have
    started one, and with a fake /proc 'watch stop' cannot see the real lock holder): SIGKILL the pids in
    their respawn.json / status.json / started.json whose command line is this tool's watch. Supervisors
    first, so none starts a new child."""
    import glob as _g
    pids = []
    for name in ("respawn.json", "status.json", "started.json"):
        for f in _g.glob(os.path.join(BASE, "*", "state", "watch", name)):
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


KILL = []          # real pids this test started, killed at the end


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:700]}]", flush=True)


with open(os.path.join(FAKEBIN, "wsl.exe"), "w") as f:
    f.write(f"""#!{sys.executable}
import json, re, sys
with open({CALLS!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
inner = sys.argv[-1]
for p in re.findall(r"'=== stack (\\d+)'", inner):
    print(f"=== stack {{p}}"); print("[<0>] __vma_start_write+0x66/0x110"); print("[<0>] do_mremap+0x71b/0x7b0")
    print(f"=== wchan {{p}}"); print("__vma_start_write")
print("=== tasks"); print("=== dmesg"); print("[Sun Nov 29 13:22:00 2026] nothing")
""")
os.chmod(os.path.join(FAKEBIN, "wsl.exe"), 0o755)


def calls():
    try:
        with open(CALLS) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def env(home, cfg=None, **kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_") and k not in ("GLIBC_TUNABLES", "PYTHONMALLOC")}
    cpath = os.path.join(home, "config.json")
    os.makedirs(home, exist_ok=True)
    with open(cpath, "w") as f:
        json.dump(cfg or {}, f)
    e.update(DINGO_HOME=os.path.join(home, "state"), DINGO_CONFIG=cpath,
             DINGO_CLAUDE_HOME=os.path.join(home, "claude"), WSL_DISTRO_NAME="Ubuntu",
             PATH=FAKEBIN + os.pathsep + e.get("PATH", ""), DINGO_FAKE_WSL="1", DINGO_FAKE_WSLCONFIG="",
             DINGO_PROBE_TIMEOUT_S="1", DINGO_SCOPE_TAG="kstuck-none",
             DINGO_FAKE_MOUNTS=os.path.join(BASE, "nomounts"))
    e.update(kw)
    return e


def run(e, *args, timeout=120):
    return subprocess.run([sys.executable, TOOL, *args], env=e, capture_output=True, text=True, timeout=timeout,
                          cwd=BASE)


def rjson(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def events(home):
    try:
        with open(os.path.join(home, "state", "watch", "events.jsonl")) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def mk(root, pid, comm, state, ppid, start=1000, wchan=None, syscall_fifo=False):
    d = os.path.join(root, str(pid))
    os.makedirs(os.path.join(d, "fd"), exist_ok=True)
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
                fh.write(comm.encode() + b"\0")
    sp = os.path.join(d, "syscall")
    if syscall_fifo:
        os.mkfifo(sp)
    else:
        with open(sp, "w") as fh:
            fh.write("25 0x7f 0x1\n")
    with open(os.path.join(d, "wchan"), "w") as fh:
        fh.write((wchan or ("__vma_start_write" if state == "D" else "0")) + "\n")


class Spy:
    """Watches FIFOs standing in for /proc files of a D process: a thread per FIFO waits on the write end,
    which opens only when some reader opens the FIFO - then it is recorded (and answered, so nobody hangs)."""

    def __init__(self, paths):
        self.paths, self.opened = list(paths), set()
        self.threads = [threading.Thread(target=self._wait, args=(p,), daemon=True) for p in self.paths]
        for t in self.threads:
            t.start()

    def _wait(self, p):
        try:
            with open(p, "w") as f:          # blocks until a reader opens it
                if not getattr(self, "closing", False):
                    self.opened.add(p)
                f.write("25 0x0\n")
        except OSError:
            pass

    def close(self):
        """-> the paths somebody opened. Unblocks the waiting threads with our own reader."""
        self.closing = True
        for p in self.paths:
            try:
                fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
                time.sleep(0.05)
                os.close(fd)
            except OSError:
                pass
        for t in self.threads:
            t.join(2)
        return set(self.opened)


def fake_proc(name, yama):
    p = os.path.join(BASE, name)
    os.makedirs(os.path.join(p, "self"))
    os.makedirs(os.path.join(p, "sys", "kernel", "yama"))
    with open(os.path.join(p, "sys", "kernel", "yama", "ptrace_scope"), "w") as f:
        f.write(f"{yama}\n")
    mk(p, 1, "init", "S", 0, start=1)
    return p


def hold_lock(lock):
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    p = subprocess.Popen([sys.executable, "-c",
                          "import fcntl, sys, time\n"
                          "f = open(sys.argv[1], 'a+'); fcntl.flock(f, fcntl.LOCK_EX); print('ok', flush=True)\n"
                          "time.sleep(600)\n", lock], stdout=subprocess.PIPE, text=True)
    KILL.append(p.pid)
    p.stdout.readline()
    return p


def fake_locks(proc, lock, pid):
    st = os.stat(lock)
    with open(os.path.join(proc, "locks"), "w") as f:
        f.write(f"1: FLOCK  ADVISORY  WRITE {pid} {os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino} 0 EOF\n")


def real_cwd(pid):
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return None


def real_env(pid):
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            return dict(x.decode("utf-8", "replace").split("=", 1) for x in f.read().split(b"\0") if b"=" in x)
    except OSError:
        return {}


try:
    # ------------------------------------------------------------ 1. the watch on record is in D
    P1 = fake_proc("proc1", 1)
    h1 = os.path.join(BASE, "h1")
    wd1 = os.path.join(h1, "state", "watch")
    lock1 = os.path.join(wd1, "lock")
    old = hold_lock(lock1)
    mk(P1, old.pid, "python3", "D", 1, start=4242, wchan="__vma_start_write")
    fake_locks(P1, lock1, old.pid)
    with open(os.path.join(wd1, "status.json"), "w") as f:
        json.dump({"pid": old.pid, "t": time.time() - 900, "interval": 2}, f)
    with open(os.path.join(wd1, "respawn.json"), "w") as f:
        json.dump({"pid": 999999, "state": "running", "child": old.pid, "t": time.time() - 900}, f)
    e1 = env(h1, {"watch": {"evidence": True, "stuck_secs": 3600, "interval": 1}}, DINGO_FAKE_PROC=P1)
    open(CALLS, "w").close()
    spy1 = Spy(os.path.join(P1, str(old.pid), n) for n in ("cmdline", "environ", "status", "statm", "smaps_rollup"))
    r = run(e1, "watch", "guard", "--once", "--every", "5")
    g = rjson(os.path.join(wd1, "guard.json"), {}) or {}
    st = rjson(os.path.join(wd1, "status.json"), {}) or {}
    new = int(st.get("pid") or 0)
    if new:
        KILL.append(new)
    rs = rjson(os.path.join(wd1, "respawn.json"), {}) or {}
    if rs.get("pid"):
        KILL.append(int(rs["pid"]))
    check("guard: watch on record in D -> a new watch is scanning, guard ok",
          r.returncode == 0 and g.get("ok") is True and new and new != old.pid
          and "SIGKILL for the stuck watch" in (g.get("detail") or ""), (r.returncode, r.stderr[-600:], g, st))
    moved = [x for x in os.listdir(wd1) if x.startswith(f"lock.stuck-{old.pid}-")]
    check("the old lock file is moved aside (lock.stuck-<pid>-<time>), a fresh lock is in place",
          len(moved) == 1 and os.path.exists(lock1), os.listdir(wd1))
    sw = rjson(os.path.join(wd1, "stuck.json"), []) or []
    check("watch/stuck.json records the old watch: pid, start, wchan, the new pid, evidence",
          len(sw) == 1 and sw[0].get("pid") == old.pid and sw[0].get("start") == 4242
          and sw[0].get("wchan") == "__vma_start_write" and sw[0].get("new_pid") == new
          and "evidence kept" in (sw[0].get("evidence") or ""), sw)
    al = open(os.path.join(wd1, "alerts.log")).read() if os.path.exists(os.path.join(wd1, "alerts.log")) else ""
    check("one line in the alert file naming both pids and the wchan",
          al.count("\n") == 1 and f"watch pid {old.pid} is stuck in the kernel" in al and f"started pid {new}" in al
          and "__vma_start_write" in al, al)
    ev = [x for x in events(h1) if x.get("kind") == "watch-kernel-stuck"]
    check("a watch-kernel-stuck event with the old and new pid",
          len(ev) == 1 and ev[0].get("pid") == old.pid and ev[0].get("new_pid") == new, events(h1)[-4:])
    cs = calls()
    check("the guard took the root-only evidence of the old watch (its kernel stack)",
          any(f"{P1}/{old.pid}/stack" in c[-1] for c in cs), cs)
    got = spy1.close()
    check("nothing opened the stuck watch's command line or other memory files", not got, got)
    time.sleep(0.5)
    check("the old watch got a SIGKILL (queued: leaves when the kernel lets go)", old.poll() == -signal.SIGKILL,
          old.poll())
    w = run(e1, "who")
    first = (w.stdout.splitlines() or [""])[0]
    check("who: first line says the watch is stuck in the kernel, with pid, wchan and the new pid",
          first.startswith(f"WATCH STUCK IN THE KERNEL: pid {old.pid} (wchan __vma_start_write)")
          and f"started pid {new}" in first, w.stdout[:400] + w.stderr[-300:])
    wj = run(e1, "who", "--json")
    try:
        sj = json.loads(wj.stdout).get("stuck_watches")
    except ValueError:
        sj = None
    check("who --json: stuck_watches", sj and sj[0].get("pid") == old.pid, wj.stdout[-300:])

    # ------------------------------------------------------------ 2. the new watch: cwd /, steady heap
    sup = int(rs.get("pid") or 0)
    check("the new watch and its supervisor run in / (the test ran from a temporary directory)",
          real_cwd(new) == "/" and real_cwd(sup) == "/", (real_cwd(new), real_cwd(sup)))
    ce = real_env(new)
    check("the watch child runs with the steady heap (GLIBC_TUNABLES mmap_threshold / arena_max, PYTHONMALLOC=malloc)",
          "glibc.malloc.mmap_threshold=33554432" in ce.get("GLIBC_TUNABLES", "")
          and "glibc.malloc.arena_max=1" in ce.get("GLIBC_TUNABLES", "") and ce.get("PYTHONMALLOC") == "malloc",
          {k: ce.get(k) for k in ("GLIBC_TUNABLES", "PYTHONMALLOC")})
    run(e1, "watch", "stop")
    # once the old pid is gone (or its start differs) it is no longer reported
    with open(os.path.join(P1, str(old.pid), "stat")) as f:
        s0 = f.read()
    with open(os.path.join(P1, str(old.pid), "stat"), "w") as f:
        f.write(s0.replace(" D ", " S ", 1))
    w2 = run(e1, "who")
    check("who: no stuck-watch line once the old watch is out of D",
          "WATCH STUCK IN THE KERNEL" not in w2.stdout, w2.stdout[:300])

    # steady_heap off in the config: no tunables
    h1b = os.path.join(BASE, "h1b")
    e1b = env(h1b, {"watch": {"steady_heap": False, "interval": 1}}, DINGO_FAKE_PROC=fake_proc("proc1b", 0))
    run(e1b, "watch", "--daemon")
    time.sleep(2.0)
    st1b = rjson(os.path.join(h1b, "state", "watch", "status.json"), {}) or {}
    p1b = int(st1b.get("pid") or 0)
    if p1b:
        KILL.append(p1b)
    ce = real_env(p1b)
    check("watch.steady_heap false: the child gets no allocator settings",
          p1b and "GLIBC_TUNABLES" not in ce and "PYTHONMALLOC" not in ce and real_cwd(p1b) == "/", (p1b, ce.get("GLIBC_TUNABLES")))
    run(e1b, "watch", "stop")

    # ------------------------------------------------------------ 3. a D lock holder that is not ours
    P3 = fake_proc("proc3", 1)
    h3 = os.path.join(BASE, "h3")
    wd3 = os.path.join(h3, "state", "watch")
    other = hold_lock(os.path.join(wd3, "lock"))
    mk(P3, other.pid, "python3", "D", 1, start=777)
    fake_locks(P3, os.path.join(wd3, "lock"), other.pid)
    with open(os.path.join(wd3, "status.json"), "w") as f:
        json.dump({"pid": 424242, "t": time.time() - 900, "interval": 2}, f)
    r3 = run(env(h3, {"watch": {"evidence": True}}, DINGO_FAKE_PROC=P3), "watch", "guard", "--once", "--every", "5")
    g3 = rjson(os.path.join(wd3, "guard.json"), {}) or {}
    check("a lock holder in D that is not the watch on record: refused, lock not moved, not signalled",
          r3.returncode != 0 and g3.get("ok") is False and "not the watch on record" in (g3.get("detail") or "")
          and not [x for x in os.listdir(wd3) if x.startswith("lock.stuck-")] and other.poll() is None,
          (r3.returncode, g3, os.listdir(wd3)))

    # ------------------------------------------------------------ 4. Yama: syscall of a D process
    P4 = fake_proc("proc4", 1)
    mk(P4, 5001, "git", "D", 1, start=900, wchan="rwsem_down_write_slowpath", syscall_fifo=True)
    h4 = os.path.join(BASE, "h4")
    os.makedirs(os.path.join(h4, "state", "watch"))
    with open(os.path.join(h4, "state", "watch", "dsince.json"), "w") as f:
        json.dump({"5001:900": time.time() - 120}, f)
    spy4 = Spy([os.path.join(P4, "5001", "syscall")])
    r4 = run(env(h4, {"watch": {"stuck_secs": 30}}, DINGO_FAKE_PROC=P4, DINGO_SCOPE_TAG=""),
             "watch", "--scans", "2", "--interval", "1")
    k4 = [x for x in events(h4) if x.get("kind") == "kernel-stuck" and x.get("pid") == 5001]
    check("Yama scope 1, not root: the D process is reported, its /proc/<pid>/syscall never opened",
          k4 and "syscall ?" in k4[0].get("msg", "") and not spy4.close() and r4.returncode == 0,
          (spy4.opened, events(h4)[-3:], r4.stderr[-300:]))
    P5 = fake_proc("proc5", 0)
    mk(P5, 5002, "git", "D", 1, start=900, wchan="rwsem_down_write_slowpath")
    h5 = os.path.join(BASE, "h5")
    os.makedirs(os.path.join(h5, "state", "watch"))
    with open(os.path.join(h5, "state", "watch", "dsince.json"), "w") as f:
        json.dump({"5002:900": time.time() - 120}, f)
    run(env(h5, {"watch": {"stuck_secs": 30}}, DINGO_FAKE_PROC=P5, DINGO_SCOPE_TAG=""), "watch", "--scans", "2", "--interval", "1")
    ks = [x for x in events(h5) if x.get("kind") == "kernel-stuck" and x.get("pid") == 5002]
    check("Yama scope 0: the syscall is still read and reported", ks and "syscall 25" in ks[0].get("msg", ""),
          events(h5)[-3:])
    if os.geteuid() == 0:
        print("(running as root: attach reads are allowed, the scope-1 case above is the non-root one)")
finally:
    sweep_watches()
    for pid in KILL:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

print(f"\n{sum(res)}/{len(res)} passed", flush=True)
sys.exit(0 if all(res) else 1)
