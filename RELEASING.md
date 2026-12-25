# 发布步骤 / Release procedure

## 维护者的设置步骤 / Maintainer configuration

1. 登录 pypi.org。若已有 `dingo-pack` 项目，在项目 Manage → Publishing 添加 GitHub publisher；
   若没有项目，进入 https://pypi.org/manage/account/publishing/ 添加 pending publisher。
2. 字段逐项填写：PyPI project `dingo-pack`（pending 时）；owner `liyifreddy`；repository
   `dingo-pack`；workflow filename `publish.yml`；environment `pypi`。文件名不带目录。
   不创建或传递 API token。
3. GitHub Settings → Environments → `pypi`：pypi 环境不设人工审批，release 建好自动发布。
   The `pypi` environment has no manual approval: once the release is created, it publishes automatically.
   PyPI 上 environment 必须与工作流完全相同。PyPI 当前账号设置本次核查没有读取，需由维护者核实。
4. 提交候选并完成独立核验后，先看 test workflow 结果；macOS/Windows 未绿不能写成已实测。
   先推代码，等 test 工作流全部格子变绿，再推版本号提交、打 tag：版本号提交不和未经 CI 的代码改动一起推。
   Push the code first and wait until every cell of the test workflow is green; only then push the version commit and tag.
   审核版本号后由授权发布者创建匹配的 release tag（当前为 `v0.4.2`）。
   新流程先构建、自测、检查元数据与清单，再进上传 job。
5. release 建好后 publish 工作流自动上传，不用批准；等它跑完变绿。
6. 上传完成后核 PyPI 版本，在干净环境安装精确版本并跑版本与 hello 冒烟。
   若上传失败，再留存该次 `gh run view <id> --log-failed`，按实际 OIDC 错误排查 publisher 字段。
7. README 两版写着当前版本和安装后应看到的版本号（如「Current release 0.5.3」「Expected: dingo-pack 0.5.3」）。
   这些只在 PyPI 上已有该版本时成立：带新版本号的 README 和发版同一次推送，或在 PyPI 上传成功之后推，不能先推。

The READMEs name the current release and the version `pip install` should print. Push a README
that names a new version together with, or after, the PyPI upload of that version - never before.

For PyPI, add an existing or pending GitHub Trusted Publisher with owner `liyifreddy`,
repository `dingo-pack`, filename `publish.yml`, environment `pypi`. No token is needed.
After review and committing, an authorized publisher creates the matching release; the
`pypi` environment has no manual approval, so the release publishes automatically. Verify
the uploaded exact version in a clean venv.

## 本地检查 / Local checks

```sh
python3 selftest_dingo_pack.py --full   # every test; the default is the quick tier
python3 selftest_release.py --large-csv
uv build
uvx twine check dist/*
python3 selftest_release.py --artifacts dist
```

`uv build` includes an sdist rebuild, so missing source files are detected. Keep test logs,
real task inputs and generated reports outside distribution allowlists. Full tests need
POSIX process support and local scratch storage; portable smoke tests run in macOS CI.

依据 / Sources:
- https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/
- https://docs.pypi.org/trusted-publishers/adding-a-publisher/
- https://docs.pypi.org/trusted-publishers/using-a-publisher/
