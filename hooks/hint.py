#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""PreToolUse hook: when an agent is about to start something heavy without dingo-pack,
add a one-line hint for the model -- or, with enforcement on, refuse the call and say how
to re-run it through dingo-pack. Never fails: any error in the hook lets the call through.

Enforcement (off by default): DINGO_ENFORCE=1, or "hook": {"enforce": true} in
~/.config/dingo-pack/config.json. It refuses heavy shell commands and bulk reads / writes on
a network or 9p disk; sub-agents and review skills only get the hint (they cannot be wrapped).
Rules can be extended in the same "hook" section: heavy_words, heavy_scripts (regex),
light_scripts (regex, never heavy), enforce_io (default true).

Heavy = a sub-agent (Agent tool), a review skill, or a shell command whose *command word*
looks like a test run / build / training or model-loading script. Each segment of a
compound command (`;`, `&&`, `||`, `|`) is judged on its own; a segment that starts with
`dingo-pack` is already wrapped.
"""
import json
import os
import re
import sys
import time
# shlex and subprocess are imported only when a command has to be parsed / a hint is given:
# this hook runs before every tool call, so its start-up time matters.

HEAVY_SKILLS = {"code-review", "security-review", "simplify"}
PY = re.compile(r"^(python[0-9.]*|uv|uvx|pipx|poetry|conda)$")
HEAVY_WORDS = {"pytest", "tox", "nox", "bazel", "gradle", "mvn", "ninja", "colcon", "catkin_make",
               "mineru", "magic-pdf"}
HEAVY_SUB = {("cargo", "build"), ("cargo", "test"), ("npm", "test"), ("npm", "run"), ("make", None),
             ("go", "test"), ("go", "build"), ("cmake", "--build"), ("docker", "build")}
HEAVY_SCRIPT = re.compile(r"(^|/)(train\w*|selftest\w*|test_\w+|bench\w*|run_all\w*|regress\w*|eval\w*"
                          r"|infer\w*|predict\w*|export\w*|preprocess\w*|convert\w*|build_\w+|mineru\w*)\.(py|sh)$")
SHELLS = {"bash", "sh", "zsh", "dash"}
PREFIX = {"sudo": 0, "nice": 0, "time": 0, "env": 0, "exec": 0, "prlimit": 0, "nohup": 0, "stdbuf": 0,
          "setsid": 0, "ionice": 0, "command": 0, "timeout": 1, "taskset": 1, "chrt": 1}   # word -> positional args it takes
RUNNERS = {"uv", "poetry", "pipenv", "conda", "mamba", "micromamba", "pixi", "hatch"}   # `X run [opts] CMD...`
HEAVY_INLINE = re.compile(r"from_pretrained|import torch|torch\.load|import tensorflow|import jax")
IO_WORDS = {"tar", "cp", "rsync", "du", "find", "zip", "unzip", "7z", "gzip", "zstd", "dd", "mv", "grep", "rg"}
BULK_ALWAYS = {"tar", "rsync", "du", "zip", "unzip", "7z", "gzip", "zstd", "dd"}
SEARCHERS = {"grep", "egrep", "fgrep", "rg"}     # judged by what they actually scan (scan_is_big)
# options of grep / rg that take a value as the next word (so that word is not a path or the pattern)
RG_VALUE = {"-A", "-B", "-C", "-d", "-E", "-e", "-f", "-g", "-j", "-M", "-m", "-r", "-t", "-T",
            "--after-context", "--before-context", "--context", "--max-depth", "--maxdepth", "--encoding", "--regexp",
            "--file", "--glob", "--iglob", "--threads", "--max-columns", "--max-count", "--replace", "--type",
            "--type-not", "--type-add", "--type-clear", "--pre", "--pre-glob", "--sort", "--sortr", "--color",
            "--colors", "--path-separator", "--ignore-file", "--engine", "--max-filesize", "--context-separator",
            "--field-match-separator", "--field-context-separator", "--dfa-size-limit", "--regex-size-limit"}
GREP_VALUE = {"-A", "-B", "-C", "-e", "-f", "-m", "-d", "-D", "--include", "--exclude", "--exclude-dir",
              "--regexp", "--file", "--max-count", "--context", "--after-context", "--before-context",
              "--label", "--color", "--colour", "--binary-files", "--devices", "--directories"}
SMALL_SCAN = 500          # a directory with at most this many entries (all levels) is a small scan
RECURSIVE = {"-r", "-R", "-a", "--recursive", "--archive", "-rf", "-fr", "-rp", "-ar", "-av", "-rv"}
NET_FS = ("9p", "drvfs", "nfs", "nfs4", "cifs", "smb3", "smbfs", "fuse.sshfs", "v9fs", "virtiofs")


def net_mounts():
    out = []
    try:
        with open(os.environ.get("DINGO_FAKE_MOUNTS", "/proc/mounts")) as f:
            for line in f:
                p = line.split()
                if len(p) >= 3 and p[2] in NET_FS and p[1] != "/":
                    out.append(p[1].rstrip("/") + "/")
    except OSError:
        pass
    return out


def here():
    """The working directory, or "/" if it was deleted under us (os.getcwd() raises then)."""
    try:
        return os.getcwd()
    except OSError:
        return "/"


VAR_REF = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def expand(a, known):
    """`$X` / `${X}` in a word filled in from an assignment earlier on the same line (`X=~/d; cp -a $X ..`,
    `export X=..`), else from the environment; a name found in neither stays as typed (unsure)."""
    if "$" not in a:
        return a
    def sub(m):
        n = m.group(1) or m.group(2)
        v = known.get(n, os.environ.get(n))
        return m.group(0) if v is None else v
    a = VAR_REF.sub(sub, a)
    return os.path.expanduser(a) if a.startswith("~") else a


def unsure(a):
    """A path still holding an unexpanded variable / substitution: where it points is not known."""
    return "$" in a or "`" in a


def abspath(a, cwd):
    a = os.path.expanduser(a)
    return os.path.normpath(a if a.startswith("/") else os.path.join(cwd, a))


def search_targets(w):
    """(recursive?, paths) of a grep / rg command; rg searches recursively by default, grep only with -r.
    No path given = the current directory (rg, grep -r)."""
    cmd = os.path.basename(w[0])
    rg = cmd == "rg"
    takes = RG_VALUE if rg else GREP_VALUE
    rec, pattern_given, paths, files_mode, depth = rg, False, [], False, None
    args, i = w[1:], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            paths += args[i + 1:]
            break
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if name in ("--recursive", "--dereference-recursive"):
                rec = True
            if name == "--files":
                files_mode = True
            if name in ("--regexp", "--file"):
                pattern_given = True
            if name in ("--max-depth", "--maxdepth"):
                depth = val if eq else (args[i + 1] if i + 1 < len(args) else None)
            if name in takes and not eq:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            letters = a[1:]
            for j, ch in enumerate(letters):
                if not rg and ch in "rR":
                    rec = True
                if ch in "ef":
                    pattern_given = True
                if ("-" + ch) in takes:
                    if ch == "d" and rg:
                        depth = letters[j + 1:] or (args[i + 1] if i + 1 < len(args) else None)
                    if j == len(letters) - 1:
                        i += 1                        # its value is the next word
                    break                             # else the rest of the cluster is the value
        elif not pattern_given and not files_mode:
            pattern_given = True                      # the first plain word is the pattern
        else:
            paths.append(a)
        i += 1
    if depth is not None and str(depth).isdigit() and int(depth) <= 1:
        rec = False                                   # rg --max-depth 1: one directory level, not a tree
    return rec, paths or ["."]


def scan_is_big(path, limit):
    """False for a file, a missing path or a directory tree with at most `limit` entries; True as soon as
    more are seen (or listing takes too long - on a slow 9p disk that alone says it is big)."""
    if not os.path.isdir(path):
        return False
    n, stack, t0 = 0, [path], time.time()
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    n += 1
                    if n > limit or time.time() - t0 > 0.8:
                        return True
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                    except OSError:
                        pass
        except OSError:
            pass
    return False


REDIR_OP = re.compile(r"(?:&>>?|>>?&?|<<?<?|<&|<>|>\|)")


def drop_redirs(w):
    """The words of a simple command without its redirections: `2>/dev/null`, `>f`, `2>&1`, `&>f`,
    `<f` come out of shlex as ("2", ">", "/dev/null") etc.; the fd number, the operator and its target
    are a redirection, not path arguments of the command."""
    out, i = [], 0
    while i < len(w):
        x = w[i]
        if REDIR_OP.fullmatch(x) and i > 0:
            if out and out[-1].isdigit() and len(out) > 1:
                out.pop()                     # 2 > ... : the fd number
            i += 2                            # the operator and its target
            continue
        out.append(x)
        i += 1
    return out


def segment_io(w, mounts, cwd=None):
    """A bulk copy / archive / scan whose arguments touch a network or 9p mount."""
    w = drop_redirs(w) if w else w
    if not w:
        return False
    cmd = os.path.basename(w[0])
    is_io = cmd in IO_WORDS or cmd in SEARCHERS or (cmd == "git" and w[1:2] == ["archive"])
    if not is_io:
        return False
    cwd = cwd or here()
    on_net = lambda a: not unsure(a) and any((abspath(a, cwd).rstrip("/") + "/").startswith(m) for m in mounts)
    if cmd in SEARCHERS:
        rec, paths = search_targets(w)
        if not rec:
            return False                              # grep without -r / rg --max-depth 1: files named on the line
        limit = RULES.get("small_scan", SMALL_SCAN)
        return any(on_net(a) and scan_is_big(abspath(a, cwd), limit) for a in paths)
    if cmd == "tar":
        return any(on_net(a) for a in tar_paths(w, cwd))
    return any(on_net(a) for a in w[1:] if not a.startswith("-"))


def tar_paths(w, cwd):
    """Paths a tar command touches, the members after `-C DIR` / `--directory=DIR` taken inside DIR."""
    out, base, i = [], cwd, 1
    while i < len(w):
        a = w[i]
        d = None
        if a in ("-C", "--directory") and i + 1 < len(w):
            d, i = w[i + 1], i + 1
        elif a.startswith("--directory="):
            d = a.split("=", 1)[1]
        elif a.startswith("-C") and len(a) > 2:
            d = a[2:]
        if d is not None:
            base = abspath(d, base)
            out.append(base)
        elif not a.startswith("-"):
            out.append(abspath(a, base))
        i += 1
    return out


def segment_bulk(w):
    """An io segment that moves or scans a lot (refused under enforcement); a single-file cp / mv only gets the hint."""
    cmd = os.path.basename(w[0])
    if cmd in BULK_ALWAYS or cmd in SEARCHERS or cmd == "git":
        return True                                   # grep / rg reach here only for a big tree (segment_io)
    if cmd in ("cp", "mv"):
        return any(a in RECURSIVE or (cmd != "mv" and a.startswith("-") and not a.startswith("--") and "r" in a.lower())
                   for a in w[1:])
    if cmd == "find":
        return "-maxdepth" not in w
    return False


def user_config():
    path = os.environ.get("DINGO_CONFIG") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "dingo-pack", "config.json")
    try:
        with open(path) as f:
            c = json.load(f)
        return c.get("hook") or {} if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


LAST_DENY = False
RULES = {"enforce": False, "enforce_io": True, "words": HEAVY_WORDS, "extra": None, "light": None,
         "small_scan": SMALL_SCAN}


def rules():
    c = user_config()
    env = os.environ.get("DINGO_ENFORCE")
    enforce = env not in ("", "0", "false", "no") if env is not None else bool(c.get("enforce"))
    words = HEAVY_WORDS | set(c.get("heavy_words") or [])
    try:
        extra = re.compile(c["heavy_scripts"]) if c.get("heavy_scripts") else None
        light = re.compile(c["light_scripts"]) if c.get("light_scripts") else None
    except (re.error, TypeError):
        extra = light = None
    try:
        small = int(c.get("small_scan", SMALL_SCAN))
    except (TypeError, ValueError):
        small = SMALL_SCAN
    return {"enforce": enforce, "enforce_io": c.get("enforce_io", True), "words": words,
            "extra": extra, "light": light, "small_scan": small}
OPS = {"&&", "||", ";", "|", "&", ";;", "|&", "(", ")"}
SUBST_OPEN = ("<(", ">(")          # process substitution; `$(` arrives as "$" then "("
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][\w.-]*)\2")
ARITH = re.compile(r"\$?\(\((?:[^()]|\([^()]*\))*\)\)")      # $((a<<b)) / ((x<<=1)): a shift, not a here-document
# Commands that only read and print: whatever file names follow them (selftest_x.py, train.py) are
# data, so such a segment is never heavy. git counts only with a read-only subcommand.
READ_ONLY = {"cat", "head", "tail", "less", "more", "wc", "nl", "od", "xxd", "hexdump", "strings",
             "sha256sum", "sha1sum", "sha512sum", "md5sum", "b2sum", "cksum", "diff", "cmp", "comm",
             "grep", "egrep", "fgrep", "rg", "ls", "stat", "file", "echo", "printf", "sort", "uniq", "cut",
             "tr", "column", "jq", "readlink", "realpath", "basename", "dirname", "which", "type"}
GIT_READ_ONLY = {"show", "diff", "log", "status", "blame", "cat-file", "ls-files", "ls-tree", "rev-parse",
                 "grep", "shortlog", "describe", "branch", "tag", "worktree", "remote", "config"}
XARGS_VALUE = {"-n", "-I", "-i", "-L", "-l", "-P", "-s", "-d", "-E", "-e", "-a", "-J", "--max-args",
               "--max-procs", "--delimiter", "--arg-file", "--max-lines", "--max-chars", "--replace"}
ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def on_path(name):
    """shutil.which, minus the Windows directories WSL appends to PATH (slow 9p lookups)."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d and not d.startswith("/mnt/") and os.access(os.path.join(d, name), os.X_OK):
            return True
    return False


