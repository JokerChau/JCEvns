# JCEvns

JCEvns 是一个 C/C++ 开发环境切换工具：把**编译器 + 构建器（Ninja、mingw32-make 等）+ 库目录（如 Qt）**记成一套配置（下称 kit），用一条命令在终端里切换；同一套 kit 也能生成 `CMakeUserPresets.json` 给 IDE 和 CMake 使用。

当前实现支持 C/C++ 的 MinGW / GCC、Clang 与 MSVC 工具链；其它语言、clang-cl 和 fish shell 等仍留 TODO。

## 获取与安装

仓库地址：<https://github.com/JokerChau/JCEvns>。发布好的 wheel 和可执行文件在仓库的 **Releases** 页面。

| 你是谁 | 怎么拿到 | 需要什么 |
|---|---|---|
| 有 Python，想直接使用 | 从 Releases 下载 wheel；或 clone 仓库后自己构建 | Python 3.10+、pip |
| 有 Python，想改代码 / 自己打 exe | clone 仓库 | Python 3.10+、pip；打 exe 还需要 PyInstaller |
| 没有 Python | 从 Releases 下载对应系统的独立可执行文件压缩包 | 不需要 Python、pip 或源码 |

JCEvns 是纯 Python 项目，没有第三方运行依赖，不需要编译 C/C++ 代码。

### 有 Python：从 Releases 下载 wheel 安装

在 Releases 页面下载 `jcevns-<版本>-py3-none-any.whl`，然后在下载目录执行：

```powershell
py -m pip install --no-index "jcevns-0.3.0-py3-none-any.whl"
```

```sh
python3 -m pip install --no-index jcevns-0.3.0-py3-none-any.whl
```

`--no-index` 表示不访问网络索引；wheel 没有依赖，所以可以在离线环境安装。安装后如果 Python 的 `Scripts`（Windows）或 `bin` 目录在 PATH 里，可以直接写 `jcevns ...`；否则用 `py -m jcevns ...` 或 `python3 -m jcevns ...`。

### 有 Python：clone 仓库

```powershell
git clone https://github.com/JokerChau/JCEvns.git
cd JCEvns
py -m pip install -e .
```

```sh
git clone https://github.com/JokerChau/JCEvns.git
cd JCEvns
python3 -m pip install -e .
```

`pip install -e .` 需要 pip 取得构建后端 setuptools。如果当前解释器没有 setuptools 且不能联网，这一步会失败；这时先安装 setuptools，或者改用 `pip install --no-build-isolation -e .`，或者直接用 Releases 里的 wheel。

### 自己构建 wheel

```powershell
py scripts\build.py
```

```sh
python3 scripts/build.py
```

wheel 会输出到 `result/`。脚本优先使用当前解释器已有的 setuptools 进行离线构建；缺失时改用 pip 隔离构建（可能需要联网）。

### 自己打包当前系统的独立可执行文件

```powershell
py -m pip install ".[exe]"
py scripts\build_exe.py
```

```sh
python3 -m pip install ".[exe]"
python3 scripts/build_exe.py
```

产物在 `result/`：`jcevns.exe`（Windows）或 `jcevns`（Linux/macOS），以及带 README/LICENSE 的压缩包。PyInstaller 不能跨平台交叉编译，Windows / Linux / macOS 的 exe 必须在各自系统上构建。

`result/` 是本地构建输出目录，不提交进 Git；GitHub Releases 里的产物由 `.github/workflows/release.yml` 在打 tag 时自动构建上传。

没有 Python 的用户不需要源码：直接去 Releases 下载 `jcevns-<版本>-windows-x64.zip`、`jcevns-<版本>-linux-x64.tar.gz` 或 `jcevns-<版本>-macos-arm64.tar.gz`（Intel Mac 额外有 `macos-x64`）。解压后运行里面的可执行文件即可。

本文档后面的示例统一写 `jcevns`。如果是独立 exe，把 `jcevns` 换成 `jcevns.exe`（Windows）或 `./jcevns`（Linux/macOS）；如果 wheel 安装后命令不在 PATH，换成 `py -m jcevns` / `python3 -m jcevns`。

## 快速开始

