# 影匣 CineVault

> 把文件、文件夹加密后封进一段普通视频的片尾——画面照常播放，只有握着你的签名密钥的人才能看到里面有什么并还原。

**CineVault（影匣）** 是一个 Windows 本地隐私工具：把一个或多个文件 / 文件夹打包、逐条加密，追加到 MP4 / MOV / M4V / MKV / WebM 视频的片尾。视频画面与音轨一个字节都不改；封装后的胶片拖回软件，用签名密钥即可解锁并还原原始文件与目录结构。

发布版是一个 **Rust 单文件可执行程序** `cinevault.exe`（内嵌已冻结的运行环境，无需安装 Python）；源码同时保留完整的 Python 后端与 Web 前端。详细用法见 [CineVault/使用说明.md](CineVault/使用说明.md)。

---

## ⚠️ 免责声明 / Disclaimer

**使用本项目即表示你已阅读、理解并同意以下全部内容：**

1. **仅供合法用途与学习研究**：本项目用于个人数据隐私保护、密码学/容器格式学习与合法的文件传输。你不得利用本项目存储、传输、传播任何违反所在地法律法规的内容，或侵犯他人著作权、隐私权、名誉权等合法权益的内容。
2. **不得用于规避规则或审查**：本项目不提供、不承诺任何“躲避平台审核 / 检测 / 风控 / 取证”的能力。请勿将本工具用于规避平台服务条款、内容审核、安全检测、版权保护或任何监管要求；由此产生的一切后果由使用者自行承担。
3. **可检测性**：封装会在视频片尾追加一个标准 MP4 `free` box，文件体积与哈希都会改变；结构化扫描、数字水印/DLP、平台转码都可能发现异常或直接丢弃片尾数据。本项目**不保证**胶片“不可被发现”或“隐写到无法察觉”，它只保证没有签名密钥的人**读不懂内容与清单元数据**。
4. **密码学边界**：“抗量子”指采用 X25519 + ML-KEM-768、Ed25519 + ML-DSA-65 混合算法以应对已知量子算法威胁，不等于绝对安全；不防御实现漏洞、侧信道、供应链攻击、被控设备、内存/截屏取证或密钥泄露。旧版 v1/v2 胶片仅使用经典算法。
5. **密钥即一切**：软件不保存密码本、没有后门、没有云端找回。签名密钥（`SGK1-…` 或导出的 `.sgkey`）或封装时显示的条目密码一旦丢失且无备份，对应胶片**永久无法还原**。请自行离线备份。
6. **按现状提供（AS IS）**：本软件不附带任何明示或默示担保，包括适销性、特定用途适用性与不侵权担保。作者与贡献者不对因使用或无法使用本软件造成的任何直接、间接、附带或后果性损失（包括数据丢失、密钥泄露、账号/平台处罚、法律纠纷）承担责任。
7. **合规责任自负**：部分国家/地区对加密软件、隐写技术或数据传输有额外规定；下载、安装或使用前请自行确认所在地法律。继续使用即视为你已获得相应授权并自行承担全部责任。

**English (summary):** CineVault is provided “AS IS” for lawful personal privacy and educational use only. You are solely responsible for complying with all applicable laws, third-party rights and platform terms. Do not use it to hide illegal content or to evade moderation, security screening, copyright enforcement or lawful investigation. The project makes no guarantee of undetectability; appended data changes file size/hash and may be detected or stripped by transcoding. Cryptography is not absolute; losing the signing key means permanent data loss. The authors accept no liability for any misuse or damages.

---

## 功能

