#!/usr/bin/env python3
import json, os, subprocess, sys
import tempfile as _tf
BASE = os.environ.get("DINGO_TEST_BASE") or _tf.mkdtemp(prefix="dingo-selftest-")
H = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks/hint.py"))
cases = [  # (command, expected: deny / hint / silent)
 ("python run_all.py", "deny"),
 ("cd /mnt/g/Projects/robot/work && python3 scripts/run_all.py --all", "deny"),
 ("python3 tools/记录.py --x", "silent"),
 ("ls -la; git status --short -- a.md", "silent"),
 ("pytest -q tests/", "deny"),
 ("python -m pytest -x", "deny"),
 ("timeout 600 python3 train.py", "deny"),
 ("nohup python3 eval_policy.py > log 2>&1 &", "deny"),
 ("bash -c 'cd x && python run_all.py'", "deny"),
 ("uv run pytest", "deny"),
 ("conda run -n robo python export_onnx.py", "deny"),
 ("./run_all.sh", "deny"),
 ("bash scripts/regress.sh", "deny"),
 ("mineru -p a.pdf -o out", "deny"),
 ("dingo-pack run --heavy --mem 4G -- python run_all.py", "silent"),
 ("dingo-pack run --heavy --mem 4G -- bash -c 'cd x && python run_all.py'", "silent"),
 ("dingo-pack who; python run_all.py", "deny"),
 ("python3 ~/.local/bin/dingo-pack run --heavy -- pytest", "silent"),
 ("echo 'python run_all.py'", "silent"),
 ("cp -r /mnt/g/Projects/big ~/x", "deny"),
 ("cp /mnt/g/data/a.md ~/a.md", "hint"),
 ("grep -rn foo /mnt/g", "deny"),
 ("grep -n foo /mnt/g/data/notes/AGENTS.md", "silent"),
 ("tar -cf /mnt/g/x.tar ~/data", "deny"),
 ("dingo-pack run --io -- tar -cf /mnt/g/x.tar ~/data", "silent"),
 ("find /mnt/g/data -maxdepth 1 -name '*.md'", "hint"),
 ("make -j8", "deny"),
]
bad = 0
for enforce in ("1", "0"):
    env = dict(os.environ, DINGO_ENFORCE=enforce, DINGO_HOME=os.path.join(BASE, "dh"))
    for cmd, want in cases:
        r = subprocess.run([sys.executable, H], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                           capture_output=True, text=True, env=env)
        o = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
        got = "deny" if o.get("permissionDecision") == "deny" else "hint" if o.get("additionalContext") else "silent"
        exp = want if enforce == "1" else ("hint" if want == "deny" else want)
        ok = got == exp and r.returncode == 0
        bad += not ok
        print(("PASS" if ok else "FAIL"), f"enforce={enforce}", f"want={exp:<6} got={got:<6}", cmd)
    # Agent tool never denied
# a fake 9p mount (DINGO_FAKE_MOUNTS) so the scan-size and cd rules do not depend on this machine.
#   net/one.md (a file), net/small/ (5 files), net/big/ (40 dirs x 20 files = 840 entries)
NET = os.path.join(BASE, "net")
os.makedirs(os.path.join(NET, "small"), exist_ok=True)
for i in range(5):
    open(os.path.join(NET, "small", f"f{i}.md"), "w").close()
for d in range(40):
    os.makedirs(os.path.join(NET, "big", f"d{d}"), exist_ok=True)
    for i in range(20):
        open(os.path.join(NET, "big", f"d{d}", f"f{i}"), "w").close()
