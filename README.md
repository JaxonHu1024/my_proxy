# my_proxy

两份配置共用同一版 [LOWERTOP lazy.conf](https://github.com/LOWERTOP/Shadowrocket/blob/main/lazy.conf)、八个代理组和一份券商规则集。日常模式按服务分流，公司模式只代理金融规则命中的请求。

## 手机订阅

把下表中的两个配置地址分别添加到手机的「配置」页，按网络环境选择其中一个。开启配置文件和规则集的自动更新。手机不需要再导入 `lazy.conf`、`custom.conf` 或单独添加券商规则集。

| 配置 | GitHub Raw 订阅地址 |
| --- | --- |
| 日常 | <https://raw.githubusercontent.com/JaxonHu1024/my_proxy/main/dist/default.conf> |
| 公司 | <https://raw.githubusercontent.com/JaxonHu1024/my_proxy/main/dist/company.conf> |

两份配置都引用 [Broker.list](https://raw.githubusercontent.com/JaxonHu1024/my_proxy/main/Broker.list) 和原有的 `Crypto.txt`。手机需要已有的节点和订阅。节点凭据、证书、去广告模块和测速设置由设备管理。

| 主配置中的请求 | 日常 | 公司 |
| --- | --- | --- |
| 券商和加密货币平台 | `💸 股票券商` | `💸 股票券商` |
| AI 和 X | AI 优先美国，X 使用美国组 | 直连 |
| Apple、Google、GitHub | 按上游与个人规则分流 | 直连 |
| 其他未匹配请求 | `FINAL,PROXY` | `FINAL,DIRECT` |
| 直连 DNS 失败后使用代理 | 开启 | 关闭 |

金融组默认使用 `♻️ 纯净家宽`，可手动切换到 `🇭🇰 香港节点`。公司模式保留完整金融网段，共享网段内的非金融请求也可能走代理。模块可以单独拦截、改写或代理请求，节点测速也会产生网络连接。

## 日常维护

- [custom.conf](custom.conf) 集中维护 DNS、Host、代理组和个人规则。节点备注名需要和手机一致。个人服务器地址变化时，修改这里的 `/32` 直连规则。
- [Broker.list](Broker.list) 供两份配置共用。直接维护域名、域名后缀和带 `no-resolve` 的 IPv4 网段，不在列表中写代理组名。

个人规则按原顺序排在通用规则之前。若 `RULE-SET` 的完整地址与上游相同，生成器仅在原位置替换策略。这样可以分别处理来自不同来源的同名 `Twitter.list`。公司配置只引用两条金融规则集和直连兜底，切换其他分组不会改变其业务分流。

## 自动构建

[GitHub Actions](https://github.com/JaxonHu1024/my_proxy/actions/workflows/update.yml) 在北京时间每天 03:17、`main` 上相关文件变更或手动运行时同步。上游只下载一次，两份成品通过校验后一起提交到 `main`。获取或校验失败时保留上次构建的成品。没有内容变化时跳过提交。发布仅使用 GitHub Raw。

本机使用 Python 3.9 或更高版本和 `curl`。在仓库根目录运行以下命令。

| 命令 | 行为 |
| --- | --- |
| `python3 build.py --sync` | 下载上游并生成两份配置 |
| `python3 build.py` | 优先用本地 `.cache/lazy.conf`，缺少缓存时联网获取 |
| `python3 build.py --check` | 核对两份成品和券商规则，不写文件。缺少缓存时联网获取上游 |
| `python3 build.py --watch` | 前台监听本地文件，按 `Ctrl+C` 退出 |

`dist/` 由构建流程管理。订阅地址公开可读，请把节点密码、证书私钥和私人订阅链接留在设备上。