用一套已有的 MinGW + Ninja + Qt 举例：

```powershell
jcevns add --language C --kitname myCEnv --compiler "C:\toolchains\mingw64" --constructor "C:\tools\ninja.exe" --library "C:\Qt\6.12.0\mingw_64"
jcevns use myCEnv
jcevns run myCEnv -- g++ --version
```

`--compiler` 可以给编译器根目录（含 `bin\`）、`bin` 目录或 `g++.exe`/`gcc.exe`/`clang++.exe`/`clang.exe`/`cl.exe` 本身；MSVC 还可以给包含 `cl.exe` 的工具链目录或 Visual Studio 安装根目录。`--constructor` 可以给 `ninja.exe`、`mingw32-make.exe`、`make.exe`/`gmake.exe`、`nmake.exe`、`jom.exe`、`MSBuild.exe`，或包含这些构建器的目录。配置里最终统一保存可执行文件的完整路径。

## 命令

| 命令 | 作用 |
|---|---|
| `jcevns help [命令]` | 看总帮助或某个命令的帮助 |
| `jcevns add ...` | 添加一套 kit，写入配置文件 |
| `jcevns set ...` | 修改已有 kit 的字段或改名字 |
| `jcevns del KIT...` / `jcevns del --all` | 从配置里删除 kit |
| `jcevns clear KIT...` / `jcevns clear --all` | 清空 kit 的所有字段，但保留名字 |
| `jcevns use KIT [--ide]` | 在当前终端加载 kit；`--ide` 生成 CMake 预设 |
| `jcevns global KIT` | 把 kit 写成新的终端 / IDE 默认环境 |
| `jcevns global --clear` | 清理 Jcevns 写入的用户级持久环境（保留 kit 配置） |
| `jcevns init SHELL` | 输出 shell 集成脚本（辅助命令） |
| `jcevns shell KIT` | 打开一个已加载 kit 的新终端（辅助命令） |
| `jcevns run KIT -- 命令...` | 临时用 kit 的环境运行一条命令（辅助命令） |

### add

```text
jcevns add --language LANG --kitname NAME --compiler PATH --constructor PATH [--library PATH ...] [--generator NAME]
```

- `--language, -l`、`--kitname, -k`、`--compiler, -c`、`--constructor, -b` 必填。
- `--library, -L` 可选，可以跟多个目录，也可以重复写多次；省略表示没有库。
- `--generator, -g` 可选：显式指定 CMake 生成器（如 `Visual Studio 18 2026`、`MSYS Makefiles`）；省略时按构建器名称自动判断。
- 语言 `C`、`C++`、`cpp`、`cxx` 视为同一个语言；目前只实现 C/C++。输入 Java、Python 等暂时没实现的语言会输出 `仍在开发中`，不会写入配置。
- `--kitname` 后面是**普通名称**，例如 `myCEnv`；只能含字母、数字、下划线、点、连字符和加号，不能有空格或路径分隔符。
- 名字已存在时输出 `该配置已存在`，不会覆盖原有配置。

### set

```text
jcevns set --kitname 已有名称 [--new-name 新名称] [--language LANG] [--compiler PATH] [--constructor PATH] [--library PATH ...] [--generator NAME]
```

- `--kitname, -k` 指定**要修改的已有 kit**。
- `--new-name, -n` 给它改名；新名字不能与配置里已有名字相同。
- `--language, -l` 可以补回语言（`clear` 之后重新配置时需要）。
- `--library, -L` 一旦出现就是**全量替换**：原来的库全部删掉，以这次给的为准；只写 `-L` 不带值表示清空库。
- `--generator, -g` 修改该 kit 的显式 CMake 生成器；传空字符串 `""` 可恢复按构建器自动判断。
- 至少指定一个要修改的内容，否则报错。

### del / clear

```text
jcevns del KIT [KIT ...]
jcevns del --all
jcevns clear KIT [KIT ...]
jcevns clear --all
```

- `del` 是从记录里抹掉整套 kit；`clear` 是把 kit 的语言、编译器、构建器、生成器覆盖、库全部清空，**名字保留**。
- 只要出现 `--all`（`-a`），后面无论写没写 kit 名字，都会作用于全部 kit；名字会被忽略。
- 指定的名字不存在时命令返回错误，并且不修改配置。
- `clear` 后的 kit 不能直接 `use`，需要先用 `set` 重新填好语言、编译器、构建器。

### use 与 CMake 预设

```text
jcevns use KIT
jcevns use KIT --ide
```

`use` 只改变当前终端的环境变量，不改配置文件。它需要在终端里加载一次 shell 集成（见下一节），因为普通子进程改不了父终端的环境变量。

`use KIT --ide` 会在**当前工作目录**生成或合并 `CMakeUserPresets.json`：

- 为这套 kit 生成 `jcevns-<kit>-debug`、`jcevns-<kit>-release` 两个 configure preset，以及对应的 `jcevns-<kit>-debug-build` / `jcevns-<kit>-release-build` build preset；
- 写入编译器绝对路径（MSVC 不写，由 CMake 在环境中探测）、构建器的 `CMAKE_MAKE_PROGRAM`（Visual Studio 生成器不写）、库目录的 `CMAKE_PREFIX_PATH`、`CMAKE_EXPORT_COMPILE_COMMANDS=ON`；
- 只覆盖同名预设，保留文件里其他人或其它 kit 的预设；
- 按构建器自动选择 CMake 生成器：`ninja`/`ninja-build` → `Ninja`，`mingw32-make` → `MinGW Makefiles`，`make`/`gmake` → Windows 下通常 `MinGW Makefiles`、MSYS 路径（如 `msys64\usr\bin\make.exe`）下 `MSYS Makefiles`、类 Unix 下 `Unix Makefiles`，`nmake` → `NMake Makefiles`，`jom` → `NMake Makefiles JOM`，`msbuild` → 按所在 Visual Studio 版本推断（例如 `Visual Studio 18 2026`）；
- 可用 kit 的 `--generator`（add/set 的选项）显式覆盖自动判断，例如 `--generator "MSYS Makefiles"`；
- MSVC 的 makefile 类生成器（NMake/JOM/Ninja 等）会在 configure 和 build preset 中带有 vcvars64 的 `INCLUDE`、`LIB`、`LIBPATH`、`PATH` 等环境；Visual Studio 生成器是多配置的，build preset 带 `Debug`/`Release` 的 `configuration`。

> 原计划里写的文件名是 `CMakeUserPresets.txt`，但 CMake 只识别 `CMakeUserPresets.json`；这里按 CMake 的实际要求使用 `.json`。

之后在命令行可以直接：

```powershell
cmake --preset jcevns-<kit>-debug
cmake --build --preset jcevns-<kit>-debug-build
```

IDE（CLion、VS、CMake Tools 等）读取预设即可，不需要把编译器 / Qt 路径写进 `.idea`、`.vs`、`.vscode`。

MSVC 示例：

```powershell
jcevns add --language C++ --kitname msvc2026 `
  --compiler "C:\Program Files\Microsoft Visual Studio\...\VC\Tools\MSVC\...\bin\Hostx64\x64\cl.exe" `
  --constructor "C:\Program Files\Microsoft Visual Studio\...\VC\Tools\MSVC\...\bin\Hostx64\x64\nmake.exe"
