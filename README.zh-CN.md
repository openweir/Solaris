<p align="center">
  <img src="docs/images/logo.svg" width="128" height="128" alt="OpenWeir">
</p>

<h1 align="center">OpenWeir</h1>

<p align="center"><strong>让 mihomo 融入操作系统。</strong></p>

<p align="center">采用平台原生系统架构的开源网络代理客户端，支持 macOS、Windows 和 Linux。</p>

<p align="center"><a href="README.md">English</a> · 简体中文</p>

<p align="center">
  <a href="https://github.com/openweir/Solaris/releases">下载</a> ·
  <a href="#原生系统集成">产品特点</a> ·
  <a href="docs/usage.md">使用指南</a> ·
  <a href="PRIVACY.md">隐私说明</a> ·
  <a href="https://github.com/openweir/Solaris/issues">反馈问题</a> ·
  <a href="docs/development.md">开发文档</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/home-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/images/home-light.png">
    <img src="docs/images/home-light.png" alt="OpenWeir 首页：已保护，左侧按地区列出节点，右侧地图标出出口，下方连接卡片显示节点、模式和断开按钮">
  </picture>
</p>

---

OpenWeir 用来管理你的代理订阅、节点和分流规则。OpenWeir 本身没有账户，开发者也没有服务器：导入自己的订阅或配置即可使用。
服务商部署的是 OpenWeir 面板时，也可以登录服务商，直接使用账户里的订阅；登录是可选的。

## 原生系统集成

- **后台保持连接**：关闭窗口后 OpenWeir 留在托盘或菜单栏，连接继续运行；「退出 OpenWeir」会先断开连接再退出。
- **日常使用无需管理员权限**：macOS 首次连接时请求系统扩展和 VPN 授权；Windows 安装时注册后台服务，Linux 安装包装上
  systemd 服务。
- **随系统使用**：支持托盘操作、登录时打开及睡眠唤醒后的连接恢复。主动断开后不会自动重连。
- **双平台签名**：正式版的 macOS 版使用 Developer ID 签名并经 Apple 公证，Windows 版使用 Authenticode 签名，
  应用内更新会核对安装包的签名。签名证书就绪前发布的测试版没有签名。

## 连接与分流

- **一个开关连接**：Windows 和 Linux 可选择 TUN、系统代理（Linux 上限 GNOME 和 KDE）或同时启用；macOS 通过 Network Extension 接管流量。
  首页一眼看到是否受保护、从哪个地区出去、用哪个节点，一下就能连接、换节点或换模式。
- **集中管理订阅**：导入各种常见格式的订阅（mihomo/Clash、sing-box、Xray、分享链接、Surge、Loon、Shadowrocket、Quantumult X、SIP008），或本地配置文件，设置定时更新，通过 `openweir://`、`clash://`、
  `mihomo://`、`clashmeta://` 链接一键导入。支持全局覆写和单份订阅覆写。
- **服务商账户（可选）**：登录一个或多个 OpenWeir 服务商，账户里的订阅自动成为这里的订阅。「账号」页显示流量、到期
  和自动续费；购买、续费、充值和订单都在服务商的用户中心完成，应用内不做购买。
- **使用订阅规则，或建立自己的方案**：把多个订阅的节点合成节点池，按地区组织，自建策略组；按服务、域名和
  IP 段设置分流。规则测试可以预览目标网站会走哪条规则，方案支持导入与导出。
- **选择与排查节点**：切换智能、全局和直连模式，选择策略组与节点，进行 HTTP 或 TCP 握手延迟测试，查看连接列表
  和内核日志。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/routing-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/routing-light.png">
  <img src="docs/images/routing-light.png" alt="分流页的「我的方案」：按服务、私有网络和国内常用设置的规则，及各自的目标策略组">
</picture>

## 更多网络能力