- **把文件/文件夹封进视频**：每个条目独立随机 24 位密码（约 120 bit 熵），`scrypt` 派生密钥，`AES-256-GCM` 加密；原视频画面、音轨、原有元数据零改动。
- **v3 隐私清单**：档案号、封装时间、条目数量、每条大小/偏移、密码封装全部再用签名种子派生的密钥加密；没有签名密钥的人看不到“有几条、每条多大、何时封的”。
- **混合后量子**：密码封装 `X25519 + ML-KEM-768`；清单 `Ed25519 + ML-DSA-65` 双签名；同一把 `SGK1-…` 密钥串 / 指纹完全兼容旧片。
- **低调容器**：片尾包在标准 MP4 `free` box 中，新胶片不含 `CINEVAULT` / `CVLTVID` 等品牌字样；播放器忽略它，照常播放。
- **哈希式默认命名 + 原目录默认**：输出胶片默认名为 32 位随机十六进制（如 `c2795ebc…46e2.mp4`），默认还原目录为 16 位哈希名，不暴露原文件名或用途；原生窗口里拖入/选择的外壳、条目、胶片直接用原路径（不再整份复制，浏览器回退模式才上传到下载/桌面）。**封装输出胶片默认落在「封存条目」第一个条目所在目录**（同目录加条目文件名不变，移除第一个条目自动跟随新第一个条目；无条目时用外壳目录兜底，手动改过后不再覆盖）；**提取默认还原目录落在所拖入胶片所在文件夹**。
- **资源管理器直达：右键菜单 + MP4 / .dll「打开方式」**：① 右键任意 `.mp4` / `.dll` →「显示更多选项」→「用影匣提取隐藏文件」（写入 `HKCU\Software\Classes\SystemFileAssociations\.mp4\shell\CineVaultExtract`）；② 把影匣加入 MP4 与 `.dll` 的「打开方式」列表（注册 `CineVault.Film` ProgID、`Applications\cinevault.exe`、`.mp4` / `.dll` 的 `OpenWithProgids` / `OpenWithList` 与 RegisteredApplications/Capabilities，**不修改默认打开程序**），之后右键 MP4 →「打开方式」→「影匣 CineVault」即可直接提取；在「打开方式」里勾选「始终使用此应用打开 .mp4 / .dll」后，双击也会直接静默提取。两种入口都无需打开主界面，直接把条目还原到视频所在的同一个文件夹（重名自动改名），只用当前签名密钥，全部只写当前用户注册表（无需管理员权限），启动时自动登记并跟随当前 exe 位置，可在「提取」页右侧分别开关。提取用静默命令行 `cinevault.exe --extract "<video>"` 完成，只有失败时才弹窗说明原因。
- **两种输出格式：MP4 胶片 / `.dll` 透明加密容器**：默认仍是把数据追加进视频片尾的 MP4 胶片；封装页「输出格式」可切换为 **`.dll` 影匣加密容器**——独立文件，**不依附外壳、不伪装成媒体/文档、不往别的文件里夹带数据**：`[64B 文件头 CINEVDL1] + [payload] + [加密清单] + [footer]`。加密/后量子封装/清单双签名/元数据隐藏与 v3 胶片完全一致，只认你的签名密钥；没有外壳复制，体积只比明文多几 KB 到几十 KB，速度更快；同样支持 3.8 GB 自动分卷（`名称-01.dll`、`-02.dll`…）。`.dll` 是影匣专用格式，不是通用压缩包，需要影匣（或持有对应签名密钥的影匣）才能打开；它只是用了 `.dll` 扩展名的加密数据，**不是可加载的 Windows 动态库**，杀毒软件或平台可能按 DLL/加密文件规则扫描，是否允许以其规则为准。
- **自动分卷（默认单卷上限 3.8 GB，按总量平分）**：封装结果超过上限时按**总大小平分**成 N 卷（例如总成品约 6 GB、上限 3.8 GB → 2 卷各约 3 GB，而不是先塞满 3.8 GB 再剩 2.2 GB），每卷只要不超过上限即可、不要求完全一样大。文件名为 `名称-01.mp4`、`名称-02.mp4`…（`.dll` 容器为 `-01.dll`、`-02.dll`…；上限可在封装页调整，0 = 不分卷）。每卷都是带完整可播放外壳的 MP4 + 自己的密文段与双签名清单，密文按卷序拼接；拖入任意一卷提取时，会在该卷所在目录及其上级目录（例如 Workshop 的 `431960`，含其中其他物品文件夹）自动找齐同名分卷，校验签名、卷号与同一封装 ID 后合并还原；缺卷时列出还缺哪几卷并拒绝合并，不会产出残缺文件。右键「用影匣提取隐藏文件」对分卷同样生效。
- **单遍流式封装**：边打包边加密直接写入成品，大文件只读一遍源、写一遍成品（512 MB ≈ 1 秒，2.2 GB ≈ 5 秒；还原约 2 倍）。
- **兼容旧片**：自动识别 v1（X25519/Ed25519 明文清单 + `uuid` 帧）、v2（后量子 + 明文清单）、v3（当前默认）。
- **本地安全**：只监听 `127.0.0.1` 随机端口；校验 `Host`/`Origin` 防 DNS rebinding；除 `/api/ping` 外所有 `/api/*` 要求 `X-CineVault: 1`；取密钥接口仅 POST；响应带 `nosniff` / `X-Frame-Options: DENY`。
- **原生窗口 + 真实路径拖入**：默认使用 WebView2 原生桌面窗口（pywebview），无控制台黑窗、无浏览器标签页；关闭窗口即退出服务。拖入文件时通过 WebView2 `postMessageWithAdditionalObjects` → `CoreWebView2File.Path` 取得真实磁盘路径（经 `/api/native_drop` 队列交付前端），大文件不再上传复制。
- **安静且快速的启动器**：Rust 启动器编译为 GUI 子系统（双击不闪任何 CMD 窗口），后端以 `CREATE_NO_WINDOW` 拉起；PyInstaller 后端采用 **onedir** 模式打包进压缩包，**每个版本只解包一次**（带 `.ready` 校验），之后启动无需再解压，实测热启动约 0.6 秒出现窗口。唯一外部 crate 是纯 Rust 的 `miniz_oxide`（解压内嵌 ZIP）。

