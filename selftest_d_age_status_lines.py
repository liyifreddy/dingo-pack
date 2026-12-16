#!/usr/bin/env python3
"""Two small fixes found in use.

  - Seconds in D after a watch restart: a process already in D at the watch's first scan is shown as
    "at least N s" with its age (stat field 22 + boot time), not as a fresh "N s".
  - Status lines: the default reads '- Status: done', '[Status 14:05] running · x' as well as
    'Status: running'; examples/status-words-zh.json reads both its bracket form and the plain
    'label: word' form, with or without a leading '- ', and the later one in the log wins.
  python3 selftest_d_age_status_lines.py [path/to/bin/dingo-pack]
"""
import json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
ZH = os.path.join(HERE, "examples", "status-words-zh.json")
BASE = tempfile.mkdtemp(prefix="dingo-d-age-status-lines-")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:700]}]", flush=True)


PROC = os.path.join(BASE, "proc")


def fake_pid(pid, state, comm, start_ticks):
    d = os.path.join(PROC, str(pid))
    os.makedirs(os.path.join(d, "fd"), exist_ok=True)
    f = [state, "1", str(pid), str(pid)] + ["0"] * 15 + [str(start_ticks), "0", "100"] + ["0"] * 20
    with open(os.path.join(d, "stat"), "w") as fh:
        fh.write(f"{pid} ({comm}) " + " ".join(f) + "\n")
    for n, v in (("wchan", "rwsem_down_write_slowpath"), ("syscall", "0 0 0"),
                 ("environ", "DINGO_SCOPE_TAG=d-age-status-lines\0"), ("cmdline", comm + "\0"), ("status", "")):
        with open(os.path.join(d, n), "w") as fh:
            fh.write(v)


os.makedirs(os.path.join(PROC, "self"))
fake_pid(5101, "D", "old-ps", 1000)            # 10 s after boot; boot is 1.5 h ago
home = os.path.join(BASE, "dh")    # the fake /proc holds only these pids: no scope tag needed (as selftest_d091)
os.makedirs(home)
env = dict(os.environ, DINGO_HOME=home, DINGO_FAKE_PROC=PROC, DINGO_PROC_TIMEOUT="0.5",
           DINGO_SCOPE_TAG="", DINGO_CONFIG=os.path.join(BASE, "none.json"),
           DINGO_FAKE_BTIME=str(time.time() - 5400))
for k in ("DINGO_SESSION", "DINGO_CLI_CHILD"):
    env.pop(k, None)

LOAD = ("import importlib.util, json, os, sys, time\n"
        "from importlib.machinery import SourceFileLoader\n"
        "ld = SourceFileLoader('dp', sys.argv[1]); spec = importlib.util.spec_from_loader('dp', ld)\n"
        "m = importlib.util.module_from_spec(spec); ld.exec_module(m)\n")
probe = os.path.join(BASE, "probe_d.py")
with open(probe, "w") as fh:
    fh.write(LOAD + r'''
wc = m.watch_config(); wc["stall_every"] = 0
w = m.Watcher(wc, dry_run=True)
w.step()
open(sys.argv[2], "w").write("go")
while os.path.exists(sys.argv[2]):
    time.sleep(0.1)
time.sleep(1.2)
w.step()
st = json.load(open(os.path.join(m.watch_dir(), "status.json")))
b = {x["pid"]: x for x in st.get("blocked") or []}
print("RESULT", json.dumps({"b": {k: {"floor": v.get("floor"), "age": v.get("age"), "secs": v.get("secs")}
                                  for k, v in b.items()},
                            "txt": {k: m.d_secs_text(v) for k, v in b.items()}}), flush=True)
''')
flag = os.path.join(BASE, "flag")
p = subprocess.Popen([sys.executable, probe, TOOL, flag], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                     text=True)
for _ in range(300):
    if os.path.exists(flag):
        break
    time.sleep(0.1)
fake_pid(5102, "D", "new-ps", int((5400 - 2) * 100))   # went into D after the watch had started
os.remove(flag)
out, err = p.communicate(timeout=60)
try:
    r = json.loads(out.split("RESULT", 1)[1])
except (IndexError, ValueError):
    r = {"b": {}, "txt": {}}
