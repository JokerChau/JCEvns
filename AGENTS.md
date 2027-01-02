# JCEvns 开发交接与 AI 工作规则

本文件给之后接手本仓库的 AI / 开发者。开始工作前先读本文件，再读 `README.md` 和 `docs/设计说明.md`。

## 1. 项目当前状态

- 名称：JCEvns（命令行入口 `jcevns`）。
- 定位：按语言和 kit 管理开发环境（当前支持 C 和 Cpp；每个语言有自己的编译器 + 构建器 + 库目录），支持命令行当前终端切换、用户级持久环境、按语言的 IDE 预设和多语言同时生效。
- 仓库：<https://github.com/JokerChau/JCEvns>
- 当前版本：`0.4.1`；已发布 Release：`v0.4.1`（最新）、`v0.4.0`、`v0.3.0`、`v0.2.0`、`v0.1.2`、`v0.1.1` 和旧的 `v0.1.0`。
- 许可证：MIT，版权行为 `Copyright (c) 2027 JokerChau`。不要恢复 `JesseMaple`（旧仓库与旧链接已弃用）。
- 主体语言：Python >= 3.10，无第三方运行依赖；PyInstaller 只在构建独立 exe 时使用。
- 入口：`src/jcevns/cli.py` 的 `main()`；`python -m jcevns` 与安装后的 `jcevns` 命令等价。

## 2. 用户沟通与改动边界

- 全程简体中文；回答第一句先给结论，再解释原因，不要绕弯或堆术语。
- 用户要求“一条条问就一条条答”时，只回答当前问题，不要顺带展开其它命令或建议。
- 不确定的地方先查证或直接问；不要编造事实、已验证结果或测试结论。
- 只改当前任务明确要求的文件；不要顺手改动无关代码、用户已有的全局配置或无关项目。
- 未经明确要求，不要修改用户的 PATH、PowerShell 配置、执行策略、真实用户环境变量或凭据。
- 不要把 AI 代写的项目说成用户个人能力的证明；不要主动分析用户心理或编造用户经历。
- 完成实现后要运行相关测试，并如实说明哪些在本机验证过、哪些只在 CI 上验证过。

用户全局还有一份 `~/.dsh/AGENTS.md` 沟通规则；本文件是仓库级的补充，不与之冲突。

## 3. 已确认的需求规则（不要擅自改变）

- 配置文件是 JSON，schema 版本 2（`{"version": 2, "kits": {"c": {名字: {...}}, "cpp": {名字: {...}}}}`，按语言嵌套），位置：
  - Windows：`%APPDATA%\Jcevns\config.json`
  - macOS：`~/Library/Application Support/JCEvns/config.json`
  - Linux：`$XDG_CONFIG_HOME/jcevns/config.json` 或 `~/.config/jcevns/config.json`
  - `JCEVNS_CONFIG_DIR` 可覆盖配置目录（测试用）。