jcevns use msvc2026 --ide
cmake --preset jcevns-msvc2026-debug
cmake --build --preset jcevns-msvc2026-debug-build
```

MSVC 的 `--compiler` 也可以给包含 `cl.exe` 的目录，或 Visual Studio 安装根目录（如 `C:\Program Files\Microsoft Visual Studio\2022\Community`）；Jcevns 会自动定位并加载 `vcvars64.bat`。Visual Studio 生成器需要 CMake 本身支持你安装的 VS 版本（例如 VS 2026 需要较新的 CMake，本机 VS 自带的 CMake 4.3.1 可用；Qt 自带的 CMake 3.30.5 不认识 `Visual Studio 18 2026`）。

没有加载 shell 集成时，`jcevns use KIT --ide` 仍会生成预设，但会明确提示当前终端的环境变量没有切换。

### global

```text
jcevns global KIT
```

`global` 把 kit 写入用户级持久配置，给**新开的终端和 IDE**使用；当前终端不会自动刷新，可以用 `jcevns use KIT` 立即切换。

用 `jcevns global --clear` 可以撤回 Jcevns 写入的持久环境（kit 配置保留，重复执行安全）：

```text
jcevns global --clear
```

- Windows：删除受管的 `JCEVNS_*` 变量；按 `JCEVNS_EXTRA_ENV` 删除 MSVC 额外变量；从用户 `Path` 去掉 `%JCEVNS_PATH%`；从 `CMAKE_PREFIX_PATH` 去掉 Jcevns 注入的目录，用户原有条目保留，清空后删除该变量。
- Linux/macOS：删除配置目录下的 `global.sh`，并从 `.bashrc`、`.bash_profile`、`.bash_login`、`.profile`、`.zshrc` 中移除受管区块，用户自己的内容保留。
- 只清理用户级持久环境，不删除 kit 配置；已经打开的终端 / IDE 需要重新打开才会刷新。
- 注意：之前被 MSVC `global` 覆盖的用户原有 `INCLUDE` / `LIB` 不会自动恢复（`--clear` 只会删除受管变量）。

**Windows**

- 写入 `HKCU\Environment`（当前用户的用户环境变量），并广播设置变更。
- 用户 `Path` 中只加入一次 `%JCEVNS_PATH%`。以后切换 kit 只改 `JCEVNS_PATH` 等变量的值，不需要再改用户 `Path`。
- 会更新 `JCEVNS_KIT`、`JCEVNS_PATH`、`JCEVNS_HOME`、`JCEVNS_COMPILER`、`JCEVNS_CONSTRUCTOR`、`JCEVNS_LIBRARIES`、`JCEVNS_CMAKE_PREFIX_PATH` 等变量。
- MSVC kit 还会写入 `INCLUDE`、`LIB`、`LIBPATH` 等 vcvars64 环境，并用 `JCEVNS_EXTRA_ENV` 记录受管变量名；切换 kit 时删除新 kit 不再需要的旧变量。
- `CMAKE_PREFIX_PATH` 会保留用户原来的其它条目，去掉上一个 kit 注入的库目录后加入新 kit 的库目录。

**Linux / macOS**

- 写入配置目录下的 `global.sh`（Linux 默认 `~/.config/jcevns/global.sh`，macOS 默认 `~/Library/Application Support/JCEvns/global.sh`）；
- 在登录 shell 的启动文件里维护一段带 `# >>> JCEVNS >>>` / `# <<< JCEVNS <<<` 标记的区块，区块只负责 source 这个 `global.sh`；
- 支持 bash（Linux 写 `~/.bashrc`，macOS 写已有的 `~/.bash_profile` / `~/.bash_login` / `~/.profile`，都没有时写 `~/.bash_profile`）和 zsh（`~/.zshrc`）；具体选哪个由环境变量 `SHELL` 决定；
- 每次新开 shell，`global.sh` 自己会去掉上一个 kit 注入的目录再加入新目录，不会越累越长；
- fish、以及在 Linux/macOS 上用 PowerShell 持久化 `global` 还没实现（见 TODO）。

