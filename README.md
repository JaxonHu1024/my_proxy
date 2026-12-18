# my_proxy

两份配置共用同一版 [LOWERTOP lazy.conf](https://github.com/LOWERTOP/Shadowrocket/blob/main/lazy.conf)、七个代理组和一份券商规则集。日常模式按服务分流，公司模式单独分流金融服务，其余请求使用兜底策略。

## 手机订阅

把下表中的两个配置地址分别添加到手机的「配置」页，按网络环境选择其中一个。开启配置文件和规则集的自动更新。手机不需要再导入 `lazy.conf`、`custom.conf` 或单独添加券商规则集。

| 配置 | GitHub Raw 订阅地址 |
| --- | --- |
| 日常 | <https://raw.githubusercontent.com/JaxonHu1024/my_proxy/main/dist/default.conf> |
| 公司 | <https://raw.githubusercontent.com/JaxonHu1024/my_proxy/main/dist/company.conf> |

两份配置都引用 [发布版 Broker.list](https://raw.githubusercontent.com/JaxonHu1024/my_proxy/main/dist/Broker.list) 和原有的 `Crypto.txt`。已有用户只需刷新原配置订阅，再更新规则集。手机需要已有的节点和订阅。节点凭据、证书、去广告模块和首页简单模式由设备管理。

| 主配置中的请求 | 日常 | 公司 |
| --- | --- | --- |
| 券商和加密货币平台 | `💸 股票券商` | `💸 股票券商` |
| AI（含 Grok） | `🤖 AI平台` | `🧭 兜底策略` |
| 命中上游 X、Facebook 或 Instagram 规则的请求 | `PROXY` | `🧭 兜底策略` |
| `gspe1-ssl.ls.apple.com` | 优先直连 | `🧭 兜底策略` |
| Apple、Google、GitHub | 按上游与个人规则分流 | `🧭 兜底策略` |
| 其他未匹配请求 | `🧭 兜底策略` | `🧭 兜底策略` |
| 直连 DNS 失败后使用代理 | 开启 | 关闭 |

两份配置都以 `FINAL,🧭 兜底策略` 结束。`🧭 兜底策略` 默认选择 `DIRECT`（直连），可在客户端切换到 `PROXY`（使用首页代理）或 `REJECT`（拒绝连接）。切换只影响未命中前面规则的请求。

`🤖 AI平台` 默认使用 `🇺🇸 美国节点`，可切换到隐藏的 `非香港节点` 组。后者按名称排除香港节点和订阅公告占位项，其余地区均可参与。`💸 股票券商` 默认使用 `♻️ 纯净家宽`，可切换到 `🇭🇰 香港节点`。

美国、香港和非香港组使用 `url-test`，纯净家宽按 `fallback` 顺序切换主备节点。四组均用 HTTPS 测速，间隔 600 秒，超时 5 秒。首页简单模式独立控制内置 `PROXY` 的测速范围。

日常模式先匹配个人配置中的 `AI.list`，再按上游顺序匹配 `Twitter.list` 和 `Facebook.list`。`grok.x.com` 跟随 AI 分组。普通 Google API 和 Apple 服务继续匹配后续通用规则。

两种模式共用券商域名和 `/32`、`/24`、`/23` 地址规则。IP 规则带有 `no-resolve`，避免为判断 IP 归属而解析域名。模块可以单独拦截、改写或代理请求，节点测速也会产生网络连接。

## 日常维护

- [custom.conf](custom.conf) 集中维护 DNS、Host、代理组和个人规则。节点备注名需要和手机一致。个人服务器地址变化时，修改这里的 `/32` 直连规则。
- 每条配置独占一行。在段内用 `# ` 开头的独立行说明下一条设置或规则。构建会把说明带到使用该条目的成品中，在说明前自动分段。文件头说明只保留在源文件中。
- [Broker.list](Broker.list) 是手工维护的源文件。构建时按字节复制到 `dist/Broker.list`，只检查源文件是否能读取及副本是否一致。条目类型、内容和数量由维护者决定。根目录的文件地址不用于订阅。

`custom.conf` 的策略和顺序优先。日常模式将个人规则排在通用规则之前，冲突项只保留一份。公司模式仅保留 `Broker.list` 和 `Crypto.txt` 两条规则集引用。两份配置都将 `custom.conf` 中的 `FINAL` 放在规则末尾。

- `[General]`、`[Host]`、`[Proxy Group]` 按名称覆盖，`[URL Rewrite]` 按匹配表达式覆盖，`[MITM]` 只允许 `hostname`。每份成品只在末尾保留一条 `FINAL`。
- 合并后从 `tun-excluded-routes` 中移除客户端报告无效的 `127.0.0.0/8`。仅当 `224.0.0.0/4` 已涵盖组播地址时，才省略单独的 `239.255.255.250/32`。
- `custom.conf` 中的 Google 重写只匹配 `g.cn`、`google.cn` 和对应的 `www` 主机。构建时过滤上游两条缺少主机边界的旧表达式，保留其他可通过校验的重写。
- 普通规则按类型与匹配条件合并。GitHub Raw 规则集按类型、仓库和文件名合并。同仓库更换目录时沿用上游新地址，保留个人策略和顺序。不同仓库的同名文件会分别保留，同一来源内部存在歧义时构建停止。

## 自动构建

[GitHub Actions](https://github.com/JaxonHu1024/my_proxy/actions/workflows/update.yml) 在北京时间每天 03:17、`main` 上相关文件变更或手动运行时同步。上游只下载一次。两份配置和券商列表在校验通过后由同一个提交发布到 `dist/`，只提交有变化的文件。获取或校验失败时保留上次构建的成品。没有内容变化时跳过提交。发布仅使用 GitHub Raw。

本机使用 Python 3.9 或更高版本和 `curl`。在仓库根目录运行以下命令。

| 命令 | 行为 |
| --- | --- |
| `python3 build.py --sync` | 下载上游并生成两份配置 |
| `python3 build.py` | 优先用本地 `.cache/lazy.conf`，缺少缓存时联网获取 |
| `python3 build.py --check` | 核对两份成品和券商列表的复制结果，不写文件。缺少缓存时联网获取上游 |
| `python3 build.py --watch` | 前台监听本地文件，按 `Ctrl+C` 退出 |
| `python3 health.py` | 独立检查线上工作流、订阅、上游和引用的远程规则集 |

`dist/` 由构建流程管理。订阅地址公开可读，请把节点密码、证书私钥和私人订阅链接留在设备上。

## 独立健康检查

在仓库工作流以外的调度器运行 `python3 -B health.py`。如有已登录的 `gh`，优先通过它读取 GitHub API。三个 `dist/` 地址和上游文件仍由 `curl` 匿名读取。检查脚本不会修改仓库或重启工作流。

工作流停用、最近一次构建失败、超过 48 小时无成功构建、订阅与 `main` 文件不一致、上游或外部规则集持续不可用时，脚本返回非零退出码。下载异常重试两次。GitHub API 访问异常单独报告。成功时退出码为零，外部调度器可据此仅在异常时提醒。无需定期创建空提交。