> 本项目**不是**把加密算法用 Rust 重写：加密、容器、打包与本地服务仍在 `CineVault/core.py`、`CineVault/app.py`，Rust 部分是单文件分发启动器。这样做的目的是便于分发、无需用户安装 Python，同时保留已经过测试的完整实现。

## 架构

```
cinevault.exe  (Rust launcher, src/main.rs)
  ├─ 内嵌 runtime/bundle.zip  (PyInstaller onedir: Python 3.13 + cryptography + pywebview + 前端资源)
  ├─ 每版本仅解包一次到 %LOCALAPPDATA%\CineVault\runtime\<版本>\（.ready 标记，后续启动 0 解压）
  └─ 以 CREATE_NO_WINDOW 拉起后端，CINEVAULT_DATA 指向 %LOCALAPPDATA%\CineVault\data
        ├─ 127.0.0.1:<随机端口> 本地 HTTP 服务 + 任务进度
        └─ 原生桌面窗口（WebView2，无地址栏/标签页）；不可用时回退系统浏览器
```

- 升级/替换 `cinevault.exe` 不会丢密钥：数据固定放在 `%LOCALAPPDATA%\CineVault\data`（可用环境变量 `CINEVAULT_HOME` 覆盖根目录、`CINEVAULT_DATA` 覆盖数据目录）。
- 源码运行仍可双击 `CineVault\启动影匣.bat`（需要系统有 Python 3.11+ 64 位）。

## 快速开始

### 方式一：下载发布版（推荐）

从 [Releases](../../releases) 下载 `cinevault.exe` 双击运行。首次启动会在 `%LOCALAPPDATA%\CineVault` 下释放运行环境，然后**直接弹出原生应用窗口（WebView2，无地址栏/标签页/控制台）**；关闭窗口即退出。若系统没有 WebView2 运行时会自动回退到默认浏览器；可用 `--browser` 强制浏览器模式，`--no-browser` 只起本地服务。

> 发布包**不包含任何视频素材**。想预置默认外壳胶片：把自己拥有使用权的视频命名为 `default_shell.mp4` 放到 `%LOCALAPPDATA%\CineVault\assets\`（免重建），或用 `build.ps1 -IncludeDefaultShell` 把 `CineVault\assets\default_shell.mp4` 嵌入 exe。

### 方式二：从源码构建（Windows 10/11 x64）

前置：Python 3.11+（64 位，含 tkinter 更佳）、Rust（stable，MSVC 工具链）、PowerShell。

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
# 或者直接双击 build.bat
```

脚本会依次：安装 `cryptography` / `pywebview` 到 `CineVault\vendor` → 运行核心自测 → 用 PyInstaller **onedir** 冻结后端 → `scripts\pack_runtime.py` 打成 `runtime\bundle.zip` → `cargo build --release`（内嵌该 ZIP）→ 产出 **`dist\cinevault.exe`**（单文件，无需 Python）。