### shell 与 run

不想加载 shell 集成时，也可以：

```powershell
jcevns shell myCEnv
jcevns shell myCEnv --shell cmd
jcevns run myCEnv -- g++ --version
jcevns run myCEnv -- cmake --build out\build
```

`shell` 打开一个继承好 kit 环境的新终端；`run` 只让这一条命令使用 kit 环境，退出后当前终端不变。两者都不修改当前终端。

## shell 集成（让 `use` 在当前终端生效）

`init` 会生成一个 shell 函数：从源码 / wheel 运行时，函数调用当前 Python 的 `-m jcevns`；从独立 exe 运行时，函数**直接调用这个 exe**（通过 `sys.frozen` 自动识别，不再依赖 Python）。把对应的一行加入 shell 的启动文件，重开终端即可。

### PowerShell（Windows PowerShell 5.1 / PowerShell 7，Windows / Linux / macOS）

源码 / wheel 安装时，在 PowerShell 里执行一次，把加载行写入 `$PROFILE`：

```powershell
$profileDir = Split-Path $PROFILE
if (-not (Test-Path $profileDir)) { New-Item -ItemType Directory -Force $profileDir | Out-Null }
Add-Content -Path $PROFILE -Encoding utf8 -Value 'Invoke-Expression (& py -m jcevns init powershell | Out-String)'
```