- 旧版 schema version 1 和旧的无语言前缀环境变量都不兼容：配置读取时报版本不支持，需要重新 `add` kit。
- `add <LANG>`：语言是第一个位置参数，不再有 `--language`。当前只注册 `C`（code `c`）和 `Cpp`（code `cpp`，别名 `c++`、`cxx`、`cplusplus`）两个独立语言；语言名大小写不敏感，输入 Java、Python、CSharp 等其它名字报“无法识别该语言”，不写配置。C/Cpp 下 `--kitname`、`--compiler`、`--constructor` 必填，`--library` 可选，`--generator` 可选。同名 kit 可以在 C 和 Cpp 下各有一份；同一语言内名字已存在时输出 `该配置已存在`，不覆盖。
- `--compiler` 接受编译器可执行文件、含 `bin/` 的根目录或 `bin` 目录；MSVC 还接受包含 `cl.exe` 的工具链目录或 Visual Studio 安装根目录。配置里统一保存可执行文件路径，MSVC 额外定位 `vcvars64.bat`。`--constructor` 接受构建器可执行文件（`ninja` / `ninja-build`、`mingw32-make`、`make`、`gmake`、`nmake`、`jom`、`MSBuild`）或包含受支持构建器的目录；配置里保存其可执行文件路径。
- `set <LANG>`：`LANG` 选择语言和该语言的字段参数，kit 创建后**不能改语言**；`--kitname` 指定该语言下已有 kit；`--new-name` 改名，新名字不能与该语言里已有名字相同；`--compiler`、`--constructor`、`--generator` 可选修改；`--library` 只要出现就是全量替换，只写 `-L` 不带值表示清空库；至少要改一项。
- `del` / `clear`：新增 `--language LANG`（大小写不敏感）。设使用 --language 为 l、--all 为 a：`!l!a` 删除/清空所有语言中名字匹配的 kit；`!la` 作用于所有语言的全部 kit；`l!a` 只作用于指定语言中名字匹配的 kit；`la` 作用于指定语言的全部 kit。`del` 删除整个 kit 记录；`clear` 清空该 kit 的语言专属字段（C/Cpp 的 compiler/constructor/generator 为空、libraries 为空数组），保留 kit 名字和语言。执行前必须列出将操作的名单（`C: foo` / `Cpp: foo`）并询问 y/n：`y`、`Y` 或直接回车同意，`n`、`N` 及其它所有输入取消；不提供 `--yes` 等跳过参数。指定名字在作用范围内不存在时直接报“配置不存在”，不进入询问，也不改配置；`--all` 忽略后面的名字。
- `use <LANG> KIT [--ide]`：只改当前终端环境，不改配置文件；需要先加载 `init` 生成的 shell 函数。`--ide` 的行为由语言适配器决定：C/Cpp 在当前目录生成/合并 `CMakeUserPresets.json`（文件扩展名必须是 `.json`，原计划的 `.txt` 不识别）。
- `global <LANG> KIT`：写该语言的用户级持久环境，不修改配置；当前终端不刷新。Windows 写 `HKCU\Environment`，每种语言有独立的变量组和 `Path` 占位符；Linux/macOS 每种语言写自己的 `global-<lang>.sh` 和启动文件里该语言专用的受管区块。
- `global --clear [--language LANG]`：不写 `--language` 时撤回所有语言的持久环境；写 `--language` 时只清理该语言。不修改 kit 配置，重复执行安全。Windows 只删除目标语言的 `JCEVNS_<LANG>_*`、该语言 `JCEVNS_<LANG>_EXTRA_ENV` 记录的 MSVC 额外变量、`Path` 中该语言的 `%JCEVNS_<LANG>_PATH%`、`CMAKE_PREFIX_PATH` 中该语言 tracker 记录的目录；保留用户自己的内容和其它语言。Linux/macOS 删除目标语言的 `global-<lang>.sh` 并从 `.bashrc` / `.bash_profile` / `.bash_login` / `.profile` / `.zshrc` 移除该语言的受管区块。`--clear` 时不能再写语言位置参数或 kit 名称。被 MSVC `global` 覆盖过的用户原有 `INCLUDE` / `LIB` 不会恢复。
- 环境变量：kit 相关变量全部使用 `JCEVNS_<LANG>_` 前缀，`<LANG>` 为语言 env_prefix 的大写形式（C → `JCEVNS_C_`，Cpp → `JCEVNS_CPP_`）；旧的无前缀 `JCEVNS_KIT`、`JCEVNS_PATH` 等直接废弃，不兼容。通用变量 `JCEVNS_CONFIG_DIR`、`JCEVNS_SHELL_EVAL` 不加语言前缀。每种语言有 `KIT` / `HOME` / `COMPILER` / `CONSTRUCTOR` / `LIBRARIES` / `PATH` / `CMAKE_PREFIX_PATH` / `EXTRA_ENV`，**不再有** `JCEVNS_<LANG>_LANGUAGE`。
- 多语言语义：每种语言同一时间只保留一套生效的 kit；不同语言可以同时生效。`use c`/`run c` 只替换或添加 C 前缀变量和 C 的 PATH/tracker 条目，不能清掉 Cpp 的变量和条目，反之亦然；C 与 Cpp 的编译器/库冲突属于历史遗留问题，不在本工具处理范围。
- `Kit` 的 C/Cpp 字段是 `compiler`、`constructor`、`generator`、`libraries`，存在 `fields` 字典里，由语言适配器校验。`--generator` 校验并保存显式生成器，`set --generator ""` 恢复自动，`clear` 清空。允许值：`Ninja`、`MinGW Makefiles`、`NMake Makefiles`、`NMake Makefiles JOM`、`MSYS Makefiles`、`Unix Makefiles`、`Visual Studio <1-2位版本> <4位年份>`。
- 预设命名：configure preset `jcevns-<lang>-<kit>-debug`、`jcevns-<lang>-<kit>-release`；build preset 再加 `-build`（`<lang>` 为 `c`/`cpp`，避免不同语言同名 kit 的预设互相覆盖）。
- 按构建器自动选 CMake 生成器：`ninja`/`ninja-build` → `Ninja`，`mingw32-make` → `MinGW Makefiles`，`make`/`gmake` → Windows 下路径含 `msys` 或位于 `usr\bin` 时 `MSYS Makefiles`、否则 `MinGW Makefiles`，类 Unix 下 `Unix Makefiles`；`nmake` → `NMake Makefiles`，`jom` → `NMake Makefiles JOM`，`msbuild` → 按路径中的 VS 版本推断（如 `Visual Studio 18 2026`），推断不了时提示用 `--generator`。
- 生成器兼容规则：NMake / JOM / Visual Studio 必须配 MSVC；MinGW / MSYS / Unix Makefiles 不能配 MSVC；Ninja 两者都可。显式 `--generator` 优先于自动判断，且仍要满足兼容规则。
- MSVC 预设：不写 `CMAKE_C_COMPILER` / `CMAKE_CXX_COMPILER`（由 CMake 在环境中探测）；makefile 类生成器的 configure preset 和 build preset 都写入 vcvars64 的额外变量，`PATH` 追加 `$penv{PATH}`；Visual Studio 生成器不写 `CMAKE_MAKE_PROGRAM`、不写 `CMAKE_BUILD_TYPE`，build preset 带 `configuration: Debug/Release`。合并时只替换同名 configure / build preset，保留其它预设和其它字段（含用户自己的 buildPresets）。
- Windows PATH 中每种语言的占位符（`%JCEVNS_C_PATH%` / `%JCEVNS_CPP_PATH%`）各只加入一次；切换时按本语言旧的 `JCEVNS_<LANG>_PATH` / `JCEVNS_<LANG>_CMAKE_PREFIX_PATH` 删除旧条目，再加入新条目，其它语言的条目保留。
- 帮助与版本：`jcevns help`、`jcevns --help`、`jcevns -h` 或直接运行 `jcevns` 显示总帮助：必须列出全部命令，并说明 help 和 version 怎么用；`jcevns help <命令>`、`jcevns --help <命令>`、`jcevns <命令> --help`、`jcevns <命令> -h` 必须等价，显示该命令的用法、必填/可选参数、语言字段、规则和示例，**不能只给示例**。add / set 的语言字段说明由适配器声明动态生成。`--` 之后的 `--help` 属于子进程（例如 `jcevns run ... -- tool --help` 不能被拦截）。新增 `jcevns version` 子命令，输出与 `jcevns --version` 相同。
- 上述都是用户确认过的语义。要改任何规则或提示语，先问用户。

