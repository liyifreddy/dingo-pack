#!/usr/bin/env python3
"""What a queued job prints, and what who / watch status show: place in line, who holds the slot, an
estimate only from comparable earlier runs. Stand-in jobs in state directories of their own.
  python3 selftest_queue_notes.py [path/to/bin/dingo-pack]
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-queue-")
PROCS, res = [], []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print("PASS" if ok else "FAIL", name, "" if ok else f"  [{detail}]", flush=True)


class Home:
    """One state directory, one job script that runs until its flag file exists."""

    def __init__(self, name, **env):
        self.d = os.path.join(BASE, name)
        os.makedirs(self.d)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_")}
        self.env.update(DINGO_HOME=self.p("state"), DINGO_CONFIG=self.p("config.json"), DINGO_CPU_SLOTS="16",
                        DINGO_CLAUDE_HOME=self.p("claude"), DINGO_SCOPE_TAG=os.path.basename(BASE),
                        DINGO_RESERVE="1M", DINGO_SAMPLE_S="0.1", DINGO_MEM_POLL_S="0.1", DINGO_QUEUE_NOTE_S="0.5")
        self.env.update(env)
        with open(self.p("job.py"), "w") as f:
            f.write("import os, sys, time\n"
                    "open(sys.argv[1] + '.began', 'w').write(str(time.time()))\n"
                    "while not os.path.exists(sys.argv[1]): time.sleep(0.05)\n")

    def p(self, name):
        return os.path.join(self.d, name)

    def start(self, name, *opts, lane="--io", cmd=None):
        err = open(self.p(name + ".err"), "w")
        p = subprocess.Popen([sys.executable, TOOL, "run", lane, "--mem", "64M", "--session", name, *opts, "--",
                              *(cmd or [sys.executable, "job.py", self.p(name + ".go")])], env=self.env, cwd=self.d, stderr=err)
        err.close()
        PROCS.append(p)
        return p

    def go(self, *names):
        for n in names:
            open(self.p(n + ".go"), "w").close()

    def notes(self, name):
        with open(self.p(name + ".err")) as f:
            return [x.rstrip("\n") for x in f if x.startswith("dingo-pack: ")]

    def tool(self, *a):
        return subprocess.run([sys.executable, TOOL, *a], env=self.env, cwd=self.d, capture_output=True, text=True).stdout

    def began(self, name):
        return os.path.exists(self.p(name + ".go.began"))


def until(f, secs=20):
    end = time.time() + secs
    while time.time() < end:
        v = f()
        if v:
            return v
        time.sleep(0.05)
    return f()


def finish(h, *ps):
    h.go("A", "B", "C")
    return [p.wait(30) for p in ps]


def main():
    # 1. A holds the one io slot, B then C queue
    h = Home("basic")
    a = h.start("A")
    until(lambda: h.began("A"))
    b = h.start("B")
    until(lambda: h.notes("B"))
    c = h.start("C")
    until(lambda: len(h.notes("C")) >= 3 and len(h.notes("B")) >= 2)
    nb, nc = h.notes("B"), h.notes("C")
    check("1a the job that got its slot at once says nothing", h.notes("A") == [], h.notes("A"))
    check("1b first in line: #1, nobody ahead", nb and "io queue: #1 in line, 0 waiting ahead" in nb[0], nb)
    check("1c second in line (blocked behind the queue lock) speaks too, and again", len(nc) >= 3
          and all("io queue: #2 in line, 1 waiting ahead" in x for x in nc), nc)
    check("1d the line names the holder, its command, since when and for how long",
          nc and re.search(r"running: \[io:0\] A: \S*python\S* job\.py .*\(since \d\d:\d\d, \d+ s;", nc[0]), nc[:1])
    check("1e no earlier runs: it says it cannot estimate", nc and nc[0].endswith("slot in: cannot estimate"), nc[:1])
    who, js, ws, ov = h.tool("who"), json.loads(h.tool("who", "--json")), h.tool("watch", "status"), h.tool()
    check("1f who: holder with its start, queue per lane in order", "1 / 1 io (2 waiting)" in who
          and re.search(r"\[io:0\] A .* since \d\d-\d\d \d\d:\d\d", who)
          and re.search(r"queue #1 \[io\] B .*\n  queue #2 \[io\] C ", who), who)
    check("1g who --json: waiting per lane, position", js["lanes"]["io"]["waiting"] == 2 and js["lanes"]["heavy"]["waiting"] == 0
          and [(w["session"], w["position"]) for w in js["waiting"]] == [("B", 1), ("C", 2)], js["waiting"])
    check("1h watch status and the overview show them as well", "io slots: 1 / 1 held, 2 waiting" in ws and "[io:0] A" in ws
          and "queue #2 [io] C" in ov, (ws, ov))
    h.go("A")
    until(lambda: h.began("B"))
    check("1i A ends: B takes over, C still waits", h.began("B") and not h.began("C"))
    moved = until(lambda: [x for x in h.notes("C") if "#1 in line" in x and "[io:0] B" in x])
    check("1j C now reads #1 behind B", moved, h.notes("C")[-2:])
    h.go("B")
    until(lambda: h.began("C"))
    n = len(h.notes("C"))
    time.sleep(1.2)
    check("1k C runs and the notes stop", h.began("C") and len(h.notes("C")) == n, h.notes("C")[-2:])
    check("1l all three exit 0", finish(h, a, b, c) == [0, 0, 0])

    # 2. estimates, from the log of case 1 with other durations
    with open(h.p("state/log.jsonl")) as f:
        recs = [json.loads(x) for x in f]
    check("2a the log carries what is needed to compare runs", all(r.get("same") and r.get("kind") for r in recs)
          and len({r["kind"] for r in recs}) == 1 and len({r["same"] for r in recs}) == 3, recs)
    for case, walls, rc, want in (("near", (290, 300, 310), 0, ("usually ~5 min, 3 runs", "about 5 min", "about 10 min")),
                                  ("apart", (5, 300, 900), 0, ("no comparable earlier runs", "cannot estimate", "cannot estimate")),
                                  ("failed", (300, 300, 300), 1, ("no comparable earlier runs", "cannot estimate", "cannot estimate")),
                                  ("over", (0.01, 0.01, 0.01), 0, ("already longer", "cannot estimate", "cannot estimate"))):
        e = Home(case)
        # job.py is another file here: the keys must come from this directory
        keys = MOD.cmd_keys([sys.executable, "job.py", "x"], e.d)
        os.makedirs(e.p("state"))
        with open(e.p("state/log.jsonl"), "w") as f:
            for w in walls:
                f.write(json.dumps({"op": "run", "rc": rc, "wall_s": w, "kind": keys["kind"], "same": "other"}) + "\n")
        ps = [e.start("A")]
        until(lambda: e.began("A"))
        ps.append(e.start("B"))
        until(lambda: e.notes("B"))
        ps.append(e.start("C"))
        until(lambda: e.notes("C"))
        x, y = e.notes("B")[0], e.notes("C")[0]
        check(f"2b {case}: {want[0]}; B {want[1]}, C {want[2]}", want[0] in x and x.endswith("slot in: " + want[1])
              and y.endswith("slot in: " + want[2]), (x, y))
        if case == "near":
            check("2c who carries the same estimates", re.search(r"queue #1 .*slot in: about 5 min.*\n.*slot in: about 10 min",
                                                                 e.tool("who")), e.tool("who"))
            job = [r["job_pid"] for r in json.loads(e.tool("who", "--json"))["holders"]][0]
            os.kill(job, signal.SIGSTOP)
            try:
                got = until(lambda: [x for x in e.notes("B") if "; paused)" in x and x.endswith("cannot estimate")])
                check("2d a paused holder: no estimate", got, e.notes("B")[-1:])
            finally:
                os.kill(job, signal.SIGCONT)
        check(f"2e {case}: all exit 0", finish(e, *ps) == [0, 0, 0])

    # 3. which runs count as the same kind
    k = MOD.cmd_keys
    kind = lambda cmd, cwd="/w": k(cmd, cwd).get("kind")       # noqa: E731
    check("3a same script, other arguments or options: same kind", kind(["python3", "a.py", "1"]) == kind(["python3", "-I", "/w/a.py"])
          == kind(["python3", "-W", "ignore", "a.py"]) and kind(["bash", "-e", "a.sh"]) == kind(["bash", "a.sh", "x"]))
    check("3b the same relative name in another directory is another script", kind(["python3", "a.py"]) != kind(["python3", "a.py"], "/v"))
    check("3c modules", kind(["python3", "-m", "pytest", "x"]) == kind(["python3", "-m", "pytest"]) != kind(["python3", "-m", "pip"]))
    check("3d inline code, plain programs, a bare interpreter: no kind", not any(kind(c) for c in (
        ["python3", "-c", "x"], ["bash", "-lc", "x"], ["node", "-e", "x"], ["find", "/a"], ["python3"], ["python3", "-"])))
    check("3e one run of the very same command is enough, one of the same script is not",
          MOD.usual_time({"same": "s", "kind": "k"}, {"s": [9.0]}) == (9.0, 1)
          and MOD.usual_time({"same": "s", "kind": "k"}, {"k": [9.0]}) is None)

    # 4. --timeout still fires on time while the notes thread runs; 0 = only the opening line; no secrets
    h = Home("timeout", DINGO_QUEUE_NOTE_S="0")
    a = h.start("A", cmd=["env", "API_TOKEN=abc123", sys.executable, "job.py", h.p("A.go")])
    until(lambda: h.began("A"))
    b = h.start("B")
    until(lambda: h.notes("B"))
    t0 = time.time()
    c = h.start("C", "--timeout", "2s")
    rc = c.wait(30)
    check("4a --timeout behind the queue lock: exit 75 on time", rc == 75 and 1.5 < time.time() - t0 < 10, (rc, time.time() - t0))
    check("4b interval 0: one opening line, then the give-up line", len(h.notes("C")) == 2 and len(h.notes("B")) == 1, h.notes("C"))
    check("4c a token in the holder's command is not shown", "abc123" not in h.notes("B")[0] and "***" in h.notes("B")[0], h.notes("B"))
    check("4d the one that gave up has left the queue", "queue #2" not in h.tool("who"))
    b.send_signal(signal.SIGINT)
    check("4e ^C while queued: exit 130", b.wait(30) == 130)
    h.go("A")
    a.wait(30)

    # 5. a job that has its slot and waits for memory names who is running
    h = Home("memory")
    with open(h.p("meminfo"), "w") as f:
        f.write("MemTotal: 1000000 kB\nMemAvailable: 100000 kB\n")
    h.env["DINGO_FAKE_MEMINFO"] = h.p("meminfo")
    a = h.start("A", lane="--heavy")
    until(lambda: h.began("A"))
    b = h.start("B", "--mem", "500M", lane="--heavy")
    until(lambda: len(h.notes("B")) >= 2)
    nb, who = h.notes("B"), h.tool("who")
    check("5a waiting for memory: why, who runs, again after the interval", len(nb) >= 2 and "waiting for memory: available" in nb[0]
          and "running: [heavy:0] A:" in nb[0] and nb[0].endswith("cannot estimate"), nb)
    check("5b who: it has no place in the slot queue", "memory [heavy] B" in who and "queue #" not in who, who)
    with open(h.p("meminfo"), "w") as f:
        f.write("MemTotal: 1000000 kB\nMemAvailable: 900000 kB\n")
    until(lambda: h.began("B"))
    check("5c memory is back: it runs", h.began("B") and finish(h, a, b) == [0, 0])

    # a holder that was just admitted has no job process yet; a damaged record must not stop the one that waits
    check("5d holder still starting: shown, no estimate", "; starting)" in MOD.slot_holder_text(0, {"lane": "heavy", "op": "starting",
          "session": "S", "cmd": "x", "since": time.time()}, {}))
    real, MOD.holders = MOD.holders, lambda lane=None: [(0, {"lane": "heavy", "since": "yesterday", "job_pid": 1})]
    try:
        check("5e a damaged record: the note still comes out", "running: ? (" in MOD.memory_note("why", time.time()))
    finally:
        MOD.holders = real

    # 6. bad settings fall back to 60 s
    check("6 queue_note_s: config, junk, negative", MOD.queue_note_s({"queue_note_s": 5}) == 5.0
          and MOD.queue_note_s({"queue_note_s": "soon"}) == MOD.queue_note_s({"queue_note_s": -1}) == MOD.queue_note_s({}) == 60.0)


if __name__ == "__main__":
    for key in [x for x in os.environ if x.startswith("DINGO_")]:
        del os.environ[key]
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("dingo_pack_tool", TOOL)
    MOD = importlib.util.module_from_spec(importlib.util.spec_from_loader("dingo_pack_tool", loader))
    loader.exec_module(MOD)
    try:
        main()
    finally:
        for p in PROCS:
            if p.poll() is None:
                p.terminate()
                p.wait(30)
        shutil.rmtree(BASE, ignore_errors=True)
    print(f"{sum(res)}/{len(res)} passed")
    sys.exit(0 if res and all(res) else 1)
