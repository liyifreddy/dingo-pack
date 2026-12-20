# 🐕 dingo-pack

<p align="center">
  <img src="https://raw.githubusercontent.com/liyifreddy/dingo-pack/main/docs/img/dingo-pack-banner.jpg" width="100%"
       alt="四只野犬在分成四格的食槽前并排吃，另外三只在旁边等着轮到">
</p>

**一台电脑上一群 agent：重活排名额、按内存准入、跑起来实时盯、登记谁在跑、死机后知道丢了谁。**

```sh
dingo-pack run --heavy --mem 4G -- pytest   # 先等名额和空闲内存，再在上限下跑
dingo-pack watch --daemon                   # 盯本用户所有进程：报警、挂起、放开，到边上才停
dingo-pack who                              # 谁在跑什么、还能放几件、谁被挂起、谁的状态行停住了
dingo-pack list                             # 死机之后：哪些 session 丢了
dingo-pack resume --midway --via print      # 打印每个的续起命令
```

🌐 [English](https://github.com/liyifreddy/dingo-pack/blob/main/README.md) · [Deutsch](https://github.com/liyifreddy/dingo-pack/blob/main/README.de.md) · **中文**

[![PyPI](https://img.shields.io/pypi/v/dingo-pack)](https://pypi.org/project/dingo-pack/)

野犬群按次序吃：一群澳洲野犬分食的时候不抢不挤。dingo-pack 是一台机器上十几个编程 agent 的「狗王」，核心五件事：

1. **重活排名额**：测试、构建、训练、导出排队（`run --heavy`）。
2. **按内存准入**：申报的峰值放得下（可用 − 已承诺给在跑的 − 余量）才进；CPU 名额 = 核数；不钉死个数。
3. **跑起来实时盯**：`watch` 看本用户所有进程，没走 dingo 的也看：报警、挂起（SIGSTOP）会把机器拖垮的那件、有余量了放开、到边上才停；状态行写 `running`（默认状态词）却 2 小时没动的会话也报。
4. **登记谁在跑**：`who` 和名册：有哪些 session、各自的活、内存、状态行。
5. **死机后知道丢了谁**：名册边干边存（`save` / `mark`）；`list` 列出丢了谁，`resume --via print` 打印每个的续起命令。双保险：dingo 管这台机器上所有会话，shepherd-dispatch 管它自己起的。

在搬家的（这里照样能用，运行时会说新家在哪）：`board`、`name`、`card`、`lint`、`queue` → shepherd-dispatch；`claim`、`boxes` → boobook-watch。不再维护的（照样能用）：`close-all`、`stow`，以及开终端标签（`resume` / `restore` / `unstow` 带 `--via wt|tmux`）；`--via print` 留着。

## 🚀 快速上手

三步：

```sh
# 1. 装
pipx install dingo-pack

# 2. 查：doctor 最后一节列出还差什么，每条一句话、一条命令，照着跑
dingo-pack doctor

# 3. 用
dingo-pack                                    # 一屏总览：内存、名额、session
dingo-pack run --heavy --mem 4G -- pytest     # 重活先等名额和空闲内存，再跑
dingo-pack stuck                              # 谁卡在内核里、谁被它拖住
dingo-pack list                               # 死机之后：哪些 session 丢了
dingo-pack resume --midway                    # 把做到一半的重新打开
```

第 2 步可能让你补的：起看门狗（`dingo-pack watch --daemon`）；把守护挂进 cron
（`dingo-pack watch guard --install`，没有 crontab 的机器打印 systemd timer 写法）；在 Claude Code
里开钩子（`/plugin marketplace add liyifreddy/dingo-pack`，再 `/plugin install dingo-pack@dingo-pack`）；
WSL 里把状态目录挪出 `/mnt/`。全齐时打一行 `Setup: all in place.`

一个文件，Python ≥ 3.8，只用标准库。Linux、macOS、WSL 都能用。

## 版本与安装演示

可用 pip 或 pipx 从 PyPI 安装：

```sh
python3 -m pip install dingo-pack        # 或：pipx install dingo-pack
dingo-pack --version
```

想从这份源码装，用独立环境：

```sh
python3 -m venv .venv-demo && .venv-demo/bin/python -m pip install .
.venv-demo/bin/dingo-pack --version
.venv-demo/bin/dingo-pack run --heavy --threads 1 --mem 64M -- python3 -c 'print("hello")'
```

两条路预期都打 `dingo-pack <版本号>`；源码那条还会打 `hello`，资源准入可能需要排队。
状态与锁放本地盘，`DINGO_HOME` 保持默认，不放 WSL 挂载盘。已含 `boxes`、`tokens`、
适配器校验及任务与等待列；`watch`、`dispatch` 和完整三表 crosscheck 仍是设计。
见 [CHANGELOG](CHANGELOG.md) 与 [发布步骤](RELEASING.md)。

## 平台与 agent

| 平台 | Claude Code | Codex | OpenCode |
|---|---|---|---|
| Linux | ✅ 原生 Ubuntu 24.04 主机实测（2026-12，Python 3.12）：`doctor`、`who`、`run --heavy`、`watch --daemon` 起停、`stuck` 都过；快档自测 60/63（3 条占卡过期测试默认主机时钟是柏林时间）；CI（Ubuntu，Python 3.8 / 3.12）绿；`run` 不依赖 agent | 🟡 同左 | 🟡 同左 |
| WSL2 | ✅ 2026-11 起天天用（plugin hooks、`run --heavy`） | ✅ 2026-11：Codex 会话用 `run --heavy` 跑整套测试；Codex 的 Stop hook 调 `dingo-pack save` | ✅ 2026-11：OpenCode 会话在 `dingo-pack session` 里起，重活走 `run` |
| macOS | 🟡 CI（macOS，Python 3.12）全套自测绿；没在真 Mac 上测 | 🟡 同左 | 🟡 同左 |
| Windows 原生 | ❌ 要 `fcntl`、POSIX 信号和资源上限；实测：清楚提示改用 WSL2，退出 2（原生 Python 3.14 和 CI `windows-boundary`） | ❌ | ❌ |

✅ 实测（附证据）· 🟡 推断（附理由）· ❌ 不支持 · ❔ 没测。「CI」指 GitHub 托管的运行机，不是一台真的该平台机器。

三种 agent 在支持的平台上可共用 `run` 队列，包一条 shell 命令不要求专有 hook。
下面的配置是给 agent 的规矩，不是强制拦截器。

- **Claude Code**：上面的 plugin 安装提供 hooks；手动 hook 配置见 [REFERENCE](REFERENCE.md)。
  仓内 `skills/dingo-pack/SKILL.md` 提供用法。
- **Codex**：把下方规则放入项目 `AGENTS.md`。也可把仓内 `skills/dingo-pack/SKILL.md`
  复制到目标项目 `.agents/skills/dingo-pack/SKILL.md`。
- **OpenCode Go**：使用 OpenCode 搭配 Go 时，也把规则放项目 `AGENTS.md`；或在
  `opencode.json` 引入规则文件：
  `{"$schema":"https://opencode.ai/config.json","instructions":["docs/heavy-work.md"]}`。
  dingo-pack 不需要任何模型服务凭据。

```markdown
重活前先跑 `dingo-pack who`，再用以下命令包住实际任务：
`dingo-pack run --heavy --mem <预计峰值> -- <命令>`。
同机共享资源的 agent 使用同一个本地 DINGO_HOME。
保留队列和内存上限；失败时把诊断行一起回报。
```

内置会话与 token 适配器目前只有 Claude Code。Codex、OpenCode 能共用排队命令，
其自动会话发现、token 读取、恢复和关闭尚未提供。可通过外部只读适配器扩展
`top`、`tokens` 和任务列，接口见 [ADAPTERS](ADAPTERS.md)。名册和 ghosts 仍直接接 Claude。
这些测试没有启动三种 agent 的交互会话。

依据：[Codex 指令](https://learn.chatgpt.com/docs/agent-configuration/agents-md)、
[skills](https://learn.chatgpt.com/docs/build-skills)、
[OpenCode 规则](https://docs.opencode.ai/docs/rules/)。

## 看懂内存失败

任务失败时，CLI 保留退出码，并输出单进程配置上限、整树上限、采样 RSS 与退出信号。
配置了上限时出现 `SIGSEGV`/139 或 `SIGKILL`/137，会提示「可能撞限」，不把信号当作
OOM 的证明；由监督器触发的整树超限则明确标为已确认。普通非零退出保留原因未知，
还需看子命令的 `MemoryError`、解析器错误或业务错误。

无配置时默认 `--mem 1G`、整树上限 1.5 × `--mem`；单进程 `--limit` 默认不开（`0` = 不设）。
RLIMIT_DATA / RLIMIT_AS 限的是地址空间、不是 RSS：单是 `import numpy` 就映射约 1.1 GB 而 RSS
只有约 27 MB，旧的「默认 1.5 × `--mem`」会把只用了申报量几个百分点的正常程序杀掉。默认的
保护改成按真实内存量（PSS/RSS）采样的整树上限。RLIMIT_DATA/AS 与 RSS 不是同一个量，
失败的分配或很短的峰值可能采不到。大 CSV 优先分块读取；确需增加内存时先看余量，
同步调整预估与上限。输入文件大小不能直接换算内存峰值。
`python3 selftest_release.py --large-csv` 用 670 MiB 合成 CSV 验证限内存失败与流式成功。

## 😩 遇到的问题

- 💥 **重活挤在一起。** 几个 session 的测试、模型加载、构建、代码审查同时开跑。我们 16 GB 的 WSL 里，13 个 session 本身就占了 4.4 GB；接着内核杀掉了一个 7.5–11 GB 的 Python，手上的活跟着没了。
- 🪟 **WSL 的 Windows 盘会掉。** 内存一用光，`/mnt/c`、`/mnt/g` 就一直报 I/O 错误，要重新挂载才好，所有 session 一起受影响。
- 👻 **关掉的 session 留下进程。** 它开的 python、node、MCP 服务还在吃内存，下一件大活一来，机器就撑不住了。
- 🧠 **死机之后记不住开过哪些。** 笔记本死机时开着 8 个 session，事后只能靠回忆一个个找。

## ✨ 五件事

- ✅ 🎟️ **名额和内存。** `run --heavy` 先等一个空名额（默认 6 个），再等内存够用，然后给整件活（连同它开的子进程）套上内存上限。在一台假装只有 350 MB 的机器上，四件 150 MB 的活一起跑会被系统杀掉；走 dingo-pack 四件都能跑完。
- ✅ 🚚 **慢盘单独一条道。** `run --io` 让网络盘 / 9p 盘上的大拷贝、打包、扫描单独排队（一次一个），不跟算力活抢。
- ✅ 📋 **名册：谁在跑、丢了谁。** session 边干边记（`save`、`mark`）；死机之后 `list` 列出丢了谁，`resume --via print` 打印每个的续起命令。（`close-all` / `stow` 批量关、开终端标签不再维护。）
- ✅ 👻 **幽灵进程和子 agent 提示。** `ghosts` 找出主人已经不在的进程。提示 hook 会在 agent 开子 agent 或跑重命令之前告诉它：还剩几个名额、还有多少内存、现在最多该并行几件。
- ✅ 🩺 **一次查完。** `doctor` 看内存、最近有没有被 OOM 杀掉的进程、每个网络盘还应不应答、WSL 设置、卡住的名额、丢了的 session、幽灵进程，以及 git 的锁文件（通过 [wombat-gate](https://github.com/liyifreddy/wombat-gate)）。只报告，不替你改。

```
 heavy 0  [###### pytest（约 2G）######]
 heavy 1  [######### 租约：代码审查 #########]
 io    0  [## 打包数据集 ##]
 queue    C ──> D ──> E      排在最前的要等到空名额，而且内存够用
```

## 🎟️ 重活和慢盘

```sh
dingo-pack run --heavy --mem 6G -- python train.py       # 等名额和 6 GB 内存，再跑
dingo-pack run --heavy --mem 2G --timeout 30m -- pytest   # 等 30 分钟还没轮到就放弃（退出码 75）
dingo-pack run --io -- tar -cf /mnt/g/backup.tar data/    # 慢盘上的大拷贝：走单独的道
dingo-pack who                                            # 谁占着名额、谁在等
dingo-pack top                                            # 每个 session 用了多少内存
```

- `--threads N`（默认 8）给这件活设好 `OMP_NUM_THREADS`、`MKL_NUM_THREADS`、`OPENBLAS_NUM_THREADS` 等线程数，并占用 N 个 CPU 名额（全机名额数 = 核数）。负载超过每核 1.5 时，`doctor` 和提示 hook 会报警。
- `--mem` 填你估计的最高用量。整棵进程树的上限默认是它的 1.5 倍（按真实内存量 PSS/RSS 算）；超了只停你这件、退出码 137，不会拖垮整台机器。单进程上限 `--limit` 默认不开：它限的是地址空间不是 RSS，`import numpy` 就映射约 1.1 GB 而实际只用几十 MB；要硬顶自己程序的地址空间时再显式加，撞上它才会看到 MemoryError。
- 不是一条 shell 命令的重活（agent 自己的审查、一批子 agent），用租约：`dingo-pack lease --mem 3G --for 45m`，做完 `dingo-pack release`。agent 退出时租约也会自动放掉。
- **名额不是固定个数**：默认不设上限个数，能放几件由内存和 CPU 定——申报的 `--mem` 放得进「可用 − 已承诺给在跑的 − 余量」就放，放不下就排队；每件按 `--threads` 占 CPU 名额，CPU 名额 = 核数。`who` 会写「现在还能放几件、按什么算的」。要钉死个数：配置 `"slots": N` 或 `DINGO_SLOTS`；余量：`"reserve"` 或 `DINGO_RESERVE`（默认 max(1 GB, 内存的 10 %)）。
- **慢盘**：能把数据拷到 WSL 本地盘（`~/`、`/tmp`）上跑的，先拷过去跑，结果再写回；非在 `/mnt/…` 上大量读写不可的，走 `run --io`。
- **排队时会说明情况**：一开始打一行，之后每 60 秒一行（`"queue_note_s": N` 或 `DINGO_QUEUE_NOTE_S`；0 = 只打开头那行）：排第几、前面几个在等、谁占着名额、从几点开始、大概多久能轮到。时间按同一条命令或同一个脚本最近几次的用时估；没有可比的记录就写 `cannot estimate`。`who` 里每条道也看得到这些。

### 强制：不走 dingo 的重活直接拦下（Claude Code）

提示 hook 加 `DINGO_ENFORCE=1`（或配置 `"hook": {"enforce": true}`）就从「提示」变成「拦」：像重活的 Bash 命令（pytest、`python run_all.py`、train / eval / export / regress 脚本、make、MinerU……；会拆开 `bash -c`、`bash -lc`、`env … bash -c`、`timeout`、`nohup`、`uv run`、`conda run`）没走 `dingo-pack run` 的被拒；复合命令（`&&`、`;`、`|`、`$( )`、heredoc）每段分别判，看的是这一段读写的路径，只拦出问题的那一段，拒绝提示三行：拦的是哪一段、为什么、怎么改（包 `dingo-pack run --heavy` / `--io`、拆开、或换到本地盘）；`DINGO_LANG=zh`（或 zh 的 locale）给中文提示；`/mnt/…` 上的批量拷贝、打包、不带 `-maxdepth` 的 `find`、扫大目录树的 `grep -r` / `rg` 也拒；`rg` / `grep -r` 查单个文件或小目录放行，单个文件的 `cp` 只提示，前面先 `cd ~/x && …` 的按 cd 之后的目录算。inline `python -c` 要吃多少内存判断不了，靠 `--mem`、规矩和 `watch`。子 agent、审查 skill 只提示（包不住）。hook 自己出错一律放行。规则可在配置 `"hook"` 里加：`heavy_words`、`heavy_scripts`（正则）、`light_scripts`（正则，永远不算重活）、`enforce_io`。

### 跑着的时候也盯：`watch`

```sh
dingo-pack watch --daemon          # 后台常驻（单实例）；dingo-pack watch stop 停
dingo-pack watch status            # 每个会话用了多少、谁被挂起了、最近的报警
dingo-pack watch resume 12345      # 接着跑被挂起的那件（或 all）
dingo-pack session --name worker-a --max 8G -- claude ...   # 起一个带名字、带上限的会话
```

guard 自己没有上级盯着。建议用 cron 或 systemd 定时器每分钟跑一次，看门狗死了才有人重起：`* * * * * ~/.local/bin/dingo-pack watch guard --once --every 60`。`--every` 要写真实周期：guard 上次检查早于 max(3 × every, 5 分钟) 就显示 STALE，周期正好等于这条线（比如每 5 分钟、不带 `--every`）每到整点都会闪一下 STALE。不带 `--once` 也不带 `--loop` 的 `watch guard` 只打一行指路（cron 用 `--once`，看状态用 `watch status`）就退出，退出码 2；要在前台一直盯着就写 `watch guard --loop --every 60`。

重启后不用人管：开机后 guard 第一次被 cron 跑起来就把 watch 拉起。第一轮扫描写出来之前，`watch status` / `who` 显示 `watch: starting (pid N, started S s ago …)`，pid 是真正拿着锁的进程，不是上一次开机留下的。STUCK 只指本次开机的 watch 超过 max(3 × interval, 2 分钟) 没扫描，或第一轮在这段时间里没扫完。`who` / `watch status` 的 `BOOT` 行还写上一次开机怎么结束的，读 `journalctl -b -1` 的末尾：内核崩溃（时间和 `kernel BUG` / `Kernel panic` / `Oops` 那一行；WSL 上再加 `%TEMP%\wsl-crashes\` 里那段时间附近的转储文件名）、正常关机，或不知道（日志读不到，或两种行都没有）。

watch 崩了会留下记录，自己重起，连着崩就停：

- `watch --daemon` 让 watch 跑在一个小看护进程（`watch --respawn`）底下。watch 一死，看护进程记一条 `watch-crash` 事件，写明退出码和信号（`-11` / `139` 写成 SIGSEGV），2 秒后重起。10 分钟内死满 5 次（`crash_max`、`crash_window`）就记 `crash-loop`，不再重起。guard 也不重起处在 crash loop 的 watch，`who` / `watch status` 里会写出来，等人看完栈后手动 `dingo-pack watch --daemon`。watch 卡住没死、或看护进程没了，归 guard 管。`watch stop` 两个一起停。
- watch 和 guard 都把 Python 的 faulthandler 写进 `watch/fault.log`，每次启动写一行头（时间、角色、pid）。段错误时各线程的 Python 栈留在这里。文件超过 1 MB 先挪成 `fault.log.1`。
- 解释器正常时，扫描代码不会抛 TypeError / KeyError / SystemError。一分钟内出两次（`odd_max`、`odd_window`），watch 记 `odd-errors`，以退出码 70 退出，交给看护进程起新的。解释器可能已经写坏了，就不再在里面做挂起 / 停进程的判定。
- D 状态进程超过 200 个（`stuck_heavy`）时，扫描只读它们的 `stat`，不读 syscall / wchan / fds。每轮最多给 200 个新出现的走祖先链（`stuck_scan_max`），其余的留给后面几轮（`status.json` 的 `stuck_pending`）。
- guard 因 SIGTERM / SIGINT / SIGHUP 或出错退出时，记一条 `watch-guard-exit` 日志，写明原因，`guard.json` 里也留着（`exited`）。SIGKILL 接不到。

- 每 2 秒看一遍本用户的所有进程，**包括没走 dingo 起的**：按环境里的 `DINGO_SESSION` / `CLAUDE_PID`、否则最近的 agent 祖先进程（claude / codex / opencode / hermes）归到会话。
- 整机可用内存低于 warn（默认 max(4 GB, 15 %)）或某个进程 60 秒涨了 2 GB 以上 → 先报警（`watch/events.jsonl`、dingo 日志、`who`）；低于 stop（max(2.5 GB, 8 %)）→ 挂起（SIGSTOP）涨得最快的、否则最大的那件，不丢活，有余量了自动 SIGCONT 接着跑（每件最多自动两次，跨挂起周期、跨 watch 重启都算；之后等 `watch resume`；每次发信号前逐个进程重核启动时间和属主，PID 被复用了不会误伤）；低于 kill（max(1.2 GB, 4 %)）→ 停掉最大的那件，事件里写清停了谁、为什么、怎么接着跑。会话超了 `session --max` → 挂起这个会话里最大的那件，不自动放。
- agent 进程本身、shell、tmux、systemd 永远不动；不属于任何会话的进程默认只报警（`"watch": {"unowned": "stop"}` 才动）。阈值都可配：`"watch": {"warn", "stop", "kill", "interval", "grow_warn", ...}` 或 `DINGO_WATCH_WARN` 等。开销：160 个进程，单核约 0.5 %，常驻 30 MB。
- `session --max`：cgroup v2 且内存控制器委派给用户时，用 `systemd-run --user --scope -p MemoryMax=…` 交给内核硬限；WSL2 默认是 cgroup v1，那里 `MemoryMax` 不生效，改由 `watch` 执行。
- 每 5 分钟还照 `board` 的读法读一遍各会话日志末尾的状态行：状态词是 `running`、2 小时（`"watch": {"stall_h": 2}`）没变的，写进 watch 事件，`who` / `board` 里出一行 `stalled:`（哪个会话、停了多久、日志在哪）。`waiting` / `blocked` / `done` / `closed` 的不报。默认状态行写成 `Status: running - 在做什么`；用中文状态行（如「【状态 11-18 14:05】跑着 · …」）的，照 `examples/status-words-zh.json` 在配置里设 `status_word_regex` 和 `stall_words`。
- 进程卡在内核 D 状态满 `"watch": {"stuck_secs": 30}` 秒才报；D 在网络盘 / 9p 上（wchan 前缀见 `"stuck_net_wchan"`）先只计数，满 `"stuck_net_secs"`（600）秒才报。
- `dingo-pack who --gate --need 4G`：起新会话前用，余量不够、或有活确实还被 watch 挂着时退出 1。watch 没开着也能 `watch resume`，放开之后 gate 就放行。

## 📋 名册

<p align="center">
  <img src="https://raw.githubusercontent.com/liyifreddy/dingo-pack/main/docs/img/dingo-pack-roster-captioned.jpg" width="100%"
       alt="三格：夜里头领在篝火边拿着名册；暴风雨把群冲散，头领护着名册躲雨；天亮头领吹哨，群回到篝火边">
</p>

1. **拍名册**：session 干活的时候，名册跟着更新。
2. **机器倒了**：名册已经存在盘上。
3. **召回**：`list` 看丢了谁，`resume` 把它们叫回来。

<p align="center"><sub>Illustrations generated with Google Gemini and edited by the author.</sub></p>

```sh
dingo-pack mark running "第 3 步"          # 报一下自己在干嘛：running | waiting | blocked | done
dingo-pack mark waiting --until 18:30 "等夜里的任务"
dingo-pack list                            # 死机之后：丢了谁
dingo-pack resume NAME... --via print      # 打印每个的续起命令，自己粘贴
dingo-pack close-all                       # （不再维护）关掉空闲的、在等或已完成的
dingo-pack restore                         # （开标签不再维护）把 close-all 关掉的放回来
```

`close-all` 不碰正在忙、正在跑、卡住等人的 session，也不碰你敲命令的这一个；关每一个之前都会再确认一次它的状态。这条命令只给人用，在 agent 里会被拒绝。

## 👻 幽灵进程

```sh
dingo-pack ghosts                 # 主人 session 已经不在的进程
dingo-pack ghosts --reap          # 问过你之后把它们停掉（只给人用）
```

进程属于哪个 session，看它带的 `CLAUDE_PID`。故意留着的（nohup、setsid、tmux，或者那个 session 自己说了在等）会列出来，但不会被收。

## 📊 看板

> 在搬到 shepherd-dispatch（这里照样能用；`name`、`card`、`lint`、`queue` 同）。`claim` / `boxes` 搬到 boobook-watch。

```sh
dingo-pack board                  # 每个 session 一行：状态、box、预计完成、提醒
dingo-pack board --html board.html --watch 30   # 生成一个会自己刷新的网页
```

它读每个 session 最后一行状态行。「ask now」是它自己写的预计完成时刻已经过了；「may have stopped」是状态行 3 小时（`--stale-h`）没变过。预计时刻只认跟在「预计 / 约 … 完 / ETA」这类字眼后面的；认不出就空着，不猜。

## 🧰 团队惯例（可选）

> 跟看板一起搬到 shepherd-dispatch。

`name`（某个字母今天的下一个 session 名）、`card new`（下一个空卡号 + 卡头骨架）、`lint`（命名、同字母只活一个、状态行过期或预计已过）、`queue`（等条件的待发 prompt）、`claim`（每台 box 的占用登记文件）。全是确定性的，不调用就不起作用，详见 [REFERENCE.md](REFERENCE.md)。

## ⚙️ 更多

插件里有命令行、名册 hook、提醒 hook，还有一段教 agent 什么时候该排队的说明。不装插件时怎么配 hook、项目设置、全部选项、WSL 内存设置，都在 [REFERENCE.md](REFERENCE.md)（英文）。

## ⚠️ 局限

- agent 进程本身限制不了，只能用租约把它算进去；`watch` 不挂起、不停 agent 进程。
- 名额和内存准入只管通过 dingo-pack 启动的活；没走 dingo 的只有 `watch` 看得到、能挂起，`watch` 没开着就谁都管不到。
- 强制 hook 只有 Claude Code 实测过；Codex / OpenCode 靠 AGENTS.md 里的规矩 + `watch` 兜底。
- `watch` 是每 2 秒抽样：比这还快的一下子吃满，它来不及；WSL2 的 cgroup v1 下没有内核硬限。
- 名额大致先到先得（谁先醒由内核决定）。
- macOS：单进程上限不生效（整棵上限有效），空闲内存是估算的；`ghosts`、`top` 和 WSL 检查只在 Linux 上可用。
- 名册读的是 Claude Code 自己的 session 文件，这不是公开接口。格式变了的话，会改为只看会话记录，并且会说明。

## ✅ 自测

```sh
python3 selftest_dingo_pack.py --base /某个本地目录    # 1–3 分钟，看机器忙不忙
python3 selftest_dingo_pack.py --mutants              # 故意放回的每个 bug 都必须被抓到
```

内存测试在一台模拟的机器上跑，不会真的占满你的内存。

## 相关工具

四个出自同一套工作流的小工具，每个都能单独用。

- [wombat-gate](https://github.com/liyifreddy/wombat-gate)：让共用一个工作树的 agent 排队提交 Git，每次提交只含点名的路径。
- [dingo-pack](https://github.com/liyifreddy/dingo-pack)（本仓）：在内存上限下给单机上的重活准入，并标出卡在内核里的进程。
- [boobook-watch](https://github.com/liyifreddy/boobook-watch)：让租来的机器上无人看守的 GPU 任务链接着跑，停了会告诉你。
- [shepherd-dispatch](https://github.com/liyifreddy/shepherd-dispatch)：由一个调度 agent 在 tmux 里带多个命令行编程 agent，有收件箱，重启后能续起。

## 📄 许可

MIT。姊妹工具：[wombat-gate](https://github.com/liyifreddy/wombat-gate)，给共用一个仓库的 agent 排队提交。
