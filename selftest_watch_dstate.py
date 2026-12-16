#!/usr/bin/env python3
"""watch / stuck under a process whose /proc reads never return.

A fake /proc (DINGO_FAKE_PROC): its memory files (cmdline, environ, status, smaps_rollup, statm)
and syscall are FIFOs with no writer, so opening them blocks forever - a read stuck in the kernel,
without making anything on this machine really stuck. Opening a writer later releases them
("the D cleared").
  - pids 4242 / 4244 / 4245 state S, every memory file blocks: reads time out once each; over many scans the
    number of threads and child processes does not grow; the watch slows down and says so in
    status.json and the who / doctor summary; after release it goes back to the normal interval.
  - pid 4243 state D: its memory files are never opened at all.
  - `dingo-pack stuck` with a blocking syscall file returns within DINGO_CLI_TIMEOUT, and a second
    call while the first reader is still stuck refuses at once instead of starting another.
  python3 selftest_watch_dstate.py [path/to/bin/dingo-pack]
"""
import errno, json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-dstate-")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:600]}]", flush=True)


PROC = os.path.join(BASE, "proc")
MEM = ("cmdline", "environ", "status", "smaps_rollup", "statm")


def fake_pid(pid, state, comm, fifo=MEM):
    d = os.path.join(PROC, str(pid))
    os.makedirs(os.path.join(d, "fd"), exist_ok=True)
    f = [state, "1", str(pid), str(pid)] + ["0"] * 15 + ["1000", "0", "100"] + ["0"] * 20
    with open(os.path.join(d, "stat"), "w") as fh:
        fh.write(f"{pid} ({comm}) " + " ".join(f) + "\n")
    with open(os.path.join(d, "wchan"), "w") as fh:
        fh.write("rwsem_down_write_slowpath")
    for n in fifo:
        os.mkfifo(os.path.join(d, n))


