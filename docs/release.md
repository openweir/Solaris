# 发布与更新

本文面向发布维护者。安装和应用内更新见 [使用指南](usage.md#更新与卸载)。

本文描述发布物和创建 Release 的工作流（第 1 节），以及界面这一侧的四件事：检查更新与下载（决策 D11）、
诊断信息导出、第三方许可证清单、订阅一键导入（决策 D6）；决策见 [decisions.md](decisions.md)。macOS 的签名与公证见
[apple/README.md](../apple/README.md)，Windows 安装器见 [architecture.md](architecture.md) 第 9 节。界面放在设置页的
「关于」分组（[ui.md](ui.md) 第 8 节）。面向用户的材料：README 的"下载与安装"、[PRIVACY.md](../PRIVACY.md) 和发布
说明的模板 `.github/release-notes.md`。

Windows 安装包由 Azure Artifact Signing 签名（D42），更新时核对校验和与签名者（第 3 节）。`solaris:`、`clash:`、`mihomo:`、
`clashmeta:` 四个 scheme 由打包向系统注册（macOS 的 Info.plist，Windows 安装器写在 HKLM，第 6 节）。

Windows 安装器采用自定义 Win32 界面（D39），由 MSVC 编译为 NSIS 的 x86 Unicode 插件；它只随安装器/卸载器
解压到临时目录，不成为应用运行时依赖。界面按实际步骤显示进度，外观见 [DESIGN.md](../DESIGN.md)「Windows 安装器」。原有静默参数保留，发布冒烟测试同时覆盖交互安装和静默升级/卸载。ARM64 上该 x86 安装引导由系统仿真运行，安装后的应用与服务原生运行。
交互安装/升级提供 GPLv3 全文与默认不选的同意项。首次安装可选择受保护的本地目录；静默安装的 `/D=<完整路径>` 必须
放在最后且不加引号，升级始终使用已登记的位置。ARM64 安装包支持替换已有 x64 安装并保留数据。复制遇到临时文件占用会有限重试；仍失败则终止安装，不启动不完整的运行时。服务启动前还会核对主程序、服务和 Cronet 的架构一致。冒烟测试覆盖含空格的自定义路径、默认路径、目录权限及文件占用后的失败恢复。

## 1. 发布物

每个版本是 GitHub 仓库 `Ember-Moth/Solaris` 的一个 Release，由发布工作流创建。界面只认下面这套约定，发布工作流
必须照此命名：

| 项目 | 约定 |
| --- | --- |
| 标签 | `v<版本>`，版本即 `pyproject.toml` 的 `version`，形如 `1.0.0`（三段数字）。预发布和草稿不提供给更新 |
| 标题与说明 | `Solaris <版本>`；说明取自 `.github/release-notes.md`，`{{version}}` 换成版本，"更新内容"在草稿里手写 |
| macOS 安装包 | `Solaris-<版本>-macos-universal.dmg`：由 `scripts/build_dmg.py` 制作，挂载后是一个固定的窗口，左边 `Solaris.app`、右边“应用程序”的快捷方式（apple/README.md 的“磁盘映像”）；磁盘映像用 Developer ID（Team `GY9ZKZMAZA`）签名、公证并 staple |
| Windows 安装包 | `Solaris-<版本>-windows-x64-setup.exe`：NSIS 安装器（architecture.md 第 9 节）。安装器、卸载器和装进去的程序用 Azure Artifact Signing 做 Authenticode 签名并加时间戳，签名者是 `Herta Network LLC`（D42）；更新时核对校验和与签名者（第 3 节第 4 步）。1.0.0 不签名（D29） |
| Windows ARM64 安装包 | `Solaris-<版本>-windows-arm64-setup.exe`：Windows 11 ARM64 原生应用、服务及匹配的 Cronet/Wintun；NSIS 引导仍为 x86，安装逻辑与签名与 x64 版相同 |
| 校验和 | `SHA256SUMS`：`sha256sum` 的输出格式，每行 `<64 位小写十六进制>  <文件名>`，覆盖本次发布的其他每个文件 |
| 源代码 | 不上传源代码包（D43）：源代码是本仓库的 `v<版本>` 标签，mihomo 和其他 Go 依赖由标签里的 `src/core/go.mod`、`go.sum` 固定；发布说明和 NOTICES 写明这些位置（第 5 节）。1.0.0 的 Release 另有 `Solaris-1.0.0-source.tar.gz`，保留不动 |

Release 上有三个安装包和 SHA256SUMS，共四个文件（1.0.0 另有源代码包）。支持 Windows x64、Windows 11 ARM64 和 macOS arm64 / x64（通用包，D2、D40）。其他平台的界面不提供
下载，「检查更新」照常显示有没有新版本。

### 1.1 发布工作流

`.github/workflows/release.yml` 在推送 `v*` 标签时运行（也可以手动运行，但只有标签才创建 Release）。每个 job 都在
`release` Environment 里，由它的审批人批准后才开始：先批准 macOS 和两个 Windows 架构的构建 job，它们成功后再批准创建 Release 的 job。

1. **macOS universal** 和 **Windows x64 / ARM64** 三个构建任务分别构建、签名、公证（macOS）安装包，Windows 的安装包还在
   runner 上装一遍、升级、卸载（architecture.md 第 10 节）。产物连同各自的 `.sha256` 存为 workflow artifact。各构建任务都把 Environment
   的机密 `SOLARIS_GOOGLE_CLIENT_ID`、`SOLARIS_GOOGLE_CLIENT_SECRET` 交给构建脚本，打包进 Google Drive 备份用的 OAuth
   客户端（storage.md 第 4 节）；没有这两个机密时给出警告，照常构建，安装包里没有 Google Drive 备份。客户端在 Google
   Cloud 里的设置见 [maintenance.md](maintenance.md) 2.8 节。

   Windows 的签名（D42）：job 有 `id-token: write`，构建完安装目录后由 `azure/login` 用 GitHub 的 OIDC 令牌以托管标识
   `id-solaris-release` 登录 Azure。它的联合凭据只认这个仓库的 `release` 环境；它只在证书配置文件上有
   「Artifact Signing Certificate Profile Signer」角色，订阅里没有角色，所以登录设 `allow-no-subscriptions` 且不选订阅。
   用到 Environment 的这些变量（不是机密）：`AZURE_CLIENT_ID`、`AZURE_TENANT_ID`、`ARTIFACT_SIGNING_ENDPOINT`、
   `ARTIFACT_SIGNING_ACCOUNT`、`ARTIFACT_SIGNING_PROFILE`；`AZURE_SUBSCRIPTION_ID` 不用。签名由 `package/windows/sign.ps1`
   调用 signtool 和 Artifact Signing 的 dlib 完成，时间戳来自 `http://timestamp.acs.microsoft.com`；签什么、怎么核对见
   architecture.md 第 10 节。签名失败、核对不过，job 就失败，不会产出未签名的安装包。
2. **release** job（只对标签运行，`contents: write`）：
   - 确认标签是 `v<pyproject.toml 的版本>`，版本是三段数字（界面只认这种，第 2 节）；
   - 取回三个安装包 artifact，用构建 job 写的 `.sha256` 核对三个安装包；`.sha256` 文件不上传；
   - 用 `sha256sum` 为三个安装包写 `SHA256SUMS`；
   - `gh release create --draft --verify-tag` 创建**草稿**，上传这四个文件。同一个标签已有 Release 时这一步失败，要先
     删掉旧的草稿再重新运行。

   `tests/test_release_workflow.py` 核对这几步：上传的正是界面要找的三个安装包和 `SHA256SUMS`，没有源代码包；发布说明
   和 NOTICES 写着第 5 节的源代码位置。

**为什么是草稿**：界面检查更新用的 `releases/latest` 跳过草稿，Release 一旦发布，所有装了 Solaris 的机器就会看到它。
审批发生在构建之前，审批人那时还看不到产物；本机又不能运行组装好的 app。所以由人从草稿下载三个安装包在真机上
试过、写好"更新内容"再发布；草稿有错可以直接删掉重来。发版的步骤见 [maintenance.md](maintenance.md) 第 4 节。

**发布说明**：模板 `.github/release-notes.md` 写下载、两个平台的安装提示（Windows 的发布者与可能出现的 SmartScreen 提示；
macOS 允许系统扩展和 VPN 配置）、源代码与许可（标签、mihomo 的提交和其他 Go 依赖在哪里，第 5 节）、隐私说明的链接。
GitHub 把正文里的换行原样显示，所以模板的段落不折行；除 `{{version}}` 以外不能有别的 `{{` 占位，否则这一步失败。

## 2. 检查更新

代码在 `src/solaris/update/`：`releases.py` 读 GitHub、`download.py` 下载与校验和、`signature.py` 校验签名，
`viewmodels/about.py` 是设置页「关于」分组的 ViewModel。

- **来源**：`GET https://api.github.com/repos/Ember-Moth/Solaris/releases/latest`，不需要认证。请求头
  `Accept: application/vnd.github+json`、`X-GitHub-Api-Version: 2022-11-28`、`User-Agent: solaris/<版本>`。
  这个接口只返回最新的正式发布，跳过草稿和预发布；仓库还没有任何发布时它回 404，界面当作已是最新版本。
  未认证的请求每个 IP 每小时 60 次，自动检查一天最多几次，够用；超限时 GitHub 回 403 或 429，界面显示
  「检查更新失败：HTTP 403」。
- **版本比较**：标签去掉开头的 `v` 后必须是 `X.Y.Z`，按三段整数比较；当前版本是 `solaris.__version__`（取自
  安装的包元数据，打包时须保留，见第 6 节）。标签不是这个形式时视为检查失败（「发布的版本号无法识别」），
  不会把它当成新版本。
- **下载地址只接受 https**，测试用的回环地址（`127.0.0.1`、`localhost`）例外。
- **自动检查**（设置项见 ui.md 第 8 节）：`update_check` 打开时，界面启动 30 秒后检查一次，之后每隔
  `update_check_hours`（每天、每 3 天、每周）检查一次。上次检查的时间不存储：界面一般连续运行很多天，每次启动多查
  一次无妨。设置改动立即重新排定下一次检查，刚打开自动检查时立即检查一次。手动检查不受这两项影响。
- **结果**写在「版本」一行的说明里：「已是最新版本 · 刚刚检查」、「有新版本 1.1.0」（右侧按钮变成「下载」，旁边
  「发布说明」链接打开 Release 页面）、「检查更新失败：…」。有新版本时只在设置页提示，不弹窗，也不打扰其他页面。

## 3. 下载、校验与安装

点「下载」后依次进行，每一步失败都停在那一步，删掉已下载的文件，原因写在说明里：

1. **选安装包**：检查更新时已按平台和架构从 Release 的资源里找第 1 节命名的文件；找不到时说明写「有新版本 1.1.0 ·
   这个版本没有适合本机的安装包」，不提供「下载」。资源声明的大小超过 1 GiB 时拒绝下载。
2. **取校验和**：下载 `SHA256SUMS`（不超过 64 KiB），找到安装包那一行。没有这个文件或没有那一行就拒绝
  （「发布没有附带校验和」），不跳过校验。
3. **下载**到用户数据目录的 `updates/`，先写 `<文件名>.part`，边下载边算 SHA-256，说明里显示进度，可以取消。
   收到的字节超过声明的大小立即停止；完成后大小和哈希都对上才改成正式文件名。开始下载前和界面启动时清空
   `updates/` 里的旧文件（删不掉的，如正在运行的安装器，就留着）。
4. **校验签名**（`update/signature.py`），都在工作线程里运行：
   - **macOS**：对磁盘映像依次运行
     - `codesign --verify --deep --strict --verbose=2`：签名有效、内容未被改动；
     - `codesign --display --verbose=2`：输出里的 `TeamIdentifier` 必须是 `GY9ZKZMAZA`；
     - `spctl --assess --type open --context context:primary-signature --verbose=2`：Gatekeeper 接受，也就是
       公证过的 Developer ID。

     不挂载磁盘映像去单独验证里面的 `.app`：映像的签名封住了整个映像的内容，公证时 Apple 已扫描过里面的
     代码，用户首次打开 App 时 Gatekeeper 还会再检查一次。挂载会在 Finder 里留下一个卷，也多一个失败点。
   - **Windows**：看构建有没有配置签名者 `signature.WINDOWS_SIGNER`。
     - **没有**（1.0.0，D29，这个常量是空字符串）：不检查签名（`signature.ChecksumOnly`）。第 2、3 步
       已经确认安装包的 SHA-256 与同一个 Release 的 `SHA256SUMS` 一致，这就是全部的校验，所以安装包的可信程度等于
       GitHub 上这个 Release 的可信程度：能改 Release 文件的人也能改 `SHA256SUMS`。说明不显示"正在校验签名…"，
       确认框写明安装包未签名（第 5 步）。这样的构建遇到签了名的安装包也照常接受。
     - **有**（1.0.0 以后的版本，D42）：经 ctypes 调用 `WinVerifyTrust`（`WINTRUST_ACTION_GENERIC_VERIFY_V2`，整条证书链
       检查吊销，不弹任何界面），通过后用 `WTHelperProvDataFromStateData` 取出签名者证书，`CertGetNameStringW` 读出它的
       显示名，必须等于 `WINDOWS_SIGNER`（`Herta Network LLC`）；`CertGetEnhancedKeyUsage` 读出证书扩展里的 EKU，必须含
       `WINDOWS_SIGNER_EKU`，Artifact Signing 只把它发给 Solaris 的证书配置文件，同名的别的组织拿不到。两个常量与
       `product.WindowsSigner`、`product.WindowsSignerEKU` 相同。Artifact Signing 每天换证书，中间 CA 也会变，所以不认
       具体证书。未签名的、别人签的安装包都被拒绝。
   - 其他平台没有安装包，不会走到这一步。
5. **确认安装**：校验通过后按钮变成「打开安装包…」。点它先弹普通确认框「打开 Solaris 1.1.0 的安装包？」，
   正文写明接下来发生什么：
   - macOS：「打开磁盘映像后 Solaris 会退出。将 Solaris 拖到“应用程序”文件夹，替换旧版本即可升级。」
   - Windows：「安装器会请求管理员权限，打开后 Solaris 会退出。」没有校验签名时（第 4 步），前面再加一句「安装包未签名，
     Windows 会提示“未知发布者”。」，因为 UAC 的确认框会这样写。

   确认后再算一次哈希（文件在用户可写的目录里），对上了才用系统打开它：macOS 由 Finder 挂载映像，Windows 由
   ShellExecute 运行安装器、弹出 UAC。系统接受打开请求后，Solaris 界面按升级路径退出。若校验或打开失败，界面会显示错误。
   界面从不静默安装，也不自己替换文件；升级本身由安装器和 Finder 完成
   （architecture.md 第 9 节）。

错误码与说明：

| 码 | 说明 |
| --- | --- |
| `check_failed` | 「检查更新失败：…」，细节是网络错误或 HTTP 状态 |
| `bad_release` | 「发布的版本号无法识别」或 Release 的 JSON 不完整 |
| `no_installer` | 「这个版本没有适合本机的安装包」 |
| `checksum_missing` | 「发布没有附带校验和」 |
| `checksum_mismatch` | 「下载的文件与校验和不符」 |
| `download_failed` | 「下载失败：…」 |
| `signature_invalid` | 「安装包的签名无效：…」，细节是 codesign、spctl 或 WinVerifyTrust 的原话 |
| `signer_mismatch` | 「安装包不是由 Solaris 的开发者签名的」；Windows 上签名者的显示名不符，或证书没有 Solaris 证书配置文件的 EKU。只在配置了签名者的构建里出现 |

## 4. 诊断信息

「关于」分组里的「诊断信息」一行，按「导出…」选择保存位置，默认文件名 `solaris-diagnostics-<日期>-<时间>.zip`。
代码在 `src/solaris/diagnostics.py`。zip 里有：

| 文件 | 内容 |
| --- | --- |
| `about.json` | 界面版本、Python、PySide6 与 Qt 的版本、操作系统与架构、是否打包版、界面语言、导出时间 |
| `host.json` | 宿主的 `GetInfo` 和 `GetStatus`；连不上服务时写错误码和原话 |
| `settings.json` | 设置（[ui.md](ui.md) 第 8 节的表），以及脱敏后的订阅、覆写和分流概况，见下文 |
| `mihomo.log` | 日志页缓冲里的全部内核日志（最多 5000 条），格式与日志页的导出相同 |
| `crashes.json` | 可读取崩溃报告的类型、时间、大小与来源可用性，不含原始内容 |

**脱敏**按白名单进行，不认识的内容一律不写：

- 设置项逐个列在 `diagnostics.SETTINGS_EXPORTED`（照写）或 `SETTINGS_WITHHELD`（只写"已设置"与否）里，测试要求
  `Settings` 的每个字段都在其中之一，所以新增设置项时必须决定它算哪一类。现有设置项都不含机密，全部照写。
- 订阅只写序号、类型、是否正在使用、是否加入节点池、自动更新间隔、节点数、有没有用量信息、更新时间和更新是否失败；
  不写名称、订阅链接、文件路径和原文。
- 覆写只写有没有全局覆写、哪几份订阅有自己的覆写（按序号），不写原文。
- 分流写方式（订阅自带 / 我的方案）、方案数、正在使用的方案里策略组和规则的条数；不写规则内容和信息节点表达式。
- WARP 账户存在系统凭据库里，诊断不读凭据库。

内核日志里有访问过的域名和节点名，所以「诊断信息」一行的说明写明「含内核日志，其中有访问过的网站」，由用户
决定是否分享。专用崩溃日志独立存储，普通诊断只含 `crashes.json` 的类型、时间、大小与来源可用性。
「崩溃报告」另行确认并导出原始内容，不上传、不自动进入诊断或备份（D37）。

发布构建保留匹配符号：macOS 的管理库、扩展和 Nuitka UI 生成 dSYM，并核对 Mach-O UUID；Windows UI
使用 `--unstripped` 生成 PDB，Go 服务保留 DWARF，存档精确二进制及 SHA-256。符号在 `build/*/symbols`，
发布工作流单独上传带 commit SHA 的 artifact，保留 90 天，不混入安装包或公开 Release 附件。长期维护的版本
应在 artifact 到期前另行归档。Python/Qt 等第三方的私有符号由各自提供方决定，不能保证完整原生栈。

## 5. 第三方许可证

`scripts/gen_licenses.py` 生成两份文件，提交进仓库（与 Theme.qml、`.qm` 一样），打包时随包附带：

- `src/solaris/licenses/third_party.json`：组件清单，每项是名称、版本、SPDX 许可证表达式、类别、主页，以及它的
  各段全文在下一个文件里的编号。设置页的「开源许可」对话框读它；
- `src/solaris/licenses/THIRD_PARTY_NOTICES.txt`：开头是 Solaris 自己的许可声明和源代码的获取方式，然后是每个
  组件的版权与许可证全文。完全相同的全文只写一次，列出共用它的组件。

覆盖的组件：

| 类别 | 来源 |
| --- | --- |
| Python | 从 `solaris` 的 `Requires-Dist` 递归求出的运行时依赖（protobuf、PySide6 及其拆分出的包、shiboken6、keyring 等），读安装的包元数据和 `.dist-info` 里的许可证文件；再加上 CPython 自身（Nuitka 把解释器打进包里）和它的构建链接进解释器的第三方库，见下文 |
| Go | `go list -deps` 使用两平台真实发布标签（D38）列出实际链接的模块，并跟随 replace 记录来源和版本；许可证文件取自模块缓存里模块的根目录，根目录没有时取被链接的包所在目录。另加 Go 标准库、Wintun，以及 purego 动态加载而不出现在 Go 包依赖中的 Windows Cronet 原生模块 |
| Qt | Qt 6.12.0 本身（LGPL-3.0-only，全文在 `package/licenses/LGPL-3.0-only.txt`），以及随附的 Qt 模块（Core、GUI、Network、Qml、Quick、Quick Controls、Image Formats）里的第三方代码。后者来自 Qt 文档的《Third-Party Code Used in Qt》和各组件的说明页，由 `--qt-docs <Qt 文档目录>` 读取后存成 `package/licenses/qt.json`，平时生成时直接用它；升级 Qt 时用新版本的文档重新生成 |
| 字体 | `ui/fonts/` 下的 Inter、JetBrains Mono、Noto Sans SC、Noto Sans Symbols 2 和 Noto Color Emoji，版本读自字体文件的 name 表，全文是各自的 `OFL.txt`；固定来源及哈希见 `sources.json` |

- **识别许可证**：先用包元数据里的 SPDX 表达式（`License-Expression`，其次 `License`）；Go 模块和没有元数据的
  组件先看全文开头的标题（GPL、LGPL、Apache、MPL、OFL 等；标题前的声明允许"任何更新的版本"时记为
  `-or-later`），再按特征句识别 MIT、BSD、ISC、Unlicense、Zlib。先看标题，是因为许可证会互相引用：GPL 的
  全文提到 LGPL，OFL 的开头与 MIT 相同。识别不出来时脚本报错，要在脚本的 `LICENSE_OVERRIDES` 里为这个模块
  写明，而不是写"未知"。Qt 文档里的许可证名称按 `QT_LICENSE_NAMES` 换成 SPDX。
- **现有的特例**：`github.com/metacubex/chacha` 的许可证文件在子目录里（MIT）；`github.com/rasky/go-lzo`
  （mihomo 的 OpenVPN 传输引入）只附 GPL-2.0 全文，它说明自己沿用 LZO 的许可证，而 LZO 是"GPL 第 2 版或任何
  更新的版本"，所以记为 `GPL-2.0-or-later`，可以与 GPL-3.0 的代码合并发布。
- **CPython 带的库**：uv 安装的 Python 是 python-build-standalone 的构建（现在是 3.14.7，发布日期 20260901），它把
  一些第三方库链接进解释器：macOS 上静态链接进 `libpython`，Windows 上是 `DLLs\` 里的 DLL 和 `.pyd`。
  `package/licenses/cpython.json` 逐个列出，每项写库的名称、版本、SPDX、用它的 CPython 模块、平台和全文，清单里
  的名称形如 `OpenSSL (CPython _ssl, _hashlib)`：
  - 两个平台：OpenSSL 3.5.8（`_ssl`、`_hashlib`）、SQLite 3.53.1（`_sqlite3`）、bzip2 1.0.8（`_bz2`）、XZ Utils 5.8.3
    的 liblzma（`_lzma`）、Zstandard 1.5.7（`_zstd`）、mpdecimal 4.0.0（`_decimal`）；
  - 两个平台版本不同，各列一项：libffi（`_ctypes`，macOS 3.4.8，Windows 3.4.7）、Expat（`pyexpat`，macOS 2.8.4，
    Windows 用 CPython 源码自带的 2.8.2）；
  - 只在一个平台：libuuid 1.0.3（`_uuid`，macOS）、zlib-ng 2.2.4（`zlib`、`binascii`，Windows）。

  不列的：macOS 自带的 zlib、libedit、ncurses（系统库，不随包分发），Tcl/Tk（只有 `_tkinter` 用，界面不导入，
  Nuitka 不打包）。CPython 一项除了 `LICENSE.txt`，还附上同一版本 `Doc/license.rst` 的"Licenses and
  Acknowledgements for Incorporated Software"一节（mimalloc、HACL\*、Mersenne Twister 等编进解释器的代码），去掉了
  reStructuredText 的标记。版本和模块取自那次构建 full 包里的 `PYTHON.json` 和 `licenses/`，核对过 `libpython` 的
  符号和 Windows 的 `DLLs\`；全文取自各库在这个版本的上游源码（找不到时用 `licenses/` 里的）。这个文件手工维护：
  脚本发现当前 Python 的版本与它不同就报错，升级 Python 时照上面的办法重做。
- **Wintun**：sing-tun 用 `go:embed` 把 `wintun.dll` 0.14.1 嵌进 Windows 服务，用 memmod 加载。这个 DLL 不是 sing-tun
  的 GPL 代码，而是 WireGuard LLC 的预编译文件，有自己的许可证（Prebuilt Binaries License），全文从
  `wintun-0.14.1.zip` 取出，存在 `package/licenses/wintun.txt`，记为 `LicenseRef-Wintun-Prebuilt-Binaries`。它允许
  随"只通过 `wintun.h` 的接口使用它的软件"一起分发，sing-tun 正是这样用的。脚本核对嵌入的 amd64 和 arm64 DLL 的 SHA-256
  （与官方 zip 里的相同），sing-tun 换了 DLL 就报错，要重新核对许可证。
- **Qt Image Formats**：本机没有它的文档，libtiff 4.7.2 和 libwebp 1.6.0 两项的全文按 Qt 文档的写法（`qt_attribution.json`
  的 `Copyright` 加上 `LicenseFile`）取自 qtimageformats v6.12.0 的源码，直接写在 `qt.json` 里。`--qt-docs`
  重新生成时，文档里没有的组件保留 `qt.json` 里同版本的全文。界面不用 TIFF 和 WebP，打包时可以不带这两个插件。
- **`--check`** 重新生成并与提交的文件比较，需要 Go 和下载好的模块缓存。`tests/test_licenses.py` 不需要 Go：
  它核对清单里 Python 组件的版本与当前环境一致、Go 模块的版本与 `go.mod` 一致、每项都有全文、`cpython.json`
  与清单里的 CPython 同一版本且每个库都写了模块和平台、Wintun 一项在、Qt 的组件都有全文，所以升级依赖后
  忘了重新生成会失败。
- **源代码**：GPL-3.0 要求发布二进制时提供对应的源代码。Release 不附带源代码包（D43），发布说明的「源代码与许可」和
  NOTICES 的开头写明在哪里取得：Solaris 是本仓库的 `v<版本>` 标签；服务和扩展链接的 mihomo 是
  `github.com/openweir/mihomo` 上由这个标签的 `src/core/go.mod` 里 `replace` 固定的提交；其他 Go 模块的版本和校验和
  由 `src/core/go.mod`、`go.sum` 固定，`go mod download` 从 Go 模块代理（默认 `proxy.golang.org`）取得；GitHub 给每个 Release 自动附带的
  "Source code"只有本仓库的代码。所以 `v*` 标签和 mihomo 分支上被引用过的提交都不删除。Qt 和 PySide6 的源代码在
  download.qt.io 的同一版本下。1.0.0 的 Release 附带了源代码包 `Solaris-1.0.0-source.tar.gz`（含 vendor 的 Go
  依赖），1.0.0 的 NOTICES 指向它，所以它一直保留。
- **设置页**：「关于」分组的「开源许可」一行写组件的个数，「查看…」打开对话框：搜索框加上按类别分节的列表
  （名称、版本、许可证），样式与可搜索列表相同，只是没有复选框；「打开全文」用系统的文本查看器打开 NOTICES
  文件。

## 6. 打包须知

- Nuitka 打包时，`package/entry.py` 的 `nuitka-project` 选项把 `src/solaris/licenses/` 复制到
  `solaris/licenses/`，把仓库根目录的 `LICENSE` 复制到程序目录；还要带上 `solaris` 的包元数据
  （`--include-distribution-metadata=solaris`），否则 `__version__` 是 `0.0.0`，每个 Release 都会被当成新版本。
- Windows 的界面由 `scripts/build_windows.py` 用同一个 `package/entry.py` 构建（architecture.md 第 10 节），这些选项
  两个平台共用。
- Google OAuth 客户端不进仓库：环境变量 `SOLARIS_GOOGLE_CLIENT_ID`、`SOLARIS_GOOGLE_CLIENT_SECRET` 都设了时，两个构建
  脚本把它写成 `build/<平台>/google_client.json`，以 `--include-data-files` 放到 `solaris/google_client.json`；只设了一个
  时构建失败（storage.md 第 4 节）。
- `solaris:`、`clash:`、`mihomo:`、`clashmeta:` 四个 scheme（`links.SCHEMES`，D6、D45）由打包注册：macOS 在
  `Info.plist` 的 `CFBundleURLTypes` 里（`scripts/build_app.py` 的 `URL_SCHEMES`），Windows 由安装器写在 HKLM 的
  `Software\Classes\<scheme>` 下，命令是 `"<安装目录>\Solaris.exe" "%1"`。写在 HKLM 而不是 HKCU：安装器以管理员
  身份运行，这个管理员不一定是使用者本人。后三个可能已被其他客户端注册：安装时覆盖 HKLM 里的，卸载时只删除仍指向
  本程序的键。
- 用户自己 HKCU 的 `Software\Classes\<scheme>` 优先于 HKLM。别的客户端删除后可能在那里留下一个打开命令指向已经
  不存在的程序的键，Windows 打开这个 scheme 的链接时就报「找不到应用程序」，Solaris 收不到链接。界面在 Windows 上
  启动时（以这个用户身份运行，`desktop/associations.py`，D45）在后台线程里对四个 scheme 逐个检查 HKCU 的
  `<scheme>\shell\open\command`：
  - 按 CreateProcess 的规则找出命令里的程序：带引号的到右引号为止；不带引号的依次是到每个空格为止的一段，路径
    含空格时每段都算；没有扩展名的加上 `.exe`。先展开 `%NAME%` 形式的环境变量（REG_EXPAND_SZ 和 REG_SZ 都展开）。
  - 只有这些路径都不存在、而它所在的盘存在时，才删除整个 HKCU `Software\Classes\<scheme>` 键，让 HKLM 里 Solaris 的
    注册生效；删除时记一条警告日志，写明 scheme 和原来的命令。
  - 程序仍然存在（用户装着的其他客户端）时不动：不抢占用户有效的选择，「最后安装的接管」不采纳。键或命令不存在时
    也不动。
  - 判断不了的命令不动，记一条警告日志：不是完整的本地路径（只有文件名、要在 PATH 里找，或盘符相对、UNC 网络
    路径）、引号不配对、含有未设置的变量或文件名不能有的字符、不是字符串的值；盘本身不在（未插入的移动盘、未连接的
    映射盘）、读注册表或文件出错时也一样。
  - 只在 Windows 自己的 Qt 平台（`windows`）上做；macOS、Linux 和测试用的 `offscreen` 平台不碰注册表。只有拿到
    单实例锁的界面做，转交链接后退出的第二个界面不做。

## 7. 一键导入

服务商网站上的「一键导入」按钮打开 `solaris://install-config?url=<订阅链接>&name=<名称>`，或其他客户端注册的同样
格式的链接：Clash 系客户端通用的 `clash://`（D6）、Clash Party 的 `mihomo://`、Clash Meta for Android 和 FlClash 的
`clashmeta://`（Remnawave 的订阅页也生成这种，D45）。后三个也可能由别的客户端注册，网页要指定 Solaris 时用
`solaris://`。代码在 `src/solaris/desktop/links.py`。

- **解析**：scheme 是 `solaris`、`clash`、`mihomo` 或 `clashmeta`（不区分大小写），主机是 `install-config`
  （允许末尾的 `/`）；查询参数按 `application/x-www-form-urlencoded` 解码，`url` 必填，`name` 可选（去掉首尾空白，
  最长 100 个字符）。`url` 必须是 http 或 https 的链接。不符合的链接视为无法识别。没有编码的 `&` 会把订阅链接截断，
  这种链接无法正确识别，与其他客户端相同。
- **到达**：
  - macOS：LaunchServices 发来 Apple Event，Qt 把它转成应用对象上的 `QFileOpenEvent`（`url()` 是这个链接）。
    `links.LinkReceiver` 是装在应用对象上的事件过滤器，从 `app.main` 一开始就装好；冷启动时链接可能在界面加载
    之前到达，先存着，界面加载后再交出。
  - Windows：安装器注册的命令把链接作为命令行参数传入，`app.main` 从 `sys.argv` 里取第一个以这四个 scheme 之一
    开头的参数。用户自己 HKCU 里失效的注册会挡住安装器的注册，界面启动时清除（第 6 节）。
  - 已经有界面在运行时，后来的界面把链接转发给它（ui.md 第 8 节"单实例"），然后退出。
- **处理**（`ViewModels.open_link`）：显示窗口，切到订阅页，弹窗显示名称（如有）和来源站点，隐藏路径和查询参数。
  四种链接都需要用户确认后才下载（D45）。链接与已有订阅完全相同时，提示更新该订阅，保留原名称。
  失败后可重试或编辑。下载中可以关闭弹窗，下载在后台继续，结果写在订阅页标题处。
  等待确认或正在导入时忽略其他导入请求。无法识别的链接在订阅页显示「无法识别的导入链接」。

## 8. 测试

- `tests/test_update.py`：本机起一个假的 GitHub（`tests/support/releases.py`，`http.server`，回环地址），覆盖有新
  版本、已是最新、还没有发布、标签无法识别、HTTP 错误、没有本机安装包、没有校验和、哈希不符、大小与声明不符、
  取消下载、签名被拒、签名者不符、打开前文件被换；签名校验用替身。Windows 的两种构建都测：没有签名者时不校验
  签名、仍要求 `SHA256SUMS` 里有这个文件且哈希一致、结果标为未签名；配置了签名者时未签名的安装包被拒；显示名对但
  没有那个 EKU 的签名者被拒；更新器、服务和 `sign.ps1` 的签名者常量一致。macOS 上
  另用系统自带的 App 真实运行 `codesign`，确认 Team ID 不符时被拒；Windows 上真实调用 `WinVerifyTrust`，未签名的
  文件被拒，找得到带内嵌签名的程序（如 PowerShell 7）时确认签名者不符被拒、读出代码签名的 EKU、没有 Solaris 的 EKU 时被拒。
- `tests/test_about.py`：「关于」分组的各个状态与按钮、自动检查的计时与设置项、确认后才打开安装包、未签名的
  Windows 安装包在确认框里写明未签名和"未知发布者"；诊断 zip
  的内容，订阅链接、名称、路径、覆写原文和方案内容不出现在任何文件里，设置项全部归了类；许可证列表与搜索。
- `tests/test_licenses.py`：见第 5 节。
- `tests/test_links.py`：四种 scheme 的解析（大小写、末尾的 `/`）和拒绝（缺 `url`、别的主机或 scheme）；命令行和
  `QFileOpenEvent` 收到每种 scheme 的链接；第二个界面把链接转交给第一个；确认前不下载、取消、添加、
  更新已有订阅、失败后重试或编辑、下载中关闭弹窗。
- `tests/test_associations.py`：在假的注册表和文件系统上清除 HKCU 失效注册的规则（带引号、不带引号、带参数、
  环境变量、程序在与不在、盘不在、键不存在、判断不了、读写出错），以及只在 Windows 的 Qt 平台上运行；Windows 上另用
  一个临时键测真实的读取和删除。`tests/test_build_windows.py` 核对安装器注册、卸载的 scheme 与 `links.SCHEMES`
  一致，`tests/test_apple.py` 核对 `Info.plist` 的 `CFBundleURLTypes`。CI 的 `smoke-test.ps1` 在真实安装上检查
  四个 scheme 的注册和卸载，并确认界面启动时删除指向不存在程序的 HKCU 注册、保留指向存在程序的。
- 组装整个界面的测试和预览都不连 GitHub：测试用 `offline_updater`，`scripts/preview.py` 用回环地址上的假发布，
  `--update` 时它比当前版本新。
