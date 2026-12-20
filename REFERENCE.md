# dingo-pack reference

The details behind the [README](README.md).


## 0.5: what stays, what moves

Core: `run` / `lease` / `who` (slots, memory admission, caps), `watch` / `session` (live guard,
session caps, stalled status lines), the roster (`save`, `mark`, `list`, `resume --via print`),
`doctor`, `ghosts`, `top`. Moving, still working here (one line on stderr says where):
`board`, `name`, `card`, `lint`, `queue` → shepherd-dispatch; `claim`, `boxes` → boobook-watch.
No longer maintained, still working: `close-all`, `stow`, and opening terminal tabs (`resume` /
`restore` / `unstow` with `--via wt|tmux`; `--via print` stays). `DINGO_NO_MOVE_NOTE=1` silences
the notes.

## Features

| | |
|---|---|
| **Slots** | No fixed number by default: a heavy job goes in when its `--mem` fits (available − promised − reserve) and its `--threads` fit the CPU slots (one per core); otherwise it queues, roughly first come first served (the kernel wakes flock waiters, so the order is not strictly guaranteed). Pin a number with `slots` / `DINGO_SLOTS`. |
| **Memory admission** | A job starts only if free memory covers its estimate + a reserve, after subtracting what already-running jobs have promised but not yet used. |
| **Limits** | Each job runs under a per-process limit (`RLIMIT_DATA`) and a whole-process-tree limit. Over the limit, that job fails by itself; the machine does not. |
| **Roster** | Snapshots the live Claude Code sessions (name, directory, state, last status line) as turns happen, at most once per 15 s. After a crash: `list` shows what was lost, `resume` reopens it in terminal tabs. |

## Commands added in 0.2

| Command | What it does |
|---|---|
| `dingo-pack` | One screen: memory, promised memory, heavy / io slots and who holds them, live sessions and their state, lost sessions. |
| `run --io -- CMD` | Like `run --heavy`, in a separate lane (`DINGO_IO_SLOTS`, default 1; default `--mem` 512M). For big copies, archives and scans on network / 9p disks. Memory admission counts both lanes. |
| `who [--json]` | Slot holders per lane, the queue, memory. `--json` adds `promised` and `suggest_parallel` = min(free heavy slots, ⌊(free − reserve − promised) / default mem⌋). |
| `top [--watch S]` | Memory (PSS) of each live session's whole process tree, the ghost total, and the five biggest other processes (0.4: plus the task view below). |
| `doctor [--json] [--no-git]` | Memory, OOM / page-allocation / 9p lines in `dmesg` from the last 24 h, each network mount probed with a 3 s limit, `.wslconfig` and `vm.min_free_kbytes` on WSL, slots held by leftovers, lost sessions, ghosts, and `wombat-gate doctor` for each live session's repository; then "Still missing" (0.5.7): watch not running, no guard in crontab / a systemd user timer, Claude Code present without the dingo-pack hooks in any settings file, the state directory under `/mnt/` on WSL - each with one command; `Setup: all in place.` when none (`missing` in `--json`). Exit 1 if something is bad. Never changes anything. |
| `ghosts [--json]` | Process trees whose owning Claude Code session is gone. Owner = the `CLAUDE_PID` in the process environment; alive = registry pid + start time match, or (no registry entry) the pid exists. Your own ancestors are never ghosts. |
| `ghosts --reap [#k...] [--yes]` | SIGTERM, then SIGKILL after 10 s, for the chosen groups; each pid checked again (start time) right before. Groups kept on purpose (nohup / setsid / tmux / session said waiting) are skipped unless named. Refused inside an agent. One log line per process. |
| `close-all [--dry-run]` | Everyday name for `stow --close` (same rules). |
| `restore [NAME...]` | Everyday name: what any recent `close-all` / `stow --close` closed (`unstow`), or, if nothing was closed that way, the sessions lost in the last 24 h (`resume --lost`). |
| `stow [--close] [--dry-run]` (advanced) | Saves a stow list of every live session. `--close` sends SIGTERM to sessions that are idle *and* self-reported `waiting` or `done` and not the caller, re-reading each one's live state right before; waits 10 s (`DINGO_STOW_WAIT_S`). Refused inside an agent. |
| `unstow [NAME...] [--all]` (advanced) | Reopens the sessions any stow in the last 7 days closed and that have not come back since (`--all` adds the others from the newest stow). Uses `unstow_prompt` from the project settings. |