def readers(pid, names=MEM):
    """Names of the FIFOs someone has open for reading (a non-blocking writer open succeeds)."""
    out = []
    for n in names:
        try:
            fd = os.open(os.path.join(PROC, str(pid), n), os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            out.append(n)
        except OSError as e:
            if e.errno != errno.ENXIO:
                raise
    return out


def release(pid, names=MEM):
    """Let every blocked reader of pid's FIFOs return (EOF)."""
    for n in names:
        try:
            fd = os.open(os.path.join(PROC, str(pid), n), os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass


def payload(line):
    try:
        return json.loads(line.split(" ", 1)[1])
    except (IndexError, ValueError):
        return {}


os.makedirs(os.path.join(PROC, "self"))
SLOW = (4242, 4244, 4245)
for q in SLOW:
    fake_pid(q, "S", "mineru-kit")
fake_pid(4243, "D", "mineru-kit")
home = os.path.join(BASE, "dh")
os.makedirs(home)
env = dict(os.environ, DINGO_HOME=home, DINGO_FAKE_PROC=PROC, DINGO_PROC_TIMEOUT="0.2",
           DINGO_SCOPE_TAG="dstate-test", DINGO_CONFIG=os.path.join(BASE, "none.json"))
for k in ("DINGO_SESSION", "DINGO_CLI_CHILD"):
    env.pop(k, None)

LOAD = ("import importlib.util, json, os, sys, threading, time\n"
        "from importlib.machinery import SourceFileLoader\n"
        "ld = SourceFileLoader('dp', sys.argv[1]); spec = importlib.util.spec_from_loader('dp', ld)\n"
        "m = importlib.util.module_from_spec(spec); ld.exec_module(m)\n")

# --- in-process: many scans of the watch against the fake tree
probe = os.path.join(BASE, "probe.py")
with open(probe, "w") as fh:
    fh.write(LOAD + r'''
def counts():
    kids = 0
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if open(f"/proc/{d}/stat").read().rsplit(")", 1)[1].split()[1] == str(os.getpid()):
                    kids += 1
            except OSError:
                pass
    return threading.active_count(), kids
wc = m.watch_config(); wc["stall_every"] = 0
w = m.Watcher(wc, dry_run=True)
w.step()
time.sleep(0.5)
w.step()
c1 = counts()
for _ in range(12):
    w.step()
c2 = counts()
st = json.load(open(os.path.join(m.watch_dir(), "status.json")))
print("SCAN", json.dumps({"c1": c1, "c2": c2, "inflight": len(m._INFLIGHT), "stuck": len(m.stuck_probes()),
      "interval": w.cur_interval, "throttle": st.get("throttle"), "st_interval": st.get("interval")}), flush=True)
sys.stdin.readline()                                   # the test releases the FIFOs now
time.sleep(0.5)
w.step()
st = json.load(open(os.path.join(m.watch_dir(), "status.json")))
print("AFTER", json.dumps({"inflight": len(m._INFLIGHT), "interval": w.cur_interval, "throttle": st.get("throttle"),
      "kinds": [e["kind"] for e in w.events]}), flush=True)
''')
p = subprocess.Popen([sys.executable, probe, TOOL], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, text=True)
line = p.stdout.readline()
a = payload(line)
check("watch: 14 scans against reads that never return - threads and child processes do not grow, "
      "no read is opened twice",
      a and a["c2"] == a["c1"] and a["c2"][1] == 0 and a["inflight"] <= len(SLOW) * len(MEM) + 2, (line, a))
check("watch: 4243 is in D - none of its memory files is ever opened", a and readers(4243) == [], readers(4243))
th = (a or {}).get("throttle") or {}
check("watch: >= 3 stuck reads slow it to 30 s and status.json says which pid it no longer reads",
      a and a["interval"] == 30 and a["st_interval"] == 30 and 4242 in th.get("pids", [])
      and "pid 4242" in th.get("msg", "") and "not reading" in th.get("msg", ""), a)
sw = subprocess.run([sys.executable, "-c", LOAD +
                     "st = json.load(open(os.path.join(m.watch_dir(), 'status.json')))\n"
                     "m.watch_running = lambda: (st['pid'], st)\n"
                     "m.now = lambda: st['t'] + 1\n"
                     "print('\\n'.join(m.watch_summary_lines()))", TOOL],
                    env=env, capture_output=True, text=True, timeout=30)
check("who / doctor summary: carries the 'watch slowed ... pid 4242 ... not reading' line",
      "watch slowed" in sw.stdout and "pid 4242" in sw.stdout, (sw.stdout, sw.stderr[-300:]))
for q in SLOW:
    release(q)
try:
    p.stdin.write("go\n")
    p.stdin.flush()
except OSError:
    pass
line = p.stdout.readline()
b = payload(line)
check("watch: once the reads come back (D cleared) it returns to the normal interval and says so",
      b and b["interval"] == 2 and not b["throttle"] and "watch-normal" in b["kinds"]
      and "watch-slowed" in b["kinds"], (line, b, p.stderr.read()[-300:] if not b else ""))
try:
    p.stdin.close()
    p.wait(timeout=20)
except (OSError, subprocess.TimeoutExpired):
    p.kill()

# --- CLI: `dingo-pack stuck` with a syscall file that blocks for longer than the CLI timeout
fake_pid(4250, "D", "stuckone", fifo=("syscall",))
e2 = dict(env, DINGO_PROC_TIMEOUT="30", DINGO_CLI_TIMEOUT="1")
t0 = time.time()
r1 = subprocess.run([sys.executable, TOOL, "stuck"], env=e2, capture_output=True, text=True, timeout=20)
d1 = time.time() - t0
check("stuck: a read that never returns does not hang the caller - back within ~1 s, says it cannot read",
      d1 < 6 and r1.returncode == 1 and "cannot read /proc" in r1.stderr, (d1, r1.stdout[-300:], r1.stderr[-400:]))
t0 = time.time()
r2 = subprocess.run([sys.executable, TOOL, "stuck"], env=e2, capture_output=True, text=True, timeout=20)
d2 = time.time() - t0
check("stuck: while the first reader is still stuck, a second call starts no new reader and says so at once",
      d2 < 3 and r2.returncode == 1 and "still stuck" in r2.stderr and readers(4250, ("syscall",)) == ["syscall"],
      (d2, r2.stderr[-400:]))
release(4250, ("syscall",))
time.sleep(1.0)
r3 = subprocess.run([sys.executable, TOOL, "stuck"], env=dict(env, DINGO_CLI_TIMEOUT="10"), capture_output=True,
                    text=True, timeout=30)
check("stuck: after the read returned it answers normally (lists the D processes)",
      "process(es) in state D" in r3.stdout, (r3.stdout[-400:], r3.stderr[-300:]))
r4 = subprocess.run([sys.executable, TOOL, "who", "--json"], env=dict(env, DINGO_FAKE_PROC=""),
                    capture_output=True, text=True, timeout=30)
try:
    ok4 = r4.returncode == 0 and isinstance(json.loads(r4.stdout), dict)
except ValueError:
    ok4 = False
check("who --json: still answers normally through the bounded runner", ok4, (r4.stdout[-300:], r4.stderr[-300:]))

n_ok = sum(res)
print(f"{n_ok}/{len(res)} passed")
sys.exit(0 if n_ok == len(res) else 1)