常用参数：`-SkipTests` 跳过构建前自测；`-IncludeDefaultShell` 把 `CineVault\assets\default_shell.mp4` 一并打入运行环境（仅在你拥有该视频分发权时使用）。

### 方式三：只运行 Python 源码

```bat
py -3 -m pip install --target CineVault\vendor -r requirements.txt
CineVault\启动影匣.bat
```

## 使用

1. 打开界面 →「封装」页：选择/拖入一段普通视频作外壳（可选），再把要封存的文件或文件夹拖进来。
2. 点「封装并签名」：完成后会**一次性**显示每个条目的独立密码票根；软件不保存密码本。
3. 到「密钥」页导出 `.sgkey` 离线备份——这是最重要的一步。
4. 还原：把封装后的胶片拖回「提取」页，用同一把签名密钥解锁清单、查看密码并还原；重名自动改名，空文件/空目录/目录结构保留。

完整说明、常见问题、安全边界与算法参数见 **[CineVault/使用说明.md](CineVault/使用说明.md)**。

## 安全模型与已知限制

| 能保护 | 不能保护 |
| --- | --- |
| 视频里没有明文密码、文件名、文件内容 | 文件体积/哈希变化，片尾多出一个高熵 `free` box，可被结构化扫描发现 |
| v3 胶片连条目数量、每条大小、封装时间都加密（仅签名密钥可解） | 平台转码/重封装会直接丢弃片尾数据，导致无法还原 |
| 另一种密钥无法解锁 v3 任何条目信息或内容 | 本机被控、键盘记录、内存/截屏取证、系统级恶意软件 |
| 新旧片均做完整性与来源验签（Ed25519 / ML-DSA-65） | 签名密钥丢失且无备份、也未记录条目密码 → 永久无法恢复 |
| 本地 HTTP 接口做了 Host/Origin 校验、`X-CineVault` 请求头校验，取密钥仅 POST | 对抗有组织取证、流量分析、隐写检测（StegExpose 等） |

- 不要用本工具逃避平台审核、版权检查或法律调查。
- v3 胶片不支持“另一把密钥 + 手动输入条目密码”的旧兜底；必须导入封装它的那把签名密钥。
- 外壳视频只支持 MP4 / MOV / M4V / MKV / WebM；MKV/WebM 不解析分辨率与时长。

## 测试

```bat
py -3 tests\selftest.py      :: 核心：66 项（放 _tools 下 ffmpeg.exe 可加 2 项解码验证）
python tests\apitest.py      :: 接口集成：55 项（py -3 下跳过 1 项弹保存框测试 → 54 项）
```

测试只写 `tests\out*` 与独立的 `tests\data_api\`，不会触碰 `CineVault\data\identity.json`。

## 项目结构

```
Cargo.lock                      Rust 依赖锁定（仅 miniz_oxide / adler2，用于解压内嵌 ZIP）
Cargo.toml                      Rust 启动器（GUI 子系统，无控制台窗口）
src/main.rs                     首次解包内嵌运行时（含最小 ZIP 读取/安全路径检查）并静默启动后端
scripts/pack_runtime.py         把 PyInstaller onedir 输出打成确定性 ZIP
build.ps1 / build.bat           一键构建：PyInstaller onedir 冻结 + 打包 + cargo build --release
runtime/bundle.zip              构建中间产物（压缩后的后端目录，不入库）
dist/                           产物 cinevault.exe（不入库）
CineVault/
  app.py / core.py              本地服务、加密、容器、打包/还原
  web/                          单页前端（原生 HTML/CSS/JS）
  assets/README.md              默认视频放置说明（视频不入库）
  启动影匣.bat / 使用说明.md
tests/                          selftest.py / apitest.py / fixtures
.github/workflows/build.yml     GitHub Actions：测试 + 构建 Windows 单文件并通过 artifact 发布
```

## 许可与第三方组件

- 本项目代码以 [MIT License](LICENSE) 发布。
- 依赖与运行时组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（`cryptography` Apache-2.0/BSD-3-Clause、PyInstaller GPL-2.0-or-later with bootloader exception、Python PSF License）。

## 安全披露

如果发现安全漏洞，请勿在公开 Issue 中贴出可用于还原他人胶片的样本、密钥或未修复细节；请通过 GitHub Security Advisory 私下联系维护者。