（如果 `jcevns` 已经在 PATH 里，把 `py -m jcevns` 换成 `jcevns`；Linux/macOS 上用 `python3 -m jcevns` 或 `jcevns`。）

重开终端，或执行 `. $PROFILE`。之后：

```powershell
jcevns use myCEnv
```

当前窗口里的 `JCEVNS_*`、`PATH`、`CMAKE_PREFIX_PATH` 就会立即更新；切换时旧 kit 的目录会被移除。`help`、`add` 等其它命令照常直接传给 JCEvns。

**独立 exe**：假设 exe 在 `C:\Tools\Jcevns\jcevns.exe`，在 `$PROFILE` 里加入：

```powershell
Invoke-Expression (& 'C:\Tools\Jcevns\jcevns.exe' init powershell | Out-String)
```

重开终端或执行 `. $PROFILE` 后即可使用 `jcevns use ...`，不需要 Python。exe 移动位置后要同步改这一行。

### bash（Linux / macOS）

在 `~/.bashrc` 中加入：

```sh
eval "$(jcevns init bash)"
```

如果 `jcevns` 命令不在 PATH：

```sh
eval "$(python3 -m jcevns init bash)"
```

**独立 exe**（假设在 `/opt/jcevns/jcevns`）：

```sh
eval "$('/opt/jcevns/jcevns' init bash)"
```

### zsh（macOS 默认 shell / Linux）

在 `~/.zshrc` 中加入：

```sh
eval "$(jcevns init zsh)"
```

**独立 exe**：

```sh
eval "$('/opt/jcevns/jcevns' init zsh)"
```

重开终端后 `jcevns use myCEnv` 生效。fish 暂未实现，会提示仍在开发中。

## 自动发布流程（GitHub Actions）

工作流在 `.github/workflows/release.yml`，只在推送 `v*` 形式的 tag 时触发：

1. **prepare**：检查 tag 是否等于 `v` + `pyproject.toml` 里的 `[project].version`，不一致就直接失败；
2. **build-wheel**：构建纯 Python wheel，离线安装并运行 `python -m jcevns --version` 做自检；
3. **build-exe**：分别在 `windows-latest`、`ubuntu-latest`、`macos-latest` 上用 PyInstaller 构建 exe（当前分别产出 windows-x64、linux-x64、macos-arm64 分发包）；另外用 `macos-15-intel` 尝试构建 macos-x64，失败不影响其它平台发布；
4. **release**：下载所有构建产物，创建 GitHub Release（如果该 tag 已有 Release 则更新并覆盖同名资产）。

工作流声明了 `contents: write` 和 `actions: read` 权限。如果仓库或组织的策略禁止工作流写权限，需要在仓库设置里允许，否则最后一步无法创建 Release。

### 发布一个新版本

1. 把 `pyproject.toml` 里的 `[project].version` 改成新版本，例如 `0.3.0`，提交并推送到 `main`；
2. 打 tag 并推送：

```powershell
git tag v0.3.0
git push origin v0.3.0
```

tag 推送后 GitHub Actions 自动构建并发布。Release 中预期包含：

```text
jcevns-0.3.0-py3-none-any.whl
jcevns-0.3.0-windows-x64.zip
jcevns-0.3.0-linux-x64.tar.gz
jcevns-0.3.0-macos-arm64.tar.gz
jcevns-0.3.0-macos-x64.tar.gz      # 可选 Intel Mac，构建成功时才有
```

### 下载独立可执行文件后怎么用