open(os.path.join(NET, "one.md"), "w").write("foo\n")
LOCAL = os.path.join(BASE, "local")
os.makedirs(LOCAL, exist_ok=True)
mounts = os.path.join(BASE, "mounts")
open(mounts, "w").write(f"C:\\ {NET} 9p rw 0 0\n")
cases13 = [  # (command, expected with enforcement, cwd)
 (f"rg -n foo {NET}/one.md", "silent", LOCAL),                         # E1 rg on one file: allowed (was deny)
 (f"rg --files {NET}/small", "silent", LOCAL),                         # E2 rg on a small directory: allowed (was deny)
 (f"rg -n foo {NET}/big", "deny", LOCAL),                              # E3 rg over a big tree: still refused
 (f"rg -n -e foo -g '*.md' {NET}/small {NET}/one.md", "silent", LOCAL),  # E4 -e / -g values are not paths
 (f"rg foo", "deny", os.path.join(NET, "big")),                        # E5 rg with no path = cwd, a big tree
 (f"rg --max-depth 1 foo {NET}/big", "silent", LOCAL),                 # E6 one level only
 (f"grep -rn foo {NET}/one.md", "silent", LOCAL),                      # E7 grep -r on one file (was deny)
 (f"grep -rn foo {NET}/small", "silent", LOCAL),                       # E8 grep -r on a small directory (was deny)
 (f"grep -rn foo {NET}/big", "deny", LOCAL),                           # E9 grep -r over a big tree: still refused
 ("bash -lc 'python3 train.py'", "deny", LOCAL),                       # E10 -c inside an option cluster (was allowed)
 ("bash -euxc 'make -j8'", "deny", LOCAL),                             # E11 (was allowed)
 ("sh -c 'pytest -q'", "deny", LOCAL),                                 # E12
 ("bash -o pipefail -c 'python run_all.py | tee log'", "deny", LOCAL), # E13
 ("env -u X bash -lc 'pytest'", "deny", LOCAL),                        # E14 env + bash -lc (was allowed)
 ("env -i PATH=/usr/bin python3 train.py", "deny", LOCAL),             # E15
 ("command python3 run_all.py", "deny", LOCAL),                        # E16 (was allowed)
 ("bash -lc 'ls -la'", "silent", LOCAL),                               # E17 a light -c string stays allowed
 ("dingo-pack run --heavy --mem 1G -- bash -lc 'pytest'", "silent", LOCAL),  # E18 already wrapped
 (f"cd {LOCAL} && cp -a big2 copy", "silent", os.path.join(NET, "big")),  # E19 cd to local disk first (was deny)
 (f"cd {LOCAL} && cp -a {NET}/big copy", "deny", NET),                 # E20 ... but an absolute /mnt source still counts
 (f"(cd {LOCAL}) && cp -a big copy", "deny", NET),                     # E21 a subshell's cd does not leak
 (f"bash -c 'cd {LOCAL} && cp -a x y'", "silent", NET),                # E22 cd inside bash -c
 ('x="$(python3 eval_policy.py)"', "deny", LOCAL),                     # E23 $(...) inside double quotes (was allowed)
 ('echo "`python3 run_all.py`"', "deny", LOCAL),                       # E24 `...` inside double quotes (was allowed)
 ("echo 'python3 train.py' | bash", "deny", LOCAL),                    # E25 echoed script piped to a shell (was allowed)
 ("printf 'pytest -q\\n' | sh -e", "deny", LOCAL),                     # E26
 ("echo 'ls -la' | bash", "silent", LOCAL),                            # E27 a light echoed script stays allowed
 ("echo $((a<<b))\npython3 train.py\nb", "deny", LOCAL),               # E28 a shift is not a here-document (was allowed)
 ('echo "$(date) python3 train.py"', "silent", LOCAL),                 # E29 quoted text around a light $(...) is data
 # 0.5.6 (开-079): each part judged on its own, by the paths it reads / writes, not by the cwd
 ("git show HEAD:selftest_hook.py | sha256sum", "silent", NET),        # F1 read-only git show | sha256sum (U16)
 (f"cp -r {LOCAL}/a {LOCAL}/b && ls {LOCAL}/b", "silent", NET),        # F2 local-disk cp while cwd is on 9p (开-037)
 (f"python3 - <<'EOF'\np = 'selftest_x.py'\nEOF\necho done >> {NET}/log.md", "silent", NET),  # F3 heredoc + log append (开-038)
 (f"cd {LOCAL} && cp -r a b && echo ok", "silent", NET),               # F4 copy inside a compound line (决赛 11-20)
 (f"t $'cd x && echo \\'q\\''\nt 'cd {LOCAL} && cp -r a b'", "silent", NET),  # F5 $'..\'..' no longer flips the quoting
 (f"tar -cf {LOCAL}/x.tar -C {LOCAL} a | sha256sum", "silent", NET),   # F6 tar members are taken inside -C DIR
 (f"ls && cp -r {NET}/big {LOCAL}/x", "deny", LOCAL),                  # F7 a real cp -r of a big 9p tree: still refused
 ("cp -r big copy", "deny", NET),                                      # F8 ... also as a relative path in a 9p cwd
 (f"tar -cf {LOCAL}/x.tar -C {NET} big", "deny", LOCAL),               # F9 tar -C into the 9p disk: refused
 ("cat <<'EOF' | bash\npython3 train.py\nEOF", "deny", LOCAL),          # F10 heredoc | bash running heavy work (0.5.3)
 ("bash <<EOF\npytest -q\nEOF", "deny", LOCAL),                         # F11
 # 0.5.7 (开-101): a variable path is judged by what it holds, not by the cwd
 (f"C={LOCAL}/a; cp -a $C {LOCAL}/b", "silent", NET),                  # G1 assignment earlier on the line
 (f"export C={LOCAL}/a && cp -a ${{C}} {LOCAL}/b", "silent", NET),     # G2 export, ${C}
 (f"C={NET}/big; cp -a $C {LOCAL}/b", "deny", LOCAL),                  # G3 the variable holds a 9p tree: refused
 (f"cp -a $DINGO_T_SRC {LOCAL}/b", "silent", NET),                     # G4 from the environment (local)
 (f"cp -a $DINGO_T_NETSRC {LOCAL}/b", "deny", LOCAL),                  # G5 from the environment (9p)
 (f"cp -a $NOT_SET_ANYWHERE {LOCAL}/b", "silent", NET),                # G6 unknown: not refused on the cwd alone
 ("cp -a $NOT_SET_ANYWHERE copy", "deny", NET),                        # G7 ... but a known 9p target still counts
 # 0.5.7 (开-102): redirections are not path arguments; /dev/null is not on 9p
 (f"du -sh {LOCAL}/a 2>/dev/null", "silent", NET),                     # H1 `2>/dev/null`: no path "2" in the 9p cwd
 (f"cp -a {LOCAL}/a {LOCAL}/b >f 2>&1", "silent", NET),                # H2 `>f` / `2>&1`
 (f"cp -a {LOCAL}/a {LOCAL}/b &>/dev/null", "silent", NET),            # H3 `&>`
 (f"tar -cf {LOCAL}/x.tar -C {LOCAL} a <f", "silent", NET),            # H4 `<f`
 (f"cp -a {LOCAL}/a {LOCAL}/b 2> /dev/null", "silent", NET),           # H5 spaced
 ("du -sh big 2>/dev/null", "deny", NET),                              # H6 a real 9p scan with a redirect: still refused
]
env13 = dict(os.environ, DINGO_T_SRC=os.path.join(LOCAL, "a"), DINGO_T_NETSRC=os.path.join(NET, "big"), DINGO_ENFORCE="1", DINGO_HOME=os.path.join(BASE, "dh"), DINGO_FAKE_MOUNTS=mounts)
for cmd, want, cwd in cases13:
    r = subprocess.run([sys.executable, H], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                       capture_output=True, text=True, env=env13, cwd=cwd)
    o = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
    got = "deny" if o.get("permissionDecision") == "deny" else "hint" if o.get("additionalContext") else "silent"
    ok = got == want and r.returncode == 0
    bad += not ok
    print(("PASS" if ok else "FAIL"), "013", f"want={want:<6} got={got:<6}", f"[cwd {os.path.relpath(cwd, BASE)}]", cmd)