CPU slots (0.2): the machine has one CPU slot per core (`DINGO_CPU_SLOTS` / `cpu_slots`).
`run --heavy` takes `--threads` of them (default 8; io jobs 1, leases 2) and exports
`OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `NUMEXPR_NUM_THREADS`,
`NUMEXPR_MAX_THREADS`, `VECLIB_MAXIMUM_THREADS`, `BLIS_NUM_THREADS` = N to the job. Admission
needs both memory and CPU slots. `doctor` rates the 1-minute load per core (> 1.5 warn,
> 3 bad); the hint adds an overload warning above 1.5.

Queue (0.2): slots go first come first served; memory / CPU admission is serialised by one
lock. A job that fits may go ahead of one waiting for memory, at most 3 times
(`DINGO_BACKFILL_MAX`); after that everybody waits for it. The default estimate is 1G; after
60 s (`DINGO_PEAK_AFTER_S`) a running job is counted at 1.2 x its measured peak.
A queued job prints its place, the slot holders and an estimate at once and then every 60 s
(`queue_note_s` / `DINGO_QUEUE_NOTE_S`, 0 = only the first line). The estimate is the median of the
last 5 successful runs (from `log.jsonl`) of the same command in the same directory, or of at least 2
of the same script / module; `cannot estimate` when there are none, they are far apart, the holder
is paused or past its usual time. The order shown is by arrival, as approximate as the queue itself.

Board (0.3): `board [--json] [--html PATH] [--watch S] [--stale-h H]`. Per session: name,
state (self-report or guessed), box (`box\d+` in the status line), expected finish, flags,
last activity, start time, status line. The write time of a status line is the first time
within 20 characters after `Status` or 状态 (e.g. `Status 11-18 14:05: running`, `【状态 UTC 18:06】`;
`19:3x` = 19:30); otherwise when dingo-pack first saw it. The expected finish is the first
time within 40 characters after 预计 / 约 … 完 / ETA / 跑完 / 完成于 (a `＝<label> HH:MM` there
wins), or `HH:MM 前`; earlier than the write time means the next day. "ask now": expected
finish passed and the session did not say done. "may have stopped": status line unchanged
for `--stale-h` hours (default 3). Heading-style status lines (`## 状态行（…）`) take the
next line as their text.

Time labels (0.5.9): a word before a time names its zone (`UTC 18:06`, `预计完成 UTC 12-09 21:00`).
Config `time_labels` (`{"<label>": "<IANA zone>"}`) adds labels; `time_label` (or `DINGO_TIME_LABEL`)
is the one dingo writes in claims and reads a status line in when the line names it anywhere.
Default `UTC`. The labels written before 0.5.9, `柏林` (`DINGO_BERLIN_TZ`, Europe/Berlin) and
`box` (`DINGO_BOX_TZ`, Asia/Shanghai), are always read. To keep writing them:
`{"time_labels": {"柏林": "Europe/Berlin"}, "time_label": "柏林"}`.

Team routines (0.3, all deterministic, all optional):

