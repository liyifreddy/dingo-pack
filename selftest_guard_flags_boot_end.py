#!/usr/bin/env python3
"""A bare 'watch guard' does not sit in the foreground; the previous-boot event says how
that boot ended (kernel crash / normal shutdown / unknown).

12-16 09:09: an agent ran 'dingo-pack watch guard' with no flags and it held the terminal until its
600 s timeout. 12-16 10:36: WSL went down with 'kernel BUG at fs/namei.c:844'; the next boot's
previous-boot event did not say so.
Each case in its own state directory (DINGO_HOME), never the machine's own watch or cron.
  python3 selftest_guard_flags_boot_end.py [path/to/bin/dingo-pack]
"""
import json, os, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "dingo-pack"))
BASE = tempfile.mkdtemp(prefix="dingo-guard-flags-boot-end-")
PY = sys.executable
SCOPE = f"guard-flags-boot-end-{os.getpid()}"
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"  [{str(detail)[:900]}]", flush=True)


def env_for(home, **kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("DINGO_") and k not in ("CLAUDE_PID", "CLAUDECODE")}
    e.update(DINGO_HOME=home, DINGO_CONFIG=os.path.join(home, "config.json"),
             DINGO_CLAUDE_HOME=os.path.join(home, "claude"), DINGO_SCOPE_TAG=SCOPE,
             DINGO_FAKE_MOUNTS=os.path.join(BASE, "nomounts"))
    e.update({k: str(v) for k, v in kw.items()})
    return e


def run(env, *args, timeout=60):
    return subprocess.run([PY, TOOL] + list(args), env=env, capture_output=True, text=True, timeout=timeout, cwd=BASE)


def home(name):
    h = os.path.join(BASE, name)
    os.makedirs(os.path.join(h, "watch"), exist_ok=True)
    return h


