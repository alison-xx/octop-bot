# Octop Bot 企业版 · 私有化部署手册

企业版私有化把 Octop Bot 装在公司自己的服务器上。员工在公司内网用桌面端、网页或手机访问，数据、模型 Key 和对话都留在公司内部，**整个过程不需要外网**。设计依据见 `docs/octop-bot-enterprise.md` §4.1、§8.2。

| 组成 | 说明 |
|---|---|
| 服务端 | 一个 Docker 容器（Octop Bot 网页版镜像，打开企业模式 `OCTOP_BOT_ENTERPRISE=1`） |
| 模型 | 公司内网的 OpenAI 兼容服务（vLLM、Ollama、Xinference、各家私有化大模型网关等） |
| 账号 | 本地账号、LDAP / AD、OIDC 单点登录。私有化实例**不用**灵策账号登录 |
| 授权 | 按席位的许可证，离线验签，不联网 |
| 员工桌面端 | 安装包 + 预配置文件，打开就连公司服务器 |

## 1. 服务器要求

- Linux x86_64 或 arm64，Docker 24 以上，带 `docker compose` 插件。
- 至少 2 核 CPU、4 GB 内存、20 GB 磁盘；员工多时按每 50 人加 1 核 2 GB 估算（不含模型服务）。
- 员工电脑能访问这台服务器的端口（默认 8090）。要用 HTTPS 时在前面放公司的反向代理（见 §9）。
- 一个内网模型服务的地址和 Key（没有 Key 的服务随便填一个非空字符串）。

## 2. 拿到离线安装包

离线安装包由灵策交付，文件名形如 `octop-bot-enterprise-nas-1.0.8.tar.gz`，里面有：

```
image.tar.gz          Docker 镜像（已核对架构）
image.tar.gz.sha256   校验值
docker-compose.yml    服务定义
.env.example          配置模板
install.sh            安装 / 升级脚本
desktop/              员工桌面端的预配置模板和静默安装脚本
```

灵策侧在能上网的机器上制作（`IMAGE` 换成要交付的版本，架构要和客户服务器一致）：

```bash
docker pull --platform linux/amd64 ghcr.io/alison-xx/octop-bot:nas-1.0.8
bash deploy/enterprise/make-offline-bundle.sh ghcr.io/alison-xx/octop-bot:nas-1.0.8 dist/
```

## 3. 安装

把安装包拷到服务器上，解压后运行：

```bash
tar xzf octop-bot-enterprise-nas-1.0.8.tar.gz
cd octop-bot-enterprise-nas-1.0.8
sudo bash install.sh --license 公司名.lic
```

脚本会：校验并导入镜像；第一次安装时生成 `.env` 和随机的管理员初始密码（打印在屏幕上）；启动服务；安装许可证（没带 `--license` 就跳过，之后在后台装）。

装好后用浏览器打开 `http://<服务器内网地址>:8090`，用 `admin` 和初始密码登录，然后在头像菜单里改密码。

想自己定管理员账号和密码，先 `cp .env.example .env` 再编辑：

| 变量 | 说明 |
|---|---|
| `OCTOP_ADMIN_USERNAME` / `OCTOP_ADMIN_PASSWORD` | 首次启动时创建的管理员。密码至少 8 位，字母和数字都要有 |
| `OCTOP_BOT_PORT` | 对外端口，默认 8090 |
| `OCTOP_BOT_DATA` | 数据目录，默认 `./data`。**备份这个目录即可** |
| `OCTOP_DATABASE_URL` | 可选，用 PostgreSQL 时填 `postgresql://用户:密码@主机:5432/库名` |

## 4. 许可证

许可证是一段以 `OCTOPLIC1.` 开头的文本（通常保存为 `.lic` 文件），写明公司名、席位数和有效期，用灵策的密钥签名。服务器**离线验签**，不联网，也不上报任何数据。

安装或更换：

- 网页：管理员登录后打开 设置 → 企业版，在「许可证」里粘贴文本，点「安装许可证」。
- 命令行：`docker compose exec -T bot octop enterprise license install - < 公司名.lic`
- 查看：`docker compose exec bot octop enterprise license status`

