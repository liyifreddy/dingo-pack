#!/usr/bin/env python3
"""The D pile-up evidence also keeps what is needed to say whether a holder of the root's memory
lock exists at all (12-01 13:25: a one-thread python3 stuck in brk -> __vma_start_write, no holder seen).

  - status counters of the root (Threads, context switches, RSS), read from /proc/<root>/status only
  - the stacks of every thread of the root, whatever they say
  - the keyword filter over all tasks also catches the per-VMA-lock / maps-reader / dentry paths
  - which processes have a file of the root's /proc open (maps readers listed, environ/cmdline counted)
  - never reads the root's maps / smaps / map_files / cmdline / environ (they queue behind the writer)
  Fake /proc only, run as the current user with sh; no wsl.exe, no root. A handful of processes.
  python3 selftest_pileup_holder_evidence.py [path/to/bin/dingo-pack]
"""
import importlib.machinery, importlib.util, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-pileup-holder-evidence-")
PROC = os.path.join(BASE, "proc")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:900]}]", flush=True)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def task(pid, tid, comm, state, stack):
    d = os.path.join(PROC, str(pid), "task", str(tid))
    put(os.path.join(d, "stat"), f"{tid} ({comm}) {state} 1 1 1\n")
    put(os.path.join(d, "comm"), comm + "\n")
    put(os.path.join(d, "stack"), stack)


def link(pid, fd, target):
    d = os.path.join(PROC, str(pid), "fd")
    os.makedirs(d, exist_ok=True)
    os.symlink(target, os.path.join(d, str(fd)))


ROOT, Q = 287286, 289696
put(os.path.join(PROC, str(ROOT), "status"),
    "Name:\tpython3\nState:\tD (disk sleep)\nTgid:\t287286\nThreads:\t1\nVmRSS:\t    9244 kB\nVmData:\t    4712 kB\n"
    "voluntary_ctxt_switches:\t2\nnonvoluntary_ctxt_switches:\t0\n")
task(ROOT, ROOT, "python3", "D", "[<0>] __vma_start_write+0x66/0x110\n[<0>] do_brk_flags+0x2e7/0x360\n")
task(Q, Q, "ps", "D", "[<0>] __access_remote_vm+0x4d/0x3a0\n[<0>] environ_read+0x18c/0x210\n")
task(500, 501, "reader", "S", "[<0>] lock_next_vma+0x10/0x20\n[<0>] seq_read_iter+0x1/0x2\n")
task(600, 600, "git", "D", "[<0>] d_alloc_parallel+0x379/0x450\n")
task(700, 700, "idle", "S", "[<0>] do_epoll_wait+0x1/0x2\n")
link(Q, 4, f"/proc/{ROOT}/environ")
link(961, 25, f"/proc/{ROOT}/cmdline")
link(500, 3, f"/proc/{ROOT}/maps")
link(700, 0, "/dev/null")

loader = importlib.machinery.SourceFileLoader("dingo_pileup_holder_evidence", TOOL)
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
os.environ["DINGO_FAKE_PROC"] = PROC
os.environ["DINGO_HOME"] = os.path.join(BASE, "home")
loader.exec_module(mod)
mod.PROC_ROOT = PROC

inner = mod.evidence_inner([ROOT, Q], 300)
forbidden = [f"{PROC}/{ROOT}/{x}" for x in ("maps", "smaps", "smaps_rollup", "map_files", "cmdline", "environ", "mem", "numa_maps")]
check("the root's maps / smaps / map_files / cmdline / environ / mem are never named as a path to read",
      not any(x in inner for x in forbidden), [x for x in forbidden if x in inner])
check("status of the root only from /proc/<root>/status; no status read of the queued one",
      f"{PROC}/{ROOT}/status" in inner and f"{PROC}/{Q}/status" not in inner, inner)

out = subprocess.run(["sh", "-c", inner], capture_output=True, text=True, timeout=60).stdout
secs, cur = {}, None
for line in out.splitlines():
    if line.startswith("=== "):
        cur = line[4:].strip()
        secs[cur] = []
    elif cur:
        secs[cur].append(line)
txt = {k: "\n".join(v) for k, v in secs.items()}
check("sections: stack/wchan of both, status/threads/openers of the root only, tasks, dmesg",
      set(secs) == {f"stack {ROOT}", f"wchan {ROOT}", f"stack {Q}", f"wchan {Q}", f"status {ROOT}", f"threads {ROOT}",
                    "tasks", f"openers {ROOT}", "dmesg"}, sorted(secs))
check("status keeps Threads and both context-switch counters, not Name / Tgid",
      "Threads:\t1" in txt.get(f"status {ROOT}", "") and "voluntary_ctxt_switches:\t2" in txt[f"status {ROOT}"]
      and "nonvoluntary_ctxt_switches" in txt[f"status {ROOT}"] and "Tgid" not in txt[f"status {ROOT}"], txt.get(f"status {ROOT}"))
check("threads lists every thread of the root with its state and stack",
      f"/{ROOT}/task/{ROOT} D" in txt.get(f"threads {ROOT}", "") and "__vma_start_write" in txt[f"threads {ROOT}"],
      txt.get(f"threads {ROOT}"))
t = txt.get("tasks", "")
check("tasks: the maps reader (lock_next_vma / seq_read), the dentry waiter and the root are kept; an idle task is not",
      "/500/task/501 reader S" in t and "/600/task/600 git D" in t and f"/{ROOT}/task/{ROOT} python3 D" in t
      and "idle" not in t, t)
o = txt.get(f"openers {ROOT}", "")
check("openers: the maps reader is listed by fd; environ / cmdline readers are counted (2), not listed",
      f"/500/fd/3 -> /proc/{ROOT}/maps" in o and "environ/cmdline readers: 2" in o and "/fd/4" not in o and "/dev/null" not in o, o)

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