def wfile(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


open(os.path.join(BASE, "nomounts"), "w").close()
now = time.time()

# ------------------------------------------------------------ guard flags
h = home("bare")
e = env_for(h)
t0 = time.time()
try:
    r = run(e, "watch", "guard", timeout=20)
    dt = time.time() - t0
    check("bare 'watch guard' exits within seconds, non-zero, and names --once / status / --loop",
          dt < 10 and r.returncode != 0 and "--once" in r.stderr and "watch status" in r.stderr and "--loop" in r.stderr,
          (dt, r.returncode, r.stderr))
except subprocess.TimeoutExpired as x:
    check("bare 'watch guard' exits within seconds", False, x)
r = run(e, "watch", "guard", "--every", "60", timeout=20)
check("'watch guard --every 60' without --once / --loop exits the same way", r.returncode == 2, (r.returncode, r.stderr))
check("bare guard starts nothing: no guard.json", not os.path.exists(os.path.join(h, "watch", "guard.json")))
h = home("once")
e = env_for(h)
r = run(e, "watch", "guard", "--once", "--every", "60", timeout=120)
g = json.load(open(os.path.join(h, "watch", "guard.json")))
check("'watch guard --once' still checks once and writes guard.json", r.returncode in (0, 1) and g.get("every") == 60, (r.returncode, r.stderr, g))
run(e, "watch", "stop", timeout=30)
h = home("loop")
e = env_for(h)
p = subprocess.Popen([PY, TOOL, "watch", "guard", "--loop", "--every", "30"], env=e, cwd=BASE,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
try:
    gf = os.path.join(h, "watch", "guard.json")
    end = time.time() + 60
    while time.time() < end and not os.path.exists(gf):
        time.sleep(0.3)
    time.sleep(1)
    check("'watch guard --loop' keeps running in the foreground", p.poll() is None and os.path.exists(gf), p.poll())
    p.send_signal(signal.SIGTERM)
    rc = p.wait(timeout=30)
    check("'watch guard --loop' stops on SIGTERM and records it", "SIGTERM" in (json.load(open(gf)).get("exited") or ""), rc)
finally:
    if p.poll() is None:
        p.kill()
    run(e, "watch", "stop", timeout=30)

# ------------------------------------------------------------ how the previous boot ended
JOURNALS = {
    "crash": [f"{now - 3600 - 40:.6f} host CRON[60185]: (user) CMD (dingo-pack watch guard --once)",
              f"{now - 3600 - 2:.6f} host kernel: ------------[ cut here ]------------",
              f"{now - 3600:.6f} host kernel: kernel BUG at fs/namei.c:844!",
              f"{now - 3600 + 0.1:.6f} host kernel: Oops: invalid opcode: 0000 [#1] SMP NOPTI"],
    "shutdown": [f"{now - 3600 - 5:.6f} host systemd[1]: Stopped target Multi-User System.",
                 f"{now - 3600 - 1:.6f} host systemd[1]: Reached target System Power Off.",
                 f"{now - 3600:.6f} host systemd-journald[80]: Journal stopped"],
    "oops_then_shutdown": [f"{now - 3600 - 300:.6f} host kernel: watchdog: BUG: soft lockup - CPU#3 stuck for 23s! [python3:4242]",
                           f"{now - 3600 - 299:.6f} host kernel: Oops: general protection fault, probably for non-canonical address",
                           f"{now - 3600 - 5:.6f} host systemd[1]: Stopped target Multi-User System.",
                           f"{now - 3600:.6f} host systemd-journald[80]: Journal stopped"],
    "shutdown_then_crash": [f"{now - 3600 - 60:.6f} host systemd[1]: Stopped target Multi-User System.",
                            f"{now - 3600:.6f} host kernel: Kernel panic - not syncing: Fatal exception"],
    "quiet": [f"{now - 3600:.6f} host CRON[1]: (user) CMD (true)"],
}
dumps = wfile(os.path.join(BASE, "wslcrash", "wsl-crash-%d-174439-_usr_bin_python3-11.dmp" % int(now - 3600 + 20)), "")
kp = wfile(os.path.join(BASE, "wslcrash", "kernel-panic-%d-{1b296abf-2c8f-4d66-8e7d-0d9cd633f277}.txt" % int(now - 3600)), "")
wfile(os.path.join(BASE, "wslcrash", "wsl-crash-%d-1-_old-11.dmp" % int(now - 86400)), "")
wfile(os.path.join(BASE, "wslcrash", "kernel-panic-%d-{00000000-0000-0000-0000-000000000000}.txt" % int(now - 86400)), "")
bidf = wfile(os.path.join(BASE, "bootid"), "new-boot-id\n")
for case in ("crash", "shutdown", "oops_then_shutdown", "shutdown_then_crash", "quiet", "unreadable"):
    h = home("boot-" + case)
    with open(os.path.join(h, "boot.json"), "w") as f:
        json.dump({"boot_id": "old-boot-id", "since": now - 7200, "last_scan": now - 3610, "last_round": "ok"}, f)
    jf = os.path.join(BASE, f"journal-{case}") if case != "unreadable" else os.path.join(BASE, "no-such-journal")
    if case in JOURNALS:
        wfile(jf, "\n".join(JOURNALS[case]) + "\n")
    e = env_for(h, DINGO_FAKE_BOOT_ID_FILE=bidf, DINGO_FAKE_PREV_JOURNAL=jf, DINGO_FAKE_WSL="1",
                DINGO_WSL_CRASH_DIRS=os.path.join(BASE, "wslcrash"))
    run(e, "watch", "--once", "--interval", "0.1", timeout=120)
    b = json.load(open(os.path.join(h, "boot.json")))
    end = (b.get("previous") or {}).get("end") or {}
    ev = []
    try:
        ev = [x for x in (json.load(open(os.path.join(h, "watch", "status.json"))).get("events") or []) if x.get("kind") == "previous-boot"]
    except (OSError, ValueError):
        pass
    who = run(e, "who").stdout
    st = run(e, "watch", "status").stdout
    boot_who = next((x for x in who.splitlines() if x.startswith("BOOT")), "")
    boot_st = next((x for x in st.splitlines() if x.startswith("BOOT")), "")
    if case == "crash":
        check("crash: previous boot ended with a kernel crash, the BUG line and both dump names (wsl-crash .dmp, kernel-panic .txt) recorded, not day-old ones",
              end.get("end") == "kernel-crash" and any("kernel BUG at fs/namei.c:844" in x for x in end.get("lines") or [])
              and end.get("dumps") == sorted([os.path.basename(dumps), os.path.basename(kp)]), end)
        check("crash: who and watch status show it on a BOOT line",
              "kernel crash" in boot_who and "fs/namei.c:844" in boot_who and "kernel crash" in boot_st, (boot_who, boot_st, who[-500:]))
        check("crash: the previous-boot event carries end = kernel-crash", ev and ev[-1].get("end") == "kernel-crash", ev)
    elif case == "shutdown":
        check("shutdown: recorded as a normal shutdown, no dumps looked up",
              end.get("end") == "shutdown" and not end.get("dumps") and "normal shutdown" in boot_who, (end, boot_who))
    elif case == "oops_then_shutdown":
        check("a non-fatal Oops / soft lockup, then a normal shutdown: a shutdown, the earlier error named",
              end.get("end") == "shutdown" and "normal shutdown" in boot_who and "kernel error before it" in boot_who
              and not end.get("dumps"), (end, boot_who))
    elif case == "shutdown_then_crash":
        check("shutdown lines, then a Kernel panic last: a kernel crash",
              end.get("end") == "kernel-crash" and "Kernel panic" in " ".join(end.get("lines") or []), end)
    elif case == "quiet":
        check("no crash / shutdown lines: unknown, not guessed", end.get("end") == "unknown" and "unknown" in boot_who, (end, boot_who))
    else:
        check("journal unreadable: unknown (could not be read)", end.get("end") == "unknown" and "could not be read" in boot_who, (end, boot_who))

print(f"{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