old, new = r["b"].get("5101") or {}, r["b"].get("5102") or {}
check("D seconds: a process already in D at the watch's first scan is a floor, with its age from stat field 22 "
      "(boot 1.5 h ago, started 10 s after boot)",
      old.get("floor") is True and 5300 <= (old.get("age") or 0) <= 5500
      and (r["txt"].get("5101") or "").startswith("at least ") and "s old" in r["txt"].get("5101", ""),
      (r, err[-400:]))
check("D seconds: one that went into D after the watch started is counted as before (no floor)",
      new.get("floor") is False and r["txt"].get("5102") == f"{new.get('secs')} s", (r, err[-300:]))

# ---------------------------------------------------------------- status lines
probe2 = os.path.join(BASE, "probe_s.py")
with open(probe2, "w") as fh:
    fh.write(LOAD + r'''
base = sys.argv[2]; zh = json.load(open(sys.argv[3], encoding="utf-8"))
os.makedirs(os.path.join(base, "log"), exist_ok=True)
en = {"Status: running - a": "running", "- Status: done - b": "done", "[Status 14:05] running · c": "running",
      "- [Status 11-24 09:30] waiting · d": "waiting", "**Status:** blocked": "blocked", "Status 14:05: closed": "closed"}
en_got = {l: (bool(__import__("re").search(m.DEFAULT_STATUS_REGEX, l)) and m.status_word(l)) for l in en}
zw = zh["watch"]["status_word_regex"]; zr = zh["projects"]["/path/to/your/project"]["status_regex"]
zl = {"【状态 柏林 23:5x】跑着 · a": "跑着",
      "状态：已交接 · b": "已交接",
      "- 状态: 已交 · c": "已交",
      "- 【状态 10:44】等人 · d": "等人"}
zh_got = {l: (bool(__import__("re").search(zr, l)) and m.status_word(l, zw)) for l in zl}
# the 11-25 case: the bracket line with running, then a plain handover line at the end
with open(os.path.join(base, "log", "2000-01-02_s1.md"), "w", encoding="utf-8") as f:
    f.write("# s1\n\n## 1\n- x\n【状态 柏林 00:03】跑着 · a\n\n## 2\n"
            "状态：已交接 · handed over\n")
pc = {"log_glob": "log/*_{name}.md", "status_regex": zr}
_, line = m.status_line(base, "s1", pc)
t = time.time()
wc = m.watch_config({"watch": zh["watch"]}, 32 << 30)
stalled = m.stalled_sessions({"sessions": {"s1": {"alive": True, "name": "s1", "status_line": line,
                                                  "status_changed_at": t - 11 * 3600}}}, wc, t)
src = open(sys.argv[1], encoding="utf-8").read()
print("RESULT", json.dumps({"en": [en_got, en], "zh": [zh_got, zl], "line": line, "stalled": len(stalled),
                            "nozh": "状态" not in m.DEFAULT_STATUS_REGEX + m.DEFAULT_STATUS_WORD_REGEX
                                    and "跑着" not in str(m.DEFAULT_STALL_WORDS)}, ensure_ascii=False))
''')
r2 = subprocess.run([sys.executable, probe2, TOOL, os.path.join(BASE, "proj"), ZH], env=env, capture_output=True,
                    text=True, timeout=60)
try:
    s = json.loads(r2.stdout.split("RESULT", 1)[1])
except (IndexError, ValueError):
    s = {"en": [{}, {"?": 1}], "zh": [{}, {"?": 1}], "line": None, "stalled": None, "nozh": False}
check("status lines (default): 'Status: x', '- Status: x', '[Status HH:MM] x · …', '**Status:** x' all read",
      s["en"][0] == s["en"][1], (s["en"], r2.stderr[-300:]))
check("status lines (zh example): bracket and plain 'label: word' forms, with or without a time or a leading '- '",
      s["zh"][0] == s["zh"][1], s["zh"])
check("status lines: a plain handover line after an older bracket 'running' line is the current one, "
      "and the session is not reported as stalled", (s["line"] or "").startswith("状态：")
      and s["stalled"] == 0, (s["line"], s["stalled"]))
check("status lines: code defaults carry no Chinese words (those live in the example / local config)", s["nozh"])
print(f"{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