完整命令说明见 `README.md`。

## 4. 模块结构和扩展约定

| 文件 | 职责 |
|---|---|
| `src/jcevns/cli.py` | argparse 解析、帮助、错误码、编码适配、命令分派 |
| `src/jcevns/commands.py` | 各主命令行为与输出 |
| `src/jcevns/config.py` | JSON 加载、校验、原子保存 |
| `src/jcevns/models.py` | `Kit` 数据模型 |
| `src/jcevns/paths.py` | kit 名称校验、路径规范化、配置目录 |
| `src/jcevns/languages.py` | 语言注册表（C / Cpp）、别名、环境变量前缀、`FieldSpec` 字段声明 |
| `src/jcevns/adapters.py` | 语言适配器注册表：按语言提供字段、环境构建、IDE 入口和清理元数据 |
| `src/jcevns/cpp_language.py` | C/Cpp 共用的适配器实现（字段规范化、JCEVNS_<LANG>_* 变量、CMake 预设） |
| `src/jcevns/env_spec.py` | 语言无关的 `KitEnvironment` / `TrackedList` 和环境列表合并工具 |
| `src/jcevns/compilers.py` | 编译器 / 构建器识别、路径规范化、CMake 生成器映射与校验 |
| `src/jcevns/msvc.py` | 调用 `vcvars64.bat` 捕获 MSVC 额外环境（干净基准环境 + 进程内缓存） |
| `src/jcevns/environment.py` | 按语言应用环境（子进程 / 当前 shell）、PATH 与 tracker 合并、POSIX global 脚本生成 |
| `src/jcevns/shell_integration.py` | `init` 脚本、冻结 exe 识别、启动 shell |
| `src/jcevns/global_env.py` | Windows 注册表、Linux/macOS 启动文件、每语言 `global-<lang>.sh` 与按语言 `global --clear` |
| `src/jcevns/presets.py` | `CMakeUserPresets.json` 生成 / 合并 |
| `src/jcevns/helptext.py` | 总帮助与分命令详细帮助（从适配器动态生成 add/set 的语言字段说明） |
| `scripts/build.py` | 构建 wheel 到 `result/` |
| `scripts/build_exe.py`、`scripts/entrypoint.py` | PyInstaller 独立 exe 与压缩包 |
| `.github/workflows/release.yml` | push `v*` tag 时自动发布 |