def dingo_cmd():
    """How the agent should call dingo-pack: by name if it is on PATH, else via the plugin."""
    if on_path("dingo-pack"):
        return ["dingo-pack"]
    root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if root and os.path.exists(os.path.join(root, "bin", "dingo-pack")):
        return ["python3", os.path.join(root, "bin", "dingo-pack")]
    return ["dingo-pack"]


def state_home():
    d = os.environ.get("DINGO_HOME")
    if d:
        return d
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "dingo-pack")


def status(cmd):
    """`dingo-pack who --json`, cached for a few seconds so most hook calls skip the subprocess."""
    cache = os.path.join(state_home(), "status-cache.json")
    try:
        if time.time() - os.path.getmtime(cache) < float(os.environ.get("DINGO_HINT_CACHE_S", "10")):
            with open(cache) as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    import subprocess
    r = subprocess.run(cmd + ["who", "--json"], capture_output=True, text=True, timeout=2)
    info = json.loads(r.stdout)
    try:
        tmp = cache + ".%d" % os.getpid()
        with open(tmp, "w") as f:
            json.dump(info, f)
        os.replace(tmp, cache)
    except OSError:
        pass
    return info


def reads_stdin_script(w):
    """True for a shell that runs its standard input as a script: `bash`, `sudo sh -e`, `bash -s x`;
    not `bash -c '...'` and not `bash script.sh` (they read their commands elsewhere)."""
    if not w or os.path.basename(w[0]) not in SHELLS or shell_command(w) is not None:
        return False
    i = 1
    while i < len(w):
        a = w[i]
        if a in ("-s", "--"):
            return True
        if a in ("--rcfile", "--init-file", "-o", "+o", "-O", "+O"):
            i += 2
            continue
        if a[:1] in ("-", "+") and len(a) > 1:
            if "s" in a[1:] and not a.startswith("--"):
                return True
            i += 1
            continue
        return False                          # a script file: stdin is its data, not its commands
    return True


