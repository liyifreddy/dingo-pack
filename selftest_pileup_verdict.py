#!/usr/bin/env python3
"""After the D pile-up evidence, dingo says one of three things on who's first line and in the alert:
no lock holder (restart WSL), the holder (pid, command, state, can it be killed), or not sure.
Fake /proc and fake evidence directories only; no root, no real D.
  python3 selftest_pileup_verdict.py [path/to/bin/dingo-pack]
"""
import importlib.machinery, importlib.util, json, os, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-pileup-verdict-")
PROC = os.path.join(BASE, "proc")
os.environ["DINGO_FAKE_PROC"] = PROC
os.environ["DINGO_HOME"] = os.path.join(BASE, "state")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:600]}]", flush=True)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def proc(pid, comm, state):
    put(os.path.join(PROC, str(pid), "stat"),
        f"{pid} ({comm}) {state} " + " ".join(["1"] * 18 + ["77", "0", "10", "0", "0"]) + "\n")


loader = importlib.machinery.SourceFileLoader("dp", TOOL)
spec = importlib.util.spec_from_loader("dp", loader)
dp = importlib.util.module_from_spec(spec)
loader.exec_module(dp)

WAIT = "[<0>] rwsem_down_write_slowpath+0x1\n[<0>] __vma_start_write+0x2\n[<0>] do_brk_flags\n"
FAULT = "[<0>] p9_client_rpc+0x1\n[<0>] v9fs_vfs_read\n[<0>] filemap_fault+0x3\n[<0>] handle_mm_fault\n"


def ev(name, threads_n, threads, openers):
    d = os.path.join(BASE, name)
    put(os.path.join(d, "status_100.txt"), f"State:\tD (disk sleep)\nThreads:\t{threads_n}\n")
    put(os.path.join(d, "threads_100.txt"),
        "".join(f"--- {PROC}/100/task/{t} {st}\n{stk}" for t, st, stk in threads))
    put(os.path.join(d, "openers_100.txt"), openers + "environ/cmdline readers: 20\n")
    return d


# 1. 12-01 13:25 shape: one thread waiting in brk, nobody has its maps open
v = dp.evidence_verdict(ev("none", 1, [(100, "D", WAIT)], ""), 100)
check("one thread, no openers -> no holder, restart WSL", v[0] == "none" and "wsl --shutdown" in v[1], v)
# 2. several threads, all waiting -> still no holder
v = dp.evidence_verdict(ev("none2", 2, [(100, "D", WAIT), (101, "D", WAIT)], ""), 100)
check("all threads waiting -> no holder", v[0] == "none", v)
# 3. a thread of its own in a 9p fault, not waiting -> that thread is the holder
proc(102, "worker", "D")
v = dp.evidence_verdict(ev("own", 2, [(100, "D", WAIT), (102, "D", FAULT)], ""), 100)
check("own thread faulting -> holder named, in D cannot be killed",
      v[0] == "holder" and "pid 102" in v[1] and "worker" in v[1] and "cannot be killed" in v[1], v)
# 4. another process has its maps open -> that process is the holder, killable
proc(300, "htop", "S")
v = dp.evidence_verdict(ev("opener", 1, [(100, "D", WAIT)], f"{PROC}/300/fd/7 -> {PROC}/100/maps\n"), 100)
check("maps opener -> holder with pid, command, state, kill",
      v[0] == "holder" and "pid 300 (htop)" in v[1] and "state S" in v[1] and "kill 300" in v[1], v)
# 5. evidence incomplete -> not sure
d = os.path.join(BASE, "partial")
put(os.path.join(d, "stack_100.txt"), WAIT)
check("missing files -> not sure", dp.evidence_verdict(d, 100)[0] == "unsure")
# 6. two threads, the other doing something unknown -> not sure, never 'restart'
v = dp.evidence_verdict(ev("unk", 2, [(100, "D", WAIT), (101, "S", "[<0>] futex_wait\n")], ""), 100)
check("unknown other thread -> not sure", v[0] == "unsure", v)
# 7. evidence_text carries the verdict (alert line and events use it)
t = dp.evidence_text({"ok": True, "path": "/x", "verdict_text": "NO LOCK HOLDER: ..."})
check("evidence text starts with the verdict", t.startswith("NO LOCK HOLDER") and "/x" in t, t)
# 8. who's first line: only while the root is still in D
proc(100, "python3", "D")
put(os.path.join(BASE, "state", "evidence", "last.json"),
    json.dumps({"state": "done", "root": 100, "t": time.time(), "path": "/ev", "verdict": "none",
                "verdict_text": dp.evidence_verdict(ev("w", 1, [(100, "D", WAIT)], ""), 100)[1]}))
ls = dp.pileup_verdict_lines()
check("who first line: RESTART WSL NEEDED while root in D",
      ls and ls[0].startswith("RESTART WSL NEEDED") and "wsl --shutdown" in ls[0], ls)
proc(100, "python3", "S")
check("who: nothing once the root left D", dp.pileup_verdict_lines() == [])

print(f"{sum(res)}/{len(res)}")
sys.exit(0 if all(res) else 1)
