# Octop Bot 腾讯云镜像使用指南

适用镜像：Octop Bot AI 智能体团队（Ubuntu Server 24.04 LTS）

## 1. 购买与配置

| 项目 | 建议 |
| --- | --- |
| 实例规格 | 推荐 2 核 4 GB；1 人轻度使用最低 2 核 2 GB |
| 系统盘 | 40 GB 以上 |
| 公网 | 分配公网 IP，带宽 3 Mbps 以上 |
| 安全组 | 入站放通 TCP 80（网页）；需要 SSH 管理时放通 TCP 22，建议只允许自己的 IP |

镜像不收费，云服务器按腾讯云标准价格计费。

## 2. 查看访问地址和首次绑定密码

实例启动 1–2 分钟后，用 SSH 或控制台的「登录」（OrcaTerm）进入服务器，执行：

```
sudo octop-bot info
```

输出示例：

```
Octop Bot 1.0.9
  访问地址: http://<公网IP>   （安全组需放通 TCP 80）
  状态: 运行中，尚未绑定主人
  首次登录: 用灵策账号登录，页面要求「原来的本地登录密码」时填写:
      AbCd3EfGh5JkMn7P
```

首次绑定密码由每台实例在第一次开机时随机生成，保存在 `/root/octop-bot-password.txt`，镜像中不含任何默认账号或密码。

## 3. 首次登录

1. 用浏览器打开访问地址。
2. 在「原来的本地登录密码（只需输入这一次）」中填入首次绑定密码。
3. 用灵策智算账号登录：选择「验证码」输入手机号或邮箱获取验证码，或选择「密码」输入账号密码。新手机号验证后自动注册。
4. 登录成功后，这个灵策账号成为这台 Octop Bot 的主人。以后只用这个账号登录，不再需要绑定密码，其他账号无法登录。

请在开机后尽快完成首次登录。

## 4. 开始使用

1. 首次进入时，Chief 会询问你的行业或岗位，选一项后它会为你组建 2–3 位 Bot 的团队。也可以点「跳过引导」。
2. 在左下角「账号与模型」中选择模型：使用灵策智算账号的云端模型（用量从灵策账号积分扣除），或添加任意 OpenAI 兼容服务的 API Key。
3. 跟 Chief 说你要完成的事，例如：「帮我建一个周末城市指南小组，一位调研员核对路线，一位编辑写开篇，一位设计师画地图。」
4. 在「浏览 Bot 市场」里可以把现成的专家加入通讯录；在 Bot 资料页可以安装技能、MCP 连接器、知识库和 IM 频道。

手机上可以直接用浏览器打开访问地址，也可以在 Octop Bot 的 iPhone、Android 客户端里连接这台服务器。

## 5. 运维命令

| 命令 | 作用 |
| --- | --- |
| `sudo octop-bot info` | 访问地址、运行状态、首次绑定密码 |
| `sudo octop-bot status` | 容器状态 |
| `sudo octop-bot logs -f` | 持续查看日志，Ctrl+C 退出 |
| `sudo octop-bot restart` | 重启服务 |
| `sudo octop-bot backup` | 停止服务，备份数据到 `/opt/octop-bot/backup-时间.tar.gz`，再启动 |
| `sudo octop-bot upgrade` | 升级到最新正式版，升级前自动备份；也可指定版本，如 `octop-bot upgrade 1.0.10` |

服务开机自动启动（systemd 服务 `octop-bot`），程序以 Docker 容器运行，配置在 `/opt/octop-bot/compose.yaml`。

## 6. 数据与备份

- 全部数据（数据库、模型配置、Bot 工作区、附件）都在 `/opt/octop-bot/data`。
- 定期执行 `sudo octop-bot backup`，并把备份文件下载或上传到对象存储。也可以给系统盘做快照。
- 迁移到新服务器：在新实例上停止服务（`sudo systemctl stop octop-bot`），把备份解压到 `/opt/octop-bot`，再启动（`sudo systemctl start octop-bot`）。

## 7. 安全建议

- 安全组只开放需要的端口；SSH 只允许自己的 IP。
- 绑定域名后配置 HTTPS：可在服务器上安装 Nginx 并申请 SSL 证书，把 443 反向代理到 `127.0.0.1:80`，再在安全组中关闭 80。语音通话等浏览器功能需要 HTTPS。
- 修改端口：编辑 `/opt/octop-bot/image.env` 中的 `OCTOP_BOT_PORT`，执行 `sudo systemctl restart octop-bot`，并在安全组放通新端口。

## 8. 常见问题

**打不开网页？** 确认安全组放通了 TCP 80，执行 `sudo octop-bot info` 看服务是否显示「运行中」。首次开机需要 1–2 分钟。

**提示「认证失败」？** 绑定密码输入有误。用 `sudo octop-bot password` 再查看一次。

**提示只能用主人账号登录？** 这台服务器已绑定其他灵策账号。如需重新绑定，请先备份，然后执行 `sudo systemctl stop octop-bot`，删除 `/opt/octop-bot/data` 下的全部内容和 `/opt/octop-bot/.env`，再执行 `sudo systemctl start octop-bot`，会生成新的绑定密码。此操作会清空所有数据。

**对话提示无法开始？** 还没有选择模型。在「账号与模型」中选择灵策云端模型或添加自己的 API Key。

## 9. 技术支持

- 服务时间：工作日 9:00–18:00
- 电话：13798560513
- 客服 QQ：785976928
- 邮箱：alison@lynxce.cn
- 开源地址：github.com/alison-xx/octop-bot