OpenWeir 使用 [mihomo 增强版](https://github.com/openweir/mihomo)内核，在 mihomo 的协议能力上加入：

- **Naive**：支持 HTTP/2、QUIC，以及兼容服务端上的 UoT。
- **AnyTLS + REALITY**：支持使用 REALITY 的 AnyTLS 节点。
- **Nowhere NW3**：Nowhere 3.3 的客户端，经 TLS 或 QUIC 连接，转发 TCP 和 UDP。

节点怎么配置、哪些参数需要服务端支持，以及完整 YAML 示例，见 [mihomo 增强版配置指南](docs/mihomo-fork.md)。

此外，可以让流量经所选节点接入 **Cloudflare WARP 或 VPN Gate** 链式出口；也可以添加 **Tailscale、ZeroTier、
EasyTier** 网络，通过分流规则访问网络中的设备。

## 日常使用

- **贴合桌面习惯**：简体中文与英文，浅色与深色外观，托盘控制和登录时打开。
- **备份与迁移**：导出本地数据，恢复时选择替换或合并；macOS 支持 iCloud 云备份。
  云备份的可用条件见 [使用指南](docs/usage.md#备份与恢复)。
- **应用内更新**：检查新版本、下载安装包并校验，经你确认后安装。
- **本地诊断**：查看运行日志，导出诊断信息；原始崩溃报告单独确认导出，不会自动上传。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/settings-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/settings-light.png">
  <img src="docs/images/settings-light.png" alt="设置页：接管方式、语言与外观、备份与同步、启动选项和关于">
</picture>

## 下载与安装

从 [GitHub Releases](https://github.com/openweir/Solaris/releases) 获取安装包：

| 支持的平台 | 安装包 |
| --- | --- |
| macOS 26 及以上，Apple Silicon / Intel x64 | `OpenWeir-<版本>-macos-universal.dmg` |
| Windows 10 / 11，x64 | `OpenWeir-<版本>-windows-x64-setup.exe` |
| Windows 11，ARM64 | `OpenWeir-<版本>-windows-arm64-setup.exe` |
| Linux x64：Ubuntu 22.04、Debian 12、Fedora 41 及更新 | `OpenWeir-<版本>-linux-x64-unsigned.deb` / `.rpm`（目前只在预览版里） |
| Linux arm64：Ubuntu 24.04、Debian 13、Fedora 41 及更新 | `OpenWeir-<版本>-linux-arm64-unsigned.deb` / `.rpm`（目前只在预览版里） |

- **macOS**：打开 DMG，把 OpenWeir 拖入「应用程序」；首次连接时按提示允许网络扩展和 VPN 配置。
- **Windows**：运行安装程序并允许管理员授权。
- **Linux**：Linux 版目前随[预览版](https://github.com/openweir/Solaris/releases)发布，没有签名：先用 `SHA256SUMS` 核对，
  再用 `sudo apt install ./OpenWeir-<版本>-linux-x64-unsigned.deb` 或 `sudo dnf install ./OpenWeir-<版本>-linux-x64-unsigned.rpm`
  安装（arm64 同理）。安装包会启动后台服务，之后从应用菜单打开 OpenWeir。GNOME 上要装 AppIndicator 扩展才有托盘图标；
  没有托盘时，关闭窗口即退出 OpenWeir。

安装位置、SmartScreen 提示、更新与卸载，见 [使用指南](docs/usage.md#安装)。`SHA256SUMS` 可用于核对下载文件。

## 隐私

OpenWeir 不收集使用统计，也不会自动上传日志或崩溃报告。订阅、配置和设置保存在本机；访问订阅服务器、代理节点、
更新服务、所选云备份服务或登录的服务商时，会产生对应功能所需的网络请求。

诊断文件可能包含访问过的域名、节点名或错误内容，由你决定是否导出和分享。数据存储、云备份和第三方服务的完整说明
见 [隐私说明](PRIVACY.md)。

## 支持与开发

- 使用问题与功能建议：[GitHub Issues](https://github.com/openweir/Solaris/issues)。
- 安装、连接、备份与常见问题：[使用指南](docs/usage.md)。
- 从源码构建、运行测试和参与开发：[开发文档](docs/development.md)。

## 许可证

OpenWeir 以 [GPL-3.0-only](LICENSE) 发布，使用基于 [mihomo](https://github.com/MetaCubeX/mihomo) 的
[mihomo 增强版](https://github.com/openweir/mihomo)内核。第三方组件及其许可证可在应用的「设置 › 关于 › 开源许可」中查看。

## 致谢

OpenWeir 桌面端基于 [Solaris](https://github.com/openweir/Solaris)（GPL-3.0-only，作者 Ember Moth）开发，
保留其完整提交历史，此后独立维护。感谢 Solaris 及 mihomo 的作者与贡献者。首页的地图用 [Natural Earth](https://www.naturalearthdata.com/) 1:110m 的陆地轮廓（公有领域）绘制，数据随应用分发，不联网下载。地区的圆形旗帜来自 HatScripts 的 [circle-flags](https://github.com/HatScripts/circle-flags) 2.9.0（MIT），不随应用分发：每个旗帜第一次显示时从 jsDelivr 或 GitHub 下载一次，存在本机（见[隐私说明](PRIVACY.md)）。
