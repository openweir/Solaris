# 架构

本文面向开发者，记录 OpenWeir 的架构。用户操作见 [使用指南](usage.md)。OpenWeir 是 mihomo 的桌面客户端（仓库 `openweir/Solaris`）。产品名、应用名都是
OpenWeir（决策 D1）；
代码里的产品标识集中在 `src/core/internal/product/product.go` 与 `src/openweir/product.py`，协议见
`proto/openweir/protocol/control.proto`。

本文只讲系统层面的结构；界面各部分的设计见 [ui.md](ui.md)，存储与备份、分流、链式出口、组网出站和发布更新分别见
[storage.md](storage.md)、[routing.md](routing.md)、[exits.md](exits.md)、[mesh.md](mesh.md)、
[release.md](release.md)。文中的决策编号（D1 等）见 [decisions.md](decisions.md)，真机验收和已知问题见
[maintenance.md](maintenance.md)。

## 1. 定位与原则

- 面向 Windows、macOS 与 Linux 的 mihomo 图形客户端，界面使用 PySide6，并以 Nuitka standalone 模式打包。
- **内核以 Go 库形式内嵌，不作为 CLI 子进程运行。** Windows 上内核位于自有的 LocalSystem 服务内，
  macOS 上位于 NetworkExtension 系统扩展内，Linux 上位于以 root 运行的 systemd 服务内（"Linux"一节）。各端共用本仓库
  自己实现的 Go 内核层 engine，直接依赖 mihomo；
  [libclash](https://github.com/Herta-Network/libclash) 只作参考，不作为依赖（见第 3 节）。
- **UI 始终以普通用户权限运行。** Windows 在安装器处请求 UAC；管理员接管其他用户的隧道时，界面经 UAC 启动的是服务
  自己的接管辅助进程，界面本身不提权（5.4 节）；Linux 上同样经 pkexec 启动服务的辅助进程。macOS 只在首次激活系统扩展时
  需要用户批准。
- **隧道不依赖界面进程。** Windows 和 Linux 的服务按属主持久化配置，并在开机后恢复；macOS 的 NE 本身就独立于 App 运行。关闭窗口
  留在托盘、界面崩溃或被结束时隧道照常运行；用户退出 OpenWeir 时先断开隧道再退出（D41，ui.md 第 8 节）。
- **控制面是自定义的方法调用协议，不使用 HTTP。** Windows 上走命名管道，Linux 上走 systemd 监听的 Unix 套接字
  `/run/openweir/control.sock`；macOS 上走 Network Extension 自带的 IPC（provider message），不监听任何 socket。
  各端都不开放 TCP 端口，mihomo 自带的 HTTP
  控制器（Clash API）在任何情况下都不启动。

### 为什么不以子进程运行 mihomo

现有客户端普遍采用"特权服务拉起 mihomo 可执行文件"的方式。例如 Clash Verge Rev 的
`clash-verge-service-ipc` 以 `-d … -f … -ext-ctl-pipe …` 启动内核。这种方式有三个问题：

- 服务必须接受"启动哪个程序、带什么参数"之类的输入，这是一个提权攻击面；
- 需要同时监管两个进程；
- 内核的控制器由内核自己按配置开放，服务无法插手。

内嵌之后，配置准入、控制接口和危险功能的关闭都由服务在同一进程内强制执行。

### 为什么不用 Clash API

继续用 Clash API，就得启动 mihomo 的 HTTP 控制器，再配一条内部管道、一个反向代理、一份路径白名单和
secret 注入。而且接口面由 mihomo 决定：上游升级时新增的接口要逐个审查，还得靠 embed mode 关掉
`/restart`、`/upgrade` 这类危险接口。

改为自有的方法协议后，对外只有方法表里列出的方法，每个方法直接调用 engine。接口面完全由
本项目控制，参数和返回值都有类型。

## 2. 组件与进程边界

```text
                       PySide6 UI  (user, unprivileged)
               control client: Protobuf Request / Response
                 |                                        |
   Windows       | named pipe, framed             macOS   | ctypes -> Swift manager dylib
                 v                                        |   activate sysext, start/stop tunnel,
   openweir-service.exe  (LocalSystem, Go)               |   sendProviderMessage(Request)
     \\.\pipe\ProtectedPrefix\Administrators\openweir    v
     peer check, host + core methods             org.openweir.app.tunnel.systemextension  (Swift)
     engine (mihomo), owned-TUN mode               handleAppMessage -> Go dispatcher
     no mihomo HTTP controller                     engine (mihomo), fd mode
                                                   no socket, no HTTP controller
```

| 组件 | 语言 | 权限 | 职责 |
| --- | --- | --- | --- |
| UI | Python / PySide6 | 用户 | 界面、配置与订阅管理、调用平台宿主 |
| engine | Go | 随宿主 | 直接内嵌 mihomo：配置准入、生命周期、查询 |
| 控制分发器 | Go | 随宿主 | 解码 Request、调用方法、编码 Response、维护订阅缓冲；Windows 服务与 macOS 扩展共用 |
| Windows 服务 | Go | LocalSystem | 管道、帧编解码与身份校验、属主、持久化与恢复、系统代理 |
| Linux 服务 | Go | root（systemd，带沙箱） | 与 Windows 服务同一套代码：套接字、对端校验、属主、恢复、GNOME/KDE 的系统代理、TUN 的清理 |
| NE 管理库 | Swift（C ABI） | 用户 | 系统扩展激活、隧道配置与启停、转发控制消息 |
| NE 系统扩展 | Swift + Go | root（系统扩展） | 隧道网络设置、utun fd、运行内核、把 app message 交给分发器 |

本仓库的 Go 模块（`src/core/`）包含 engine、控制分发器和 Windows 服务；macOS 用的 xcframework
也由这个模块编出，其中包含 engine 和控制分发器。

## 3. Go 内核层：engine

内核层由本仓库自己实现，位于 `src/core/internal/engine`，直接依赖 mihomo（`github.com/metacubex/mihomo`）；
配置准入流水线的各步在 `src/core/internal/admission`（3.2 节）。

[libclash](https://github.com/Herta-Network/libclash) 是此前为移动端写的 CMFA 风格封装，**只作参考，不作为依赖**。
可以借鉴的有：配置补丁流水线的组织方式、fd 模式下启动 TUN 的写法、代理组与 provider 查询的实现。
它面向移动端的一些假设在桌面上不成立，对应的要求列在 3.3 节。

### 3.1 TUN 模式

| 模式 | 使用场景 | 路由 | TUN 来源 |
| --- | --- | --- | --- |
| fd 模式 | macOS NE | 宿主负责，`auto-route: false` | 宿主传入 fd，mihomo 用它的副本（`tun.file-descriptor`） |
| 自管模式 | Windows 服务；CI 与测试虚拟机里的 TUN 测试 | mihomo 负责，开启 `auto-route`、`auto-detect-interface`、`strict-route` | mihomo 自建 wintun 网卡或 utun |
| 无 TUN 模式 | 本机开发 | 不改路由 | 不创建 TUN，只开放回环地址上的混合端口 |

模式在创建 engine 时固定（`engine.Options.Tun`，取 `admission.TunNone`、`TunOwned`、`TunFD`），配置流水线按模式
打补丁：

- **无 TUN 模式**无视用户配置和覆写：写入全部关闭的 `tun` 段（`enable`、`auto-route`、`auto-redirect`、
  `auto-detect-interface`、`strict-route`），清零 `redir-port` 和 `tproxy-port`，并把全部入站限制在回环地址
  （见第 11 节）。`RunOptions` 请求 TUN 时返回 `ErrUnsupported`。
- **自管模式**按 `RunOptions.tun_enabled` 写 `tun.enable`，强制 `auto-route`、`auto-detect-interface`、
  `strict-route` 为 true，`auto-redirect` 为 false，`file-descriptor` 为 0；保留用户的设备名、MTU 和排除项。栈取
  `RunOptions.tun_stack`（设置页的"TUN 协议栈"，D3），没有指定时保留用户的。
  `system` 栈对需要 TUN 分片的 UDP 数据报（超过 TUN 的 MTU，9000 时约 9 KB）收不到回包，这里和 fd 模式都是，
  其他栈没有这个问题；普通应用和 QUIC 的数据报都在 1500 字节以内，碰不到。
  TUN 打开时同时打开 mihomo DNS，因为 dns-hijack 要交给它解析。`allow_lan` 为 false 时，入站同样限制在回环地址。
- **fd 模式**（`engine.Options.TunFD` 是宿主的 utun 描述符）：TUN 总是开着，因为扩展只在隧道连接时运行；
  关闭 `auto-route`、`auto-redirect`、`auto-detect-interface`、`strict-route`，`dns-mode` 设为 `disabled`，
  路由和系统 DNS 都由宿主设置；去掉 `device`，接口由描述符决定。TUN 的网络是 `admission.FDNetwork`，也就是
  mihomo 的默认值：mihomo 从 fake-ip 段取 TUN 的 IPv4 地址（段首地址的 /30），所以 `dns.fake-ip-range` 固定为
  `198.18.0.1/16`，得到 198.18.0.1/30；IPv6 是 fdfe:dcba:9876::1/126，MTU 9000。mihomo 总会劫持 TUN 地址的下一个
  地址（198.18.0.2:53），宿主把它设为系统的 DNS 服务器（6.2 节）。栈取 `RunOptions.tun_stack`，没有指定时用
  配置里的，配置也没写时默认 gVisor（构建不带 `with_gvisor` 时为 mips）；扩展开启了 `includeAllNetworks` 时（D19，
  扩展在 attach 时告诉 engine，即 `engine.Options.IncludeAllNetworks`，engine 再交给流水线），不论栈来自哪里，
  `system` 和 `mixed` 都换成这个默认栈，并由 engine 记一条警告日志（3.4 节），解析后再核对一次，留下这两种栈就
  拒绝。打开 mihomo DNS；
  `allow_lan` 为 false 时，入站同样限制在回环地址。准入最后核对 TUN 的地址和 MTU。用户关掉 `ipv6`，或者系统没有
  全局单播 IPv6 地址时，mihomo 不给 TUN 配 IPv6 地址；扩展的 utun 自带 fdfe:dcba:9876::1，所以在扩展里只有前一种
  情况。这时宿主仍把 IPv6 路由进隧道，这部分流量被丢弃。
- **fd 模式下描述符的归属**：sing-tun 在 mihomo 关闭或替换 TUN 时，会关掉 TUN 所用的描述符，所以 mihomo 拿到的
  不是宿主的描述符，而是 engine 复制的一份（`F_DUPFD_CLOEXEC`），在应用配置前填进 `tun.file-descriptor`。TUN
  设置与 mihomo 正在用的相同时沿用同一份副本，`Reload` 不重建 TUN；设置变了就给一份新的，旧的由 mihomo 关闭。
  副本设为非阻塞：sing-tun 在 macOS 上自己会这样设，在 Linux 上不会，而 Go 要等阻塞文件上未完成的 `Read`
  返回后才真正关闭它，被替换的 TUN 会一直占着副本，直到下一个包到来。
  每次应用和停止之后，engine 放掉 mihomo 不再使用的副本：mihomo 没能打开 TUN 时副本仍开着，engine 确认这个
  号码仍指向那个 TUN（比对接口名）后才关掉它，因为号码可能已经属于别的文件。宿主的描述符 engine 从不关闭，
  `Close` 返回后由宿主关闭。
- 三种模式都会从 `listeners` 里删掉 `tun`、`redir`、`tproxy` 类型的入站：TUN 只能由 `tun` 段描述。
- "限制在回环地址"包括：`allow-lan: false`、`bind-address: 127.0.0.1`；`listeners` 的 `listen`、`tunnels` 的
  监听地址、`dns.listen`、`tuic-server.listen`、`ss-config` 和 `vmess-config` 的地址都改为 `127.0.0.1`，端口不变。
- `RunOptions.mixed_port` 非 0 时替换配置里的 `mixed-port`。
- `RunOptions.tun_stack` 在覆写之后写进 `tun.stack`，所以配置和覆写都改不动用户在设置页选的栈；无 TUN 模式下
  TUN 不开，忽略它。

### 3.2 engine 的职责

- **初始化**（`engine.New`）：为属主设置 mihomo 的 home 目录（`C.SetHomeDir`），开启 `route.SetEmbedMode(true)`，
  然后自检路径沙箱。开发服务的 home 默认在用户配置目录下的 `OpenWeir/dev-core`（`-home` 可改）；
  Windows 服务的 home 是属主的 `%ProgramData%\OpenWeir\users\<SID>`（5.1 节）。
  mihomo 在进程内只打开一次 `cache.db`，所以 home 在进程生命周期内不能更换，更换属主需要新的服务进程（5.4 节）。
- **配置准入**：订阅原文经 subconv 读成映射（`compose.Normalize`，D54：任何格式都读，mihomo 会拒绝的节点、策略组、
  规则逐项略去或修复，锚点和合并键在这一步展开，补丁无法被别名绕过），或者由节点池和方案拼装出映射 → 依次应用覆写 → 按 TUN 模式打补丁 → 最后一步强制安全项 → 重新编码后交给
  `executor.ParseWithBytes` → 校验解析结果，任一项不符就拒绝（fail closed）→ `hub.ApplyConfig`。`Validate`、
  `Start`、`Reload` 都走同一条流水线，`Validate` 走到校验为止。
  - 分工：解析之前的各步在 `internal/admission`（`admission.Prepare`，拼装调用 `internal/compose`），对解析结果的
    校验也在那里（`admission.Verify`）；中间的 `executor.ParseWithBytes` 和之后的应用由 engine 调用，因为解析也会
    改动 mihomo 的全局状态（见下文覆写一节的 `temporaryUpdateGeneral`）。`admission` 不写日志：fd 模式换栈这类
    改动经 `Host.Warn` 当场告诉 engine，由 engine 以 `[engine]` 前缀记进 mihomo 日志。
- **拼装**（决策 D16，[routing.md](routing.md) 第 8 节）：`admission.Profile.Composition` 取代 YAML 时，
  `internal/compose` 把每份订阅转成内联 proxy-provider，按方案生成内置组、地区组和自建组（成员在内核里算好，
  写成 `use` 加精确的 `filter`），把规则条目展开成规则，再加上基础段（`compose/base.yaml`：fake-ip DNS、嗅探、
  GEO 数据）。拼装只是流水线的起点：覆写、平台补丁和安全项照常在它之后，有测试守住这一顺序。`Validate`、
  `Start`、`Reload` 返回拼装报告（警告、生成的组和规则、节点池）；应用后 engine 保存"规则 → 规则条目"的对照表，
  `ListRules` 和连接快照用它带上条目 id，改用 YAML 时清空。
- **路由模板**（D54，routing.md §8.9）：没有可用规则的订阅在"订阅自带"下按 subconv 的路由模板分流。engine 在
  InspectSource 时最多每 6 小时从 subconv 的 CDN 主机取一次模板，存在 home 的 `routing-template/`（`internal/routingtemplate`）；
  读订阅时只读这份缓存，准入不走网络。主机由宿主给出（`engine.Options.TemplateHosts`）：Windows 服务和 macOS 扩展总是
  给，开发服务只在 `-routing-template` 时给。
- **GEO 数据**（D17）：安装包附带四份数据，由宿主在打开 engine 前补齐。运行时下载、缓存、重试和调度归 Python
  `models/geodata.py`；GUI 完全退出后暂停，下次打开补查。Go 只提供已应用配置的更新计划、接收分块、校验与原子安装。
  MMDB/ASN 通过 fork 的不可变内存 reader 安全切换，旧查询保留自己的 reader；DAT 清除加载缓存后在下次应用配置时
  生效。内嵌模式关闭 mihomo 的隐式 GEO 下载，缺少或损坏的数据直接报错，不让配置解析等待网络。详见 routing.md §8.4。
- **覆写**（决策 D4：只做 Merge，不做 Script）：
  - 来源是一份全局覆写加上每份订阅各一份。请求里的 `overrides` 是一组 YAML 映射原文，按顺序应用：
    先全局覆写，再正在使用的订阅的覆写，后面的覆盖前面的。空串或只有注释的覆写不做任何事。
  - 位置在"解析用户 YAML"之后、平台补丁和 3.3 节安全项之前，所以覆写改不动开发模式护栏、自管模式的
    TUN 段和安全项（有测试覆盖）。
  - `prepend-rules` / `append-rules`、`prepend-proxies` / `append-proxies`、`prepend-proxy-groups` /
    `append-proxy-groups` 把列表插到 `rules`、`proxies`、`proxy-groups` 的前面或后面；插入发生在同一段覆写的
    其他键合并之后，所以同一段里替换整个列表再追加也成立。这六个键不进入最终配置。
  - 其余键做深度合并：映射递归合并，标量和列表整体替换。
  - 某段覆写解析失败（不是 YAML 映射，或插入键的值、目标不是列表）时返回 `invalid_config`，信息形如
    `override 2 of 3: …`，指出第几段出错。
  - mihomo 解析时会临时套用新配置的 general 部分（`temporaryUpdateGeneral`），所以运行中的 `Validate`
    会短暂影响模式等全局设置；分发器用操作锁串行执行它。
- **启停与重载**：
  - Start 首次应用配置；Reload 原地 `hub.ApplyConfig`，mihomo 在 TUN 配置不变时不重建 TUN。
  - Reload 不断开已有连接：`hub.ApplyConfig` 只替换代理表和规则表（`tunnel.UpdateProxies`、`UpdateRules`），
    不碰 `statistic.DefaultManager` 里的连接；入站只在地址变化时重建，关闭的也只是监听 socket。已有连接沿用
    建立时选定的出站，直到结束，即使那个节点已从新配置里删掉。应用期间（毫秒级）隧道处于 Suspend，这时新到的
    连接会被直接关闭（`tunnel.isHandle`）。`tests/e2e` 的 `test_reloads_keep_connections` 守住这一点。
  - 应用前先试开新配置要新开的入站端口（TCP，混合端口和 SOCKS 端口还有 UDP），已经由内核打开的跳过。端口被
    占用时直接返回 `ErrApplyFailed`，信息是系统的监听错误，什么都不改：Reload 保留原来的配置和端口，Start
    进入 FAILED。`hub.ApplyConfig` 会先关旧端口再开新端口、失败只记日志，没有这一步，运行中的内核会丢掉端口。
  - 应用后仍核对端口和 TUN 是否真的打开（`hub.ApplyConfig` 只记日志、不返回错误；试开与应用之间端口可能
    被抢走），没打开就返回 `ErrApplyFailed`：Start 回到空闲配置并进入 FAILED；Reload 保持运行并记录 `last_error`。
  - Stop 先调 `executor.Shutdown`（关闭 TUN、清理 iptables、保存 fake-ip 池），再应用一份空闲配置，
    然后关闭全部连接和旧 provider。`executor.Shutdown` 本是为进程退出写的，单独调用会留下监听端口、
    DNS 服务和 provider 的后台任务。对已停止的内核调用 Stop 不做任何事。
  - 连续启停 50 次后 goroutine 和文件描述符数回到初始水平（`TestStartStopDoesNotLeak`）。
- **查询与操作**：模式、代理组与节点、选择节点、测速、provider、规则、连接列表与关闭、流量与内存、
  fake-ip 与 DNS 缓存清理、日志订阅，覆盖 4.3 节的内核方法表。
  - 代理组按配置顺序（即 `GLOBAL` 的成员顺序）列出，`GLOBAL` 排最后，隐藏组不列出。
  - 选择节点对 selector 生效，对 url-test、fallback 是固定节点；健康检查会像 mihomo 自己的组测速一样解除固定。
  - 节点的 `delay_ms` 按所在组的测速地址取：从没测过时不填，最近一次测速失败时为 0，否则是延迟。界面把前者
    显示为"—"、后者显示为"超时"。重载会换掉节点对象，测速结果随之清空。
  - 连接的 `rule` 和规则列表的 `type` 用配置里的写法（`DST-PORT`、`MATCH`），不用 mihomo 内部的类型名
    （`DstPort`、`Match`）。
  - provider 列表不含 mihomo 为组内联节点生成的 compatible provider。
- **单实例**：mihomo 用包级全局变量保存状态，`engine.New` 在已有 engine 打开时直接失败。
- **mihomo 的运行时只在 engine 里**：保存运行时状态或操作它的包（`hub`、`executor`、`route`、`tunnel`、
  `statistic`、`listener`、`resolver`、`updater`、`cachefile`、`proxydialer`、`log`）只有 engine 引用；
  `admission`、`compose`、`vpngate` 只用 mihomo 无状态的解析函数、类型和常量。`internal/engine/imports_test.go`
  检查其他包的导入，守住这条界线。
- **接口直接用协议消息**（D31）：engine 的方法返回控制协议的 protobuf 消息（`controlpb`），分发器原样放进响应，
  不再映射。这些消息就是控制协议的数据模型；分发器是 engine 唯一的调用方；`compose`、`warp`、`vpngate` 本来就
  产出它们；而从 mihomo 类型到消息的映射只能留在 engine，因为分发器从不引用 mihomo。把映射挪出 engine，就得再
  定义一套与协议一一对应的 Go 类型，行为上没有任何收益。
- **mihomo 自身的竞态**：`log.SetLevel` 写全局变量时没有同步，`go test -race` 下 Reload 会报出；属于上游问题。

### 3.3 以 SYSTEM 身份运行时的安全要求

Windows 服务以 SYSTEM 身份、Linux 服务以 root 身份运行内核，下面每一项都必须满足，并且各有回归测试
（`internal/engine/security_test.go` 里的 `TestSecurity1` 到 `TestSecurity7`）。这些要求源自 libclash 里在移动端由应用沙箱兜底、在桌面上不再成立的地方。

| # | 要求 | 原因 | 实现与测试 |
| --- | --- | --- | --- |
| 1 | 任何构建都不带 `cmfa` 标签 | 该标签会让 mihomo 的 `IsSafePath` 恒为 true，路径沙箱失效 | `cmfa.go` 只在 cmfa 构建里参与编译，且无法通过类型检查；`New` 在 `features.CMFA` 为真时拒绝运行 |
| 2 | 流水线最后一步（在覆写之后）清空 `external-controller`、`-tls`、`-unix`、`-pipe`、`external-doh-server` 和 `secret` | 否则用户配置或覆写可以让 SYSTEM 开出 mihomo 控制器；其中 `-pipe` 的默认 SDDL 允许所有本地用户读写 | 同时清空 `external-ui`、`-url`、`-name`（否则 mihomo 会往 home 下载面板）；解析后再校验一次，各模式都测 |
| 3 | 初始化时开启 `route.SetEmbedMode(true)` | 第二道防线：万一控制器被启动，也关闭 `/restart`、`/configs` 写入和 `/upgrade` | 测试手动起一个 unix socket 控制器，确认这些接口被拒绝 |
| 4 | provider 路径用 `filepath` 规范化并检查 `filepath.IsLocal`；不设置 `SKIP_SAFE_PATH_CHECK` / `SAFE_PATHS` | 只按 `/` 切分时，Windows 上的 `..\` 可以跳出 `providers/`；`IsSafePath` 作为兜底 | mihomo 在启动时读取这两个变量，`New` 按行为自检（home 外的路径必须被拒），不通过就拒绝运行；测试用子进程带上变量验证 |
| 5 | 持久化节点选择（`profile.store-selected`） | 开机恢复后要回到用户上次选的节点 | 强制为 true；测试选择节点后重启内核，确认仍是该节点 |
| 6 | 组网出站只用作出站（[mesh.md](mesh.md) 第 4 节）：`easytier` 的 `enable-exit-node` 强制 false、`no-listener` 强制 true，`proxy-networks`、`mapped-listeners`、`listeners` 清空 | 这些选项让组网里的其他设备把本机当出口、进入本机所在的子网，向它们公布监听地址，或在所有网卡上接受它们的连接；以 SYSTEM 身份运行时会把用户的网络暴露出去 | 改写顶层 `proxies` 和 provider 的 `payload`；远程 provider 和带 `override-expr` 的 provider 在 `override-expr` 末尾追加同样效果的表达式，mihomo 对下载来的每个出站最后执行它们。测试覆盖配置、覆写、内联和远程 provider，并用 mihomo 的表达式求值器核对；同时确认三种组网出站的 `state-dir` 越出 home 时被拒绝（Tailscale 只在 `with_gvisor` 构建里有，CI 另外带这个标签跑） |
| 7 | Linux 上自管模式的 TUN 固定在产品的位置（D67）：`device` 强制为 `openweir0`，`iproute2-table-index`、`iproute2-rule-index` 强制为 9347；删除 `include-uid`、`exclude-uid`（及 `-range`）、`include-android-user`、`include-package`、`exclude-package`、`include-interface`、`exclude-interface`、`route-address-set`、`route-exclude-address-set` 和 auto-redirect 的标记与回落规则，`redir-port`、`tproxy-port` 置 0 | TUN 对整台机器生效（D66）：以 root 运行时，按 UID、包、接口挑选流量的列表会把别的用户的流量带进属主的隧道或漏在外面；`redir-port`、`tproxy-port` 只收防火墙规则送来的流量，服务不写这样的规则，以 root 开出属主选的端口没有意义；固定的位置让崩溃后的清理（`internal/tunclean`）知道删什么，也碰不到别的隧道 | `internal/admission/pins.go` 在覆写之后改写，解析后由 `admission.Verify` 再核对一次；`TestSecurity7LinuxTUNStaysPinned`，真实 TUN 上由 `tun` job 的 `TestPinnedTUN` 验证（第 11 节） |

拼装时，第 6 项关闭的每个选项在报告里给出 `mesh_restricted` 警告。EasyTier 不监听时能否打洞还要实测
（[mesh.md](mesh.md) 第 8 节）。

流水线还在所有模式下强制两项：`iptables.enable: false`（仅 Linux，失败时 mihomo 会直接退出进程）和
`ntp.write-to-system: false`（修改系统时间需要用户未必拥有的权限，不能由 SYSTEM 代劳）。

### 3.4 构建标签

mihomo 提供的可选标签有 `with_gvisor`、`with_low_memory`、`no_tailscale`、`no_zerotier`、
`no_easytier`、`no_fake_tcp`。任何情况下都不带 `cmfa`。Windows 服务带 `with_gvisor` 构建，四种 TUN 栈都提供，
由用户在设置里选择（决策 D3）；macOS NE 同样带 `with_gvisor` 构建（D3 在 macOS 上的决定，`scripts/build_apple.py`
的默认标签），fd 模式默认用 gVisor 栈。各构建标签的产物大小以对应构建为准。

- TUN 栈：`system` 和 `mips`（mihomo 的默认栈）总是可用；`gvisor` 和 `mixed` 需要 `with_gvisor`，否则要到创建
  TUN 时才报错，所以准入流水线在缺少该标签时直接以 `invalid_config` 拒绝这两种栈，不论它来自配置、覆写还是
  `RunOptions.tun_stack`。用户在设置页的"TUN 协议栈"里选（D3，ui.md §8），两个平台都默认 `mips`。选"跟随配置"
  而配置没写 `tun.stack` 时，自管模式用 mihomo 的默认栈 `mips`，fd 模式用 gVisor（3.1 节）。
- macOS NE 开启 `includeAllNetworks` 时，`system` 和 `mixed` 栈不能工作，只剩 `mips` 和 `gvisor`。sing-tun 有
  对应的检查（`StackOptions.IncludeAllNetworks`），但 mihomo 不传这个选项，所以由准入流水线在 fd 模式下把这两种栈
  换成 gVisor（3.1 节）。`includeAllNetworks` 默认关闭，用户可以在设置页打开（D19，ui.md §8），下次连接时生效；
  设置页同时把这两种栈置灰，已选的改成 `gvisor`。CI 的 fd 模式测试对这两种栈再各跑一次打开它的情形。
- 没开 `includeAllNetworks` 时，macOS 上的 `system` 和 `mixed` 栈靠 mihomo 增强版的一处修复：NE 扩展自己的 socket
  不进隧道，system 栈的 TCP 转发监听要绑定到 utun，回给 TUN 的包才不会从别的网卡出去。上游在 fd 模式下去掉了这个
  绑定（`listener/sing_tun/server.go` 的 `forwarderBindInterface`），增强版只在 Darwin 的 fd 模式下恢复它，与 sing-box
  一致；跟进上游时保留这个提交。CI 的 TUN 测试在 Linux 上跑，覆盖不到它，要在测试 Mac 上验收。
- 系统扩展的可执行文件（Release，`with_gvisor,with_naive`）由 Xcode 在签名前做 `strip -x`（`STRIP_STYLE: non-global`），
  最终体积包含下文静态链接的 Cronet 原生库。
- TUN 自动化在 Linux 网络命名空间中运行（第 11 节）；平台验收按 [维护清单](maintenance.md) 执行。

OpenWeir 保留 `github.com/metacubex/mihomo` 导入路径，通过 go.mod replace 锁定
[openweir/mihomo](https://github.com/openweir/mihomo) 的明确版本（D38）。内核和原生依赖版本以
[`src/core/go.mod`](../src/core/go.mod) 与 go.sum 为准，状态和许可证清单使用实际替换版本。
用户侧参数及示例见 [mihomo 配置指南](mihomo-fork.md)。
本项目的改动合并在 fork 的 `Alpha` 分支上，即上游的 `Alpha` 加上本项目的提交（D44、D52），Snell v1–v6 用上游的实现：v5 按 v4 连接，v6 的 `mode` 需与服务端一致，
显式 `unsafe-raw` 模式不提供加密及 PSK 验证；v3–v6 的 UDP 经 TCP 承载，不支持 v5 QUIC proxy。
Cronet Go 绑定使用 openweir 的 MetaCubeX/sing 适配版本；
Cronet 原生库由 `openweir/cronet-go/all` 的模块依赖选定。
Windows 的绝对路径加载必须调用同一套 openweir 绑定，不能混入旧 SagerNet Go 绑定的加载状态。

发布标签在 macOS 为 `with_gvisor,with_naive`，Windows 为 `with_gvisor,with_naive,with_purego`。
Naive 默认 HTTP/2，可用 `quic: true` 选 QUIC；UDP 需要 `udp-over-tcp: true` 及兼容服务端。
Windows 随服务带 `libcronet.dll`，从安装目录的绝对路径加载，不回退 PATH；macOS 把静态 Cronet 合并进
Go archive，并传递它所需的系统库和 framework。两端的原生版本均从 `cronet-go/all` 选中的 Go 模块图读取，
与绑定一起锁定，不能另找不同版本的 DLL 替换。Naive 节点和 REALITY 字段照常通过订阅、自定义方案和准入校验。
Windows x64 和 ARM64 分别使用 `windows_amd64`、`windows_arm64` 原生模块；Wintun 也按 Go 目标架构嵌入对应 DLL。

mihomo 的 go.mod 把
`google.golang.org/protobuf` 替换为 `metacubex/protobuf-go`；依赖里的 replace 不会传递，本模块用的是上游
protobuf，编译和测试都正常。

## 4. 控制协议

两个平台共用同一组 Protobuf 消息和同一个 Go 分发器，区别只在传输层和"启停"这类宿主方法。
协议只有请求和响应两种消息，没有服务端主动推送，因为 macOS 的 provider message 只支持一问一答。
schema 放在 `proto/openweir/protocol/control.proto`，Go 与 Python 的绑定由它生成。
Swift 侧（管理库和扩展）只转发字节，不解析消息。

### 4.1 消息

```proto
message Request  { uint32 protocol_version = 1; uint64 id = 2; uint32 timeout_ms = 3; int64 deadline_unix_ms = 4; oneof method { ... } }
message Response { uint32 protocol_version = 1; uint64 id = 2; oneof result { Error error = 3; ... } }
message Error    { string code = 1; string message = 2; bool retryable = 3; }
```

- 协议版本放在消息体里，两种传输都能校验；版本不一致时返回错误，不做兼容。
- 响应的 `id` 必须与请求一致。
- 未知方法、未知枚举、缺少必填字段一律返回错误，不做兼容猜测。
- 会改变状态的方法和需要配置解析器的预览、校验由一个执行队列串行处理；要拿内核生命周期锁的查询
  （`ListGeoCategories`、`GetGeoUpdate`）也在这个队列里等，不在内核里等锁；普通查询最多 32 个同时执行。
  排队时可以取消，已经过期的请求不进入内核。订阅使用连接的生命期，不使用单次请求的期限。

### 4.1.1 请求期限与宿主恢复

`host/timeouts.py`、`internal/control/timeouts.go` 和 `internal/operation` 共同执行 D33：

| 操作 | UI 总预算 | 宿主预算上限 | 内核预算上限 |
| --- | --- | --- | --- |
| 普通查询 | 15 秒 | 12 秒 | 9.6 秒 |
| 配置校验、启动、重载、分流预览和导出 | 60 秒 | 55 秒 | 50 秒 |
| 停止、认领、系统代理、组网登录 | 30 秒 | 25 秒 | 20 秒 |
| 测速、更新 provider、注册 WARP | 120 秒 | 110 秒 | 105 秒 |
| VPN Gate 列表 | 75 秒 | 70 秒 | 65 秒 |

`UploadGeo` 的宿主上限与配置校验相同：最后一块要读取、校验并解析最多 256 MiB 的文件。界面仍按普通查询给它
15 秒，所以实际用到的是这 15 秒。

UI 的预算包含建立连接、认领与重试、等待发送锁、发送和响应。发送前扣掉已用时间与响应余量，把剩余预算写入
`timeout_ms`，同时写本机绝对截止时间 `deadline_unix_ms`，这样传输期间过期的请求也不会开始执行。宿主再扣掉最多
5 秒（短请求为预算的五分之一）给内核，调用者只能缩短预算，不能扩展上限。两个字段都是可选补充，零值使用宿主默认
上限，字段号不改变已有消息，因此协议版本保持 1。认领的整个重试循环另外限制为 20 秒。
Windows 和开发服务上，一个 UI 进程的请求和订阅共用一条连接。已发出的请求超时或被取消时连接保持打开，迟到的响应
丢弃；还没写出的请求说明发送卡住，这时关闭连接，下一个请求重新连接。

调用者断开时取消还在排队的操作；已进入内核的事务保留自身期限，在结束前始终占用执行槽。普通查询、串行队列里不改变
状态的请求（`Validate`、`InspectSource`、`PreviewGroup`、`MatchRule`、`ConvertToPlan`、`ExportPlan`、
`ListGeoCategories`、`GetGeoUpdate`）、过了期限就不再写入的 `UploadGeo`，以及过了期限就不再改属主的认领（Linux 上
它向 logind 查询调用者的会话，次数随调用者的会话数增长，查询带着请求的期限）迟到时，调用者照样在期限时得到
`timeout`，请求继续占着执行槽直到返回，结果丢弃；超出这个方法自己的宿主预算仍未返回才算卡死，不论调用者给的期限
多短：解析和 logind 不会因为调用者着急而变快，任何通过校验的调用者都能给出只剩 1 毫秒的期限，为此回收宿主会连
别人的隧道一起断掉。不可安全中断的
内核写操作超时立即把分发器标记为不可用（接管也是：迟到时它可能已停掉另一个用户的隧道，却没改属主），返回 `timeout`，后续请求得到 `core_unresponsive`。生产宿主在短暂发送
余量后以带诊断原因的致命错误退出：Windows 由 SCM 恢复服务，macOS 由系统回收扩展进程与隧道。不会释放执行槽后再并行启动另一个内核，也不会接受迟到的成功结果或把它写回持久化配置。

串行请求留给内核的时间不足 1 秒时直接返回 `timeout`，排队后剩余不足 1 秒的也不开始：UI 可能只剩几毫秒，
这样的事务进入内核只会超时并回收宿主。`Start`、`Reload` 和服务的自动恢复要应用整份配置（打开端口、TUN 和 DNS，
加载可能要下载的 provider），门槛是 20 秒。`Stop` 时间不足时也不保存意图。

显式 `Stop` 在等待内核前重新校验属主、保存 `was_running=false`，并使旧的 Start、Reload 和自动恢复失效；旧操作完成时
直接停止内核，不把断开意图改回连接。Windows 服务在自己的状态锁下使旧操作失效，`Applied` 在同一把锁下检查；
这把锁不跨越系统代理（以属主身份调用 WinINet）、内核或配置文件写入，`profile.json`、`state.json` 总是写入当时
最新的意图，所以断开只等小文件写入，不等慢的连接收尾。宿主恢复前也重新检查断开意图与属主登录状态。连接 EOF 会先取消请求再等待结束，
响应写入（含写锁等待）最多 5 秒。关闭分发器会停止接收请求并取消其队列。

macOS 管理库的启停、加载/保存 VPN 配置和 provider message 共用每次操作的单调时钟期限，排队和每个回调都消耗同一份
预算。Python 还在原生超时外保留 2 秒余量，管理库没有返回时 UI 也能结束等待；过期回调不会启动后续步骤。
用户允许扩展由独立的等待授权状态表示，不靠延长内核请求来等待。

### 4.2 传输

| | Windows | macOS |
| --- | --- | --- |
| 通道 | 命名管道（见 5.3 节） | `NETunnelProviderSession.sendProviderMessage` → `handleAppMessage`（见 6.3 节） |
| 分界 | 12 字节帧头 + 载荷 | 系统按整条消息投递，不需要帧头 |
| 连接 | 每个 UI 进程一条长连接，可同时有多个请求在途 | 每次调用一问一答 |
| 身份 | 连接建立时校验一次 | 由系统保证只有本应用能取得 session |
| 可用时机 | 服务运行即可 | 隧道已连接、扩展进程在运行时 |

Windows 的帧头为 12 字节，整数一律小端序：

| 字段 | 长度 | 说明 |
| --- | --- | --- |
| magic | 4 字节 | 随产品名确定 |
| version | u16 | 协议版本，与服务端不一致时直接断开 |
| kind | u16 | 1 请求，2 响应 |
| length | u32 | 载荷长度。请求上限 16 MiB（配置可能很大），响应上限 8 MiB |

服务端先校验帧头（magic、版本、类型、长度上限），再分配载荷缓冲区。macOS 上由扩展在解码前检查消息长度。
响应的上限两种宿主都执行：分发器的回答编码后超过 8 MiB 时（如十万条内联规则的 `ListRules`、很大的 `ListGroups`、
`ConvertToPlan` 或 `ExportPlan`），改为回答不可重试的 `response_too_large`。帧写不出去会关闭整条连接，连带同一连接上
在途的请求和订阅，界面重连后再问还是一样。

任何交互用户都能运行界面、连上以 SYSTEM 身份运行的服务，所以服务限制连接：同时最多 64 条（含还在校验的），每个
用户最多 8 条，超出的直接断开。属主以外的调用者只能调用 `GetInfo` 和 `Claim`（5.4 节），它们只有几个字节；这样的
调用者发来超过 4 KiB 的请求时，服务只读出开头的 64 字节取请求的 `id`，跳过其余部分，按它此刻得到的
`not_claimed`、`owned_by_other_user` 或 `service_restarting` 作答，不把载荷读进内存，也不解码，连接照常可用。
Windows 上 UI 断线后按退避间隔重连，并重新建立订阅。

### 4.3 方法表

`Claim` 和 `SetSystemProxy` 只在 Windows 服务上提供。`Validate`、`Start`、`Reload`、`Stop` 两种宿主都有：macOS 的
配置也经 `Start` / `Reload` 传入（D7），隧道本身的启停走 `NETunnelProviderManager`。

| 方法 | 平台 | 说明 |
| --- | --- | --- |
| `GetInfo` | 两者 | 协议版本、服务版本、mihomo 版本、运行状态；Windows 上还返回属主状态（空闲 / 调用者 / 其他用户，5.4 节） |
| `Claim` | Windows | 服务没有属主、调用者已是属主，或属主的隧道没在运行时认领；带 `take_over` 时，有管理员权限的调用者还能接管另一个用户运行中的隧道（5.4 节） |
| `Validate` | 两者 | 配置只经过流水线解析，不应用 |
| `Start` | 两者 | 提交配置（YAML 或拼装来源）、覆写和运行选项，然后准入、应用；Windows 上还要持久化（5.2 节） |
| `Reload` | 两者 | 运行中替换配置，由 `hub.ApplyConfig` 原地应用；Windows 上同样持久化 |
| `Stop` | 两者 | 停止内核；Windows 上还清除 `was_running`、还原属主的系统代理 |
| `SetSystemProxy` | Windows | 开启或关闭属主的系统代理 |

内核方法两个平台都有，直接调用 engine：

| 方法 | 说明 |
| --- | --- |
| `GetStatus` | 运行状态、模式、运行时长、内存用量、连接数 |
| `SetMode` | 切换 rule / global / direct |
| `ListGroups` / `GetGroup` | 代理组及节点，支持排序；节点带两种测速各自最近的结果 |
| `SelectProxy` | 在 selector 组中选择节点 |
| `HealthCheck` / `TestDelay` | 组健康检查、单节点测速；`test` 选 HTTP（默认）或 TCP 握手（D32） |
| `ListProviders` / `UpdateProvider` | provider 列表与更新 |
| `ListRules` | 规则列表 |
| `CloseConnection` / `CloseAllConnections` | 关闭连接 |
| `FlushFakeIP` / `FlushDNSCache` | 清理 fake-ip 池和 DNS 缓存 |
| `SubscribeLogs` / `SubscribeTraffic` / `SubscribeConnections` | 开始订阅，返回 subscription_id |
| `PollEvents` | 取走某个订阅自上次拉取以来缓存的事件 |
| `Unsubscribe` | 结束订阅 |
| `InspectSource` | 按拼装的方式读一份订阅：节点及其地区、有没有规则、策略组和规则的数量，读时略去或改动的内容（subconv 的警告）；顺带刷新路由模板 |
| `ListGeoCategories` | home 里 GEO 数据的 GEOSITE / GEOIP 分类名，以及文件的 sha256 和修改时间 |
| `GetGeoUpdate` | 已应用配置的更新代次、周期、实际使用的数据集及安装时间；停止或关闭自动更新时为空 |
| `UploadGeo` | 按代次、文件名和偏移接收最多 48 KiB 的块；完整文件最多 256 MiB，校验 SHA-256 和格式后原子安装 |
| `PreviewGroup` | 按方案草稿和节点池算出一个策略组的成员，供策略组编辑器预览 |
| `MatchRule` | 用运行中的配置或另行构建的草稿匹配一个域名或 IP，返回命中的规则、条目 id 和出站链路 |
| `ConvertToPlan` | 把一份订阅或 mihomo 配置的策略组和规则转成方案，附摘要和没能转换的规则 |
| `ExportPlan` | 把方案写成可分享的 `proxy-groups` 和 `rules`，或写出内核会运行的完整配置 |
| `RegisterWarp` | 经运行中配置的一个组注册 WARP 设备，或为已有设备换另一种协议的密钥 |
| `ListVpnGate` | 经运行中配置的一个组取 VPN Gate 的服务器列表，返回能用的 TCP OpenVPN 服务器 |
| `GetMeshStatus` | 运行中配置里每个组网出站的状态：是否在线、本机的组网地址、对等点数量、登录链接 |
| `LoginMesh` | 为一个组网出站取登录链接（Tailscale 发起交互式登录，ZeroTier 给出 SSO 链接），界面在浏览器里打开 |

`PreviewGroup` 到 `ExportPlan`（字段号 51 到 54）的约定见 routing.md 8.2、8.3、8.8 节；`RegisterWarp`（55）、
`ListVpnGate`（56）见 [exits.md](exits.md) 3.2、5.2、7.2 节；`GetMeshStatus`（57）、`LoginMesh`（58）见
[mesh.md](mesh.md) 10.5 节。

方法的行为约定：

- `Validate`、`Start`、`Reload` 携带配置来源、覆写列表 `overrides`（先全局、后正在使用的订阅，见 3.2 节）和
  `RunOptions`（`Validate` 没有），经过 3.2 节的准入流水线。配置来源是 oneof：订阅原文 `config_yaml`，或拼装
  来源 `composition`（节点池的订阅、信息节点表达式、方案 JSON，routing.md 8.1、8.5 节）。用 `composition` 时
  三个方法返回 `CompositionReport`，用 `config_yaml` 时返回 Empty。
  `mixed_port` 超过 65535、`tun_stack` 不是已知的值时返回 `invalid_request`。`RunOptions` 不带
  `includeAllNetworks`：它属于 macOS 的 VPN 配置，连接时才生效，由扩展在 attach 时告诉 engine（6.2 节）。
- `HealthCheck`、`TestDelay` 的 `test` 选测速方式（D32），未知的值返回 `invalid_request`：
  - HTTP（`DELAY_TEST_UNSPECIFIED`）是 mihomo 的 URL 测试：经节点请求组的测试地址（`TestDelay` 用请求里的
    `test_url`），结果记在 mihomo 的历史里，即 `Proxy.delay_ms`。`HealthCheck` 还像 mihomo 自己的组测速一样取消
    url-test、fallback 组的固定选择，让它们按新结果重新选。
  - TCP 握手（`DELAY_TEST_TCP`）：内核用 mihomo 的拨号器直接连节点的服务器和端口，计到连接建立为止，像 mihomo 的
    出站一样绑定出口网卡，不进 TUN；界面进程不拨号，开着 TUN 时它的连接会被接管。服务器名先用拨号同一个解析器
    解析，不计入时间。只说明服务器能连上，不说明代理可用。结果由 engine 按节点名保存（连同拨的地址，地址变了的
    不算），应用下一份配置（`Start`、`Reload`）时清空，即 `Proxy.tcp_delay_ms`：同样没测过不带、失败为 0。它不改
    任何组的选择：url-test、fallback、load-balance 组只按 mihomo 的 URL 测试选择，URL 测试没有 TCP 方式。
    `HealthCheck` 每个节点只测一次，最多同时 32 个握手，整体仍是 5 秒：轮到之前就到时的节点保留上次的结果，
    被截断的记为失败；`TestDelay` 用请求的超时。
  - 只测总是经 TCP 连服务器的类型：Shadowsocks、ShadowsocksR、Snell、SOCKS5、HTTP、VMess、VLESS、Trojan、SSH、
    AnyTLS、Sudoku。其余没有固定 TCP 接入方式，`tcp_delay_ms` 不带：可选择 QUIC 的 Naive，走 UDP 的 Hysteria、Hysteria2、TUIC、
    WireGuard、ShadowQUIC，按选项可能走 UDP 的 Mieru、OpenVPN、MASQUE、TrustTunnel，组网出站，直连、拒绝；
    经 `dialer-proxy` 连服务器的节点也不测，直接握手走的不是它的路径（如 WARP、VPN Gate 出口）。成员是组时，
    测量和报告的都是它此刻所用的节点；load-balance 组没有单一节点，不带。`TestDelay` 对这些返回 `invalid_request`。
- `ListRules` 的 `Rule.entry_id` 和连接快照的 `Connection.rule_entry_id` 是运行中的规则来自哪个规则条目
  （兜底是 `fallback`）；订阅自带的规则和覆写插入的规则为空。
- `InspectSource`、`ListGeoCategories` 只读，不需要内核在运行，两种宿主都提供（macOS 上仍要隧道已连接，6.3 节）。
  `InspectSource` 读不了订阅时返回 `invalid_config`；`ListGeoCategories` 在 home 里没有某个文件时那一类为空，
  `ServiceHost` 改用应用附带的分类名清单。
- `Stop` 对已停止的内核不做任何事。开发模式下 `Claim` 直接成功、`GetInfo` 报告调用者就是属主，因为开发 socket
  只接受运行服务的那个用户。
- Windows 服务上，属主以外的调用者只能调用 `GetInfo` 和 `Claim`，其余方法得到 `not_claimed`（可以认领：服务没有
  属主，或属主的隧道没在运行）或 `owned_by_other_user`（另一个用户的隧道正在运行）。
- 内核未运行时，列表类查询（代理组、provider、规则）返回空列表，改变状态的内核方法返回 `not_running`；
  `GetStatus` 和订阅随时可用。
- `Claim` 和 `SetSystemProxy` 只在 `HostMethods` 打开时提供（Windows 服务和开发服务），其余宿主返回
  `unsupported_method`，`RunOptions.system_proxy_enabled` 也是；其余方法在所有宿主上都有。
- 系统代理：开发服务对开启请求（`SetSystemProxy`，以及 `RunOptions.system_proxy_enabled`）返回
  `unsupported_method`，关闭请求直接成功。Windows 服务把属主的系统代理指向 `RunOptions.mixed_port`（5.5 节），
  所以开启时这个端口不能为 0；`SetSystemProxy` 开启需要内核在运行（否则 `not_running`），关闭随时可以。
  `GetStatus.system_proxy_enabled` 是服务的系统代理此刻是否在属主那里生效。

错误码：

| 码 | 含义 | retryable |
| --- | --- | --- |
| `invalid_request` | 请求本身不合法：缺少字段、未知枚举、不存在的组或节点、组不接受选择等 | 否 |
| `unsupported_protocol_version` | 协议版本不一致 | 否 |
| `unsupported_method` | 当前宿主不提供该方法或该能力（如开发服务上的 TUN 和系统代理） | 否 |
| `not_implemented` | 方法已定义，但当前宿主没有实现 | 否 |
| `not_claimed` | Windows 服务不属于调用者，但可以认领（5.4 节） | 否 |
| `owned_by_other_user` | Windows 服务属于另一个用户，他的隧道正在运行；没有管理员权限的接管也得到它 | 否 |
| `service_restarting` | 认领换了属主，服务要重启才能打开新属主的 home；稍后再认领 | 是 |
| `invalid_config` | 配置无法解析，或被准入流水线拒绝；`message` 是 mihomo 的原始错误文本。拼装出错时以 `plan: ` 或 `subscription "名称": ` 开头 | 否 |
| `not_running` | 需要运行中的内核 | 否 |
| `already_running` | 内核已在运行时调用 `Start`（切换配置走 `Reload`） | 否 |
| `apply_failed` | 配置没有生效：macOS 扩展没能把 TUN 交给 mihomo；`message` 是原因 | 是 |
| `inbound_failed` | 端口或 TUN 没有打开：`Start`、`Reload` 前试开的新端口被占用，或应用后 mihomo 没能打开（原因只在它的日志里）。`message` 只列出它们，如 `mixed-port 9347, TUN`，由界面措辞。`Start` 时内核停在失败状态；`Reload` 试开失败时保留原来的配置，应用后才失败时其余部分照常生效 | 是 |
| `system_proxy_failed` | Windows 服务没能写属主的系统代理，或没能写回他原来的设置（`SetSystemProxy`；`Stop` 时隧道已经断开） | 是 |
| `system_proxy_unavailable` | Linux 上属主的桌面没有服务能写的代理设置（只支持 GNOME 和 KDE，D63），`SetSystemProxy` 开不了系统代理；界面把这一行设为不可用 | 否 |
| `started_without_system_proxy` | `Start` 或 `Reload` 已经生效，隧道在运行，但系统代理没能按 `RunOptions` 更改 | 是 |
| `provider_update_failed` | mihomo 没能更新 provider；`message` 是它的原文 | 是 |
| `mesh_login_failed` | 组网出站没有给出登录链接 | 是 |
| `claim_failed` | 认领时服务没能记下新属主 | 是 |
| `take_over_failed` | 接管时没能停下另一个用户的隧道，或没能记下新属主 | 是 |
| `unknown_subscription` | 订阅不存在、已过期，或属于其他调用者 | 否 |
| `too_many_subscriptions` | 同时存在的订阅超过上限 | 是 |
| `operation_failed` | 其他内核操作失败，如测速超时、WARP 注册被拒；`message` 是原文，界面显示在「操作失败：」之后 | 是 |
| `timeout` | 请求排队、传输或执行期限已到 | 是 |
| `cancelled` | 排队请求被取消，或连接操作被后来的断开意图取代 | 是 |
| `core_unresponsive` | 内核操作未在期限内结束，宿主正在回收，不能继续使用这个运行时 | 是 |
| `response_too_large` | 回答编码后超过 8 MiB 的响应上限（4.2 节） | 否 |
| `internal_error` | 无法编码响应 | 否 |

### 4.4 订阅

协议没有服务端推送，订阅由"服务端缓存 + 客户端拉取"实现：

- 订阅建立后，分发器为它维护一个有界缓冲区，持续写入事件。
- 客户端定期调用 `PollEvents` 取走缓冲区里的事件。
- 缓冲区满时丢弃最旧的事件，下一次 `PollEvents` 的结果里带上丢弃数量。单个慢客户端不会阻塞内核。
- 超过 30 秒没有被拉取的订阅自动失效。Windows 上连接断开时，该连接的订阅也立即失效。

| 订阅 | 事件 | 建议拉取间隔 | 缓冲上限 |
| --- | --- | --- | --- |
| 日志 | 每条日志，按级别过滤（未指定时为 info） | 0.5 秒 | 1024 条 |
| 流量 | 每秒一条：上下行速率与累计值 | 1 秒 | 600 条 |
| 连接 | 每秒一份快照，最多 4 MiB | 1 秒 | 4 份（每份快照都取代前一份） |

实现细节：

- 订阅属于创建它的调用者（`peer.Identity.UserID`），其他调用者拉取或退订时得到 `unknown_subscription`。
  订阅 ID 是随机的 53 位整数。
- 同时最多 64 个订阅。单次 `PollEvents` 最多返回 `max_events` 条（0 表示不限），事件累计超过 4 MiB 时
  剩余的留到下一次，保证响应不超过 8 MiB 的帧上限。一份连接快照总是整份返回，所以它自己也限制在 4 MiB：
  连接多到装不下时（约三万条起），快照只带最早建立的那些，新建的略去，活动页的连接的行和按行算的速率因此保持稳定。
  `GetStatus` 的连接数不受影响。
- 有订阅时才运行一个采样协程：每秒采一次流量和连接（多个订阅共享同一份样本），并清理过期订阅；
  有日志订阅时才订阅 mihomo 的日志。没有订阅时两者都不运行。
- "连接断开即失效"靠分发器收到的 `ctx`：Windows 管道上它随连接结束而取消；macOS 的 provider message
  没有连接，只靠 30 秒过期。

两个平台用同一套拉取逻辑，UI 不需要为推送和拉取分别写代码。

## 5. Windows：特权服务

### 5.1 安装布局

```text
C:\Program Files\OpenWeir\            默认位置；可自定义，安装目录管理员所有、普通用户只读运行
├── OpenWeir.exe                      Nuitka standalone UI
├── openweir-service.exe              Go 服务；wintun.dll（0.14.1）由 sing-tun 嵌在里面，从内存加载
├── geodata\                         附带 GeoSite.dat、GeoIP.dat、geoip.metadb、ASN.mmdb（D18），服务补齐 home 缺少的文件
├── LICENSE、openweir\licenses\        许可证与第三方声明（release.md 第 5 节）
├── uninstall.exe
└── …                                  Python / Qt 运行依赖

C:\ProgramData\OpenWeir\              仅 SYSTEM 与 Administrators 可访问
├── service.log                        服务日志；运行中超过 1 MiB 就移到 service.log.1
├── owner.json                         属主的 SID、会话编号和连接所属的 Windows 登录时间
└── users\<SID>\                       该用户的 mihomo home 目录（IsSafePath 根）：只有 SYSTEM 能写，属主能读
    ├── profile.json                   最近一次 Start / Reload 生效的请求：配置来源、覆写、运行选项（protojson）
    ├── state.json                     was_running：同一次 Windows 登录中是否恢复隧道
    ├── resume-attempt.json            自动恢复尚未完成的保护标记，仅含开始时间；阻止崩溃循环
    ├── proxy.json                     服务的系统代理生效期间，属主自己原来的代理设置（5.5 节）
    ├── GeoSite.dat、GeoIP.dat、geoip.metadb、ASN.mmdb  GEO 数据：打开 engine 前从 geodata\ 补齐，之后由 engine 更新
    ├── providers\ …                   provider 与规则集缓存
    ├── routing-template\               subconv 的路由模板和它的清单（D54）
    └── cache.db                       mihomo profile 缓存，包括节点选择（store-selected）
```

- 服务启动和认领时创建这些目录并设置 ACL：所有者是 Administrators（管理员总能取回），DACL 受保护，不继承
  ProgramData 默认允许用户新建子目录的 ACE。已有的目录如果是链接，或者不是 SYSTEM 或 Administrators 建的，服务
  拒绝使用：它的创建者能把 ACL 改回去，也可能在里面留了链接。
- 属主对自己的 home 只能读：mihomo 以 SYSTEM 身份在里面写文件，属主能写的话，放一个链接就能把这些写入引到任意
  位置。
- `profile.json` 是订阅原文或拼装来源，可能含订阅链接里的令牌和 WARP 账户的密钥（[exits.md](exits.md) 第 3 节），
  所以只有 SYSTEM 和属主能读。

UI 必须使用 Nuitka standalone 模式。onefile 模式会解压到 `%TEMP%` 后运行，客户端路径校验会失败，
而且 `%TEMP%` 对用户可写。

### 5.2 服务

- 服务名 `OpenWeirService`，以 LocalSystem 身份运行，自动启动。
- SCM 故障恢复：依次在 5 s、15 s、60 s 后重启。
- 接受的控制事件：Stop、Shutdown、SessionChange（SessionLogon、SessionLogoff）、PowerEvent。
  另外经 `PowerRegisterSuspendResumeNotification` 接收现代待机通知；回调只发布事件，不等待内核。
- **一个进程只服务一个属主**：启动时读 `owner.json`，在属主的 home 里打开 engine；没有属主时不打开 engine，只回答
  `GetInfo` 和 `Claim`。认领换了属主时（包括第一次认领），服务写好新的 `owner.json`，回复 `service_restarting`，
  启动一个 `openweir-service.exe -restart` 辅助进程，然后退出；辅助进程等服务停下后再启动它，新进程打开新属主的
  home。辅助进程没能启动时，服务以错误退出，由 SCM 的故障恢复重启它：安装器打开了 `failureflag`，服务以错误
  退出也算故障，正常退出则不算。界面重连后再次认领（5.4 节）。
- **持久化**：`Start`、`Reload` 生效后写 `profile.json` 并置 `was_running`；`Stop` 清除 `was_running`；
  `SetSystemProxy` 改写 `profile.json` 里的系统代理开关。写入失败只记日志，已经生效的请求照常成功。节点选择由
  mihomo 的 `store-selected` 存在 home 的 `cache.db` 里（3.3 节第 5 条）。
- **恢复**：`was_running` 为真且仍是原来的 Windows 登录会话时才恢复，走与 `Start` 相同的流水线。
  服务先监听管道，再像处理属主登录一样在后台恢复：内核启动最多用掉 `Start` 的整个预算，这期间界面照常连接；
  这时的 `Stop` 立即保存断开意图，并在执行队列里取代这次恢复。
  `Start`、`Reload` 生效时记录 WTS 的 `LogonTime`；恢复时同时核对 SID、会话编号和登录时间。
  同一次登录中的服务重启、升级仍恢复，睡眠唤醒仍按 D34；重新登录或重启后不沿用旧连接意图。
  会话编号被复用、旧版本没有登录时间、查询登录时间失败时，都不能凭旧状态自动连接。
  开机后由用户启用的登录计划任务启动界面并连接；未启用时，服务可空闲运行，但不自动建立隧道。
- 服务停止（关机、升级）时还原属主的系统代理，`was_running` 保留供同一次登录中的恢复使用。
- 分层期限与卡死恢复见 4.1.1 节。SCM 请求停止或关机时最多等待 20 秒清理，超过后结束进程；显式服务停止不触发恢复循环。

**睡眠与唤醒**（D34，`internal/power`、`internal/owner/power.go`）：

- 合并 SCM 和原生回调的重复通知，记录每次睡眠的序号与最新状态；即使睡眠、唤醒发生在消费队列之前，也会执行一次恢复。
  自动唤醒和随后用户活动的通知属于同一轮；没有前置睡眠通知的关键唤醒也可以触发重置。
- 睡眠时停止内核并还原系统代理，保留 `was_running`、配置和节点选择；唤醒先清理旧连接与 TUN，再恢复最近成功的配置。
  只恢复仍登录着的原属主，且其连接意图仍为开启。空闲用户、主动断开（包括退出 OpenWeir，D41）、注销、换属主或服务关闭
  都会取消恢复。
- 重试间隔依次为 0、1、2、5、10 秒，整轮最多一分钟。先检查本机接口是否启用且有可用地址，不发公网探测请求；
  真正的配置/内核错误仍由启动返回。无效配置或内核卡死不继续重试。睡眠/注销等临时停止与用户断开分别处理。
- `GetStatus.recovery_state` 报告 sleeping、waiting_network、connecting、failed 或 none；`recovery_error` 只给稳定原因码。
  恢复时界面与托盘都允许断开，失败后显示原因并允许手动连接。
- 登录/注销事件在记录顺序后异步执行；同一会话的新事件取消旧事件排队的工作，其他用户的事件不覆盖属主的事件。
- 每次自动恢复先写 `resume-attempt.json`，成功后清除；普通错误返回后也清除。注销或新的电源事件只撤回还在排队的
  恢复，已进入内核的启动结束后才决定是否清除。卡死、超时或进程崩溃留下标记时，下一次
  服务启动保持可用但不自动连接，界面说明恢复失败。用户手动连接成功后清除保护，避免 SCM 对同一配置无限重启。

### 5.3 管道与客户端校验

管道名为 `\\.\pipe\ProtectedPrefix\Administrators\openweir`，SDDL 为
`D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGW;;;IU)`。这是服务唯一的对外入口。

`ProtectedPrefix\Administrators` 前缀下只有管理员和 SYSTEM 能创建管道，因此客户端不必再核对服务端
PID 来防止管道名被抢注。

服务在每条连接建立时校验客户端（`internal/peer`），任一项不通过就断开：

1. 用 `GetNamedPipeClientProcessId` 取得客户端进程，并在整个连接期间持有其进程句柄，这期间进程 ID 不会给别的
   进程用；
2. 以只允许共享读的方式打开客户端的映像文件，比较它与服务旁边的 `OpenWeir.exe` 的卷序列号和文件 ID。只打开本机固定或可移动
   磁盘上的映像：服务以 SYSTEM 运行，打开共享上的文件会以计算机账户向共享的服务器认证。客户端的映像按卷设备路径
   打开，途中不跟随任何链接（`OBJ_DONT_REPARSE`）：Windows 记下的是进程启动时链接指向的路径，途中再有链接就是
   之后才放进去的，可能把这次打开引到共享上。打开时也不等待别的程序在这个文件上持有的 oplock 让出（读取签名时
   仍会等）。映像的句柄
   同样持有到连接结束，这期间文件不能被改写、改名或删除。服务自己的 `openweir-service.exe` 也按文件 ID 接受，它是
   管理员接管用的辅助进程（5.4 节），要求第 3 项读到管理员权限；
3. 客户端必须在用户会话里（会话 ID 不为 0）；读取它 token 的用户 SID、会话 ID，以及 Administrators 组是否启用
   （管理员权限），作为属主判断的身份；
4. 发布构建（`scripts/build_windows.py --sign`，链接时设 `product.SignedRelease=true`）还要求客户端的 Authenticode
   签名为 Windows 信任，签名证书主题的显示名是 `product.WindowsSigner`（`OpenWeir`），并且证书带
   `product.WindowsSignerEKU` 这个扩展密钥用法（EKU）。Artifact Signing 的证书有效期只有几天、每天换新，中间 CA 也会变
   （D42），所以不固定证书或 CA；组织名别的同名机构也可能通过验证，而这个 EKU 是 Artifact Signing 只发给 OpenWeir 这个
   证书配置文件的。不检查吊销：那可能要联网，而且每条连接都要做。被拒的连接在 `service.log` 里记一行
   `rejected control client`，原因是 `pipe client signature: …` 或 `pipe client is signed by …`；
5. 最后确认客户端进程仍在运行。

谁都可以反复连接，所以这类日志限流：`rejected control client`、连接数超限的 `refused a control connection` 和
读取出错的 `control connection closed`，同一类每分钟最多记一行，下一行的 `unlogged` 写明这期间略去了几条。

服务启动时在 `service.log` 的 `service started` 一行记下 `signed=true` 或 `signed=false`。

**未签名的构建**：CI、测试 VM 和本地的构建不加 `--sign`，链接服务时只注入版本，`SignedRelease` 保持默认的 `"false"`，
服务把零值的 `peer.Signer` 交给 `peer.PipeClientVerifier`，只跳过第 4 项；1.0.0 也是这样（D29）。第 1、2、3、5 项
照常：客户端必须就是服务旁边那个 `OpenWeir.exe` 文件本身（卷序列号和文件 ID 相同，连接期间锁住），复制到别处的同一个
程序、同名的其他程序都会被断开。安装目录（默认 `C:\Program Files\OpenWeir`）只有管理员能写，所以能换掉这个文件的人本来就
能换掉服务。`peer_windows_test.go` 用零值的签名者测这几项（复制出的程序被拒、界面没装时被拒、会话 0 被拒），以及服务的
可执行文件只在有管理员权限时通过（以 UAC 那样过滤过的 token 起的子进程被拒）；用发布的签名者测未签名的测试程序被拒，
用 Edge 的微软签名测显示名和 EKU 的读取，以及同名不同 EKU 被拒（`signer_test.go` 用生成的证书在所有平台上测后者）。
CI 的 `smoke-test.ps1` 用 PowerShell 连一次装好的服务的管道，只确认它在监听；发布工作流以 `-Signed` 运行它，另外核对
装好的程序的签名、`signed=true`，以及服务没有因签名拒绝界面。界面的更新器用同样的两项校验下载的安装包（release.md
第 3 节）。

做法参考 sing-box `experimental/boxdd` 的 `peer_windows.go`。

### 5.4 属主

实现在 `internal/owner`。

- 同一时间只有一个属主，按用户 SID 认定。`owner.json` 还记下他最近一次认领或登录所在的会话，写系统代理和判断
  注销时用它。
- `GetInfo` 的属主状态：调用者就是属主时为"调用者"；另一个用户的隧道在运行（内核不是停止或失败）时为"其他
  用户"；其余情况（没有属主，或属主的隧道没在运行）为"空闲"。
- 属主以外的调用者只能调用 `GetInfo` 和 `Claim`，其余方法得到 `not_claimed` 或 `owned_by_other_user`（4.3 节）。
- `Claim`：调用者已是属主时成功（会话变了就记下新的）；服务没有属主，或属主的隧道没在运行时，改认调用者，服务
  重启（5.2 节）；另一个用户的隧道在运行时返回 `owned_by_other_user`。属主注销后清除连接意图，这期间
  其他用户可以认领；原属主下次登录是否连接由其登录项决定，不自动接管其他用户的隧道。
- 属主注销他所在的会话时停止隧道并清除 `was_running`（决策 D5）。TUN 是全局的，不停止的
  话，其他用户的流量会走属主的订阅。
- 界面（`ServiceHost`）只在要做事时认领：只读的请求（状态、代理组、规则、订阅、GEO 分类、停止、关闭连接）遇到
  `not_claimed` 时按内核停止作答，不认领。两个用户同时开着界面时，各自的轮询因此不会把服务抢来抢去（每换一次
  属主都要重启服务）。其余请求遇到 `not_claimed` 就先认领，等过服务重启再发一次。遇到 `owned_by_other_user` 时，
  首页的状态区写"其他用户正在使用"，连接按钮不可用；管理员在连接卡片的提示条上另有"接管…"。
- **管理员接管**（决策 D5b）：另一个用户的隧道在运行时，管理员经 UAC 确认后可以接管。那个用户的隧道停止，管理员
  成为属主；不是管理员的用户仍要等对方断开或注销。
  - 界面：管理员（token 的提权类型是"受限"或"完全"，或者 UAC 关着时是 Administrators 的成员）在首页连接卡片上点"接管…"、
    确认后（ui.md 第 8 节），界面以 `ShellExecuteEx` 的 `runas` 启动服务旁边的 `openweir-service.exe -take-over`，
    UAC 弹出同意提示。这个辅助进程连上管道，发带 `take_over` 的 `Claim`，得到 `service_restarting`（或 Empty，
    已经是它的）就以 0 退出。界面随后照常认领，等过服务重启。用户在 UAC 提示里选"否"时什么都不变。
  - 服务（`owner.Service.TakeOver`）：调用者 token 的 Administrators 组没有启用时，与 `Claim` 一样得到
    `owned_by_other_user`。启用时停止内核，与 `Stop` 相同：清除 `was_running`，写回原属主的系统代理；他不在登录
    状态、写不了时，`proxy.json` 留到他下次登录再写回，与注销时一样。然后记下新属主，经 `-restart` 辅助进程重启，
    与普通的换属主相同。分发器在认领时已持有操作锁，所以停止内核的函数由它传给 `TakeOver`。
  - 原属主的界面之后照常看到空闲或 `owned_by_other_user`；他的隧道不会自己恢复，要他再连接、重新认领。
  - 为什么这样认定管理员：UAC 给管理员的界面一个过滤过的 token，Administrators 组只用于拒绝；同一用户的其他进程
    还能注入界面，所以界面的连接不能证明什么。启用的 Administrators 组只有经用户确认的提权才有（UAC 关着时管理员
    的进程总有它，那时本来就没有确认这一步）。中完整性级别的进程注入不了高完整性级别的辅助进程；不提权运行辅助
    进程时，它连管道都通不过校验（5.3 节第 2 项）。辅助进程是服务自己的 Go 程序，只发这一个请求，不加载 Python、
    Qt 和用户目录里的东西。
  - 只给管理员显示"接管"：标准用户要在 UAC 里填另一个管理员账户的密码，接管后成为属主的会是那个账户，不是他。

### 5.5 系统代理

系统代理是每个用户 HKCU 下的设置，服务以 SYSTEM 身份直接写只会改到 SYSTEM 自己。服务的做法（`internal/sysproxy`，
参考 boxdd 的 `platform_windows.go`）：

- 先调 `RegDisablePredefinedCacheEx`，让 `HKEY_CURRENT_USER` 跟着线程的 token 走；用 `WTSQueryUserToken` 取得属主
  会话的 token，在锁定的线程上模拟该用户，经 WinINet 的 `INTERNET_OPTION_PER_CONNECTION_OPTION` 读写默认连接的
  代理设置，再发 `SETTINGS_CHANGED` 和 `REFRESH` 通知正在运行的程序；
- 开启时先把属主原来的设置（开关、代理服务器、例外、自动配置脚本）存进 home 的 `proxy.json`，再写
  `127.0.0.1:<混合端口>`，例外是回环、私有地址和 `<local>`；
- 读到的"原来的设置"如果正是服务自己写的那种（`127.0.0.1:<端口>` 加上面的例外列表，例如旧版本留下的 7890，D53），
  就当作不用代理存下；`proxy.json` 里已经存着这种设置时，写回的也是不用代理，不会把用户的系统代理还原成一个没人监听的端口；
- `Stop`、属主注销、服务停止时写回原来的设置，删除 `proxy.json`。属主不在登录状态、写不了时，`proxy.json` 留到他
  下次登录再写回；属主已经换了人也一样，原属主登录时服务替他写回。因认领换了属主而退出的进程，
  也只把原属主的设置写回原属主的会话，不写给新属主；
- 恢复隧道时（5.2 节）照 `profile.json` 的开关再开启；不恢复或恢复失败时，崩溃的进程留下的设置指向没人监听的端口，
  服务写回属主原来的设置。

## 6. macOS：NetworkExtension

### 6.1 包结构

```text
OpenWeir.app/Contents/
├── Info.plist                                      org.openweir.app；URL scheme openweir、clash（D6）
├── MacOS/OpenWeirUI                                 Nuitka standalone UI；旁边是它的库和 openweir/ 数据目录
├── Frameworks/OpenWeirManager.dylib                 Swift，C ABI，供 ctypes 调用
└── Library/SystemExtensions/org.openweir.app.tunnel.systemextension
    ├── MacOS/org.openweir.app.tunnel             NEPacketTunnelProvider + 本仓库 Go 模块编出的 xcframework（静态链接）
    └── Resources/GeoSite.dat、GeoIP.dat、geoip.metadb、ASN.mmdb  附带的 GEO 数据（routing.md 8.4 节）
```

- 源码、构建与签名见 [apple/README.md](../apple/README.md)：XcodeGen 工程 `apple/project.yml`，原生部分的构建
  脚本 `scripts/build_apple.py`，整个 app 的组装与签名 `scripts/build_app.py`。构建 arm64 + x86_64 通用二进制（D2）；扩展和管理库的
  最低系统版本是 macOS 15.0；主应用以 macOS 26.0 为底线，并取 bundle 中更高的库版本要求（见 apple/README.md）。
  CI 和发布环境均为 macOS 26（决策 D28）。
- 需要 Developer ID 签名、公证，以及 `packet-tunnel-provider-systemextension` entitlement。可执行文件叫
  `OpenWeirUI`，因为卷不区分大小写，`MacOS/openweir/` 是 Python 包的数据目录。
- 管理库用 `OSSystemExtensionRequest` 激活扩展（用户需在系统设置中批准；包内的扩展总是替换其他构建激活的
  扩展）、配置 `NETunnelProviderManager`、启停隧道、查询状态、收发 provider message。配置和启动时按设置写
  `includeAllNetworks`（D19，默认关闭；`MacExtensionHost` 取自界面的 `RunOptions.include_all_networks`，这是
  Python 侧的字段，不进协议）；打开它时同时设 `excludeLocalNetworks`，局域网流量（打印机、AirDrop、Bonjour）照旧
  不进隧道。隧道连着时不改这两项：扩展只在 attach 时读一次，所以改动下次连接时生效。C 接口是
  `apple/Manager/OpenWeirManager.h`：调用阻塞到完成或超时，要在后台线程调用；本库交出的字符串和缓冲区由
  调用方用 `openweir_manager_free` 释放。
- hypervpn-desktop 的 `src/packet-engine/native/macos/SystemNetworkExtension/` 和它的 NE 管理库可以作为参考。

### 6.2 扩展内的运行流程

1. 从 Go 读出隧道的网络（`openweir_tunnel_network`，即 `admission.FDNetwork`），用 `setTunnelNetworkSettings`
   设置：地址 198.18.0.1/30 和 fdfe:dcba:9876::1/126，MTU 9000，IPv4 和 IPv6 的默认路由都进隧道；DNS 服务器
   198.18.0.2，查询进入隧道后由 mihomo 劫持应答（3.1 节）。地址只在 Go 里定义这一处，扩展的网络设置和准入流水线
   的 fd 补丁都从这里取，Go 的测试核对补丁解析出的 TUN 与它一致；
2. 网络设置完成后 NE 才打开 utun。扩展在 0 到 1024 号描述符里找
   `getsockopt(SYSPROTO_CONTROL, UTUN_OPT_IFNAME)` 返回 utun 名字的那个（与 hypervpn 的
   `AppleRawTunFileDescriptor.locate` 相同），连同 `protocolConfiguration` 的 `includeAllNetworks`
   用 `openweir_attach_tun` 交给 Go，同时交出扩展的资源目录：Go 先把 home（扩展容器的
   `Application Support/OpenWeir/core`）里缺少的 GEO 数据从资源目录复制过去，再以 fd 模式打开 engine 和分发器，
   mihomo 此时还不运行；
3. 配置和 Windows 一样由界面经控制协议的 `Start` / `Reload` 传入（决策 D7），不经
   `startVPNTunnel(options:)`；mihomo 在描述符的副本上运行 TUN（3.1 节）。不监听任何 socket，mihomo 的 HTTP
   控制器也不启动；
4. 停止时，`stopTunnel` 先调 `openweir_detach_tun`：取消在途的消息并等它们结束，停止内核，关闭 Go 的副本；
   然后才调用 completion handler，NE 随后拆掉 utun、关闭它自己的描述符。描述符始终归 NE，Go 从不关闭它。
   已进入内核的操作（如最多 50 秒的 `Start`）占着内核的生命周期锁，停止内核要等它返回；这段等待由它自己的期限和
   分发器的看门狗约束，detach 自己的 20 秒上限只计其余部分，否则一次正常但较慢的 `Start` 会让扩展进程被回收。
   attach 和 detach 在同一个串行队列上按序执行；还在等网络设置时就被停止的启动，不再 attach。

扩展自身发出的流量本来就不进入隧道，因此不用设置 socket 保护回调。

### 6.3 控制通道

系统扩展的用途说明通过 `en.lproj/InfoPlist.strings` 与 `zh-Hans.lproj/InfoPlist.strings` 本地化（D36）。
`Info.plist` 保留英文回退，构建脚本校验编译后的语言资源和源文件一致；主 app 声明两种语言，
系统提示按 macOS 的语言偏好解析，不读取应用内的语言设置。系统按钮由 macOS 提供。

macOS 不监听任何 socket，控制消息全部走 Network Extension 自带的 IPC：

1. UI 通过 ctypes 调用管理库的发送函数 `openweir_manager_send`，传入编码好的 Request 和超时；
2. 管理库调用 `NETunnelProviderSession.sendProviderMessage` 发给扩展，超时则返回错误；
3. 扩展在 `handleAppMessage` 里把消息交给 Go 分发器（xcframework 导出的 `openweir_handle_message`）。
   分发在并发队列上执行，不阻塞 provider 的其他回调；改变状态的方法由分发器的操作锁串行；
4. 分发器返回编码好的 Response，经 completion handler 回到管理库，再交回 Python。

- **访问控制由系统负责**：只有本应用（同一 Team ID、带 NE entitlement 的签名进程）能加载自己的
  `NETunnelProviderManager` 并取得 session，扩展内不再做对端校验。
- **只有隧道已连接时可用**：扩展进程只在隧道连接期间运行。未连接时发送函数返回 `NOT_CONNECTED`，UI 只能
  通过管理库查看连接状态。`MacExtensionHost` 这时按隧道状态报告运行状态，列表和轮询为空，GEO 分类用安装包的
  清单，其余需要内核的方法（包括 `Validate`、`InspectSource`）报 `not_running`（apple/README.md“Python 宿主”）。
- **断开时的订阅与改动**（D27）：宿主的 `core_available` 这时为假。导入的订阅存为未读，改动不经校验存储，规则页
  隐藏要内核的部分（ui.md 第 3、9 节）。连接分两步：`prepare_start` 让隧道起来、扩展能回答，界面读未读的订阅、
  定下分流，再发 `Start`；读不了正要使用的那份或 `Start` 被拒绝、超时、被取消时，隧道断开（另用一份停止预算）。
  界面在两步之间退出或崩溃时，隧道连着而内核停止，所有流量进入隧道却无处可去：下一个界面读状态时，只要本进程
  没有在连接，`MacExtensionHost.get_status` 就把这样的隧道断开；扩展也在两分钟没有配置消息后自行终止（9.1 节）。
- **方法**：除 `Claim`、`SetSystemProxy` 外与 Windows 相同。隧道的启停走管理库，配置经 `Start` / `Reload` 走
  provider message；没有 attach 的隧道时，消息得到 `not_running`。`MacExtensionHost` 发出的 `RunOptions` 总是开着
  TUN、关着系统代理，不论设置怎么写（ui.md 第 8 节"接管方式"）。
- **消息大小**：配置用一条 provider message 发送，不分片（决策 D8）。单条消息的系统上限未知，要在测试 Mac 上
  用大配置核实；真带不动时，大配置可以改经主应用和扩展共有的 App Group `group.org.openweir.app` 传递。
- 做法与 hypervpn 一致，见它的 `NetworkExtensionManager.swift`（`providerExchange`）和
  `PacketTunnelProvider.swift`（`handleAppMessage`）。

## Linux

Linux 版（决策 D60–D67）是一个以 root 运行的 systemd 系统服务，加上以普通用户身份运行的界面，装在 `/opt/openweir`，
以 `.deb` 和 `.rpm` 发布（现在只有不签名的预览版，release.md 1.2 节）。服务跑的是 Windows 服务那套 Go 代码（属主、
控制分发器、帧协议），控制协议不变，平台相关的部分在各包的 `*_linux.go` 里。路径、单元名、TUN 设备和路由表号都在
`product.json` 的 `linux` 段，Go 经 `product_gen.go`（`product.Linux*`）、界面经 `openweir.product`（`LINUX_*`）读取。

### 服务与单元

- **运行方式**（`service/service_linux.go`，D60）：
  - `-system`：在 systemd 下运行，要求 euid 0。从 `LISTEN_FDS` 取 systemd 传来的套接字（必须正好一个；加
    `-foreground` 时自己监听 `/run/openweir/control.sock`，调试用），状态根目录取 `$STATE_DIRECTORY`
    （`/var/lib/openweir`），就绪后经 `NOTIFY_SOCKET` 报告 `READY=1`，然后在日志里写一行
    `service started version=… core=…`。日志写到 stderr，进 journal。属主换人时干净退出（mihomo 的 home 在进程的
    一生里不变），由 `Restart=always` 为新属主重新启动。
  - `-cleanup`：TUN 留下的东西的清理（见下面的"TUN"），要求 root，由单元的 `ExecStartPre`（带 `-` 前缀，失败不阻止
    启动：sing-tun 启动时自己也会清掉它的规则范围）和 `ExecStopPost` 运行。
  - `-take-over`：管理员经 pkexec 运行的接管辅助进程（D66），只认 pkexec 设的 `PKEXEC_UID`，一分钟内结束。
  - `-install-update <包> <SHA256SUMS> <SHA256SUMS.sig>`：经 pkexec 运行的安装辅助进程（D62，见"更新"）。
  - `-socket <路径>`：开发服务（第 11 节），拒绝以 root 运行，与 macOS 上相同。
- **单元**（`package/linux/`）：`openweir.socket` 监听 `/run/openweir/control.sock`，套接字 0666、目录 0755：每个本地
  用户都能连接，访问控制是服务自己的对端校验；`RemoveOnStop=yes`，卸载停掉它时套接字文件一并删除。`openweir.service` 是 `Type=notify`，`Requires=openweir.socket`，排在
  `network.target` 和 `systemd-resolved.service` 之后（关机时它先停，`-cleanup` 还找得到要清的东西），`Restart=always`、
  `RestartSec=2`、`TimeoutStopSec=25`；`WantedBy=multi-user.target` 加 `Also=openweir.socket`，所以开机就启动，按属主
  恢复隧道，与 Windows 服务相同（5.2 节）。
- **沙箱**：`StateDirectory=openweir`（0711）、`CacheDirectory=openweir`（更新辅助进程的副本）、`UMask=0077`、
  `NoNewPrivileges`、`ProtectSystem=strict`、`ProtectHome`、`PrivateTmp`、`DevicePolicy=closed` 只开 `/dev/net/tun`、
  `ProtectKernelModules`、`ProtectKernelLogs`、`ProtectControlGroups`、`RestrictNamespaces`、`LockPersonality`、
  `RestrictRealtime`、`SystemCallArchitectures=native`，地址族只有 `AF_UNIX`、`AF_INET`、`AF_INET6`、`AF_NETLINK`。
  能力只留 `CAP_NET_ADMIN`、`CAP_NET_RAW`、`CAP_NET_BIND_SERVICE`、`CAP_SYS_PTRACE`（读别的用户的 `/proc/<pid>/exe`：
  对端校验和 mihomo 的进程规则要用）、`CAP_CHOWN`、`CAP_FOWNER`、`CAP_DAC_OVERRIDE`（把每个用户的 home 交给他读）。
  有意不设的：`ProtectProc=invisible`（对端校验要读别的用户的进程）、`MemoryDenyWriteExecute`（经 purego 加载的
  Cronet）、`ProtectKernelTunables`（还没有测试证明 sing-tun 不写 sysctl）。
- **Cronet**：服务以 `CGO_ENABLED=0` 构建，标签与 Windows 相同（`with_gvisor,with_naive,with_purego`），Naive 出站经
  purego 只加载服务旁边的 `libcronet.so`，不看 `LD_LIBRARY_PATH`（`service/naive_purego.go`）。

### 对端校验

`peer.LinuxClientVerifier`（`internal/peer/peer_linux.go`）是这个人人都能连接的套接字的访问控制：

- **进程**来自内核：Linux 6.5 起是 `SO_PEERPIDFD` 给的 pidfd；更早的内核用 `SO_PEERCRED` 报告的 pid 做 `pidfd_open`，
  并要求这个进程不是在校验开始之后才启动的（比较 `/proc/<pid>/stat` 的启动时间）。校验完进程必须还在，否则这个 pid
  可能已经换了主人；连接一直握着 pidfd 直到关闭，就像 Windows 服务握着客户端的进程（5.3 节）。
- **可执行文件**：`/proc/<pid>/exe` 必须是 `/opt/openweir/openweir-ui`（任何非 root 用户运行）或
  `/opt/openweir/openweir-service`（只认 root：pkexec 运行的辅助进程，唯一带 `Administrator` 的调用者），而且就是此刻
  在那里的那个文件（设备号和 inode 相同）；这个文件和它上面的每一级目录都必须归 root、组和其他人不可写，这样别的
  用户既放不进来，也换不掉。`/opt` 是指向别处的链接的系统（如 ostree）因此被拒绝。root 不能以界面的身份连接，也就
  从不以界面的身份认领隧道。
- **身份**：`UserID` 和 `SessionID` 都是调用者的 uid（服务按 logind 的用户而不是会话，见下），`ProcessID` 是它的进程。
  `GetInfo` 对通过校验的调用者都开放。开发服务只比较 uid（第 11 节）。

### 属主、会话与认领

- `internal/owner/platform_linux.go` 是属主（5.4 节）在 Linux 上的 `Platform`，`internal/logind` 经系统总线读
  systemd-logind（`github.com/godbus/dbus/v5`）。用户是十进制 uid；"会话"是 logind 里登录着的用户，以 uid 编号：
  有未关闭的会话就算登录着，只有 linger 不算；`SessionLogonTime` 是 logind 的 `User.Timestamp`，用户全部注销再登录
  时才变。logind 的 `UserNew`、`UserRemoved`、`SessionRemoved` 交给 `SessionChanged`，`PrepareForSleep` 交给
  `Sleep`：服务握着 delay 抑制锁，直到隧道停好。网络是否就绪看 `power.NetworkAvailable()`。
- **认领**（D66，`MayClaim`）：调用者的进程必须在它自己的、活动的本地会话里（logind 的 `Active`、`Remote=false`、
  class `user`）。桌面经用户的 systemd 启动的程序往往不在任何会话里（GNOME、KDE 都这样），这时像 polkit 一样看这个
  用户的显示会话，也就是他登录的那个图形会话；在别人会话里的进程被拒。拒绝时是 `claim_failed`（接管时
  `take_over_failed`），原话是只有在这台机器前活动会话里的用户能使用隧道。TUN 对整台机器生效，v1 不按用户分流
  （不用 include-uid）。
- **接管**（D66）：管理员的界面经 `pkexec /opt/openweir/openweir-service -take-over` 运行辅助进程，polkit 动作
  `org.openweir.app.take-over` 要求 `auth_admin`，只对本机的活动会话。辅助进程以 root 连接；root 不成为属主：服务
  停止另一位用户的隧道、写回他的系统代理（现在或他下次登录时）、删除 `owner.json` 后重启
  （`internal/owner/evict.go`），再由管理员的界面认领。界面只对 sudo、wheel、admin 组的成员、而且 pkexec 和服务都在时
  显示「接管」（ui.md 第 8 节）；pkexec 的 126（取消验证）和 127（未授权）什么都不改变。
- **目录**（`internal/owner/securedir_linux.go`）：只有 root 写。根目录 `/var/lib/openweir` 和其中的 `users/` 是 0711，
  别的用户能穿过、不能列出；属主的 home `users/<uid>` 是 0750 加 POSIX ACL（访问 ACL 和默认 ACL），只让属主读和进入，
  服务和 mihomo 在里面建的东西继承下去；文件系统不支持 ACL 时 home 只有 root 能读，记一条警告。链接、不是目录的和
  不归 root 的目录一律拒绝。服务的崩溃日志在属主 home 的 `crashes/`（0750、0640，没有属主时在根目录下），界面的
  崩溃报告读得到自己的那一份（D37）。

### TUN 与崩溃后的清理（D67）

- 自管模式的 TUN 由服务里的 engine 建立（sing-tun 的 auto-route、strict-route）。宿主交给 engine 的 `Pins`（设备
  `openweir0`、路由表 9347、规则起点 9347）由准入在覆写之后写进每份配置，解析后再核对（3.3 节第 7 项）。DNS 交给
  sing-tun：有 systemd-resolved 时按链接设置（`resolvectl`，关闭时 revert），从不改 `/etc/resolv.conf`。
- strict-route 的规则在服务崩溃后还在，sing-tun 要到下次启动才删：在那之前，TUN 没有地址的地址族的每个包都被
  `unreachable` 规则拦下，挂住的服务更是拿走所有流量，机器等于断网。所以 `-cleanup`（`internal/tunclean`）在服务启动
  前和停止后（包括崩溃和 `kill -9`）运行：先删除 IPv4、IPv6 优先级 9347–9357 的规则（有了它们，路由表就不在任何查找
  里了），再清空路由表 9347；设备 `openweir0` 还在（有进程握着它）时先 `resolvectl revert`，再删除它；同名但不是 TUN
  的设备是别人的，不动。没有东西可删时什么都不做。在 PID 1 以外的网络命名空间里不调用 resolvectl：resolved 按网卡
  编号接收设置，会落到宿主上同号的网卡（CI 的 TUN 测试就在命名空间里跑）。
- NetworkManager：包里的 `/usr/lib/NetworkManager/conf.d/90-openweir.conf` 写 `unmanaged-devices+=interface-name:openweir*`，
  让它不管这个设备；用 `+=` 追加，不盖掉别的配置（如 Ubuntu 的 `10-globally-managed-devices.conf`）设的值。

### 系统代理（D63）

`internal/sysproxy/sysproxy_linux.go`：服务以属主的身份改他桌面自己的设置。`systemd-run --user
--machine=<用户>@.host --wait --pipe --quiet --collect` 在他的用户管理器里运行桌面的工具（systemd 248 起），那里有他的
会话总线和设置守护进程。GNOME 写 GSettings 的 `org.gnome.system.proxy`（GTK、Firefox、Chromium 也读它）；KDE 用
`kwriteconfig6`（没有就用 5）写 `kioslaverc` 的 `[Proxy Settings]`，再经 D-Bus 通知 KIO 重读；两样都在就都写。读出的
原值存进 `sysproxy.Settings.Desktop`，还原时原样写回，所以崩溃后和下次登录时能像 Windows 一样写回（5.5 节）。命令行
里的 `$` 写成 `$$`，因为 systemd-run 会展开它。不设环境变量。别的桌面（既没有 gsettings 也没有 kwriteconfig）上服务
返回 `system_proxy_unavailable`（不重试），设置页的系统代理一行不可用，写「仅 GNOME 和 KDE 支持系统代理」；Linux 的
新安装默认只开 TUN（D46）。

### 界面

- **选宿主**（`app.default_host`）：设了 `OPENWEIR_DEV_SOCKET` 时连开发服务（`TAKEOVER_NONE`）；打包版（可执行文件旁边
  有 `package-format`）连 `/run/openweir/control.sock` 的 `ServiceHost`（`TAKEOVER_SETTINGS`），套接字不在时的说明
  点名 `openweir.socket`；从源码运行又没设开发套接字时，服务不可用。
- 用户数据在 `$XDG_DATA_HOME/OpenWeir`（默认 `~/.local/share/OpenWeir`），凭据在 Secret Service（storage.md 第 1 节）。
- 桌面行为见 ui.md 第 8 节：系统的窗口装饰（D64）；有 StatusNotifier 宿主时才有托盘，没有时关闭窗口即退出（D65）；
  后来的界面把启动令牌转交给已在运行的界面；登录项是 `~/.config/autostart` 里的条目；SIGTERM、SIGINT 像系统的退出
  一样不断开就离开，Ctrl+Q 是用户的退出，先断开（D41）；启动时清理 `mimeapps.list` 里失效的 scheme 默认程序
  （release.md 第 6 节，D45）。
- 命令行参数（`src/openweir/app.py`）：`--background`（登录时启动）、`--quit`（请已在运行的界面退出，安装包升级前用）、
  `--update-result=<code>`（更新辅助进程的退出码，「版本」一行说明结果）。

### 安装包（D61）

- **布局**（`package/linux/README.md`）：`/opt/openweir/` 里是 Nuitka standalone 的界面 `openweir-ui`（包的数据在旁边的
  `openweir/` 目录里，所以可执行文件不叫 `openweir`）、`openweir-service`、`libcronet.so`、`geodata/`、`LICENSE`、
  `openweir/licenses/`，以及写着 `deb` 或 `rpm` 的 `package-format`（更新时下载同一种包）。`/usr/bin/openweir` 指向
  `/opt/openweir/openweir-ui`；两个单元在 `/usr/lib/systemd/system/`；polkit 的 `org.openweir.app.take-over` 和
  `org.openweir.app.install-update` 都是 `auth_admin`，按 `exec.path` 和 `exec.argv1` 区分；`org.openweir.app.desktop` 的
  `MimeType` 取自 `product.json` 的 `urlSchemes`；hicolor 图标由 `scripts/gen_icons.py` 生成；还有 NetworkManager 的
  配置。root 拥有一切，`/opt/openweir` 里只有 root 可写：服务只接受这样的目录里的界面。
- **依赖**：`scripts/build_linux.py` 读树里每个 ELF 文件的 `readelf -d`（NEEDED）。树里带的库之外，只能是
  `package/linux/system-libraries.toml` 列出的系统库（glibc、libstdc++、zlib、GLib、D-Bus、fontconfig、FreeType、
  libglvnd 的 EGL 和 GL、xkbcommon、X11 与 xcb 一族、Wayland 的客户端库），否则构建失败。列出的库不进构建；只被
  它们需要、树里没人用的库（如 libdbus 带来的 libsystemd）构建时删掉。`.deb` 依赖 Debian 的包名（`a | b` 照顾
  Ubuntu 24.04 为 64 位 time_t 改的名字；libc6 带最低的 glibc 版本），`.rpm` 依赖 soname 本身（`libfoo.so.1()(64bit)`
  和最高的 `GLIBC_`、`GLIBCXX_`、`CXXABI_` 版本），Fedora、openSUSE、RHEL 不管把库放在哪个包里都提供它们；两种包还
  依赖 systemd 和 pkexec。界面用 ctypes 按 soname 加载的 `libxcb.so.1`（X11 的窗口激活）readelf 看不到，在列表里标
  `loaded_by_name`，总是依赖。彩色 emoji 字体只推荐、不强制（`fonts-noto-color-emoji`、`google-noto-color-emoji-fonts`）：
  Linux 上界面用系统的字体画 emoji，桌面一般都有，精简安装可能没有。
- **架构与 glibc**：只为构建机的架构构建（Python 的扩展模块不交叉编译）。x64 在 `ubuntu:22.04` 里构建（glibc 2.35），
  arm64 在 Ubuntu 24.04 上（glibc 2.39，PySide6 aarch64 轮子的下限）；构建检查每个 ELF 的 `e_machine`，需要的
  `GLIBC_`、`GLIBCXX_`、`CXXABI_` 版本不超过构建镜像的，树里的链接不出树。支持的最老发行版：x64 是 Ubuntu 22.04、
  Debian 12，arm64 是 Ubuntu 24.04、Debian 13；`.rpm` 在 Fedora 41 上测试。新加系统库之前先确认这些发行版都有它。
- **维护脚本**：安装时 daemon-reload，启用并启动套接字和服务；升级前请运行中的界面退出（以各自的用户
  `runuser -u <用户> -- /opt/openweir/openweir-ui --quit`，最多等 15 秒，剩下的发 SIGTERM；两样都不断开），文件就位后
  `try-restart`，服务为属主恢复隧道；删除时停止并禁用两个单元；清除（只有 deb 有）删除 `/var/lib/openweir` 和
  `/var/cache/openweir`，用户自己的数据目录不动。`systemctl` 的启停只在 systemd 运行时做，容器和 chroot 里只启用。
- **崩溃符号**：`openweir-ui` 和 `openweir-service` 的 DWARF 由 `objcopy --only-keep-debug` 分到 `symbols/`，二进制里留
  `.gnu_debuglink`，`build-ids.json` 记下 GNU build ID（服务由 `-B gobuildid` 从 Go 的 build ID 得到它）。

### 更新（D62）

- 安装包名 `OpenWeir-<版本>-linux-<x64|arm64>.<deb|rpm>`，界面按 `package-format` 选同一种。发布用 Ed25519 给
  `SHA256SUMS` 签名（`SHA256SUMS.sig`）；公钥在构建时由环境变量 `OPENWEIR_LINUX_UPDATE_KEY` 写进 `product.json` 的
  `signing.linuxUpdateKey`，并以 `-X` 链接进服务（`product.LinuxUpdateKey`）。
- 界面先用公钥验 `SHA256SUMS.sig`，验过才信 `SHA256SUMS`，再下载并核对安装包（release.md 第 3 节）。「打开安装包…」
  启动一个脱离的 shell：`pkexec /opt/openweir/openweir-service -install-update <包> <SHA256SUMS> <.sig>`，等旧界面退出，
  再以 `--update-result=<退出码>` 启动界面。辅助进程（`service/update_linux.go`）要求 euid 0 和 `PKEXEC_UID`，把三个文件
  以 `O_NOFOLLOW` 复制进 `/var/cache/openweir` 下新建的 0700 目录，用链接进来的公钥再验一次签名和哈希，核对包名
  `openweir`、架构和更新的版本，再用 `apt-get install`、`dnf install`（没有 dnf 时 `zypper install`）安装。退出码：0 装好、
  3 文件没通过校验、4 包管理器失败、126 取消了验证、127 未授权或没有验证代理。
- **没有公钥的构建**（预览版现在都是）不提供安装：有新版本时「版本」一行写「请从发布页下载安装包」，按钮是
  「打开下载页」。正式版的 Linux 安装包和签名还没做（release.md 1.3 节）。

## 7. Python UI

- 分层参考 hypervpn：视图（QML）→ ViewModel → models → 宿主客户端。asyncio 事件循环运行在后台线程，结果
  通过排队信号回到 Qt 线程。
- 控制客户端只依赖 protobuf：Windows 上是命名管道的一条长连接，Linux 上是 `/run/openweir/control.sock` 的一条长连接，
  macOS 上通过 ctypes 调用管理库。
- 宿主抽象 `TunnelHost` 有 `ServiceHost`（Windows 和 Linux 的服务；开发模式下走本地 socket）和 `MacExtensionHost`（macOS
  打包的 app，经管理库发 provider message，`src/openweir/host/extension.py`）两个实现；测试和预览用模拟宿主。
- Tor 出口未实现。设计是把 arti 做成 pyo3 扩展模块 `openweir_tor`，运行在界面进程里，不进服务和系统扩展
  （D23，[exits.md](exits.md) 第 4 节）。

界面各部分的设计见 [ui.md](ui.md)。

## 8. 安全模型

| 威胁 | 措施 |
| --- | --- |
| 其他本地进程冒充 UI | Windows：连接建立时比较映像与安装的 `OpenWeir.exe` 的文件 ID 并锁住映像，要求用户会话，读取 SID 与会话，签名的发布构建再校验签名者（5.3 节）；Linux：从内核取对端进程的 pidfd 并握住，`/proc/<pid>/exe` 必须是 `/opt/openweir/openweir-ui` 本身，它和上面每一级目录都归 root、他人不可写（"Linux"一节"对端校验"）；macOS：只有本应用能取得 NE session |
| 抢注服务管道名 | 使用 `ProtectedPrefix\Administrators` 前缀；Linux 的套接字由 systemd 建在 root 的 `/run/openweir/` 里 |
| 其他用户抢注界面的单实例管道名或 socket，截取后来的界面转交的一键导入链接（其中常有订阅的 token） | 名字含数据目录里只有本用户能读的随机 `ui.key`；后来的界面和 `--quit` 写之前核对对端以本用户身份运行：Windows 比较管道服务端进程的令牌用户 SID，macOS、Linux 比较 socket 对端的 uid；第一个界面也只读本用户进程的连接，名字被占时换一个新 key（[ui.md](ui.md) 第 8 节"单实例"） |
| 配置让 SYSTEM 读写任意文件 | 每个 SID（Linux 上每个 uid）独立的 mihomo home 目录 + `IsSafePath`（不带 `cmfa`，不设 `SKIP_SAFE_PATH_CHECK` / `SAFE_PATHS`），并修正 `ResolveAsRoot` |
| 用户借链接让 SYSTEM 写到别处 | home 只有 SYSTEM 能写，属主不能在里面放链接；服务不用链接或别人建的目录（5.1 节） |
| 属主的配置与凭据落在磁盘上 | `profile.json` 和 mihomo 的缓存只有 SYSTEM 和属主能读 |
| 配置开放 mihomo 控制器 | engine 清空全部控制器字段，HTTP 控制器从不启动；embed mode 作为第二道防线 |
| 通过控制接口替换二进制或重启进程 | 对外只有方法表中的方法，没有对应能力 |
| 畸形或超大的消息 | Windows 先校验帧头再分配缓冲区，macOS 在解码前检查长度；未知方法和枚举直接拒绝；属主以外的调用者的请求超过 4 KiB 时不读入内存（4.2 节） |
| 其他用户耗尽 SYSTEM 服务的资源或写满磁盘 | 连接同时最多 64 条、每个用户 8 条；被拒连接的日志每类每分钟一行（5.3 节） |
| 订阅拖住内核或泄漏 | 事件缓存在有界缓冲区，满了丢弃最旧的；超过 30 秒未拉取的订阅自动失效 |
| 其他用户接管隧道 | 属主 SID 校验；另一个用户的隧道运行时不能认领，只有经 UAC 提权的管理员能接管（5.4 节）；一个服务进程只打开一个属主的 home。Linux 上只有 logind 里活动的本地会话能认领，接管经 pkexec 以 `auth_admin` 确认（D66） |
| 同一用户的其他进程借界面接管隧道 | 接管要求客户端 token 启用 Administrators 组，只有经 UAC 确认的提权进程有；界面不提权，服务的可执行文件不提权运行时通不过客户端校验 |
| 其他用户的流量走属主的隧道 | 属主注销时停止隧道；同一次登录内恢复，新登录由启用的登录项连接（D5）。Linux 的 TUN 对整台机器生效，所以只让坐在这台机器前的用户打开，配置也挑不了谁的流量（D66、3.3 节第 7 项） |
| 崩溃的 TUN 留下的规则让机器断网 | Linux：systemd 在服务启动前和停止后运行 `-cleanup`，按固定的设备、路由表和规则范围删除（D67，"Linux"一节） |
| 系统代理留在失效的端口上 | 停止、注销、服务停止，以及崩溃后没能恢复隧道时写回属主原来的设置；写不了就存着，等他下次登录 |
| 局域网暴露 | `allow-lan` 和监听 `0.0.0.0` 的 listeners 默认关闭，由用户显式开启 |
| Google 登录时，同一台机器上的其他程序抢先请求回环端口上的监听 | 只接受带本次随机 `state` 的请求；授权码要配合只在界面进程内存里的 PKCE `code_verifier` 才能换到令牌；令牌存系统凭据库（[storage.md](storage.md) 第 4 节） |
| Tor 出口的回环端口被同一台机器的其他用户使用 | 只监听回环地址，要求每次界面启动随机生成的账号密码（Tor 出口未实现） |
| Tor 中继发来的数据攻击解析代码 | arti 运行在普通用户权限的界面进程里，不进 SYSTEM 服务和系统扩展（Tor 出口未实现） |
| UI 与内核侧版本不一致 | 消息体（Windows、Linux 上还有帧头）携带协议版本，不一致时拒绝；Windows 安装器和 Linux 安装包同时更新 UI 与服务，macOS 的 UI 与扩展在同一个包里 |

## 9. 安装、升级与卸载

- **Windows**：NSIS 安装器 `package/windows/installer.nsi`，由 `scripts/build_windows.py` 编译（第 10 节）。安装器和
  卸载器以管理员身份运行；界面从不提权，只在管理员接管其他用户的隧道时经 UAC 启动服务的接管辅助进程（5.4 节）。界面有中英两种语言，按系统的显示语言选择。关闭界面和处理
  服务的几步在 `package/windows/setup.ps1` 里，由安装器和卸载器以 64 位 Windows PowerShell 运行。流程参考 hypervpn 的
  `packaging/windows/`。
  - 自定义界面（D39）：`package/windows/ui/setup_ui.cpp` 是独立的 Win32 UI 线程，配色、字号及窗口尺寸从
    DESIGN.md 生成，支持中英文、系统浅深色、高对比度和 DPI 变化，外观见 DESIGN.md「Windows 安装器」。NSIS 的默认页面
    隐藏；普通运行先由 UI 收集安装/卸载选择，再在静默引擎中执行原有事务。事务用 `OpenWeirSetupUI::Step <序号>`
    报告做到第几步（界面的步骤清单），用 `Status` / `Log` 往详细信息里写一行，用 `Finish` 报告结果和错误信息；
    步骤文字和错误文字放在 `package/windows/messages.nsh`，界面预览共用。更新时 `Begin` 还带上卸载信息里的
    `DisplayVersion`，界面显示「旧版本 → 新版本」。控件只返回选择，不执行安装命令。`/S` 不创建界面；操作进行中
    不能关闭，完成或失败后可查看详细信息并关闭，安装、更新完成还可打开 OpenWeir。
  - 安装：默认 `C:\Program Files\OpenWeir`，首次安装可输入路径或浏览选择，静默安装支持最后一个参数 `/D=<完整路径>`（不加引号）。
    交互安装与升级需主动勾选 GPLv3 同意项，可在同一窗口阅读仓库 LICENSE 全文；静默执行不显示确认页。
    写文件及执行已有程序前，`prepare-directory` 检查本地固定 NTFS/ReFS 卷、路径各级的所有者和 ACL、目录链接及已有内容。
    只新建缺失目录，并在创建时设置受保护的 ACL（SYSTEM / Administrators 完全控制，Users 读取执行），不修改现有父目录权限。
    路径只接受 `\` 分隔、与 Windows 规范化结果一致的写法（静默安装的 `/D=` 不经界面，含 `/` 时直接拒绝），逐级检查；
    安装目录及其中的文件夹上只对子项生效（inherit-only）的授权也计入，因为装进去的文件会继承（CREATOR OWNER 除外）。
    普通用户可修改/替换的目录、链接和不属于 OpenWeir 的非空目标会被拒绝；应用目录的标记支持失败后的重试。然后复制
    文件；用 `sc.exe` 注册 `OpenWeirService`（LocalSystem、自动启动，5.2 节的故障恢复，`failureflag 1` 让服务带错误
    退出时也重启）并启动；在 HKLM 下注册 `openweir:`、`clash:`、`mihomo:`、`clashmeta:`（D6、D45），命令是
    `"<安装目录>\OpenWeir.exe" "%1"`；所有用户的开始菜单快捷方式；"应用"里的卸载信息。安装器以管理员身份运行，可能
    不是使用者本人，所以 scheme 写在 HKLM 而不是 HKCU；用户自己的 HKCU 里如有其他客户端注册的同名 scheme，对这个用户
    仍是它优先，其中指向已不存在的程序的，由界面启动时删除（release.md 第 6 节）。完成页的"打开 OpenWeir"经 Explorer
    以登录用户的身份打开界面，不继承安装器的管理员权限。
  - 升级：注册表里已有安装时，先关闭正在运行的界面（见下面的"关闭界面"；隧道在服务里，不受影响），停止服务并等它
    的进程退出，再以 `/UPGRADE` 静默运行旧版本的卸载器。它只按自己的清单删除装过的文件，服务、计划任务和注册
    都留着；删除前清除这些文件的只读属性，遇到占用有限重试，仍失败则报告文件路径和非零退出码，停止本次升级。
    然后复制新文件，核对全部 EXE/DLL/PYD 的架构（NSIS 卸载器除外），再把服务指向新文件并启动，
    服务按 `was_running` 恢复隧道（5.2 节）。升级始终沿用注册表记录的位置，包括自定义目录；如需迁移位置，先卸载再安装。
  - 卸载：关闭界面；停止并删除服务；删除每个用户指向本安装的"登录时打开"计划任务（`OpenWeir (<域>_<用户>)`，
    `src/openweir/desktop/login.py`）、开始菜单快捷方式和卸载信息；四个 scheme 只在仍指向本安装时删除；按清单逐个
    删除装过的文件并确认删除成功，安装目录只在空了时删除，不递归删除未知文件，也不修改未知文件的属性。
  - 关闭界面：`setup.ps1` 以安装目录里的 `OpenWeir.exe --quit` 请界面退出（ui.md 第 8 节；不断开隧道，D41），最多等 15 秒；之后
    再给各会话里从安装目录运行的 `OpenWeir.exe` 共 5 秒，仍在运行的直接结束。`--quit` 以运行安装器的用户身份
    执行，只请得到这个用户的界面；其他用户的界面（快速切换用户，或以另一个管理员账户提权安装时）等完这 5 秒后被
    结束。
  - 用户数据：卸载确认界面的数据清除选项默认不勾选，勾选（静默卸载时加 `/PURGE`）才删除
    `C:\ProgramData\OpenWeir`（服务一侧，所有用户的配置、覆写与缓存）和运行卸载器的用户的 `%LOCALAPPDATA%\OpenWeir`。
    其他用户的界面数据和系统凭据库里的 WARP 账户卸载器够不着，留着。
  - 失败时显示独立的失败状态和操作详情，静默运行时原因写进 `%TEMP%\OpenWeir-setup-error.log`；退出码沿用 Windows Installer 的：
    1603 一般失败、1633 不是 64 位的 Windows 10 及以上、1638 已装在别的目录。
  - 签名（D42，第 10 节）：发布构建的安装器和卸载器都由 Artifact Signing 签名，卸载器经 makensis 的 `!uninstfinalize`
    在放进安装器之前签名；安装目录里的程序在编译安装包之前签好。
  - NSIS：工作流用 `package/windows/install-nsis.ps1` 从 Chocolatey 安装固定的版本（脚本的 `$Version`）。社区源出错时 choco 什么都没装也返回成功，
    所以脚本最多试四次，直到 `makensis` 存在并能运行，否则这一步就失败，不留到构建时才发现。
  - 验证：CI 的 `windows-installer` job 在 `windows-latest` 上构建不签名的安装包，由 `package/windows/smoke-test.ps1`
    首次安装通过 UI Automation 操作真实安装窗口，之后打开界面、静默升级、静默卸载（保留数据）、再安装、以 `/PURGE` 卸载，核对文件、服务的
    路径、启动方式、账户、恢复策略与管道监听、注册表、快捷方式、计划任务，升级和卸载时界面自己退出（退出码 0，
    没有留下 `ui.lock`），以及卸载后什么都没留下。不建 TUN，不连接。界面每次启动的输出（设了 `QT_FORCE_STDERR_LOGGING`，
    Qt 的消息也在里面）写到 `%RUNNER_TEMP%\openweir-ui`；界面启动即退出时，脚本当场把它的崩溃目录复制过去，再把日志
    打印出来，因为后面的 `/PURGE` 会删掉用户数据。测试失败时工作流把这个目录作为 artifact 上传。真机上的 UAC、开机恢复和隧道见
    [maintenance.md](maintenance.md) 2.1 节。
- **Linux**：`sudo apt install ./OpenWeir-….deb` 或 `sudo dnf install ./OpenWeir-….rpm`；维护脚本启用并启动服务，升级前请
  界面退出、之后重启服务，删除时停止服务，清除时删掉服务的状态（"Linux"一节"安装包"）。
  - 验证：CI 的 `linux-package` job 构建两种架构的安装包，`linux-install` job 用 `package/linux/smoke-test.sh` 在 Ubuntu
    24.04 虚拟机上安装（单元、套接字、服务与日志、目录的属主和模式、`package-format`、polkit 动作、`.desktop` 文件、`ldd`）、
    在测试网段上造出崩溃的 TUN 留下的 IPv4 和 IPv6 规则、路由表和设备后 `kill -9` 服务并确认清理恢复原样、确认 offscreen
    界面在 `--quit` 和升级到下一个版本时退出且服务重启、删除时保留状态而清除时删掉；再在 `ubuntu:22.04`、`debian:12`、
    `debian:13` 容器里装 `.deb`，在 `fedora:41` 容器里装 `.rpm`。真正的 TUN、系统代理、接管和 IPv6 出口 runner 上做不到，
    在真机上验收（maintenance.md 的 Linux 清单）。
- **macOS**：拖入"应用程序"文件夹完成安装，首次连接时激活系统扩展。设置页「系统扩展」提供停用入口（D35）：
  确认后断开所有 OpenWeir 隧道、调用 `deactivationRequest`，系统确认完成后删除本应用的 VPN 配置，保留订阅、设置和凭据。
  待用户处理、未完成、取消和失败分别显示，可重试；下次显式连接会重新激活扩展。应用不会自行删除自己的安装目录。

### 9.1 本地崩溃记录

`bootstrap` 在 Qt 导入前安装 Python 记录器，捕获主入口、线程、asyncio 的未处理异常及 faulthandler 的
致命堆栈；取消和已处理的操作失败不记作崩溃。Go 的 `crashlog.Open` 在创建 engine 前注册
`debug.SetCrashOutput`，Windows 使用当前属主的受保护 home，macOS 在 provider 初始化时注册到自身容器，
开发服务使用 dev-core home。零字节活动文件不算报告，正常退出清除；记录器失败不阻止连接。
macOS attach 后如果尚无可运行配置且连续两分钟没有配置消息（`InspectSource`、`Validate`、`Start`），启动保护会终止
扩展，使系统拆除空隧道；解析多份订阅时，这些消息持续刷新空闲预算。状态查询、拉取等其他消息不算：重新打开的界面
每秒查询状态，并不说明有配置要来。正常 Start 或 detach 永久取消保护，已运行隧道无需界面心跳。

Windows 安装器为两个 OpenWeir 可执行文件设置独立的 WER mini dump 策略，卸载只移除本次安装拥有的键；
原生服务转储在 SYSTEM/管理员专用目录，不混入用户可读的日志。macOS 原生报告由系统生成与维护。
界面只收集本人可读取且标识匹配的报告，禁止链接/重解析点、限制导出大小；不为日志启动隧道或改变权限。
普通诊断只含类型、时间、大小与来源可用性；原始报告经过独立确认导出。保留与导出限额见 D37 和隐私说明。

## 10. 构建与发布

| 产物 | 构建方式 |
| --- | --- |
| Windows 服务 | `go build -trimpath`，windows/amd64 或 windows/arm64，不用 cgo，使用 `with_gvisor,with_naive,with_purego`，注入版本并保留 DWARF |
| Linux 服务 | 同上，linux/amd64 或 linux/arm64，`-B gobuildid`，有更新公钥时以 `-X` 链接进去；DWARF 分到 `symbols/` |
| macOS xcframework | 本仓库 Go 模块的 c-archive 构建，包含 engine 与控制分发器，导出供 `handleAppMessage` 调用的 C 函数 |
| 协议绑定 | 由 `control.proto` 生成 Go 与 Python 代码 |
| UI | Nuitka standalone（Windows 上是 `--mode=standalone` 的 `OpenWeir.exe`，用 MSVC；macOS 上是 `--mode=app`） |
| Windows 安装包 | MSVC x86 编译自定义安装器 UI 插件，NSIS 3 封装它与 x64 或 ARM64 原生应用；`scripts/build_windows.py --arch` 选择目标 |
| macOS 包 | `scripts/build_app.py` 组装并签名 `OpenWeir.app`；发布工作流公证后做成 `.dmg` |
| Linux 安装包 | `scripts/build_linux.py`：Nuitka standalone 的 `openweir-ui`、服务、Cronet 和 GEO 数据组成 `/opt/openweir` 的目录树，检查后由 nfpm（固定版本，`go run`）做成 `.deb` 和 `.rpm`（"Linux"一节） |
| 崩溃符号 | Nuitka `--unstripped`；macOS dSYM 校验 UUID；Windows PDB 与精确 Go 服务二进制独立存档，发布 artifact 保留 90 天 |

- **Windows 构建**（`scripts/build_windows.py`，在 Windows 上运行，`uv run --group build`，Nuitka 4.2.2 锁在 `uv.lock` 里）：拉取 GEO 数据
  （`scripts/fetch_geodata.py`）、构建服务、Nuitka 构建界面（不带界面用不到的 Qt 模块、QML 目录和图片格式插件，与
  macOS 相同；Qt 的 OpenSSL 后端也不带，TLS 用 Schannel，CPython 自带的 libssl 和 libcrypto 留着给 `ssl` 模块），
  ARM64 另给 Nuitka 加上依赖分析插件 `package/windows/nuitka_pefile.py`（原因见 [development.md](development.md)「从源码构建」），
  x64 组装到 `build/windows/OpenWeir/`，ARM64 组装到 `build/windows-arm64/OpenWeir/`；检查必需文件、链接及每个 PE 的目标架构，
  再生成卸载清单与 `OpenWeir-<版本>-windows-<x64|arm64>-setup.exe`。`--skip-installer` 停在安装目录，
  `--installer-only` 只从已有的安装目录编译安装包。`--sign` 只给发布工作流用（D42）：构建服务时打开 `SignedRelease`
  （5.3 节），编译安装包时先由 `package/windows/sign.ps1 -Directory` 给安装目录里没有发布者签名的 exe、dll、pyd 签名
  （微软的 C++ 运行库、Python 和 Qt 的库保留它们自己的签名；只认文件自带的签名，runner 上靠系统 catalog 才有效的文件
  照样签，用户的机器上未必有那份 catalog；`OpenWeir.exe`、`openweir-service.exe` 必须是 OpenWeir 的签名），
  再签安装界面插件 `OpenWeirSetupUI.dll`，然后经 makensis 的 `!uninstfinalize`、`!finalize` 签卸载器和安装器。
  Wintun 不是单独的文件：它嵌在服务里，随服务一起签名。每签一个文件，`sign.ps1` 都核对 Windows 信任这个签名、证书是
  `OpenWeir` 的且带证书配置文件的 EKU、签名带时间戳；任何一步失败，makensis 和整个构建都失败。
- **Linux 构建**（`scripts/build_linux.py`，在本机架构的 Linux 上运行，`uv run --group build`）：拉取 GEO 数据、构建服务、
  Nuitka 构建界面（不带 macOS、Windows 也不带的那些，加上 GTK 3 的平台主题、FFmpeg 和 Qt 的 OpenSSL 后端；要带 xcb、
  Wayland 和 Wayland 装饰插件），组装到 `build/linux-<x64|arm64>/openweir/`，统一模式、删掉只被系统库需要的库、检查
  目录树和依赖，再由 nfpm 打包；`--skip-packages` 停在目录树，`--packages-only` 只打包，`--format` 选一种。CI 的
  `linux-package` job 构建、`linux-install` job 安装验证（第 9 节）；构建失败时脚本把原因写成 GitHub 的错误注释。
- 需要的证书：Apple Developer ID；Windows 用 Azure Artifact Signing 的 Public Trust 证书配置文件（D42），证书由服务
  每天签发，不经手私钥。Linux 将来要一对 Ed25519 密钥给 `SHA256SUMS` 签名（D62），还没有建（release.md 1.3 节）。
- **发布工作流** `.github/workflows/release.yml`：`main` 的推送 CI 全部通过后由 CI 调用（`workflow_call`），在 `release`
  Environment 里经审批后运行；
  macOS 上建临时钥匙串、签名、`notarytool` 公证、staple，产出 `OpenWeir-<版本>-macos-universal.dmg` 和它的 `.sha256`；
  Windows 上以 `--skip-installer --sign` 构建安装目录，再经 `azure/login` 用 GitHub OIDC 以托管标识登录 Azure（不选订阅），
  立即取一次签名用的访问令牌，然后以 `--installer-only --sign` 签名并编译安装包，用 `signtool verify /pa /v` 和
  `sign.ps1 -Check` 核对安装包，用 `smoke-test.ps1 -Signed` 在 runner 上装一遍、升级、卸载，产出两种 Windows 架构的
  安装包和各自的 `.sha256`。signtool（Windows SDK build tools）和 Artifact Signing 的 dlib（`Microsoft.ArtifactSigning.Client`）
  按固定版本和 SHA-256 从 nuget.org 取得，都用 x64 版：dlib 只有 x86、x64 版，ARM64 runner 在 Windows 11 的 x64 仿真下
  运行它们，另装 x64 的 .NET 10 到 `C:\Program Files\dotnet\x64`；被签的文件是什么架构都可以。三个安装包存为 workflow artifact；对标签，最后一个
  job 再经一次审批，核对三个安装包，写 `SHA256SUMS`，把这四个文件放进一个**草稿** GitHub Release，由人试过安装包、
  写好说明后发布（release.md 第 1.1 节）。不上传源代码包，源代码是本仓库的标签（D43）。Linux 安装包现在只进
  预览版（`prerelease.yml`，不签名），正式版要等签名做好（release.md 1.3 节）。
- 签名的范围：签名和构建在同一个 job 里，构建时运行的依赖（Nuitka、PyPI 包、Go 模块）与签名在同一台 runner 上，
  也能取到这个 job 的 OIDC 令牌，和 macOS 的签名证书在同一个 job 里一样。能换到的只是这个证书配置文件的签名权限，
  只在这次运行里。`metadata.json` 的 `CorrelationId`（`openweir-<运行 ID>-<尝试次数>-<架构>`）把发布工作流的签名请求
  与运行对应起来，便于在 Azure 的签名日志里查找。
- 许可：本项目以 GPL-3.0-only 发布（[LICENSE](../LICENSE)）；服务和扩展链接的 mihomo 同为 GPL-3.0。
  发布二进制时须同时提供对应的源代码，发布说明和 NOTICES 写明它在哪里（release.md 第 5 节、D43）；新增依赖须与
  GPL-3.0 兼容。

Windows ARM64（D40）最低支持 Windows 11。GUI 必须用 ARM64 Python/Nuitka 构建，Go 服务、Cronet 和 Wintun 同为 ARM64；
NSIS 及自定义安装窗口是 x86 引导组件，由系统仿真运行。更新器通过 `IsWow64Process2` 优先识别原生 OS 架构，
即使当前 GUI 是仿真运行的 x64 版本，也会选择 ARM64 更新包。安装器沿用已有目录，先停止旧 GUI/服务并调用旧卸载清单，
再替换为同架构新文件；用户与服务数据保持原位。`windows-arm64-upgrade` 在原生 ARM runner 验证 x64 → ARM64 迁移，
包含只读的旧 protobuf 扩展；两种 Windows 安装器 job 还运行独立的临时目录回归，验证只读文件、占用失败、释放后重试
与未知文件保留。该回归只复制和删除测试文件，不安装服务或启动 OpenWeir。

## 11. 开发与测试

- **在 Mac 或 Linux 上调试服务的逻辑**：服务二进制在 macOS 和 Linux 上可以作为前台进程运行开发服务（`-socket`），以普通
  用户身份启动；以 root 身份启动时直接拒绝运行。此时帧协议跑在一个本地 socket 上，客户端校验降级为 uid 检查，engine 使用无 TUN
  模式，分发器标记为开发宿主（`Development`）。这样 `ServiceHost` 和全部方法都能在 Mac 或 Linux 上联调。这只是开发
  模式：macOS 正式版走 provider message，不使用 socket；Linux 的发布版是 `-system`，由 systemd 传来套接字。

  ```bash
  go -C src/core run ./service -socket /tmp/openweir-dev.sock
  ```

  `scripts/dev.py` 一步完成联调：构建并启动开发服务，界面的配置和设置放在单独的目录（默认临时目录），
  mihomo 的 home 放在其中的 `dev-core`，不碰用户数据目录；"登录时打开"在源码运行时本来就不可用。

- **本机开发不得改动本机网络**：开发机就是日常使用的机器，开发模式必须满足以下各条，并有测试覆盖
  （`internal/engine/admission_test.go` 的 `TestNoTUN*`，`service/service_dev_unix_test.go` 用真实的开发服务接线验证）：
  - 不创建 TUN；用户配置或覆写里的 `tun`、`auto-route`、`auto-redirect`、`tproxy-port`、`redir-port` 一律被清除；
  - 混合端口和其他入站只监听 `127.0.0.1`，强制关闭 `allow-lan`；
  - 不设置系统代理，不修改路由和系统 DNS；
  - 请求开启 TUN 或系统代理的方法返回 `unsupported_method`。

  验证真实流量时，用 `curl -x http://127.0.0.1:<混合端口>` 走代理，并在启动前后用只读命令
  （`ifconfig -l`、`netstat -rn`、`scutil --dns`、`scutil --proxy`）确认本机网络没有变化。
- **TUN 只在隔离环境里测试**：自管模式在 CI 的 Linux runner 上、独立的网络命名空间里测试；wintun 和
  strict-route 在 Windows 测试虚拟机里验证；macOS NE 在单独的测试 Mac 或虚拟机上验证，不在开发机上运行。
  - `internal/engine/tun_linux_test.go` 有三道开关：只在 `-tags tuntest` 时编译，只在
    `OPENWEIR_TUN_TEST=1` 时运行，并且拒绝在宿主机的网络命名空间里运行。本机执行 `go test ./...`
    不会编译它。
  - CI 的 `tun` job 建两个命名空间，用 veth 相连：`md-tun` 里以 root 运行测试，`md-srv` 里起一个 HTTP 服务。
    服务监听在 `md-srv` 回环口上的 10.201.0.1，不在 `md-tun` 的链路网段里：auto-route 让主表里比默认路由
    更具体的路由优先（`suppress_prefixlength 0`），同网段的目的地不进 TUN。
    测试用自管模式启动 TUN，经 TUN 访问 `md-srv`，并用 mihomo 的流量统计确认流量确实经过内核；再验证
    TUN 配置不变时 Reload 不重建网卡，关闭 TUN 或 Stop 后链路、策略路由和各路由表都恢复原样。
    矩阵覆盖 `system`、`mips` 栈，以及带 `with_gvisor` 的 `gvisor`、`mixed` 栈。
    Linux 服务的 TUN 也在这里测（D67）：`TestPinnedTUN`（`tun_pins_linux_test.go`）用产品的设备、路由表和规则起点跑自管
    模式，配置和覆写都想挪走它们、想挑谁的流量进 TUN，TUN 仍必须是 `openweir0`、走表 9347、只在 9347–9357 写规则，停止后
    什么都不留；`TestCrashedTUN`（`tun_crash_linux_test.go`）让子进程带着 strict-route 的 TUN 运行，先 `kill -9` 它，再换一个
    冻住不动的，两次都由 `tunclean.Clean` 把命名空间恢复原样（包括连通性），旁边别人的规则和路由不动。为此 `md-srv` 在
    `md-veth1` 自己的 IPv6 地址上也提供页面，`OPENWEIR_TUN_TARGET6` 指向它：TUN 没有 IPv6 地址时，strict-route 让 IPv6 不可达，
    崩溃后规则还在时一直如此，清理之后必须重新连得上。`tun` job 最后核对 runner 自己的 DNS 设置没有被改动。
    同一个 job 还跑 fd 模式的测试（`tun_fd_linux_test.go`）：测试扮演扩展，自己建 TUN、配上 `FDNetwork` 的地址和
    到服务的路由，把描述符交给 fd 模式的 engine，检查流量经过内核、TUN 的 DNS 地址由 mihomo 应答、TUN 设置
    不变时 Reload 沿用副本，并数 `/dev/net/tun` 的描述符：运行时两个，Stop 和 Close 后只剩宿主的一个。
    `system` 和 `mixed` 栈再以 `IncludeAllNetworks` 跑一次，确认 mihomo 换用默认栈后流量照常（D19）。
    两种模式都测 UDP（`tun_udp_linux_test.go`）：`md-srv` 在 10.201.0.1:8081 起 UDP 回显，测试进程经 TUN 发数据报，
    先 DIRECT，再经同一进程里的 shadowsocks 节点（节点监听回环口，经 `md-veth0` 转发）；大小覆盖 1、1200、1472、
    4000 字节、TUN 一个包能装下的最大值，以及超过 TUN MTU、要分片进出协议栈的数据报（`system` 栈两种模式都
    不测最后这一项，见 3.1 节）。
- **UDP 端到端（无 TUN）**：`internal/engine/udp_test.go` 在本机起 UDP 回显，用 mihomo 入站在同一进程里扮演节点
  （只转发到回环地址），经混合端口的 SOCKS5 UDP ASSOCIATE 往返，并检查回复的中继地址就是 127.0.0.1 上的混合端口。
  订阅自带的配置和「我的方案」各跑一遍，都经过准入改写（`restrictToLoopback`、`setMixedPort`）。覆盖 Shadowsocks
  （含 2022、UoT）、VMess、VLESS（XUDP、Vision + TLS、Vision + REALITY）、Trojan、Hysteria2、TUIC、SOCKS5、
  AnyTLS + REALITY、Snell v3–v6，以及按域名发送。协议本身的上限写在用例表里：Trojan 把超过 8192 字节的数据报拆成
  几个发出，Hysteria2 丢弃超过 4096 字节的，Snell v4/v5 的数据报要装进当前记录（空闲 31 秒后是 1421 字节）。
  节点没有 `udp: true` 时 UDP 跳过规则、直连，也有用例固定。`udp_quic_test.go` 经节点建立 QUIC 连接，ClientHello
  跨两个 Initial 包，确认「我的方案」的 QUIC 嗅探不依赖本机能解析 SNI。
- **TUN 协议栈的 UDP（无 TUN）**：`internal/engine/tun_stack_test.go` 不建 TUN，用内存里的设备代替：测试扮演 TUN
  另一侧的系统，写入 IP 包，读回协议栈写出的包，检查 MTU、校验和，并把分片拼回去。协议栈、mihomo 的 TUN 处理器和
  运行中的 engine 都是宿主实际用的那一套，按 `sing_tun.New` 的方式组装；设备分别模拟 Windows 服务的 wintun（逐包
  `ReadPacket`）和 macOS 扩展的 utun（recvmsg_x 批量读、带四字节地址族头写，即 mihomo 在 macOS 上的默认值）。
  覆盖 mips 栈在 MTU 9000 和 1500 下的 1–8972 字节数据报、进出都要分片的数据报（含最后一片先到）、IPv6 分片、
  64 个 1350 字节的突发和 64 条并发流，都经节点往返。macOS 的 `net.inet.udp.maxdgram` 是 9216 字节，回环上的
  socket 发不出更大的数据报，所以最大只测到 9000 字节。gVisor 栈需要设备自己的链路端点，这里不测。
- **端到端测试**（`tests/e2e`，标记 `e2e`）：界面连真实的开发服务。每个测试起一个开发服务子进程，用
  `ServiceHost`、临时数据目录和真实的 ViewModel 组装界面，离屏加载 QML，通过 ViewModel 的槽操作，再用
  `curl -x` 经混合端口访问本机的 HTTP 服务；配置里的节点是本机的 HTTP 代理，它们记下经过的请求，所以能看出
  流量走了哪条路。覆盖导入文件和订阅、连接、各页数据、切换模式和节点、TUN 与系统代理被拒、覆写 / 订阅更新 /
  切换订阅时重载不断开已有连接、断开重连与服务重启、混合端口被占用和局域网连接，以及模拟宿主与真实服务对一组
  配置的判定一致；自定义分流另有用例：只有节点的订阅加方案连接、域名规则把流量导向指定节点、连接快照带规则
  条目 id、重载改方案。分流用例需要 GEO 数据，用 `scripts/fetch_geodata.py` 拉取并缓存。默认跳过，设置
  `OPENWEIR_E2E=1` 才运行；`OPENWEIR_E2E_SERVICE` 可以指向已
  构建的服务，否则测试自己 `go build`；`OPENWEIR_E2E_SCREENSHOTS` 指向一个目录时保存各页截图。CI 的
  `e2e` job 在 macOS runner 和 Ubuntu 24.04 上先构建服务再运行。全程只用回环地址，不需要 TUN。
- **测试覆盖**：
  - engine：配置流水线的回归测试，对应 3.3 节各项；开发模式护栏；启停与重载；50 次启停的泄漏检查；
    只有 engine 引用 mihomo 运行时的导入检查（`imports_test.go`）。这些测试经 mihomo 解析、核对解析结果；
    不需要解析的流水线步骤（覆写插入、fd 模式的警告、`FDNetwork` 与 TUN 的核对）在 `internal/admission` 里单测；
  - 控制协议：帧头校验、超限拒绝、请求 ID 匹配、订阅缓冲与过期，Go 与 Python 两端用同一组样本互测
    （样本里的响应来自一个不链接 mihomo 的假 engine，所以不随 mihomo 版本变化）；
  - 属主：认领与换属主重启、管理员接管、按属主恢复、注销停止、系统代理的开启与还原，用替身平台在所有平台上测
    （`internal/owner`），分发器的放行、接管时停止内核和错误码见 `internal/control/host_test.go`，接管辅助进程的
    请求见 `service/takeover_test.go`；
  - Windows CI：客户端校验（真实的命名管道、文件 ID、锁住映像、签名者与 EKU，服务的可执行文件只在有管理员权限时通过）、
    管理员权限的判断（对照 `CheckTokenMembership` 和 UAC 那样过滤过的 token）、home 目录的 ACL 与拒绝链接、WinINet
    代理设置的读写与还原（只在 CI 上改代理），以及界面以 `runas` 启动程序并取回退出码（runner 本来就提权，不弹
    UAC 提示）。服务的安装、升级与卸载由 `windows-installer` job 覆盖（第 9 节）；模拟属主 token、认领后的服务
    重启、真实的 UAC 提示和两个登录用户之间的接管要 SYSTEM 身份和登录的用户，CI 不覆盖；
  - Python：用模拟宿主（`tests/support/simulated.py`）测试 models 与 ViewModel。它代替内核回答的部分在
    `simulated_core.py`：配置检查、拼装、读订阅、预览、规则测试、转换和导出。`testdata/core-vectors.json` 记着内核
    对一组输入的回答（`internal/compose/vectors_test.go` 核对，带 `-update` 时改写），`tests/test_simulated.py`
    核对模拟宿主答得一样；配置检查的错误码和措辞由端到端测试与开发服务核对。内核运行时报告的 WARP 设备、
    VPN Gate 列表和组网状态在模拟宿主里是编出来的样例，测试需要哪种状态就自己设定。
- **Linux CI**：`python` job 在 Ubuntu 24.04 的 x64 和 arm64 上跑 pyright 和全部测试（离屏，先装 Qt 要的系统库），`e2e`
  在 Ubuntu 24.04 上跑；`go` job 在 Linux 上另跑 Cronet 原生库的 fork 测试（`LD_LIBRARY_PATH` 指向 `linux_<arch>` 模块里的
  `libcronet.so`）和两个发布服务的交叉构建；对端校验的测试在测试进程里重新执行自己去连接（`OPENWEIR_TEST_PEER_DIAL`），
  系统代理的测试要 `/bin/sh`，ACL 的测试在不支持 ACL 的文件系统上跳过。安装包由 `linux-package`、`linux-install` 两个
  job 构建和验证（第 9 节），失败的构建和每项失败的安装检查都写成错误注释，不登录也看得到。
- **竞态检查**：`go test -race` 会报出 mihomo 自身在 `log.SetLevel` 上的竞态（见 3.2 节），所以 CI 不带
  `-race`；分发器的订阅代码可以单独用 `-race` 检查。
- **真机验收**：CI 覆盖不到的部分（真实 TUN 流量、系统代理的模拟写入、真机上的安装与升级、系统扩展激活，Linux 上
  GNOME 和 KDE 的系统代理、pkexec 接管、桌面会话里的托盘和窗口）见 [maintenance.md](maintenance.md) 第 2 节。

## 12. 待定事项

决策都记录在 [decisions.md](decisions.md)，目前没有待定的。

## 13. 参考

| 来源 | 参考内容 |
| --- | --- |
| hypervpn-desktop `src/packet-engine/src/bin/windows_service/main.rs` | 管道 SDDL、客户端校验、属主与会话、超时分层、恢复记录 |
| hypervpn-desktop `proto/hyper_vpn/protocol/tunnel_control.proto`、`src/hyper_vpn/host/runtime/transport/windows.py` | 帧头格式、请求与响应匹配、版本拒绝 |
| hypervpn-desktop `packaging/windows/` | 安装、升级与卸载流程 |
| hypervpn-desktop `src/packet-engine/native/macos/SystemNetworkExtension/` | 系统扩展与 NE 管理；provider message 收发见 `NetworkExtensionManager.swift` 的 `providerExchange` 与 `PacketTunnelProvider.swift` 的 `handleAppMessage` |
| sing-box `experimental/boxdd`（testing 分支 `e5d91fa`） | `ProtectedPrefix` 管道、`peer_windows.go` 客户端校验、`platform_windows.go` 系统代理模拟 |
| clash-verge-service-ipc | 子进程模式的对照实现 |
| mihomo（`Alpha` 分支 `ca8d7c4`） | `hub`、`hub/executor`、`hub/route`（embed mode）、`constant/path.go`（IsSafePath） |
| libclash `02c0ab7`（仅参考） | 配置补丁流水线、fd 模式启动 TUN、代理组与 provider 查询的写法；3.3 节各项要求的来源 |