- **Windows**：下载 `windows-x64.zip`，解压得到 `jcevns.exe`。可以直接运行 `jcevns.exe add ...`、`jcevns.exe use ...`；要让 `jcevns use` 改当前 PowerShell 窗口，需要在 `$PROFILE` 里用 exe 的完整路径执行 `init`（见上面的 shell 集成一节）。
- **Linux**：下载 `linux-x64.tar.gz`，解压后 `chmod +x jcevns`（tar 通常已保留权限），运行 `./jcevns ...`；在 `~/.bashrc` 中用 exe 路径执行 `init bash`。
- **macOS**：按 CPU 选择 `macos-arm64`（Apple Silicon）或 `macos-x64`（Intel），解压后运行；由于还没有 Apple 开发者签名，首次运行可能需要右键“打开”，或执行 `xattr -dr com.apple.quarantine jcevns` 去掉下载隔离标记。
- Linux 可执行文件由 GitHub 的 `ubuntu-latest` 构建，目标机器的 glibc 需要不低于构建环境；老系统建议在目标机自行运行 `scripts/build_exe.py`。
- 独立可执行文件**只包含 JCEvns 工具本身**，不包含编译器、构建器（Ninja、mingw32-make 等）、Qt 或 kit 配置。新机器仍然要先用自己的路径执行 `jcevns add`。

## 环境变量与 PATH 规则

一套 kit 会设置这些带 `JCEVNS_` 前缀的变量，避免和语言官方变量冲突：

| 变量 | 含义 |
|---|---|
| `JCEVNS_KIT` | 当前 kit 名 |
| `JCEVNS_LANGUAGE` | 语言 code（目前只有 `cpp`） |
| `JCEVNS_HOME` | 编译器根目录（`bin` 的上一级；编译器不在 `bin` 下时就是其所在目录） |
| `JCEVNS_COMPILER` | 编译器可执行文件完整路径 |
| `JCEVNS_CONSTRUCTOR` | 构建器可执行文件完整路径 |
| `JCEVNS_LIBRARIES` | 库目录列表（用当前系统路径分隔符分隔） |
| `JCEVNS_PATH` | 本 kit 要加入 PATH 的目录列表：编译器 `bin`、构建器目录、各库下存在的 `bin` |
| `JCEVNS_CMAKE_PREFIX_PATH` | 本 kit 注入的库目录列表（用于切换时清理旧的） |
| `JCEVNS_EXTRA_ENV` | 本 kit 额外注入的变量名列表（MSVC 的 INCLUDE/LIB/LIBPATH 等，用于切换时清理） |

切换时：

- `PATH`：先删掉上一条 `JCEVNS_PATH` 里的目录，再把新 kit 的目录放到最前面；用户原有的其它 PATH 条目保留。
- `CMAKE_PREFIX_PATH`：先删掉上一条 `JCEVNS_CMAKE_PREFIX_PATH` 里的目录，再把新 kit 的库目录放到最前面；用户原有的其它条目保留。

Windows 的 `global` 不直接改这些实际目录，而是让用户 PATH 里保留 `%JCEVNS_PATH%`，由 Windows 在创建新进程时展开。

## 配置文件

- Windows：`%APPDATA%\JCEvns\config.json`
- macOS：`~/Library/Application Support/JCEvns/config.json`
- Linux / 其他类 Unix：`$XDG_CONFIG_HOME/jcevns/config.json` 或 `~/.config/jcevns/config.json`
- 可用环境变量 `JCEVNS_CONFIG_DIR` 临时覆盖整个配置目录（测试用）。

格式为 JSON：

```json
{
  "version": 1,
  "kits": {
    "myCEnv": {
      "language": "cpp",
      "compiler": "C:/toolchains/mingw64/bin/g++.exe",
      "constructor": "C:/tools/ninja.exe",
      "libraries": [
        "C:/Qt/6.12.0/mingw_64"
      ]
    }
  }
}
```

`clear` 后的 kit 会把 `language`、`compiler`、`constructor`、`generator` 变为空字符串，`libraries` 变为空数组，但键名保留。

## 模块结构与扩展点

代码按职责拆开，便于后续替换或增加语言、编译器、shell：