用户定的三条开发规矩（来自最初需求）：

1. 所有模块要可扩展，可扩展处用 `# TODO:` 标出，并写清“可以扩展什么”。Python 里等价于用户原始写法 `// TODO:`。
2. 模块尽量解耦；新功能放进职责对应的模块，不要在 `commands.py` 或 `cli.py` 里堆全部逻辑。
3. 代码逻辑写清楚；过长或不易懂的地方要有易懂的中文注释（解释原因和约束，不是复述代码）。

现有扩展点都用 `# TODO:` 标出：新语言（`languages.py` 注册语言/前缀，`adapters.py` 注册适配器，`cpp_language.py` 里有字段和 IDE 扩展示例）、clang-cl / 其它编译器家族（`compilers.py`）、Linux/macOS 动态库路径（`environment.py` / 语言适配器）、Xcode / Ninja Multi-Config 等其它 CMake 生成器（`compilers.py`、`presets.py`）、fish 等 shell（`shell_integration.py`、`global_env.py`）。

## 5. Shell 集成的事实（最容易误解）

- `jcevns init SHELL` 只往 stdout 打印一段 shell 加载代码，然后退出。它本身不安装、不加载、不写文件、不改环境、不读写 kit 配置。`SHELL` 参数可选 `powershell`/`pwsh`、`bash`、`zsh`。
- 只有把 `init` 的输出真正加载进 shell（当前窗口执行或写进启动文件）后，当前窗口才多出 `jcevns` 函数。
- `jcevns use <语言> <kit>` 只有在加载了该函数（环境变量 `JCEVNS_SHELL_EVAL` 被 shell 函数设置）时才会把环境修改应用到当前窗口；直接运行 exe 的 `use` 会报“当前终端没有加载 Jcevns shell 集成”并返回 1。
- `jcevns use <语言> <kit> --ide` 在没有 shell 集成时仍然会生成该语言的 IDE 预设并返回 0，只提示当前窗口环境没切换。
- `jcevns shell <语言> <kit>` 新开一个终端并给它 kit 环境，不要求 `init`；`jcevns run <语言> <kit> -- 命令` 只给这一条子进程命令 kit 环境，也不要求 `init`。
- `use` 只影响执行它的当前窗口；新窗口不继承，除非用 `global` 或再次 `use`。
- 冻结 exe（PyInstaller，`sys.frozen` 为真）下，`init` 生成的函数必须直接调用 exe；绝不能带 `-m jcevns`。源码 / wheel 安装时才是 `python -m jcevns`。
- `use` 成功提示通过生成的 shell 脚本输出（PowerShell `Write-Output` / POSIX `printf`），不要改回 Python stderr 打印，否则 PowerShell 5.1 会显示成红色错误。
- MSVC kit 会在当前 shell / 子进程中写入 `INCLUDE`、`LIB`、`LIBPATH` 等额外变量，并用该语言的 `JCEVNS_<LANG>_EXTRA_ENV` 记录名单；同语言切换时删除新 kit 不再提供的旧变量，不影响其它语言的其它变量。Windows `global` 同样按语言保存并清理这些变量。
- `jcevns run` 在执行前用 kit 环境的 PATH 调用 `shutil.which` 解析命令，因为 Windows 的 CreateProcess 用父进程 PATH 查找可执行文件；不要删掉这步，否则 `cl` 等只在 kit PATH 中的命令找不到。

## 6. 编码适配（不要再踩）

- 英文 Windows（如 GitHub `windows-latest`）控制台编码是 cp1252；直接 `print("中文")` 会抛 `UnicodeEncodeError`。
- `src/jcevns/cli.py`、`scripts/build.py`、`scripts/build_exe.py` 都含有 `_ensure_console_encoding()`；当前编码无法表示中文时切到 UTF-8。不要删掉。
- `.github/workflows/release.yml` 顶层设置了 `PYTHONUTF8: "1"`。修改构建脚本时不要随意移除。