| Command | What it does |
|---|---|
| `name L WHAT [--suffix S]` | Next session name for letter L today: `L-MMDD-WHAT`, then `L2-…`, `L3-…` (from the roster). Exit 3 and a warning if a session of that letter is alive (one per letter at a time). |
| `card new TITLE [--registry FILE] [--out FILE]` | Next free number = 1 + the highest `0-NNN` found in the registry file (only read) and in this machine's reservations; reserves it here and writes a skeleton (fixed block + ten items). Never overwrites a file. Project settings: `card_registry`, `card_number_regex`, `card_prefix`, `card_template`. |
| `lint [--json]` | Findings: `name` (not `L[n]-MMDD-what`), `letter` (two of one letter alive), `stale` / `overdue` (from the board), `no-status` (project has a log pattern but no status line found). Each can be switched off: `"lint": {"letter": false}` in the config. Exit 1 if anything is found. |
| `queue add --when C [--when C2] --to WHO --prompt TEXT` · `queue list` · `queue show ID [--clip]` · `queue sent ID` | Prompts waiting for conditions: `mark:NAME=done` (self-reported), `file:PATH`, `at:HH:MM`, `alive:NAME`, `gone:NAME`. `list` marks the ready ones; `show --clip` copies to the Windows clipboard; `sent` archives. Nothing is sent by dingo-pack. |
| `claim list / check / add / wait / sweep / remove --file CLAIM_boxNN.txt` | The box occupancy file (run on the box: `python3 dingo-pack claim …`). dingo writes `who · task · cards · 预计完成 <label> MM-DD HH:MM · 完成标志 PATH · 写于 <label> MM-DD HH:MM` (the config's `time_label`, default UTC) (`add --until … --done FLAG`) and also reads hand-written lines: cards from `GPU n` (`不占卡` = none), the end = the latest time after an end word (`预计`, `完`, `≈`, `ETA`), times after any time label converted (see Time labels), `预计约 N h` after a `起` time. States: live · done (the flag exists: the next claim command on that box removes the line, into `<file>.released`) · overdue (past end + `--grace` 30 min, cards still computing: still blocks) · stale (past end + grace, no compute process on its cards: reported, written once to `runs/claim_stale_<box>.alert` for the box watchdog, never deleted) · open (no end found: blocks). `check` / `add`: exit 3 if a live line is in the way, 4 if only stale ones are (`--take-stale` treats them as free, only if your card says so). `wait`: removes done lines as their flags appear, waits for live ones, reports stale ones once (`--stop-on-stale`: exit 4), `--timeout` exit 75. `remove [--task T]`: the caller's lines only. |

Task manager and boxes (0.4; read only, no signals):

| Command | What it does |
|---|---|
| `top [--all] [--json] [--watch S]` | Memory as before, then per session: its children older than 60 s (command, age, CPU over 1 s, PSS; `--all` for every one), the waiting loops it runs and what each waits for (a file / a string in a file / a process / a tmux session / on which box), spin flags, tokens today and the last turn's input. Spin: `until ! pgrep -f X` / `while pgrep -f X` whose own shell matches X (never ends); a local wait older than `DINGO_SPIN_H` (3 h) whose files never changed; a waited-on sub-agent output untouched for `DINGO_AGENT_OUT_H` (1 h). "Context long" when the last input is over `DINGO_CTX_WARN` (600000). |
| `tokens [--day YYYY-MM-DD] [--json]` | Tokens per session for a day from the transcripts (input, cache write, cache read, output, turns, sub-agents, last input); each message counted once. Read incrementally, cached in `tokens.json`. |
| `boxes [BOX…] [--no-du] [--every S] [--json]` | One read-only ssh per box (this file is piped to `python3 -`; nothing is installed or written there): up with cards / up without cards / fewer cards than expected / unreachable, cards actual / expected, who is on it (claim lines with their state, cards computing without a line), data disk used / total, biggest top-level directories (`du`, up to 90 s, on the box), watchdog heartbeat, the last boot-failure record. Boxes and their expected card counts: `boxes.json` (`$DINGO_BOXES` or `~/.config/dingo-pack/boxes.json`: `{"boxes": [{"name": "box22", "gpus": 4, "data": "/root/gpufree-data"}]}`), else the `box*` hosts in `~/.ssh/config`. A change into or out of a bad state is logged to `boxes.log.jsonl`; `board` shows the last read. |
| `boxes note BOX TEXT` · `boxes history [BOX]` | Write down what dingo cannot see (a failed start in the provider's console); list a box's records, automatic and written. |
| `adapter test [--agents …]` | Check agent adapters against this machine (see ADAPTERS.md). `DINGO_AGENTS=claude-code,/path/adapter.py` makes `top`, `tokens` and `board` see other agents too. |

`board` also flags `spin?`, `context long` and `time N min ahead` (a status line whose own time is later than when it was written: read `date` first), and lists each session's waits; `lint` reports the last as `future-time`.

"Inside an agent" means any of `CLAUDECODE`, `CLAUDE_PID`, `CLAUDE_CODE_SESSION_ID`,
`CLAUDE_CODE_ENTRYPOINT`, `WOMBAT_NO_ESCAPES`, `DINGO_NO_ESCAPES` is set to something
other than empty or `0`.

The hint hook (`hooks/hint.py`) adds, before sub-agents, review skills, heavy commands
and bulk I/O on network mounts: slots per lane, free memory after promised, the ghost
count (cached by `save` in `ghosts.json`), who holds the slots, and the
`suggest_parallel` advice ("No room right now" when it is 0).

## Install notes

Single file, Python ≥ 3.8 standard library, Linux / macOS / WSL (needs `fcntl`; native
Windows is not supported, WSL is).

State lives in `~/.local/state/dingo-pack/` (override with `DINGO_HOME`). It must be on a
**local disk**: flock on network / 9p mounts is not reliable, and dingo-pack refuses to
start there.

## Heavy jobs

```bash
dingo-pack run --heavy --mem 6G -- python train.py      # wait for a slot + 6G free, then run
dingo-pack run --heavy --mem 2G --timeout 30m -- pytest  # give up (exit 75) after 30 min
dingo-pack who                                           # who holds slots, who is queuing
dingo-pack log -n 20                                     # one JSON line per job
```

- `--mem` is the expected peak (default 1G; configurable via default_mem / DINGO_DEFAULT_MEM). `--limit` is the opt-in per-process
  limit on virtual size (default none, `0`; RLIMIT_DATA / AS count address space, not RSS -
  `import numpy` maps ~1.1 GB at ~27 MB RSS). `--tree-limit` caps the sum over the job's whole
  process tree (default 1.5 × `--mem`, or `--limit` when that is given): a program that forks
  8 workers, each under the per-process limit, is still caught. Over the tree limit the tree gets SIGTERM, then
  SIGKILL after 10 s, and `run` exits 137 with a line saying so.
- Reserve: `max(1 GB, 10 % of RAM)` by default (`DINGO_RESERVE`). Slot count: not fixed —
  the ceiling is the number of CPU slots, and memory admission + CPU slots decide; `who` /
  `who --json` (`capacity`) and `board` say how many more default-sized jobs fit and what
  limits it. Pin it with `DINGO_SLOTS` or
  `--slots`.
- The job inherits the slot lock: if `dingo-pack` itself is killed, the slot stays taken
  until the job is gone too. Nothing to clean up after a crash — the kernel drops flocks.

## Work that is not a shell command

An agent's own review pass or a fan-out of sub-agents runs inside the agent process, so
it cannot be wrapped. Take a **lease** instead:

```bash
dingo-pack lease --mem 3G --for 45m --note "code review"   # returns at once
dingo-pack release                                         # or let it expire
```

The lease ends on `release`, at `--for`, or when the agent process that took it exits
(found via `CLAUDE_PID`, or `DINGO_OWNER_PID`).

## Roster

```bash
dingo-pack save                       # snapshot now (the hooks do this as turns happen)
dingo-pack mark running "step 3"      # self-report: running (= midway) | waiting [--until T] | blocked | done
dingo-pack mark waiting --until "18:30" "nightly job on the build box"
dingo-pack list                       # after a crash: what was lost, grouped
dingo-pack resume --midway            # reopen everything that was mid-task, 4 tabs at a time
dingo-pack resume NAME... --via tmux  # or by name; --via wt | tmux | print
```

`list` groups the sessions that were alive at the last snapshot and are gone now:

- 🔴 midway — resume now · ⏰ waiting — resume when due (sorted by the first `HH:MM` in
  `--until`; no time last) · ⛔ blocked on a person · 💤 idle (no self-report) · ✅ done — no
  need to resume.
- A session that died **with the machine** (last seen before the current boot) is
  `ended reboot`; one closed while the machine was up is `ended closed` and hidden unless
  `--closed`.

`resume` runs `cd <dir> && claude --resume <id> "<prompt>"` in a new Windows Terminal tab
(WSL), a tmux window, or just prints the commands. It skips sessions that are already
running again and pauses after every batch of 4.

Hooks (`hooks/hooks.json`; add to your project's `.claude/settings.json` if you do not use
the plugin):

```json
"UserPromptSubmit": [{ "hooks": [{ "type": "command", "timeout": 5,
  "command": "\"$HOME/.local/bin/dingo-pack\" save --hook >/dev/null 2>&1 || true" }]}],
"Stop": [{ "hooks": [{ "type": "command", "timeout": 5,
  "command": "\"$HOME/.local/bin/dingo-pack\" save --hook >/dev/null 2>&1 || true" }]}]
```

The hook returns immediately; the save runs in a detached child (stopped after 30 s), at
most once per 15 s across all sessions, and never fails the agent's turn.

## Per-project settings

`<project>/.dingo-pack.json`, or under `"projects"` in `~/.config/dingo-pack/config.json`
keyed by the project's absolute path:

```json
{
  "log_glob": "log/*_{name}.md",
  "status_regex": "^Status:",
  "name_regex": "(?<![A-Za-z0-9])([A-Z][0-9]?-\\d{4}-[^\\s,:;]+)",
  "resume_prompt": "The machine crashed and was restarted. Re-read your log ..."
}
```

- Session name: a name you gave the session (`/rename`) wins; else the first match of
  `name_regex` in its first message; else Claude Code's automatic name.
- Status line: the last line matching `status_regex` (default `^\s*Status\b`, anchored at the
  start of the line so a quoted status line inside the text does not count) in the newest file matching
  `log_glob` (`{name}` = session name; relative to the session's cwd; the directory part may be a
  pattern too, for logs kept per team outside the repo: `../team-notes/*/logs/*_{name}.md`).

## WSL notes

Running out of memory inside WSL does more than kill a process: the 9p file server that
serves `/mnt/c`, `/mnt/g`, … needs contiguous kernel memory, and when it cannot get it the
Windows drives start returning I/O errors. Symptoms and fixes:

```bash
dmesg -T | grep -iE "out of memory|oom-kill|9p|page allocation failure"   # what happened
free -g; cat /proc/sys/vm/min_free_kbytes
```

- `%UserProfile%\.wslconfig`: give WSL a fixed budget and swap, e.g.
  `[wsl2]` / `memory=24GB` / `swap=8GB`, then `wsl --shutdown`.
- Keep some memory free for the kernel: `vm.min_free_kbytes = 262144` in
  `/etc/sysctl.d/99-9p.conf`.
- WSL2 uses cgroup v1 here, so `systemd-run -p MemoryMax=…` has no effect (checked: a 200 MB
  scope let 500 MB through, with `MemoryMax` and `MemoryLimit`); rlimits (`prlimit --data`,
  which is what `--limit` sets) do. A whole-session cap therefore comes from `watch`
  (`dingo-pack session --max`). For a kernel cap, switch WSL to pure cgroup v2:
  `kernelCommandLine = cgroup_no_v1=all` under `[wsl2]` in `.wslconfig`, then `wsl --shutdown`.

## Watch and sessions

| Command | What it does |
|---|---|
| `watch [--interval S] [--dry-run] [--once] [--scans N]` | foreground guard loop (single instance via `watch/lock`) |
| `watch --daemon` / `watch stop` | start in the background under `--respawn` (log `watch/watch.out`) / stop the watch and its supervisor; paused jobs stay paused. `stop` signals the lock holder only (or a pid on record that really is a watch), never a pid from the previous boot |
| `watch --respawn` | supervisor: run the watch as a child, log each death as a `watch-crash` event (exit code and signal, e.g. `died of SIGSEGV (exit 139)`), start it again after `respawn_delay`; `crash_max` deaths within `crash_window` → `crash-loop` event, `watch/respawn.json` `state: crash-loop`, exit 1. Only `watch --daemon` (a new supervisor) clears the mark; a foreground `watch` does not. A mark written before the last boot no longer counts |
| `watch status [--json]` | level, memory per session, paused jobs, self-locked sessions, last events. The watch is the process holding `watch/lock` (from `/proc/locks`), not the pid in `status.json`; until its first scan it is `starting` (counted from `watch/started.json`, else its process start), STUCK only past max(3 x interval, 2 min). `--json` adds `pid` (the lock holder), `status_pid`, `phase` (`scanning` / `starting` / `foreign`: the holder is not a dingo-pack watch), `since`, `age_s`, `stuck` |
| `watch guard (--once \| --loop) [--every S]` | without `--once` or `--loop`: one line saying where to go (`--once` from cron, `watch status`), exit 2. Outside heartbeat: start `watch --daemon` again when nobody holds the lock or the last scan is older than max(3 x interval, 2 min) - for a watch still in its first scan, its start (stopping the stale watch's supervisor first); a new watch still in its first scan after `DINGO_GUARD_WAIT_S` (20 s) counts as started, the next run looks again; log lines start with an ISO time; records `watch/guard.json` and a log line; `--once` for cron, `--loop` keeps checking in the foreground. Does not restart a watch in a crash loop (`ok: false`, exit 1 with `--once`). On SIGTERM / SIGINT / SIGHUP or an error it logs `op: watch-guard-exit` with `why` / `signal` and writes `exited` into `guard.json` |
| `watch guard --install` / `--uninstall` | add one `* * * * * … watch guard --once --every 60 >> <state>/guard_cron.log 2>&1` line to the user's crontab (not if one is there), print it; `--uninstall` removes only lines that run `dingo-pack … watch guard`. No `crontab` command: print a systemd user timer instead, install nothing. `DINGO_CRONTAB` names another crontab command (tests) |
| `watch resume [PID...\|all]` | SIGCONT a paused job's tree (each process re-checked, see below); works with or without a running watch |
| `session [--name N] [--max SIZE] [--cgroup auto\|off] [--dry-run] -- CMD` | exec CMD with `DINGO_SESSION` / `DINGO_SESSION_MAX` set (systemd-run MemoryMax where cgroup v2 memory is delegated) |
| `who --gate [--need SIZE]` | exit 1 if room after promised + reserve < need (default 4G), all slots are held, or a job is really still paused by watch (same process, state T) |

Levels (config `"watch"` or `DINGO_WATCH_*`; sizes or `"15%"`): `warn` max(4G, 15 %) → alert;
`stop` max(2.5G, 8 %) → SIGSTOP the fastest-growing (> 128 MB in the window), else the biggest
job tree; `kill` max(1.2G, 4 %) → SIGKILL the biggest (paused ones included). Other keys:
`interval` 2, `min_target` 256M, `grow_warn` 2G, `grow_window` 60 s, `cooldown` 5 s between
actions, `alert_every` 120 s per alert, `unowned` alert|stop, `auto_resume` true (machine-level
pauses only, after `resume_hold` 20 s, when available > warn + max(1G, half the job)),
`max_auto_resumes` 2 (per process over all its pause cycles; the count is kept in
`watch/status.json` across watch restarts and starts over only when that pid names a new
process; a manual `watch resume` neither counts nor resets it), `protect` (extra command names
never touched). Events: `watch/events.jsonl` and `log.jsonl` (`op: watch`); status:
`watch/status.json`.

Crashes: `watch` and `watch guard` enable faulthandler into `watch/fault.log` (one header line per
start: time, role, pid; moved to `fault.log.1` over 1 MB). Supervisor keys: `crash_max` 5,
`crash_window` 600 s, `respawn_delay` 2 s. `odd_max` 2 TypeError / KeyError / SystemError within
`odd_window` 60 s in one watch → `odd-errors` event, exit 70 (`EX_SOFTWARE`), and the supervisor
starts a fresh one. Many in D: above `stuck_heavy` 200 processes in state D, a scan reads only
their `stat` (no syscall / wchan / fds, `kill_pending` unknown) and walks the ancestors of at
most `stuck_scan_max` 200 new ones; `status.json` has `stuck_heavy` and `stuck_pending`. All
keys also as `DINGO_WATCH_<KEY>`.

Stalled status lines: every `stall_every` (300 s; 0 = off, off by default under `DINGO_SCOPE_TAG`)
watch refreshes the roster the way `board` does (status lines from each session's log, per
project `log_glob` / `status_regex`; bounded to 30 s, so a hung mount cannot stop the guard). A
live session whose line says one of `stall_words` (default `["running"]`) and
has not changed for `stall_h` hours (default 2; since the earlier of when dingo saw the line change
and the line's own time) gives a `status-stalled` event (once per line, again every `stall_h`),
a `stalled` list in `status.json`, a `stalled:` line in `who` (while watch runs) and in `board`
(computed there, also without watch) and a `stalled N h` flag on the board row. Other words and
ended sessions are not reported. `DINGO_WATCH_STALL_H`, `DINGO_WATCH_STALL_EVERY`.

Status words: the word is the first group of `status_word_regex`. The default reads
`Status: <word> - ...` (also `Status 11-18 14:05: <word>`, `**Status:** <word>`) and the words are
`running` (working; the only default stall word), `waiting` (needs someone else), `blocked`
(cannot go on), `done` (handed in) and `closed` (session over). Plain English verbs anyone can
type, no names; only `running` is checked because the other states either already ask for a
person or are finished. A log written in another convention sets both keys, e.g.
`examples/status-words-zh.json` for `【状态 MM-DD HH:MM】跑着 · …`. `stall_words` and
`stuck_net_wchan` take a list; a single string is one item.

Kernel-stuck (processes in state D): a process is reported only after it has stayed in D for
`stuck_secs` (default 30; `DINGO_WATCH_STUCK_SECS`). A D whose wchan starts with one of
`stuck_net_wchan` (default `p9_`, `v9fs_`, `nfs`, `rpc_wait`, `cifs`, `smb2`, `wait_for_response`,
`fuse_`, `request_wait_answer`) is a slow network / 9p disk: it is counted in `status.json`
(`blocked_net`) and in `watch status`, and alerted only after `stuck_net_secs` (default 600;
`DINGO_WATCH_STUCK_NET_SECS`): a share that has not answered for ten minutes is hung.

Evidence of a pile-up (`"watch": {"evidence": true}`, off by default because it runs a root
command): once `evidence_min` (20) or more processes are in D besides the one longest in D, the watch
reads as root, read-only, the kernel stack and wchan of that one, of up to three other D processes
that are not `/proc` readers (`ps`, `pgrep`, …) and of the newest one in the queue, the kernel stacks
of every task in the memory-lock / fault / 9p path (the holder of the lock is among them), then -
where the kernel has sysrq (WSL's has not) - writes `w` to `/proc/sysrq-trigger` and keeps the last
`evidence_dmesg` (300) lines of `dmesg`, all under `<state>/evidence/<time>_<pid>/` with an
`info.json`; files are fsynced. Once per pile-up (while that process is still in D, also across a
watch restart). Root without a password: `wsl.exe -d <distro> -u root -e sh -c …` under WSL (`-e`: with
`--` a login shell would expand the line a second time), `sudo -n`
elsewhere; without it the record says so and gives the command to run by hand. `who` shows
`evidence kept: <path>` or `evidence not taken (…); by hand: …` for 12 h.

Heavy I/O on a network / 9p mount (`"watch": {"mntio": true}`, on by default; report only): every
`mntio_every` (10) s the watch reads `/proc/<pid>/io` (rchar + wchar: 9p traffic does not show in
read_bytes / write_bytes; pipes are included) and the cwd of each process not in D. A process whose
cwd is on such a mount and that moved more than `mntio_mb` (500) MB per minute over `mntio_window`
(60) s, or holds `mntio_fds` (500) files open there, is listed in `who` ("heavy I/O on /mnt/g: pid
· command · MB/min - copy the work to ~/ and run it there") and `status.json` (`mntio`); after
`mntio_alert_after` (300) s an event `mnt-heavy-io`, at most every 30 min per process.

Dropped drives (`"mounts": {"auto_remount": true}`, off by default): every `check_every` (30) s the
watch probes the network / 9p mounts; one that is `gone` ("No such device": a Windows drive that
dropped out under WSL) is remounted as root with the command `doctor` shows, then proved by a read
within `verify_s` (5) s. A `hung` mount is never touched. At most `remount_max` (3) tries per mount
within `remount_window` (600) s, recorded in `<state>/remount.json`; events `remounted` /
`remount-failed` (with the command to run by hand). `who` says "MOUNT /mnt/g dropped out at …,
remounted automatically at …". While the watch is not scanning, the guard does the same before
restarting it. Cron has no `WSL_DISTRO_NAME`: the distro is remembered from the last interactive
run, or set `"mounts": {"distro": "…"}`. `DINGO_AUTO_REMOUNT=0/1` overrides.

Signal safety: a pause record keeps pid, start time and owner of every process in the tree
(`members`). Before each SIGSTOP / SIGCONT / SIGKILL every member is checked again (same start
time, same owner, not now an agent or protected command, not exited; with Python 3.9+ through a
pidfd, so the check and the signal hit the same process); a member that fails is skipped, and if
the root itself changed the whole record is dropped and nothing is signalled. Records from
before this change hold only the root's start time: their other pids are never signalled.
`watch resume` and the watch share `watch/control.lock` for the resume mailbox
(`watch/resumed.json`) and `status.json`: concurrent resumes are all kept, and with no watch
running `watch resume` updates `status.json` itself.

Attribution: `DINGO_SESSION` in the environment, else `CLAUDE_PID` (name from Claude Code's
session file), else the nearest ancestor whose command name is an agent (claude, codex,
opencode, hermes, ...). Never targeted: agent processes, shells, tmux, systemd, sshd, the
watch itself and its ancestors, other users' processes. `DINGO_SCOPE_TAG` narrows everything to
processes carrying the same tag (tests).

## Enforcing hook

`hooks/hint.py` with `DINGO_ENFORCE=1` (or config `"hook": {"enforce": true}`) answers heavy
Bash calls with `permissionDecision: deny`. A compound line is split into its parts (`;`, `&&`,
`||`, `|`, `$( )`, `<( )`, backticks, here-documents fed to a shell, bash ANSI-C `$'...'`
strings); each part is judged on its own and by the paths it reads / writes (`tar -C DIR`
members inside DIR), not by the current directory as such. The reason is three lines - the
refused part, why, how to fix it - in English, or Chinese with `DINGO_LANG=zh` (else `LC_ALL` /
`LANG`). Config `"hook"`:
`heavy_words` (list), `heavy_scripts` / `light_scripts` (regex on the script path),
`enforce_io` (default true: bulk io on network / 9p mounts is denied; single-file cp / mv is
only hinted), `small_scan` (default 500). `grep -r` / `rg` are judged by what they scan: a
file, a directory tree of at most `small_scan` entries, or `rg --max-depth 1` passes; a bigger
tree (or one that takes over 0.8 s to list) is denied. Shell wrappers are opened up also with
`-c` among other options (`bash -lc`, `sh -ec`, `bash -o pipefail -c`), after `env …` /
`command`; a `cd DIR` moves the directory relative paths of the following commands are judged
in (a subshell's `cd` does not leak). Not covered: how much memory an inline `python -c` will
take (`python3 -c "b=bytearray(2*1024**3)"` passes) - that is left to `--mem`, the rules in
AGENTS.md and `watch`.

## Self-test in full

```bash
python3 selftest_dingo_pack.py --base /some/local/dir     # ~40 s
python3 selftest_dingo_pack.py --mutants                  # each mutant must turn a check red
python3 selftest_hook.py && python3 selftest_slots.py && python3 selftest_watch.py
python3 selftest_watch_control.py                          # watch signal safety / resume state (simulated pids)
python3 selftest_stall.py                                  # stalled `running` status lines in watch / who / board
```

Memory tests never stress the real machine: they run against a simulated one — a
supervisor writes a fake `/proc/meminfo` and plays OOM killer at 350 MB. The negative
control (same four jobs without dingo-pack) must hit the OOM killer; with dingo-pack all four
must finish.

## Limits in full

- Memory used by the agent process itself (and its in-process sub-agents) cannot be
  limited, only counted via leases.
- Processes not started through dingo-pack are not managed; admission only sees what
  `MemAvailable` sees.
- macOS: rlimits on data size are not enforced (only the tree limit works) and free
  memory is approximated from `vm_stat`.
- The roster reads Claude Code's session files (`~/.claude/sessions/*.json`), which are
  not a documented interface. If their shape changes, `save` falls back to transcripts
  only and says so.
- The roster never decides for a session; `resume` only opens it and pastes one line.