def piped_to_shell(rest):
    """True if the pipeline that goes on in `rest` (the line after a here-document marker) hands its
    data to a shell that runs it: `cat <<EOF | bash`, `cat <<'EOF' | tee x.log | sudo sh`."""
    parts = re.split(r"(\|\||&&|\||;|&)", rest)
    for sep, stage in zip(parts[1::2], parts[2::2]):
        if sep != "|":
            return False
        if reads_stdin_script(strip_prefix(stage.split())):
            return True
    return False


def strip_heredocs(cmd, keep_shell=True):
    """Drop here-document bodies: they are a file's text or a script for another program, not
    commands of this shell. A body fed to a shell (`bash <<EOF`, `sudo sh <<'EOF'`, `cat <<EOF | bash`)
    is kept, unless keep_shell is False."""
    if "<<" not in cmd:
        return cmd
    out, pending = [], []                     # pending: (terminator, strip tabs, keep body)
    for line in cmd.split("\n"):
        if pending:
            word, dash, keep = pending[0]
            if (line.lstrip("\t") if dash else line) == word:
                pending.pop(0)
            elif keep:
                out.append(line)
            continue
        out.append(line)
        scan = ARITH.sub(lambda a: " " * len(a.group()), line)
        for m in HEREDOC.finditer(scan):
            owner = strip_prefix(re.split(r"[;&|()]", line[:m.start()])[-1].split())
            keep = keep_shell and (reads_stdin_script(owner) or piped_to_shell(line[m.end():]))
            pending.append((m.group(3), bool(m.group(1)), keep))
    return "\n".join(out)


