# my_proxy

手机使用 `dist/default.conf`。在本地维护个人规则，GitHub Actions 每天检查 LOWERTOP 的 `lazy.conf` 并更新成品。节点、订阅、模块和解密证书仍由手机管理。

## 维护配置

| 改动 | 文件 |
| --- | --- |
| 最高优先级的直连或代理例外 | `src/special.conf` |
| AI、券商、Crypto、X 和个人域名 | `src/personal.conf` |
| 代理组、节点名称、测速与故障切换 | `src/groups.conf` |
| 个人 DNS 与 Host 映射 | `src/dns.conf` |
| 上游规则集的目标策略 | `src/policies.json` |
| 上游精简快照，由生成器更新 | `src/base.conf` |

匹配顺序为特殊规则 → 个人规则 → 上游通用规则 → `GEOIP,CN,DIRECT` → `FINAL,PROXY`。同名 DNS 或 Host 设置以个人文件为准。`policies.json` 只按上游规则集的文件名匹配。规则集在上游缺失或同名匹配多次时会停止生成。想让对应服务跟随上游默认策略，可以删除该项覆写。

基础快照来自 `https://raw.githubusercontent.com/LOWERTOP/Shadowrocket/main/lazy.conf`。只保存生效的配置行，不导入上游代理组和代理节点。`RULE-SET` 仍指向各自的远程文件，手机需要独立开启规则集更新。

## 本地使用

使用 Python 3.9 或更新版本。同步时需要 `curl`。在仓库根目录执行所需命令。

| 命令 | 用途 |
| --- | --- |
| `python3 build.py` | 使用本地快照生成成品 |
| `python3 build.py --sync` | 联网同步、覆写策略并生成成品 |
| `python3 build.py --check` | 离线校验成品与源文件是否一致，不写文件 |
| `python3 build.py --watch` | 前台监听本地修改，按 `Ctrl+C` 退出 |

直接修改 `src/base.conf` 或 `dist/default.conf` 会在下一次同步时被覆盖。上游获取失败、配置校验失败时保留上一版。若上游更改解密范围、重写目标或引入新类型，先审查差异再更新 `build.py`。

## 出口策略

- `AI.txt` 和 `AI.list` 都使用 `🤖 AI平台`。默认使用美国组，按顺序故障切换。需要跨地区时可手动选择日本、新加坡组成的 `非香港节点`。两份 Twitter 规则都走美国组。
- 券商和 Crypto 共用 `💸 股票券商`。默认在两个自建香港家宽配置间切换。它们共用服务器，整机离线时手动切到 `🇭🇰 香港节点`。更名时同步修改 `src/groups.conf` 中的实际节点名。
- 自动选择排除订阅提示和本次样本中持续失败的台湾线路。规则不会删除订阅中的节点。`PROXY` 仍遵循客户端的全局节点设置，应用内的全局测速独立于这里的分组。
- 保留 AI 规则覆盖范围和完整券商网段。若希望整个 Meta 服务都走美国，可在 `src/policies.json` 中增加 `"Facebook.list": "🇺🇸 美国节点"`。

## 自动更新与手机订阅

`.github/workflows/update.yml` 在北京时间每天 03:17、`main` 上的配置或生成逻辑变更以及手动运行时同步。工作流只在快照或成品变化时回写这两个文件。要求仓库允许 Actions 写入 `main`。同一分支的更新按顺序执行。

私有仓库中，`dist/default.conf` 供已授权用户下载。需要手机通过固定地址自动更新时，使用支持 HTTPS GET 和 PUT 的个人文件服务，读写指向同一文件。按需将下列两个地址保存至仓库的 `Settings → Secrets and variables → Actions → Secrets`。

| Secret | 权限与用途 |
| --- | --- |
| `CONFIG_READ_URL` | 手机使用的稳定只读地址，直接返回配置正文，首次不存在时返回 404 |
| `CONFIG_PUT_URL` | 仅供 Actions 写入单个文件的地址，支持 PUT 并立即可读 |

未设置这两个值时，工作流仅更新私有仓库。只设置其中一个时，发布阶段会报错。完整配置后，在 Actions 手动运行一次。`publish.py` 先对比远端内容，仅在变化时上传，并重新读取确认完全一致。可用同名环境变量在本地执行 `python3 publish.py`。

手机上通过 URL 新增配置，使用 `CONFIG_READ_URL` 对应的地址。开启配置与规则集的自动更新，建议间隔一天。保留原配置，验证后再切换。导入后检查 AI 和两份 Twitter 规则、富途行情与长连接、Apple 直连是否与预期一致。手机上的手动分组选择可能覆盖默认值。