| 文件 | 职责 |
|---|---|
| `src/jcevns/cli.py` | 参数解析、帮助、错误码与命令分派 |
| `src/jcevns/commands.py` | 各主命令的动作和输出 |
| `src/jcevns/config.py` | JSON 配置加载、校验、原子保存 |
| `src/jcevns/models.py` | Kit 数据模型 |
| `src/jcevns/paths.py` | kit 名称校验、路径规范化、配置目录 |
| `src/jcevns/languages.py` | 语言注册表；其它语言统一提示仍在开发中 |
| `src/jcevns/compilers.py` | 编译器 / 构建器路径识别、生成器映射；clang-cl 与交叉编译器 TODO |
| `src/jcevns/msvc.py` | 调用 `vcvars64.bat` 并解析 MSVC 额外环境变量 |
| `src/jcevns/environment.py` | PATH / CMAKE_PREFIX_PATH 合并与环境脚本生成 |
| `src/jcevns/shell_integration.py` | PowerShell / POSIX 集成脚本与启动 shell |
| `src/jcevns/global_env.py` | Windows 注册表、Linux/macOS 启动文件与 `global.sh` |
| `src/jcevns/presets.py` | `CMakeUserPresets.json` 生成、合并、原子写入 |
| `scripts/build.py` | 用 pip 构建 wheel 到 `result/` |
| `scripts/build_exe.py`、`scripts/entrypoint.py` | 用 PyInstaller 构建当前平台的独立可执行文件并打包到 `result/` |
| `.github/workflows/release.yml` | push `v*` tag 时构建 wheel 和 Windows / Linux / macOS exe 并发布 GitHub Release |

可扩展处在代码里用 `# TODO:` 标出，并写明了“可扩展什么”：

- 在 `languages.py` 注册新语言，并实现对应环境 / 预设规则；
- 在 `compilers.py` 增加 clang-cl、其它编译器家族（如 Intel oneAPI）；
- 在 `environment.py` 增加 Linux/macOS 动态库运行时路径；
- 在 `compilers.py` / `presets.py` 增加 Xcode、Ninja Multi-Config、Watcom 等其它 CMake 生成器；
- 在 `shell_integration.py` / `global_env.py` 增加 fish 等 shell。

## 测试

安装后（或设置 `PYTHONPATH` 指向 `src`）运行：

```powershell
py -m unittest discover -s tests -v
```

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

测试覆盖：

- 配置 JSON 读写与原子保存、kit 名称校验、路径规范化；
- `add` / `set` / `del` / `clear` / `help` 的全部规则；
- 编译器、构建器、库目录识别（GCC/MinGW、Clang、MSVC 的 VS 目录形态与 `vcvars64` 定位；Ninja、mingw32-make、make/gmake、nmake、jom、MSBuild；MSYS 路径映射）；
- MSVC 环境捕获（Windows 下用伪造的 `vcvars64.bat` 验证干净基准环境与变量解析）；
- PATH、`CMAKE_PREFIX_PATH` 和 MSVC 额外变量的切换清理（切回普通 kit 时取消 INCLUDE/LIB）；
- `CMakeUserPresets.json` 的生成、合并、版本校验与不覆盖其它预设；生成器映射与 `--generator` 覆盖；NMake/JOM/Visual Studio 的 configure + build presets；
- Windows `global` 的注册表写入计划，以及写入 / 删除流程（用假 winreg 模拟，不触碰真实用户环境）；MSVC 额外变量的写入与清理；
- `global --clear` 的清理计划与假注册表应用（只删受管变量、保留用户条目、幂等）、POSIX 启动文件受管区块移除与 `global.sh` 删除、CLI 参数校验；
- Linux/macOS 启动文件受管区块与 `global.sh` 的 PATH 切换（用 bash 实跑）；
- 本机 Windows PowerShell 5.1 的 `jcevns use` 集成（实际启动 PowerShell 验证变量已进入当前会话）。
- 冻结 exe 模式下 `init powershell` / `init bash` 直接调用 exe 而不是 `python -m jcevns`。

当前自动化测试共 89 项（在本机 Python 3.15 + Windows PowerShell 5.1 + Git Bash 下全部通过）。

额外手工验证：在本机用 PyInstaller 6.22.3 打了 Windows x64 exe，独立 exe 的 `init powershell`、`use`、`run ... -- g++ --version` 都成功。Linux / macOS 的 exe 由 GitHub Actions 在各自 runner 上构建。

MSVC 真实工具链验证（本机 VS 2026 Community + CMake 4.3.1 + Qt 6.12.0）：