# 0.5.6: the refusal names the part, says why and how, in English or (DINGO_LANG=zh) Chinese
for lang, keys in (("en", ("refused this part: cp -r big copy", "\nWhy: ", "\nFix: ", "run --io -- cp -r big copy",
                           "split them off")),
                   ("zh", ("拦下了这一段：cp -r big copy", "\n为什么：", "\n怎么改：", "run --io -- cp -r big copy", "拆开"))):
    r = subprocess.run([sys.executable, H], input=json.dumps({"tool_name": "Bash", "tool_input": {
        "command": "ls && cp -r big copy"}}), capture_output=True, text=True, env=dict(env13, DINGO_LANG=lang), cwd=NET)
    o = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
    why = o.get("permissionDecisionReason") or ""
    ok = o.get("permissionDecision") == "deny" and all(k in why for k in keys) and "ls &&" not in why.split("\n")[0]
    bad += not ok
    print(("PASS" if ok else "FAIL"), f"056 refusal text ({lang}) names the part, why and fix")
# 0.5.7: a single command split by find -exec says nothing about "other parts"; a part refused inside a
# pipe / xargs / heredoc says to wrap the whole line in bash -c
n057 = 0
for cmd, cwd, want, nowant in (
        (f"find {NET}/big -exec cat {{}} +", LOCAL, ["run --io -- find"], ["split them off", "bash -c"]),
        ("ls | xargs pytest", LOCAL, ["wrap the whole pipeline", "run --heavy --mem <peak> -- bash -c 'ls | xargs pytest'"],
         ["split them off"]),
        ("cat <<'EOF' | bash\npython3 train.py\nEOF", LOCAL, ["wrap the whole pipeline", "-- bash -c"], ["split them off"]),
        ("pytest -q && echo hi", LOCAL, ["split them off"], ["bash -c"]),
        # 开-087: the refused part is shown as written (2>&1, not 2 '>&' 1)
        ("pytest -q 2>&1 | tail -5", LOCAL, ["refused this part: pytest -q 2>&1\n", "-- pytest -q 2>&1`"], ["'>&'"]),
        # 开-087: after a heredoc ends, the next lines are parts of the line again
        ("cat <<'EOF' >notes.txt\npytest here is text\nEOF\npytest -q", LOCAL,
         ["refused this part: pytest -q\n", "split them off"], ["bash -c", "here is text"]),
        ("cat <<EOF >f\nx\nEOF\necho a; pytest -q", LOCAL, ["refused this part: pytest -q\n", "split them off"], ["bash -c"])):
    r = subprocess.run([sys.executable, H], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                       capture_output=True, text=True, env=dict(env13, DINGO_LANG="en"), cwd=cwd)
    o = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
    why = o.get("permissionDecisionReason") or ""
    ok = o.get("permissionDecision") == "deny" and all(k in why for k in want) and not any(k in why for k in nowant)
    bad += not ok
    n057 += 1
    print(("PASS" if ok else "FAIL"), "057 refusal text", repr(cmd)[:60], "" if ok else why)