def lift_quoted_substitutions(text):
    """`"$(python3 x.py)"` runs x.py although it sits in double quotes; shlex would keep it as one
    quoted word. Close the quotes around each `$(...)` inside double quotes so it is split like an
    unquoted one: `x="a $(cmd) b"` -> `x="a "$(cmd)" b"`. Single quotes and `$((...))` are left alone."""
    if "$(" not in text:
        return text
    out, i, n, dq = [], 0, len(text), False
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        if c == "'" and not dq:
            j = text.find("'", i + 1)
            j = n - 1 if j < 0 else j
            out.append(text[i:j + 1])
            i = j + 1
            continue
        if c == '"':
            dq = not dq
        elif dq and text.startswith("$(", i) and not text.startswith("$((", i):
            depth, j = 0, i + 1
            while j < n:
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            out.append('"' + text[i:j + 1] + '"')
            i = j + 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


ANSI_C = re.compile(r"\$'((?:[^'\\]|\\.)*)'")


def plain_ansi_c(text):
    """`$'it\\'s'` (bash ANSI-C quoting) -> `'it'"'"'s'`: shlex does not know `\\'` inside it, and a
    stray quote would turn the rest of the line inside out (quoted text judged as commands)."""
    if "$'" not in text:
        return text
    import shlex
    return ANSI_C.sub(lambda m: shlex.quote(re.sub(r"\\(['\\])", r"\1", m.group(1))), text)