规则（2026-12-09 定）：

| 情况 | 会怎样 |
|---|---|
| 没装许可证 | 最多 3 个启用的账号，够部署验证用 |
| 席位 | 每个**启用**的账号占一个席位。停用账号会释放席位 |
| 席位用满 | 不能再新建或启用账号，包括 LDAP / 单点登录的首次登录（提示「席位已用完」）。**已有员工照常使用**，换成席位更少的许可证也不踢人 |
| 年度订阅 / 试用 | 有到期日。到期后 30 天宽限期内照常使用，后台显示提醒 |
| 宽限期过后 | 员工不能登录，管理员（及有「企业概览」权限的人）仍可登录，换上新许可证后立即恢复 |
| 永久授权 | 没有到期日 |
| 已装的许可证无法验证 | 按宽限期过后处理：员工不能登录，管理员重新安装许可证即可 |

服务器按自己的系统时间判断到期，请保持服务器时间正确（内网 NTP）。

## 5. 配置内网模型

员工没有自己选 Key 时，所有 Bot 都用管理员在服务器上配置的模型。用 OpenAI 兼容接口接入内网模型：

网页：管理员登录后打开 设置 → 模型，添加「OpenAI 兼容」供应商，填 Base URL（例如 `http://llm.corp.internal:8000/v1`）、Key 和模型 id，保存后立即生效。

或者用命令行（命令行直接写数据库，**加完要重启服务才生效**）：

```bash
docker compose exec bot octop provider create --name intranet --kind openai \
  --base-url http://llm.corp.internal:8000/v1 --api-key <Key> \
  --models '[{"id":"qwen3-32b","name":"Qwen3 32B","enabled":true,"input":["text"]}]'
docker compose restart bot
```

模型服务和 Octop Bot 在同一台 Docker 主机上时，Base URL 不要写 `127.0.0.1`（那是容器自己），写主机的内网地址或者把两个服务放进同一个 compose 网络。

## 6. 员工账号

任选一种或组合使用：

- **管理员建号**：设置 → 本机管理 → 用户管理。也可以用命令行 `docker compose exec bot octop user create`。
- **LDAP / AD**：设置 → 本机管理 → 用户管理 →「LDAP」，配置见 `docs/ldap.md`。员工用域账号首次登录时自动建号（占一个席位）。同一页的「企业目录同步」把部门（按 OU 或按组）和在职状态同步进来：目录里删除或禁用的员工会被停用并进入离职交接，数据不删；默认每 6 小时同步一次，员工登录时也会更新自己的部门。
- **单点登录**：同一页的「企微登录」「飞书登录」「钉钉登录」「通用OIDC」（Keycloak 等）。

私有化实例上管理员就是 Octop 的 `admin`，也可以给其他人分配内置的「企业管理员」角色模板。

## 7. 员工桌面端

### 7.1 预配置文件

在员工电脑上放一个 `octop-enterprise.json`，Octop Bot 启动时读它，直接打开公司服务器：

```json
{ "server": "https://octop.corp.example", "name": "示例公司", "lock": true }
```

| 字段 | 说明 |
|---|---|
| `server` | 公司服务器地址。公网地址必须 HTTPS；内网 IP、`.local` 可以用 `http://` |
| `name` | 菜单里显示的公司名，可选 |
| `lock` | 默认 `true`：只能连这台服务器，菜单里没有「本机服务」「灵策云」「连接其他服务器」，连不上时只能重试或退出。`false`：首次启动连公司服务器，之后员工可以切换 |

放置位置（只有管理员能写，对这台电脑所有用户生效）：

| 系统 | 路径 |
|---|---|
| Windows | `%ProgramData%\Octop Bot\octop-enterprise.json` |
| macOS | `/Library/Application Support/Octop Bot/octop-enterprise.json` |
| Linux | `/etc/octop-bot/octop-enterprise.json` |

文件写错（不是 JSON、地址不合格）时应用忽略它，按普通安装启动。

### 7.2 静默安装

安装包里的 `desktop/` 目录有两个脚本，IT 可以直接用，也可以照着写进 MDM、组策略：