r = subprocess.run([sys.executable, H], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls | xargs pytest"}}),
                   capture_output=True, text=True, env=dict(env13, DINGO_LANG="zh"), cwd=LOCAL)
why = (json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}).get("permissionDecisionReason") or ""
ok = "把整条管道包进" in why and "bash -c" in why
bad += not ok
n057 += 1
print(("PASS" if ok else "FAIL"), "057 refusal text (zh) wrap the whole pipeline")
gone = os.path.join(BASE, "gone")          # 013: the caller's cwd was deleted (os.getcwd() raises) -> still judged
os.makedirs(gone, exist_ok=True)
r = subprocess.run(["sh", "-c", f'cd "{gone}" && rmdir "{gone}" && exec "{sys.executable}" "{H}"'],
                   input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest -q"}}),
                   capture_output=True, text=True, env=env13)
o = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
ok = o.get("permissionDecision") == "deny"
bad += not ok
print(("PASS" if ok else "FAIL"), "013 deleted cwd: pytest still denied")
env = dict(os.environ, DINGO_ENFORCE="1", DINGO_HOME=os.path.join(BASE, "dh"))
r = subprocess.run([sys.executable, H], input=json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "x"}}), capture_output=True, text=True, env=env)
o = json.loads(r.stdout)["hookSpecificOutput"]; ok = "permissionDecision" not in o and o.get("additionalContext")
bad += not ok; print("PASS" if ok else "FAIL", "Agent tool: hint only, never denied")
r = subprocess.run([sys.executable, H], input="garbage", capture_output=True, text=True, env=env)
ok = r.returncode == 0 and r.stdout == ""; bad += not ok; print("PASS" if ok else "FAIL", "bad input -> silent, exit 0")
n_all = 2 * len(cases) + len(cases13) + 3 + n057
print(f"{n_all-bad}/{n_all} passed")
sys.exit(1 if bad else 0)