def segments(cmd, with_ops=False, keep_shell=True):
    """Split a shell command into simple commands (lists of words), honouring quotes. with_ops: pairs
    (words, operator that ends them). A substitution `$(...)` / `<(...)` / `>(...)` is a command of
    its own; the words after it still belong to the command it sits in."""
    import shlex
    try:
        text = re.sub(r"`([^`]*)`", r"$(\1)", strip_heredocs(plain_ansi_c(cmd), keep_shell))     # `...` is the old spelling of $(...)
        text = lift_quoted_substitutions(text)
        lx = shlex.shlex(text.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        toks = cmd.split()
    out, cur, opened = [], [], []             # opened: per "(": the outer words of a substitution, or None
    for t in toks:
        if t in SUBST_OPEN or (t == "(" and cur and cur[-1].endswith("$")):
            if t == "(":
                cur[-1] = cur[-1][:-1]
                if not cur[-1]:
                    cur.pop()
            opened.append(cur)
            if with_ops:
                out.append(([], "("))         # flatten: a cd inside does not leak out
            cur = []
            continue
        if t == "(":
            opened.append(None)
        elif t == ")" and opened:
            outer = opened.pop()
            if outer is not None:
                if cur or with_ops:
                    out.append((cur, ")") if with_ops else cur)
                cur = outer
                continue
        if t in OPS:
            if cur or with_ops:
                out.append((cur, t) if with_ops else cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append((cur, None) if with_ops else cur)
    return out


def segment_heavy(w):
    r = RULES
    w = strip_prefix(w)
    if not w:
        return False
    cmd = os.path.basename(w[0])
    if is_wrapped(w):
        return False
    if cmd in READ_ONLY or (cmd == "git" and any(a in GIT_READ_ONLY for a in w[1:3] if not a.startswith("-"))):
        return False                                  # git show x:selftest_a.py | sha256sum
    script_args = [a for a in w[1:] if not a.startswith("-")] if (PY.match(cmd) or cmd in SHELLS) else []
    if r["light"] and any(r["light"].search(a) for a in [w[0]] + script_args):
        return False
    if cmd in r["words"]:
        return True
    if HEAVY_SCRIPT.search(w[0]) or (r["extra"] and r["extra"].search(w[0])):
        return True                                   # ./run_all.sh, scripts/regress.py
    if cmd in SHELLS:
        return any(HEAVY_SCRIPT.search(a) or (r["extra"] and r["extra"].search(a)) for a in script_args[:1])
    if (cmd, w[1] if len(w) > 1 else None) in HEAVY_SUB or (cmd, None) in HEAVY_SUB:
        return True
    if PY.match(cmd):
        rest = w[1:]
        if "-c" in rest:
            i = rest.index("-c")
            return bool(HEAVY_INLINE.search(" ".join(rest[i + 1:i + 2])))
        if "-m" in rest:
            i = rest.index("-m")
            return rest[i + 1:i + 2] in (["pytest"], ["unittest"], ["torch.distributed.run"])
        return any(HEAVY_SCRIPT.search(a) or (r["extra"] and r["extra"].search(a)) for a in rest if not a.startswith("-"))
    return False


def strip_prefix(w):
    """Drop env assignments and wrappers (nohup, timeout 600, nice -n 5, ...) in front of the real command."""
    while w and (ENV_ASSIGN.match(w[0]) or os.path.basename(w[0]) in PREFIX):
        n = 0 if ENV_ASSIGN.match(w[0]) else PREFIX[os.path.basename(w[0])]
        w = w[1:]
        while w and w[0].startswith("-"):         # options of nice / prlimit / env / timeout
            w = w[2:] if w[0] in ("-n", "-s", "-k", "-c", "-u", "-p") and len(w) > 1 and not w[1].startswith("-") else w[1:]
        w = w[n:]
    return w


def is_wrapped(w):
    cmd = os.path.basename(w[0]) if w else ""
    return cmd == "dingo-pack" or (len(w) > 1 and cmd.startswith("python") and w[1].endswith("dingo-pack"))


def shell_command(w):
    """The command string of `bash -c '...'`, also with the c among other options (`bash -lc`, `sh -ec`,
    `bash -l -c`, `bash -o pipefail -c`, `bash --login -c`); None if this shell runs no -c string."""
    has_c, i = False, 1
    while i < len(w):
        a = w[i]
        if a in ("--", "-"):
            i += 1
            break
        if a.startswith("--"):
            if a in ("--rcfile", "--init-file"):
                i += 1
        elif a[:1] in ("-", "+") and len(a) > 1:
            letters = a[1:]
            if "c" in letters:
                has_c = True
            if "o" in letters or "O" in letters:
                i += 1                                # -o pipefail: the option name is the next word
        else:
            break
        i += 1
    return w[i] if has_c and i < len(w) else None


def unwrap(w):
    """`bash -c '...'` -> its segments; `uv run X` / `conda run -n e X` -> [X ...]; else [w]."""
    w = strip_prefix(w)
    if not w:
        return []
    cmd = os.path.basename(w[0])
    if cmd in SHELLS:
        inner = shell_command(w)
        if inner is not None:
            return [s for seg in segments(inner) for s in unwrap(seg)]
    if cmd in RUNNERS and len(w) > 1 and w[1] in ("run", "exec"):
        rest = w[2:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("-n", "-p", "--name", "--prefix", "-e", "--env", "--with") and len(rest) > 1 else rest[1:]
        if rest:
            return unwrap(rest)
    if cmd == "xargs":
        rest = w[1:]
        while rest and rest[0].startswith("-"):
            opt = rest[0]
            # options that take a value as the next word (`-n 1`, `-I {}`); `-n1` / `--max-args=1` carry it
            rest = rest[2:] if opt in XARGS_VALUE and len(rest) > 1 else rest[1:]
            if opt == "--":
                break
        if rest:
            return [w] + unwrap(rest)
    if cmd == "find":
        out = [w]
        for i, a in enumerate(w):
            if a in ("-exec", "-execdir", "-ok", "-okdir"):
                inner = []
                for x in w[i + 1:]:
                    if x in (";", "+", "\\;"):
                        break
                    inner.append(x)
                if inner:
                    out += unwrap(inner)
        return out
    return [w]


def flatten(cmd, cwd, depth=0, known=None):
    """Simple commands of `cmd` (wrappers opened up) and, for each, the directory it runs in: a
    `cd DIR` moves the following commands of the same list; a subshell `( ... )` does not leak its cd."""
    segs, cwds, stack, here = [], [], [], cwd
    known = {} if known is None else known           # X=... set earlier on this line (shared with bash -c)
    parts = segments(cmd, with_ops=True)
    for k, (w, op) in enumerate(parts):
        # `echo 'python3 train.py' | bash`: the words echoed are the script the shell runs
        e = strip_prefix(w[1:] if w and w[0] == "(" else w)
        if op == "|" and e and os.path.basename(e[0]) in ("echo", "printf") and k + 1 < len(parts) \
                and reads_stdin_script(strip_prefix(parts[k + 1][0])) and depth < 4:
            text = " ".join(a for a in e[1:] if not (a.startswith("-") and len(a) <= 3))
            inner, dirs = flatten(text.replace("\\n", "\n"), here, depth + 1)
            segs += inner
            cwds += dirs
        if w and w[0] == "(":
            w = w[1:]
        bare = w[1:] if w and w[0] in ("export", "declare", "local", "readonly", "typeset") else w
        if bare and all(ENV_ASSIGN.match(x) or x.startswith("-") for x in bare):
            for x in bare:                            # `X=~/d` / `export X=~/d` alone: remember it
                if ENV_ASSIGN.match(x):
                    n, v = x.split("=", 1)
                    known[n] = expand(v, known)
        s = [expand(x, known) for x in strip_prefix(w)]
        if s and s[0] in ("cd", "pushd"):
            dest = [a for a in s[1:] if not a.startswith("-")]
            here = abspath(dest[0], here) if dest else os.path.expanduser("~")
        elif s and not is_wrapped(s) and os.path.basename(s[0]) in SHELLS and shell_command(s) is not None \
                and depth < 4:
            inner, dirs = flatten(shell_command(s), here, depth + 1)
            segs += inner
            cwds += dirs
        elif s:
            for u in ([s] if is_wrapped(s) else unwrap(s)):
                segs.append(u)
                cwds.append(here)
        if op == "(":
            stack.append(here)
        elif op == ")" and stack:
            here = stack.pop()
    return segs, cwds


def net_arg(w, mounts, cwd):
    """The first argument of `w` that lies on a network / 9p mount (as typed), or None."""
    w = drop_redirs(w)
    args = tar_paths(w, cwd) if os.path.basename(w[0]) == "tar" else \
        (search_targets(w)[1] if os.path.basename(w[0]) in SEARCHERS else [a for a in w[1:] if not a.startswith("-")])
    for a in args:
        if unsure(a):
            continue
        if any((abspath(a, cwd).rstrip("/") + "/").startswith(m) for m in mounts):
            return a
    return None


def chinese():
    v = os.environ.get("DINGO_LANG") or os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    return v.lower().startswith("zh")


REDIR = re.compile(r"[<>&|]+")


def show(w):
    """The words of a part as the user wrote them: redirections glued back (`2>&1`, `>f`), not quoted."""
    import shlex
    out, glue = [], False
    for i, x in enumerate(w):
        if REDIR.fullmatch(x) and x not in ("|", "||", "&&", "&"):
            if out and out[-1].isdigit() and i > 0 and w[i - 1] == out[-1]:
                out[-1] += x                     # 2 >& 1 -> 2>&1
            else:
                out.append(x)
            glue = True
            continue
        q = shlex.quote(x)
        if glue and out:
            out[-1] += q
        else:
            out.append(q)
        glue = False
    return " ".join(out)


def refusal(kind, culprit, d, compound, whole=None):
    """Three plain lines: which part is refused, why, how to change it (English, or Chinese with DINGO_LANG=zh).
    `compound`: the line has other top-level parts. `whole`: the refused part runs inside another command
    (pipe into xargs / find -exec / heredoc / bash -c), so only wrapping the whole line works."""
    import shlex
    w, cwd, path = culprit
    part = show(w)
    rel = path is not None and not os.path.expanduser(path).startswith("/")
    zh = chinese()
    if kind == "heavy":
        why = (f"`{os.path.basename(w[0])}` 像是测试 / 构建 / 训练这类重活；共享机器上的重活要排队等内存、限着内存跑，"
               f"不然一个任务就能拖垮整台机器（连同 /mnt 盘）。" if zh else
               f"`{os.path.basename(w[0])}` looks like a test run / build / training; heavy work on this shared machine"
               f" must wait for memory and run under a cap, or one job can take the whole machine (and /mnt) down.")
        fix = (f"把这一段包成 `{d} run --heavy --mem <峰值，如 4G> -- {part}`（小活 --mem 1G --threads 2）"
               if zh else f"wrap this part: `{d} run --heavy --mem <peak, e.g. 4G> -- {part}` (small job: --mem 1G --threads 2)")
    else:
        where = path or "?"
        if rel:
            where = (f"{path}（相对当前目录 {cwd}）" if zh else f"{path} (relative to the current directory {cwd})")
        why = (f"它在网络盘 / 9p 盘上大量读写（{where}），慢盘上一次大拷贝、大扫描能卡住整台机器。" if zh else
               f"it copies / archives / scans a lot on a network or 9p disk ({where}); one big pass over that slow"
               f" mount can stall the whole machine.")
        fix = (f"把这一段包成 `{d} run --io -- {part}`，或先拷到本地盘（~/、/tmp）再在那里做" if zh else
               f"wrap this part: `{d} run --io -- {part}`, or copy the data to the local disk (~/ or /tmp) and work there")
        if rel:
            fix += ("；路径本来就在本地盘的话，先 cd 过去或写绝对路径" if zh else
                    "; if the data is really on a local disk, cd there first or give absolute paths")
    if whole is not None:
        flag = "--heavy --mem <峰值>" if zh and kind == "heavy" else "--heavy --mem <peak>" if kind == "heavy" else "--io"
        wrap = f"{d} run {flag} -- bash -c {shlex.quote(whole)}"
        fix += (f"。这一段是在别的命令里面跑的（管道 / xargs / find -exec / heredoc / bash -c），只包它替换不了原行："
                f"把整条管道包进 `{wrap}`" if zh else
                f". This part runs inside another command (pipe / xargs / find -exec / heredoc / bash -c), so wrapping"
                f" it alone cannot replace the line: wrap the whole pipeline: `{wrap}`")
    elif compound:
        fix += ("。其余各段没问题，可以拆开照常跑" if zh else ". The other parts of the line are fine: split them off and run them as they are")
    if zh:
        return (f"dingo-pack 拦下了这一段：{part}\n为什么：{why}\n怎么改：{fix}。"
                f"\n（判错了就写进日志；规则在 ~/.config/dingo-pack/config.json 的 \"hook\" 里。）")
    return (f"dingo-pack refused this part: {part}\nWhy: {why}\nFix: {fix}."
            f"\n(If this is wrong, say so in your log; the rules live in ~/.config/dingo-pack/config.json, \"hook\".)")


def hint(data):
    """The message for the model, or None. Sets LAST_DENY when enforcement refuses the call."""
    global RULES, LAST_DENY
    LAST_DENY = False
    tool = data.get("tool_name", "")
    ti = data.get("tool_input") or {}
    if not isinstance(ti, dict):
        return None
    kind = None                              # decide first: most calls need no hint at all
    if tool == "Agent":
        kind, what = "lease", f"a sub-agent ({ti.get('subagent_type') or 'general'})"
    elif tool == "Skill" and str(ti.get("skill", "")).split(":")[-1] in HEAVY_SKILLS:
        kind, what = "lease", f"the {ti.get('skill')} skill"
    elif tool == "Bash":
        cmd = str(ti.get("command", ""))
        RULES = rules()
        segs, cwds = flatten(cmd, here())
        culprit = None                       # (words, cwd, net path) of the segment that is refused / hinted
        heavy = [w for w in segs if segment_heavy(w)]
        if heavy:
            kind, what, culprit = "heavy", "a heavy-looking shell command", (strip_prefix(heavy[0]), None, None)
        else:
            mounts = net_mounts()
            io_segs = [(w, d) for w, d in zip(segs, cwds) if w and not is_wrapped(w) and segment_io(w, mounts, d)]
            if io_segs:
                kind, what = "io", "a big read / write on a network or 9p disk"
                bulk = [(w, d) for w, d in io_segs if segment_bulk(w)]
                w, d = (bulk or io_segs)[0]
                culprit = (w, d, net_arg(w, mounts, d))
                if RULES["enforce"] and RULES["enforce_io"] and bulk:
                    LAST_DENY = True
        if kind == "heavy" and RULES["enforce"]:
            LAST_DENY = True
    if kind is None:
        return None
    import shlex
    exe = dingo_cmd()
    d = " ".join(shlex.quote(x) for x in exe)
    how = {"lease": f"{d} lease --mem <est> --for <time> --note '<what>'  (then {d} release)",
           "heavy": f"{d} run --heavy --mem <peak> -- <command>",
           "io": f"{d} run --io -- <command>"}[kind]
    msg = f"dingo-pack: you are starting {what}. On this shared machine it takes a slot: {how}."
    if LAST_DENY:
        # parts of the line itself: every here-document body dropped (a body fed to a shell runs inside
        # that shell), lines after the terminator are parts again
        top = [strip_prefix(w[1:] if w and w[0] == "(" else w)
               for w, _ in segments(cmd, with_ops=True, keep_shell=False)]
        top = [w for w in top if w and w[0] not in ("cd", "pushd")]
        inner = culprit is not None and list(culprit[0]) not in [list(w) for w in top]
        msg = refusal(kind, culprit, d, len(top) > 1, cmd if inner else None)
    try:
        info = status(exe)
        L = info["lanes"]
        gb = 1024 ** 3
        free = (info["avail"] - info["promised"]) / gb if info.get("avail") is not None else None
        g = info.get("ghosts") or {}
        cpu = info.get("cpu") or {}
        pinned = (info.get("capacity") or {}).get("slots_pinned", True)
        heavy = (f"heavy slots {L['heavy']['held']}/{L['heavy']['n']}" if pinned else
                 f"heavy jobs {L['heavy']['held']} running (count not fixed: memory and CPU decide)")
        msg += (f" Now: {heavy}, io {L['io']['held']}/{L['io']['n']}"
                + (f", CPU {cpu.get('used')}/{cpu.get('total')}" if cpu else "")
                + (f", {free:.1f} GB free after promised" if free is not None else "")
                + (f", ghosts {g.get('n')} ({(g.get('pss') or 0) / gb:.1f} GB)" if g else "") + ".")
        names = sorted({h.get("session", "?") for h in info.get("holders", [])})
        if names:
            msg += " Held by: " + ", ".join(names) + "."
        if info.get("overloaded"):
            msg += (f" The machine is overloaded (load {info.get('load')} on {info.get('ncpu')} cores):"
                    f" use fewer threads, e.g. `{d} run --heavy --threads 4 -- ...`.")
        k = info.get("suggest_parallel")
        if k is not None:
            msg += (f" Run at most {k} heavy job(s) in parallel right now." if k > 0 else
                    f" No room right now: wait, `{d} run --heavy` queues for you.")
    except Exception:          # noqa: BLE001 - no numbers is fine; never fail the hook
        pass
    return msg


def main():
    try:
        data = json.load(sys.stdin)
        msg = hint(data) if os.environ.get("DINGO_HINT", "1") != "0" else None
        if msg and LAST_DENY:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": msg}}))
        elif msg:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": msg}}))
    except Exception:   # noqa: BLE001 - a hint hook must never get in the way
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