## 7. 测试、构建与发布

测试（Python 3.15、Windows PowerShell 5.1、Git Bash 实测）：

```powershell
py -m unittest discover -s tests -v
```

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

- 当前共 105 项；涉及 PowerShell 5.1 当前会话切换、伪造 winreg 写入、伪造 `vcvars64.bat` 捕获和假 VS 目录解析的测试只在 Windows 运行，bash/global 脚本测试在 Linux/macOS/Git Bash 可运行。`global --clear` 的 Windows 清理用假 winreg 测试，POSIX 清理用临时 home 与真实文件测试；`del` / `clear` 的确认交互用 mock input 测试，覆盖 y/Y/回车同意与其它输入取消；帮助测试覆盖总帮助内容、所有帮助入口等价、version 子命令和 run 的 `--` 后 `--help` 交给子进程。
- 测试必须通过 `JCEVNS_CONFIG_DIR` 隔离配置；不要读取或修改真实用户配置、用户环境变量或真实注册表。Windows 注册表写入用假 `winreg` 测试。
- 修改行为至少补相应单元测试；涉及真实 Shell、真实编译器、真实 CMake 的改动要说明手工验证结果。

本地构建：

```powershell
py scripts\build.py
py scripts\build_exe.py
```

- `result/` 是本地构建目录，已被 `.gitignore` 忽略；不要提交里面的 wheel/exe/zip。
- wheel 构建也支持 `pip wheel`；exe 构建需要 `pip install ".[exe]"`（PyInstaller）。PyInstaller 必须在目标平台上运行，不能交叉编译。
- 2027-01-02 时本机 `result/` 有 `jcevns-0.4.1-py3-none-any.whl`、`jcevns.exe`、`jcevns-0.4.1-windows-x64.zip`（Windows 本机构建）。

自动发布：

- `.github/workflows/release.yml` 触发条件：push `v*` tag。
- `prepare` 校验 tag 必须等于 `v` + `pyproject.toml` 的 `[project].version`，不一致直接失败。
- 构建 job：`build-wheel`；`build-exe` 的 Windows/Linux/macOS 矩阵；可选 `build-macos-intel`（`continue-on-error: true`）。
- `release`：`needs` 包含 prepare / build-wheel / build-exe / build-macos-intel，并用 `always()` + 前三个结果判断；必须有 `actions/checkout@v4`（`gh release` 需要 Git 仓库上下文），不能加回依赖本地 tag 的 `--verify-tag`。
- 工作流权限：`contents: write`、`actions: read`。Release 由 `gh release create` / `gh release upload --clobber` 创建或更新。
- 版本号要同时修改 `pyproject.toml` 和 `src/jcevns/__init__.py`，并按需同步 README 中带版本号的例子。不要在成功发布后移动已有 tag；新版本用新 tag。
- 正常发布流程：提交并推送 `main` → 创建 `vX.Y.Z` tag 并推送 → 等 Actions 全部成功 → 检查 Release 资产。
- v0.1.0 发布历史中有多次失败运行（中文编码、Release job 缺 checkout），最终已在 v0.1.0 修复并成功；v0.1.1 更新了 LICENSE 版权；v0.1.2 增加了 mingw32-make / make / gmake 构建器支持；v0.2.0 增加了完整 MSVC 支持（vcvars64 环境、额外变量切换清理）与 NMake / JOM / MSYS Makefiles / Visual Studio 生成器、显式 `--generator` 和 build presets；v0.3.0 增加了 `global --clear` 持久环境清理命令；v0.4.0 把 C/Cpp 拆成独立语言，命令改用语言位置参数，配置升级到 schema v2，环境变量改为 `JCEVNS_<LANG>_*` 前缀，支持多语言共存和 `del`/`clear` 的语言过滤与 y/n 确认；v0.4.1 重做帮助系统（总帮助列全部命令和 help/version 用法，分命令帮助说明必填/可选/语言字段/规则/示例，`help 命令`、`--help 命令`、`命令 --help`、`命令 -h` 等价）并新增 `jcevns version` 子命令。

## 8. 已知限制 / TODO