- `jcevns run` 带入 vcvars64 环境后直接用 `cl.exe` 编译并运行 C++ 程序成功；
- PowerShell 中 `use` 加载 MSVC kit 后 `INCLUDE`/`LIB`/`cl` 可用，切到 MinGW kit 时 `INCLUDE`/`LIB` 被清除，再切回 MSVC 时恢复；
- 用 NMake、JOM、Visual Studio 生成器（MSBuild 自动推断）和显式 `--generator "Visual Studio 18 2026"` 生成预设，并用 `cmake --preset` + `cmake --build --preset` 配置、构建、运行成功；
- MSYS Makefiles 本机没有安装 MSYS make，只做了路径映射单元测试，未做真实构建。
- `global --clear`：本机用假 winreg 跑完整 CLI 链路，验证只删除受管变量、保留用户 `Path` / `CMAKE_PREFIX_PATH` 条目、重复执行幂等；真实用户环境当前没有 Jcevns 写入的变量，未在真实注册表上执行清理。

## 已知限制 / TODO

- 语言：目前只支持 C/C++；Java、Python、Rust、Go、C# 等注册为“仍在开发中”。
- 编译器：支持 MinGW/GCC、Clang/llvm-mingw 与 MSVC；MSVC 目前只支持 Windows x64 的 `Hostx64\x64` 工具链和 `vcvars64.bat`，`clang-cl`、x86/ARM64 工具链未实现。
- 加载 vcvars64 需要启动一次 `cmd.exe`，`use` / `run` 等构造 MSVC 环境的命令会多花约 1–3 秒（进程内按 kit 缓存）。
- CMake 预设支持 Ninja、MinGW Makefiles、MSYS Makefiles、Unix Makefiles、NMake Makefiles、NMake Makefiles JOM、Visual Studio；可用 `--generator` 显式覆盖。MSYS Makefiles 的自动识别依赖 make 路径里含 `msys` 或位于 `usr\bin`，本机未做真实构建验证。
- NMake/JOM/Visual Studio 生成器需要 MSVC 编译器；MinGW/MSYS/Unix Makefiles 不能与 MSVC 一起使用。
- Visual Studio 生成器需要 CMake 本身支持对应的 VS 版本；旧的 CMake（例如 3.30）不认识 `Visual Studio 18 2026`。
- 同时生成 Debug/Release 的 configure preset 和对应的 build preset；Visual Studio 是多配置工程，`configuration` 写在 build preset 里。
- Linux/macOS 的 `global` 只处理 bash / zsh 启动文件；fish 和 Linux/macOS 下的 PowerShell 持久化尚未实现。
- Linux/macOS 尚未自动设置 `LD_LIBRARY_PATH` / `DYLD_LIBRARY_PATH`；Qt 运行时依赖目前优先通过 PATH（Windows）或 CMake 预设解决。
- Windows 上推荐使用 PowerShell 或 cmd；Git Bash 等 MSYS 环境下的 `use` 集成没有作为第一版目标，跨平台 POSIX shell 支持以 Linux/macOS 为准。
- 独立可执行文件目前没有 Windows 代码签名 / Apple 开发者签名与公证，首次运行可能被 SmartScreen 或 Gatekeeper 提示；Linux 可执行文件的 glibc 兼容性取决于 GitHub 的 `ubuntu-latest` 构建环境。
- 独立 exe 不包含任何编译器、Qt 或 kit 配置；每台新机器仍要安装自己的工具链并运行 `jcevns add`。
- `global --clear` 只撤回 Jcevns 自己写入的内容；被 MSVC `global` 覆盖过的用户原有 `INCLUDE` / `LIB` 等变量不会自动恢复。
- qmake：用户已明确决定不做 qmake 支持（不解析 `.pro` 文件、不把 qmake 当构建器）；qmake 项目仍可用 `jcevns use` / `run` 切换编译器与 Qt 环境，但 `--ide` 只生成 CMake 预设。

## 开发交接

后续开发者或 AI 接手前请读 [AGENTS.md](AGENTS.md)：里面有项目当前状态、开发规则、Shell 集成/编码的易错点、测试与发布流程、TODO 和本机交接信息。
