# Octop Bot 腾讯云市场镜像

在腾讯云市场上架的「Octop Bot AI 智能体团队」镜像：Ubuntu Server 24.04 LTS + Docker +
Octop Bot 网页版（`ghcr.io/alison-xx/octop-bot:nas-<版本>`，lite 变体）。

| 文件 | 用途 |
| --- | --- |
| `setup.sh` | 在构建机上安装安全更新、Docker、Octop Bot 服务和 `octop-bot` 管理命令，冒烟测试后清理 |
| `build_image.py` | 开构建机、跑 `setup.sh`、制作自定义镜像、销毁构建机；`try` 按买家方式试开实例 |
| `publish_archive.sh` | 把某个版本的 amd64 镜像导出成 tar，经生产机传到 dl.lynxce.cn |
| `listing/listing.md` | 商品表单每一项的内容 |
| `listing/guide.md` | 买家使用指南，`make_guide_pdf.py` 导出 PDF 后上传（≤2 MB） |
| `listing/cover-390x260.png` | 商品图片，由 `listing/make_cover.py` 生成 |

## 镜像里有什么

- `/opt/octop-bot/compose.yaml`：容器 `octop-bot`，80 → 8088，数据挂载 `/opt/octop-bot/data`。
- `octop-bot.service`：开机先运行 `/usr/local/lib/octop-bot/firstboot`，再 `docker compose up -d`。
- 首次开机生成 16 位随机绑定密码，写入 `/opt/octop-bot/.env` 和 `/root/octop-bot-password.txt`。
  容器第一次启动时用它创建本地主人 `local`（`OCTOP_ADMIN_USERNAME` /
  `OCTOP_DEFAULT_PASSWORD`）。第一次灵策登录必须带上这个密码（`local_password`），
  绑定后只认这个灵策账号。没有密码的人无法认领公网上的新实例。
- `/usr/local/bin/octop-bot`：`info`、`logs`、`restart`、`backup`、`upgrade [版本]`。
- `/usr/local/lib/octop-bot/pull`：先下载 `dl.lynxce.cn/releases/octop-bot/docker/` 上的镜像包
  （校验 `.sha256` 后 `docker load`），失败才去 ghcr.io 和南大镜像站。国内云服务器拉 ghcr.io
  的镜像层基本卡住（1.0.9 构建时 20 分钟只下了 11 MB），所以每个版本都要先发镜像包。
- 登录 SSH 时 MOTD 显示访问地址、状态和绑定密码。

## 发布新版本

每次 Octop Bot 正式发版（`octop-bot-v<版本>`，NAS 工作流推送 `nas-<版本>` 镜像）后：

0. 发布镜像包（本机需要 Docker 和到生产机的 SSH，745 MB 左右）：

   ```sh
   deploy/tencent-market/publish_archive.sh 1.0.10
   ```

   已购实例的 `octop-bot upgrade` 也从这里下载，所以不上架新镜像时也要发。

1. 构建镜像（约 15 分钟，按量计费几毛钱）：

   ```sh
   set -a; . ~/.config/octop-bot/cvm.env; set +a
   uv run --no-project --with tencentcloud-sdk-python python deploy/tencent-market/build_image.py build 1.0.10
   ```

   默认在香港二区（SA9.MEDIUM8）用默认 VPC 构建，那里拉 ghcr.io 很快；做好后自动复制到
   广州和上海（同名、各地域镜像 ID 不同，约 10 分钟）。账户余额为负时开不出实例。
   构建机会核对拿到的镜像就是 ghcr.io 上 `nas-<版本>` 的 linux/amd64 镜像（按 digest）。
   脚本建的安全组会自动补上「出站全放行」规则；用 API 新建的安全组默认没有出站规则，
   构建机会完全上不了网。

2. 试开一台，确认首次登录流程：

   ```sh
   uv run --no-project --with tencentcloud-sdk-python python deploy/tencent-market/build_image.py try img-xxxx
   # 浏览器打开输出的地址，登录页要求「原来的本地登录密码」；用绑定密码 + 灵策账号登录，看到 Chief 即可。
   # 80 端口只对本机出口 IP 开放；Chrome 若走代理会打不开，用 curl 或不走代理的浏览器。
   uv run --no-project --with tencentcloud-sdk-python python deploy/tencent-market/build_image.py end ins-xxxx
   ```

3. 对新镜像做主机安全（专业版）检测，拿到检测报告：用新镜像开一台（`try`），在主机安全
   控制台「授权管理」把专业版授权绑定到这台，漏洞管理里一键扫描（约 1 分钟），扫描详情里
   「PDF扫描报告」导出后 `end`。导出按钮用弹窗打开 COS 链接，弹窗被拦时不会下载；1.0.9 的
   报告在 `listing/reports/`（不提交）。授权换绑一个自然月只能两次，但销毁的机器不算。
   已买 1 个专业版授权（2026-12-11 至 2027-03-11），换绑即可，到期前要续费。

4. 服务商控制台 → 商品管理 → 选中商品 → 编辑：「接入镜像」换成新镜像，「版本名称」改成
   `v1.0.10`，选择新的检测报告，同步修改 `listing/listing.md` 里的版本和集成软件，提交审核
   （约 5–7 个工作日）。审核通过后旧镜像可以删除。

已经买了的用户不用等市场：在实例里执行 `sudo octop-bot upgrade` 即可升级到最新正式版，
升级前自动备份数据。

## 导出使用指南 PDF

需要 macOS 上的 Google Chrome。PDF 是生成物，不提交。

```sh
uv run --no-project --with markdown python deploy/tencent-market/listing/make_guide_pdf.py
uv run --no-project --with pillow python deploy/tencent-market/listing/make_cover.py \
  fnos/bot/ICON_256.PNG deploy/tencent-market/listing/cover-390x260.png
```