```powershell
# Windows（管理员 PowerShell）：写预配置文件，再用 /S 静默安装
powershell -ExecutionPolicy Bypass -File desktop\install-octop-bot.ps1 `
  -Installer .\Octop-Bot-Setup-1.0.8-x64.exe -Server https://octop.corp.example -Name "示例公司"
```

```bash
# macOS：写预配置文件，再把应用装到 /Applications
sudo bash desktop/install-octop-bot-mac.sh --dmg Octop-Bot-1.0.8-mac-arm64.dmg \
  --server https://octop.corp.example --name "示例公司"
```

参数 `-Unlocked` / `--unlocked` 让员工可以切换服务器；`-ConfigOnly` / `--config-only` 只写预配置文件，给已经装好的电脑用。Windows 安装包的 `/S` 装到运行它的用户名下，用组策略按用户分发时以用户身份运行。

### 7.3 手动连接和企业码

没有预配置时，员工在菜单 → 服务器 → 连接自建服务器，输入公司服务器地址即可。

也可以输入**企业码**（例如 `ABCD-2345`）：灵策在交付许可证时登记「企业码 → 公司服务器地址」，桌面端向 bot.lynxce.cn 查询后连接。查询需要员工电脑能上外网；纯内网电脑请用预配置文件或直接输入地址。企业码只换来地址，不带任何登录凭据。

## 8. 网页和手机

- 网页：浏览器打开 `http(s)://<服务器地址>`。
- 手机 App：登录页 → 自建服务器，填公司服务器地址。

## 9. HTTPS、升级、备份

- **HTTPS**：在服务器前放 Nginx 等反向代理，把 443 转发到 8090，并转发 WebSocket（`Upgrade`、`Connection` 头）。员工桌面端连公网地址时必须 HTTPS。
- **升级**：拿到新版本离线包，解压到新目录，把旧目录的 `.env` 拷过去（`OCTOP_BOT_DATA` 指向原数据目录），运行 `sudo bash install.sh`。数据库迁移在启动时自动完成。升级前先备份数据目录。
- **备份**：停服务（`docker compose stop`）后打包数据目录；用 PostgreSQL 时另外备份数据库。

## 10. 排错

| 现象 | 处理 |
|---|---|
| 打不开网页 | `docker compose ps`、`docker compose logs bot --tail 200`；确认防火墙放行端口 |
| 「席位已用完」 | 设置 → 本机管理 → 用户管理里停用不用的账号，或换更多席位的许可证 |
| 「许可证已过期或无法验证」 | 管理员登录后安装新许可证 |
| 「这个许可证不能用」 | 复制时漏了字符，或是别的产品的许可证；整段重新粘贴 |
| Bot 不回复 | 设置 → 模型里检查供应商；命令行加的供应商要 `docker compose restart bot`；容器里 `curl <Base URL>/models` 看模型服务是否可达 |
| 桌面端「公司服务器连不上」 | 员工电脑是否在公司网络；预配置文件里的地址能否在浏览器打开 |

## 附：灵策内部 · 签发许可证和登记企业码

签名私钥**不进仓库**，只保存在签发机的 `~/.octop-bot-license/`（权限 600），另有离线备份。私钥丢失只能换新密钥：在 `src/octop/infra/enterprise/license/token.py` 的 `PUBLIC_KEYS` 加新的 key id 并发版，旧许可证不受影响。

```bash
uv run python scripts/enterprise_license.py issue \
  --key ~/.octop-bot-license/license-2026a.pem --kid 2026a \
  --customer "示例公司" --seats 200 --kind subscription --expires 2027-12-31 \
  --out 示例公司.lic
uv run python scripts/enterprise_license.py verify 示例公司.lic
```

`--kind` 取 `subscription`（年度）、`trial`（试用，都要 `--expires`，到当天 24:00 北京时间）或 `perpetual`（永久，不写 `--expires`）。席位和价格由商务确定，脚本只负责签名。

企业码登记在 bot.lynxce.cn 的服务端（运维在云端容器里执行）：

```bash
octop enterprise code add --origin https://octop.corp.example --name "示例公司"   # 生成并打印企业码
octop enterprise code list
octop enterprise code remove ABCD-2345
```