- 目前只注册 C 和 Cpp 两种独立语言（环境前缀 `C`、`CPP`；内部 code `c`、`cpp`）；Java、Python、Rust、Go、C# 等还没有适配器，输入这些语言名会报“无法识别该语言”。
- 旧配置 schema v1 和旧的无前缀环境变量不兼容；`v0.4.0` 起没有迁移逻辑，需要重新 `add` kit。
- MSVC 只支持 Windows x64 的 `Hostx64\x64` 工具链和 `vcvars64.bat`；`clang-cl`、x86 / ARM64 工具链未实现。每次新进程加载 vcvars64 约需 1–3 秒。
- CMAKE 预设支持 Ninja、MinGW Makefiles、MSYS Makefiles、Unix Makefiles、NMake Makefiles、NMake Makefiles JOM、Visual Studio（可用 `--generator` 覆盖）。MSYS Makefiles 的自动识别依赖 make 路径含 `msys` 或位于 `usr\bin`，本机没有 MSYS make，只做了路径映射单测。
- Visual Studio 生成器要求 CMake 本身支持对应 VS 版本；本机 VS 2026 只有 VS 自带的 CMake 4.3.1 能识别 `Visual Studio 18 2026`，Qt 自带的 CMake 3.30.5 不认识。
- 同时生成 Debug/Release 的 configure preset 和 build preset；Visual Studio 的 `Debug`/`Release` 通过 build preset 的 `configuration` 区分。
- Linux/macOS 的 `global` 只处理 bash/zsh 启动文件；fish、Linux/macOS 下 PowerShell 的 `global` 未实现。每语言使用 `global-<lang>.sh` 和 `# >>> JCEVNS <PREFIX> >>>` / `# <<< JCEVNS <PREFIX> <<<` 区块。
- 未自动设置 `LD_LIBRARY_PATH` / `DYLD_LIBRARY_PATH`。
- `global --clear`（以及 `--clear --language`）只清理 Jcevns 自己写入的内容，不会恢复被 MSVC `global` 覆盖的用户原有 `INCLUDE` / `LIB` 等变量；只处理标准 bash/zsh 启动文件，非标准路径的启动文件需要手动移除对应语言的受管区块。
- Windows 上 Git Bash 等 MSYS 环境的 `use` 集成未作为支持目标（POSIX 脚本以 Linux/macOS 为准），仅 `use --ide` 生成 CMake 预设可用。
- exe 没有 Windows 代码签名 / Apple 开发者签名与公证；macOS 首次运行可能需要在 Gatekeeper 中放行。Linux 可执行文件由 ubuntu-latest 构建，对老系统 glibc 有兼容性要求。
- 独立 exe 不包含编译器、构建器（Ninja、mingw32-make 等）、Qt 或 kit 配置；新机器仍需自己安装工具链并 `jcevns add`。
- qmake：用户已明确决定不做 qmake 支持（不解析 `.pro` 文件、不把 qmake 当构建器）；qmake 项目仍可用 `use` / `run` 切换环境，但 `--ide` 只生成 CMake 预设。不要把 qmake 加回 TODO 当成待办。

## 9. 本机（用户当前 Windows 机器）交接状态

- 项目目录：`D:\ ProgramPieces\github\JCEvns`；Git 仓库 remote `origin` = `https://github.com/JokerChau/JCEvns.git`；本地 `main` 跟踪 `origin/main`。
- 本机 Python：`E:\ProEnvironments\PythonEn\python.exe`（Python 3.15.2）；JCEvns 以 editable 方式装在这个 Python 里。
- PowerShell 启动配置 `E:\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1` 固定调用这个 Python 来加载 `jcevns init powershell`；所以新开的 PowerShell 自动有 `jcevns` 函数。
- 用户明确要求**不要**把这个 E 盘 Python 或它的 Scripts 目录加入 PATH（本机还有其它环境会影响 Python）。
- CurrentUser PowerShell 执行策略已设为 `RemoteSigned`（用户同意后设置）。
- 截至 2027-01-02，本机 `%APPDATA%\Jcevns\config.json` 仍不存在，即用户还没有添加真实 kit。
- 本机全局 Git 提交作者名仍为 `JesseMaple`，但 GitHub 推送凭据/GCM 账号是 `JokerChau`；不要把这个和 LICENSE 版权持有者混淆。修改 Git 作者配置前先问用户。
- 旧仓库 `https://github.com/JesseMaple/JCEvns` 已弃用；不要往那里推送。
