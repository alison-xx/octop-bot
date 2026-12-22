# Octop Bot 企业版设计（定稿，2026-12-08）

状态：**定稿**。§15 的 7 个问题用户 2026-12-08 回复「全按建议定」。代码基线是 origin/main `2c7f1100`（迁移到 035）。灵策侧依据是 `~/Desktop/lynxce/ai-employee-node` main。

## 0. 结论先说

1. **企业 = 一个专属 Octop 实例。** 灵策云上给每家企业开一个专属实例（`<企业>.ent.lynxce.cn`），私有化客户把同一套代码装在自己机房。两种形态只是部署位置不同，功能代码只有一份。现有的 bot.lynxce.cn 多租户云继续服务个人用户，不往里面塞企业。
2. **成员、部门、席位、钱包、成员额度、发票全部复用灵策的企业组织**（`Organization` / `OrganizationMember` / `OrganizationDepartment` / `Wallet` / `periodQuotaUnits`）。Octop 不再造一套组织和计费，只做企业**资源**的集中配置：模型、专家与 Bot、知识库、技能与连接器、电脑与本机执行、策略、审计。
3. **管理员下发资源有三档：可用 / 默认 / 必选。** 现在 Octop 的分组授权（`resource_group_grant`）只能「收窄」谁看得见，企业版加上「推送」：默认就装好，必选的员工删不掉。下发对象可以是全企业、部门（含子部门）、分组、角色或个人。
4. **员工客户端零配置。** 员工在桌面、手机或网页上用灵策账号（或企业 SSO）登录，客户端自动发现所属企业实例并切过去：模型、Bot、知识库已经在那里，不用填 Key，不用选模型。
5. **分五期。** E0 打地基，E1 做最小可用版「集中配置，员工直接用」（灵策云专属实例），E2 做策略与安全，E3 做私有化与目录同步，E4 做合规增强。E1 大约需要灵策侧 4 项改动，见 §11。

## 1. 目标、非目标和角色

### 1.1 目标
- 企业管理员在一个后台里统一配置：员工能用哪些模型、默认用哪个；企业专家与 Bot（人设、技能、知识库、连接器配好）；知识库和谁能看、谁能改；连接器用企业凭据；员工能不能在本机执行、能不能用云电脑；每人每月额度。
- 员工打开客户端就能用，看到的是企业配好的 Bot 和模型，不需要懂 Provider、API Key、MCP。
- 用量、费用、审计能按成员、部门、Bot、模型拆开看。
- 同一套代码同时支撑「灵策云专属实例」和「私有化部署」。

### 1.2 非目标（本期不做）
- 不在 bot.lynxce.cn 多租户云里做企业隔离（理由见 §4.2）。
- 不自建成员和计费系统，也不在 Octop 里做发票、席位购买（灵策已有）。
- 不做跨企业协作（A 公司的 Bot 拉进 B 公司的群）。
- 不定价。价格、席位单价、套餐内容由老板定（`lynxce-release-rules`），本文只给结构。

### 1.3 角色

| 角色 | 是谁 | 能做什么 |
|---|---|---|
| 企业所有者 | 买企业版的人，灵策 `TenantRole=owner` | 一切，包括计费、转让所有者 |
| 企业管理员 | IT 或行政，灵策 `admin` | 成员、部门、资源下发、策略、审计 |
| 分管管理员 | 新增的委派角色 | 只管某一类资源：「模型管理员」「知识库管理员」「Bot 管理员」，可以限定到某个部门 |
| 部门负责人 | 部门上的负责人 | 看本部门用量，给本部门下发「可用」级别的资源（策略可关） |
| 成员 | 员工 | 用企业下发的东西；在策略允许的范围里自己建 Bot、建个人知识库 |

## 2. 现状盘点

### 2.1 Octop 已有（可直接复用）

| 能力 | 位置 | 企业版怎么用 |
|---|---|---|
| 管理员 / 普通用户 + 角色模板 | `infra/users/identity.py`，`user_role`（018），`api/routers/users.py` | 映射灵策 owner/admin/member；分管管理员做成角色模板 |
| ~60 个权限键 | `infra/users/permissions.py`，`require_permission()` | 新增 `org.*` 权限键（§10.3） |
| 用户分组 + 8 类资源的分组可见性 | `user_group` / `resource_group_grant`（023），`infra/users/groups.py` | 下发模型从这里扩展（§6） |
| 每人策略：Token 配额、Bot 上限、后端类型 | `user_policies`（014），`infra/users/resource_policy.py` | 并入企业策略引擎 |
| SSO：飞书、企业微信、钉钉、OIDC、LDAP | `infra/auth/sso/providers/`，`infra/auth/ldap/` | 私有化登录；目录同步是缺口 |
| 灵策登录、每人一把灵策 Key | `infra/cloud/bot_cloud/accounts.py`，`infra/agents/providers/lynxce.py` | 企业成员的模型调用天然记到企业钱包（§7.7） |
| 实例级模型供应商 + 模型白名单 | `providers` 表，`/api/providers/resolved` 经 `GroupAccess` 过滤；每回合、故障切换都检查 | 实例 = 企业，所以这张表天然就是「企业模型目录」 |
| 专家目录、已发布专家、Bot 市场 70 个模板 | `infra/agents/experts/`，`published_experts`，`infra/agents/bot_market/` | 企业专家库；缺「受众」和「版本升级」 |
| 共享 Bot（一个真实 Agent，多人各自私聊） | `agents.is_shared` + `RESOURCE_EXPERT` 授权，`api/common/agent.py` | 企业共享 Bot（HR 助手、IT 助手） |
| 知识库：属主、共享、分组、默认打开 | `knowledge_bases`，`infra/knowledge/service.py` | 缺「编辑者」和按部门授权 |
| 连接器：多实例、共享、`off_for_agents`、只读 | `connectors`，`infra/connectors/service.py`、`tool_policy.py` | 企业凭据的连接器下发给员工 |
| 审计日志、用量日志 | `audit_log`、`usage_log`（035 保留历史） | 加部门维度和企业视图 |
| 个人 API Token | `api_tokens`（032） | 企业集成用服务 Token（E2） |
| Bot 客户端设置中心 | `dashboard/src/pages/OctopBot/settings/` | 新增「企业管理」分区 |
| 桌面「切换服务器」 | `desktop/src/main/windows/app-menu.ts` | 企业实例发现后自动切换 |

### 2.2 灵策已有（可直接复用）

| 能力 | 位置 | 企业版怎么用 |
|---|---|---|
| 企业组织、成员、角色 owner/admin/member | `Organization`、`OrganizationMember`（`schema.prisma`） | Octop 企业的身份来源 |
| 部门树、岗位 | `OrganizationDepartment`、`OrganizationPosition`，`/api/user/enterprise/departments` | 下发对象「部门（含子部门）」 |
| 17 项企业权限矩阵 | `RolePermission`，`role-permission.ts`，`checkCapability()` | 成员、计费类权限留在灵策；资源类在 Octop |
| 邀请（手机号）、席位上限、换企业 | `EnterpriseInvite`，`moveUserToOrganization()` | 成员加入流程直接用 |
| 企业钱包 + 成员月度额度（超额 402） | `Wallet`，`member-quota.ts`，`periodQuotaUnits` | 员工每人额度；Octop 云电脑预扣已计入 |
| 用量账本按成员、群、产品 | `UsageLedger`（`product=octop_bot`），`member-usage`、`department-usage` | 企业用量报表的计费口径 |
| 企业预算告警 75/90/100% | `settings.usageBudget` | 直接用（只告警不拦截） |
| OIDC 中心，`scope=org` 带 `org_id/org_role` | `site-sso-oidc.ts`，`CenterApp`（带 `billingOrganizationId`、白名单） | **每个企业实例注册为一个 CenterApp** |
| 企业集成 Key 策略：模型白名单、IP、限速、日/月额度 | `enterprise-api-gateway.ts` | 企业对外集成（E2） |
| 企业微信第三方应用：装应用即建企业，首次登录即入企 | `wecom-suite*.ts` | 企业微信客户的开通入口（E3） |
| 企业空间管理界面（成员、部门、席位、余额、分配积分、发票） | `apps/agent-web/src/pages/settings/` | E1 直接跳转过去，不重做 |

### 2.3 两边都没有（要新做）

1. Octop 没有「部门」，分组是平的，也不和目录同步。
2. Octop 只能「收窄」资源可见性，不能「推送」（默认装好、必选）。
3. 已发布专家没有受众控制（所有登录用户都看得到），也没有版本升级。
4. 知识库没有编辑者角色，不能按部门授权。
5. 没有统一的企业策略（本机执行上限、个人 Bot 是否允许、连接器白名单……）。
6. 灵策 `ProductSubscription`（Octop 的会员）没有席位、没有企业受众，Octop 企业版在灵策里还买不了。
7. 灵策一个用户只能在一个企业；加入企业后他名下**所有** API Key 都改记到企业钱包（`moveUserToOrganization` 会改 `ApiKey.organizationId`），包括他在 bot.lynxce.cn 个人云上的 Key（§7.7 处理）。
8. 灵策没有目录同步（企业微信通讯录、飞书、钉钉、SCIM），也没有 SAML。

## 3. 对标

**Grok Bot 团队与企业版**（docs.grok.com/grok-bot/teams-and-enterprises，底层是 Cursor 的团队体系）：
- 企业版由管理员开通，再按「全员 / 指定分组」授权；SAML SSO 可强制，SCIM 仅企业版。
- 管理员设置的是**上限**：本机执行「总是允许 / 每次询问 / 永不允许」，成员只能更严不能更松。网络策略、团队密钥（只写不读，只注入脚本环境变量）、批量回收电脑。
- 团队 Bot：某个成员拥有，共享给全员、个人或分组，每个人的对话互相私有，可以自动加到成员侧边栏；管理员能删任何 Bot，但打不开没共享的 Bot。
- 审计日志、动作记录（只记元数据，90 天）、空闲 Bot / 电脑 / 旧消息的自动删除（30–365 天，默认关）。
- 它**没有**按成员的花费上限和积分池；模型对管理员不可选。

**我们要比它多做的三件事**：管理员能选模型和设默认模型；按成员、按部门的额度（灵策现成）；企业知识库和专家库集中下发。这三件正是用户点名要的。

**灵策智算自己的企业空间**已经覆盖成员、部门、钱包、额度、知识库分享、AI 员工。Octop 企业版和它的关系是：**组织和钱在灵策，Bot 运行和 Bot 资源在 Octop**，两边用 OIDC 和服务接口串起来，管理界面能跳转就跳转。

## 4. 核心架构

### 4.1 三种形态，一套代码

```
                    ┌──────────────── 灵策智算（组织 · 成员 · 部门 · 钱包 · 额度 · 发票 · OIDC） ───────────────┐
                    │                                                                                                  │
   个人用户 ───► bot.lynxce.cn（多租户，现状不变）                                                                       │
                                                                                                                         │
   企业 A 员工 ──► a.ent.lynxce.cn ── 专属 Octop 实例（edition=enterprise，灵策云托管，独立 PG 库、独立 OSS 前缀） ◄──── OIDC scope=org
   企业 B 员工 ──► b.ent.lynxce.cn ── 专属 Octop 实例                                                                     │ 计费到企业钱包
                                                                                                                         │
   私有化企业 C ──► octop.c-corp.com ── 客户机房的 Octop 实例（edition=enterprise，目录 = LDAP/企微/飞书/钉钉，可离线）  ──┘ （可选：连灵策模型）
```

| | 灵策云专属实例 | 私有化部署 |
|---|---|---|
| 谁运维 | 我们（octop-bot-production 编排） | 客户 IT（安装包 / Docker / 飞牛 NAS） |
| 身份来源 | 灵策组织（OIDC），可叠加企业微信、飞书、钉钉 | LDAP / 企微 / 飞书 / 钉钉 / OIDC（Octop 已有） |
| 部门来源 | 灵策部门树（同步） | 目录同步（E3 新做） |
| 模型 | 灵策模型（扣企业钱包）+ 企业自带 Key | 企业自带 Key、内网模型；可选灵策 |
| 计费 | 灵策企业钱包、席位、成员额度 | 授权（按席位的许可证），模型费用客户自付 |
| 电脑 | 云电脑（CVM/AGS，按分钟扣企业钱包）+ 员工本机 | 员工本机 + 客户自己的服务器或沙箱 |

### 4.2 为什么不在 bot.lynxce.cn 多租户云里做企业

| | 方案 A：多租户云加 `org_id` | 方案 B：每家企业一个专属实例（推荐） |
|---|---|---|
| 改动面 | providers、user_group、角色、知识库、连接器、技能、专家、审计……每张表都要加企业维度，每个查询都要带企业过滤 | 上游 Octop 本来就是「一个实例 = 一个组织、多用户、有管理员」，大部分管理能力现成 |
| 安全 | 漏一个过滤就是跨企业泄漏（安全岗 11-25 审计里租户隔离是 P0 类） | 进程、数据库、对象存储前缀天然隔离 |
| 和私有化 | 两套代码路径 | 同一套，私有化只是换个部署位置 |
| 成本 | 低，适合三五个人的小团队 | 每实例约 1–3 GB 内存；需要开通和升级的自动化 |
| 灵策对接 | 要在一个 OIDC 客户端里区分企业 | 每个实例一个 `CenterApp`，`billingOrganizationId` 和白名单现成 |

结论：企业版走 B。成本问题这样处理：实例按企业规模分档（小企业共享节点、低内存配置、空闲时缩容到零，首个请求冷启动），这是运维问题，不是架构问题。三五人的「团队」需求如果出现，先用 B 的最小规格；真的量大再评估 A。

### 4.3 新版本形态 `edition=enterprise`

现在 `GET /api/octop-bot/server-info` 返回 `cloud / desktop / web / server`。新增 `enterprise`：
- 由环境变量 `OCTOP_BOT_ENTERPRISE=1` 打开，可与 `OCTOP_BOT_WEB=1` 同时开（企业实例同时服务网页客户端）。
- 和 `cloud` 的关键区别：`cloud` 把非管理员当作**互不信任的租户**，一律禁用文件系统、自定义 MCP、终端等（`api/common/bot_cloud.py` 的 `no_cloud_tenant`）；`enterprise` 下成员是同一家企业的员工，这些能力**交给企业策略决定**（§7.6），默认值仍然保守。
- 实现上把 `is_cloud_tenant()` 的三处副本（`api/common/bot_cloud.py`、`manager.py` `_cloud_tenant`、`infra/agents/bot_limits.py`）收成一个 `infra` 函数，再让它在 enterprise 下读策略，而不是写死。

### 4.4 员工本机和企业实例的关系

账号设计（`docs/octop-bot-accounts.md`）定的是「桌面 = 本机 Octop + 可选的灵策同步」。企业版沿用它的边界，但**企业 Bot 在企业实例上跑**：

- 员工桌面登录企业后，桌面窗口连的是企业实例（和现在「切换服务器」一样的远程模式），模型 Key、知识库、企业连接器凭据都只在企业实例上，**从不下发到员工电脑**。
- 员工电脑以「本机执行节点」身份连到企业实例：Bot 需要操作本机文件和应用时，经桌面转发到本机执行，受企业策略的「本机执行上限」约束。这复用 `docs/octop-bot-task-execution.md` 的本机连接设计。
- 员工本机的 🔒 个人 Bot 是否允许、能不能用企业模型，由策略「个人空间」决定（§15 Q4）。

## 5. 身份与组织

### 5.1 目录提供方（Directory Provider）

在 `infra/enterprise/directory/` 定义一个接口，提供：拉取部门树、拉取成员（含所属部门、角色、状态）、增量变更（webhook 或轮询）。实现：

| 实现 | 用于 | 期 |
|---|---|---|
| `lynxce` | 灵策云专属实例：读灵策组织、成员、部门；灵策推送成员变更 webhook | E1 |
| `manual` | 私有化不接目录时，在后台手工建部门、手工加人 | E1（私有化可用时） |
| `wecom` / `feishu` / `dingtalk` | 通讯录同步：部门、成员、离职 | E3 |
| `ldap` | 组 → 部门或分组映射（现在 LDAP 只映射 admin/user 两档） | E3 |
| `scim` | 标准 SCIM 2.0 接收端 | E4 |

一个实例只有一个**主目录**（成员和部门的真相来源），登录方式可以有多个。例如企业 A 的主目录是灵策，但员工也可以用企业微信扫码登录，只要企业微信身份绑定到同一个灵策成员。

### 5.2 角色映射

| 灵策 `TenantRole` | 灵策云专属实例上的 Octop 角色 | 私有化实例上的 Octop 角色 |
|---|---|---|
| owner | 内置角色模板「企业所有者」（`role` 不是 `admin`） | `admin` |
| admin | 内置角色模板「企业管理员」（`role` 不是 `admin`） | `admin` |
| member | `user`（或管理员指定的角色模板） | `user` |

**灵策云上，企业管理员不能是 Octop 的 `admin`。** Octop 的 `admin` 会绕过所有检查，包括 `no_cloud_tenant` 挡住的宿主机文件、终端、浏览器和自定义 MCP。专属实例跑在我们的服务器上，这些能力只属于运维账号（开通实例时建的运营者账号）。所以灵策云上的企业所有者和管理员是普通用户加一组 `org.*` 权限键和原有的管理类权限键（`users`、`providers`、`knowledge_settings`……），企业管理页一律用 `require_permission`，不用 `require_admin`。私有化部署时客户自己管机器，企业管理员可以就是 `admin`。

- 每次登录时从 OIDC `org_role` 声明刷新，灵策 webhook 推送时也刷新。灵策降级、移除立即生效（`session_version` 加 1，踢掉现有会话）。
- **分管管理员**不在灵策里，只在 Octop：用现有角色模板（`user_role`）做三个内置模板「模型管理员」「知识库管理员」「Bot 管理员」，权限键见 §10.3。可以加一个可选的「管理范围 = 某些部门」。
- 修一个现有问题：角色模板现在是**复制**到用户身上的，改模板不影响已分配的人（`users.py` `_resolve_role_template`）。企业版需要**引用**：用户记 `role_name`，生效权限 = 模板权限 ∪ 个人附加权限，改模板对所有人生效。

### 5.3 部门

- 新表 `org_departments`（树，`parent_id`），`users` 加 `department_id`（主部门）；兼职部门放 `org_department_members`。
- 灵策云：部门从灵策同步，**在 Octop 里只读**，修改跳转到灵策企业空间。私有化：从目录同步或手工维护。
- 下发对象「部门」默认包含子部门（和灵策 `collectDepartmentSubtreeIds` 一致）。
- 现有「分组」保留，用于跨部门的虚拟团队（项目组、试点小组）。

### 5.4 成员生命周期

| 事件 | 灵策侧 | Octop 实例侧 |
|---|---|---|
| 邀请 | 手机号邀请（现有）；E2 起加邀请链接和「申请加入，管理员审批」（`member.approve` 已有权限键，服务端补实现） | 无 |
| 首次登录 | 接受邀请，`primaryOrganizationId` 切到企业 | OIDC 登录即建号；按部门、分组、角色把「默认」「必选」资源装好（§6.3）；签发每人灵策 Key（记到企业钱包） |
| 换部门 | 部门变更 | 重新计算下发结果：新部门的必选资源装上；旧部门独有的资源标为「已失去权限」，对话保留只读 |
| 停用 / 离职 | 移除成员 | 立刻吊销会话和 API Token；员工的 Bot、对话、个人知识库**归企业**，进入「待交接」，管理员指定接收人或归档；本机执行节点断开 |
| 恢复 | 重新加入 | 从归档恢复（保留期内） |

离职交接是企业版的硬需求，现有 Octop 没有。实现在 `infra/enterprise/handover.py`，写审计。Bot 不改属主，而是给接收人复制一份（原因见 §13.11）。

## 6. 资源下发模型（企业版的核心）

### 6.1 三档

| 档位 | 员工看到什么 | 员工能做什么 | 例子 |
|---|---|---|---|
| **可用** | 在「企业库」里能找到 | 自己决定装不装、用不用 | 一批行业专家模板、可选的连接器 |
| **默认** | 首次登录（或新下发时）已经装好、已经选上 | 可以移除、可以换 | 默认模型、「行政助手」Bot、公司制度知识库 |
| **必选** | 已经装好，带「企业」标 | 不能移除、不能关；托管 Bot 的人设和技能不能改 | 合规审查技能、安全策略、「IT 服务台」共享 Bot |

另有一档**禁用**，用于收窄：比如全员禁用某个连接器，或者禁止某部门使用某个高价模型。禁用优先级最高。

### 6.2 统一的下发表

新表 `org_assignments`，取代并兼容现在的 `resource_group_grant`：

| 字段 | 说明 |
|---|---|
| `resource_type` | `model`、`expert`、`shared_bot`、`knowledge_base`、`skill_package`、`connector`、`plugin`、`policy_bundle` |
| `resource_key` | 资源的公开 id（模型是 `provider/model`） |
| `subject_type` | `org`（全企业）、`department`、`group`、`role`、`user` |
| `subject_id` | 对应 id；`org` 为空 |
| `mode` | `available`、`default`、`required`、`denied` |
| `include_children` | 部门是否含子部门，默认是 |
| `created_by`、`created_at` | 审计 |

**解析规则**（一个成员对一个资源的最终档位）：
1. 收集所有命中他的行（全企业、他所在的每个部门及其上级、他的分组、他的角色、他本人）。
2. 有 `denied` → 禁用。
3. 否则取最高档：`required` > `default` > `available`。
4. 一条都没有 → 资源自身的可见性（属主、管理员能看；企业资源默认对成员不可见）。

兼容：现有 `resource_group_grant` 的每一行迁移成 `subject_type=group, mode=available`，`GroupAccess` 的调用点改成走新的解析器 `infra/enterprise/assignments.py`，非企业实例上行为不变（没有 `org` 行时退化成现在的「分组收窄」）。

### 6.3 「装好」到底做了什么

| 资源 | 默认 / 必选时，系统替员工做的事 |
|---|---|
| 模型 | 进入员工的模型选择器；`default` 的那个成为他的默认模型 |
| 专家模板 | 为员工创建一个**托管 Bot**（他自己的实例，有自己的记忆和工作区），出现在侧边栏 |
| 共享 Bot | 出现在侧边栏，点开就是和它的私聊（现有 `is_shared` 机制） |
| 知识库 | 员工的 Bot 默认打开它（现在 `default_open` 只对属主生效，要扩展到被下发的人） |
| 技能包 | 装到员工所有 Bot（必选）或新建 Bot（默认） |
| 连接器 | 企业凭据的连接器实例对员工可用；`required` 时注入员工所有 Bot |

执行时机：首次登录、下发变更时（后台任务按受影响成员批量执行）、员工换部门时。全部幂等：用 `(assignment_id, user_id)` 记录「已为谁装过」，员工自己移除的「默认」资源不会被下次同步装回来（除非管理员点「重新推送」）。

## 7. 各模块设计

### 7.1 模型

**目标**：管理员决定员工能用哪些模型、默认用哪个；员工什么都不用配。

- **企业模型目录** = 实例的 `providers` 表（实例即企业，这张表本来就是管理员维护的全局表）。来源三种：
  1. **灵策模型**：预置的「灵策智算」供应商。调用时用**员工本人的灵策 Key**（`accounts.py` `ensure_model_key` 签发），灵策按成员把费用记到企业钱包并检查成员额度。这条链路现在就通，只是 Octop 里还没把企业成员和这条路径连起来。
  2. **企业自带 Key**：腾讯云、百炼、方舟、OpenAI 兼容端点，管理员配置，Key 只存实例。
  3. **内网模型**（私有化）：vLLM、Ollama、LM Studio 等 OpenAI 兼容地址。
- **白名单**：每个模型一条 `org_assignments`（`resource_type=model`），按部门、角色下发。现有的四个检查点（模型选择器、每回合模型检查、故障切换候选、斜杠命令）已经走 `GroupAccess`，换成新解析器即可。
- **默认模型与兜底链**：企业设默认模型（可按部门覆盖），再设兜底链（主模型失败时按顺序换），复用现有故障切换。
- **展示名**：管理员可以给模型起业务名，例如把 `deepseek-v4.1-flash` 显示成「快速」，把某个推理模型显示成「深度思考」，员工看到的是业务名和一句用途说明。
- **成本保护**：模型上可设「仅限某些部门」「单次对话上限」；高价模型默认只给 `available`。
- **约束**：灵策对 `X-Lynxce-App: octopbot` 的文本请求只路由到腾讯 TokenHub（`app-provider-scope.ts`）。企业可选的灵策模型只能在这个范围里，企业白名单是它的子集。
- **个人 Key**（`own_keys.py`）：企业版里由策略决定是否允许，默认关闭，避免企业数据走到员工私人账号。

### 7.2 专家与 Bot

两种企业 Bot，用途不同，都要：

| | 企业模板（托管 Bot） | 企业共享 Bot |
|---|---|---|
| 是什么 | 管理员定义的专家，每个员工各有一个实例 | 一个真实 Bot，全员（或部分人）共用 |
| 记忆、工作区 | 每人独立 | 一份；每个人的对话互相私有 |
| 适合 | 个人助理类：销售助理、写作助手、代码助手 | 服务台类：HR 问答、IT 服务台、制度查询 |
| 现有基础 | `published_experts` + 从专家建 Agent | `agents.is_shared` + `RESOURCE_EXPERT` |
| 缺口 | 受众控制、版本与升级、锁定字段 | 下发到侧边栏、管理员代管、按部门共享 |

**企业专家库**：
- 来源：Bot 市场 70 个模板（一键导入成企业专家，再改）、内置专家、管理员从自己的 Bot「发布到企业」、从灵策 AI 员工模板导入（E4）。
- 专家的内容：人设与系统提示、形象、默认模型、技能包、知识库、连接器、例行任务（cron）、开场白和示例问题。
- **版本**：每次发布生成一个版本号（`published_experts` 加 `version`、`changelog`；快照仍存 `control_files`）。托管 Bot 记住自己基于哪个版本。
- **锁定字段**：管理员发布时勾选哪些字段锁定（默认锁人设、系统提示、技能、知识库，不锁头像昵称）。员工改不了锁定字段；未锁定字段员工改了以后，升级时保留员工的版本。
- **升级**：新版本发布后，管理员选「立即推送」或「员工下次打开时提示」。推送只改托管 Bot 的锁定字段和新增资源，不动员工的记忆、对话和工作区文件。
- **受众**：`published_experts` 的 `list_all()` 换成按 `org_assignments` 过滤（这也顺手修掉「已发布专家对所有登录用户可见」的现状）。

**企业共享 Bot**：
- 管理员（或有 `org.bots` 权限的人）创建，属主是「企业」而不是某个员工（离职不受影响）。实现：属主记在一个系统用户 `__org__` 名下，管理员都能代管。
- 下发成 `default` 或 `required` 后自动出现在员工侧边栏。
- 管理员能看它的配置和用量，**看不到员工和它的私聊内容**，除非开了审计留存策略（§7.8）并且员工被告知。

**员工自建 Bot**：策略「允许自建 Bot」开时，员工照常建 Bot，模型、技能、知识库只能从企业下发给他的范围里选；Bot 数受 `max_agents` 限制。

### 7.3 知识库

现状：Octop 的知识库有属主、共享、分组过滤、默认打开，引擎是 pgvector；写权限只有属主和管理员。

企业版补四件事：
1. **三层归属**：个人知识库（员工自己的）、部门知识库、企业知识库。部门和企业知识库的属主是企业（同共享 Bot 的 `__org__`），管理员指定维护人。
2. **授权表** `knowledge_base_acl(kb_id, subject_type, subject_id, permission)`，`permission` = `read`（能检索、能引用）/ `edit`（能上传、改目录）/ `manage`（能改授权）。`subject_type` 同 §6.2，部门含子部门。这和灵策 `KnowledgeBaseShare` 的模型一致，方便以后互通。
3. **只能引用**：知识库上加 `member_file_access` = `download` / `cite_only`。`cite_only` 时员工和 Bot 只能拿到检索片段和出处，原文件不能下载、不能整篇读给员工（对应灵策同名字段）。
4. **下发**：知识库可以作为 `default` / `required` 下发，含义是「员工的 Bot 默认打开它」。现在 `default_open` 只对属主生效，要扩展到被下发的人。

其他：
- 嵌入、OCR、重排序的设置已经是实例全局设置（`infra/knowledge/gate.py`），企业实例上就是企业设置，不用改。
- 知识库更新通知：维护人更新文档后，可选「通知使用者」。
- **灵策知识库互通**（E4，可选）：已经在灵策企业空间建了知识库的企业，可以把它挂成 Octop 的外部知识源（只读检索）。不做双向同步。

### 7.4 技能、连接器、插件

- **技能包**：企业技能库 = `skill_packages` 里属主为企业的包，按 `org_assignments` 下发。`required` 的技能（例如「合规检查」「公司文风」）注入员工所有 Bot，员工不能卸。
- **连接器**：管理员用企业凭据建连接器实例（例如公司的飞书应用、企业邮箱、CRM、内部 API 的 MCP），下发给员工后员工的 Bot 可以调用，但**看不到凭据**；现有 `read_only`、`off_for_agents` 继续用。
- **员工自己连的连接器**（个人 OAuth）：策略控制白名单（允许哪些连接器、是否允许自定义 MCP）。
- **团队密钥**（E2）：企业级环境变量，只写不读，只注入技能脚本环境，不进模型上下文（对标 Grok Team Secrets；现有「secrets = 全局环境变量」需要加企业作用域和只写属性）。

### 7.5 电脑与本机执行

| 策略 | 取值 | 默认 |
|---|---|---|
| 本机执行上限 | 永不允许 / 每次询问 / 总是允许（员工只能更严） | 每次询问 |
| 本机授权目录 | 允许员工授权的目录范围（例如只允许 `~/Documents/工作`） | 不限，员工自己授权 |
| 本机应用控制 | 允许 / 禁止 Bot 操作本机应用 | 允许，每次询问 |
| 云电脑 | 允许 / 禁止；规格上限；同时运行数；空闲自动暂停时间 | 允许标准规格，1 台 |
| 云电脑网络 | 不限 / 黑名单 / 白名单 | 不限 |
| 回收 | 管理员批量暂停、删除员工的云电脑 | — |

云电脑费用按分钟记到企业钱包，计入成员额度（灵策已把 Octop 云电脑预扣计入成员额度，`member-quota.ts`）。

### 7.6 策略引擎

把散落的开关收成一个可继承的策略集：

- 新表 `org_policies(scope_type, scope_id, key, value_json, locked)`，`scope_type` = `org` / `department` / `group` / `role` / `user`。
- **解析**：从全企业往下覆盖（部门 → 分组 → 角色 → 个人）。对「上限」类策略（本机执行、额度、模型范围）只能往**更严**覆盖；`locked=true` 的值下级不能覆盖。
- 现有 `user_policies`（Token 配额、Bot 上限、后端类型）作为 `scope_type=user` 的一部分迁进来，旧接口保留。

第一批策略键：

| 类别 | 键 |
|---|---|
| 账号 | `auth.methods`（允许的登录方式）、`auth.require_sso`、`auth.mfa_required`、`session.max_days` |
| 个人空间 | `personal.bots_allowed`、`personal.own_keys_allowed`、`personal.local_bots_allowed`（桌面 🔒 Bot）、`personal.kb_allowed` |
| Bot | `bots.self_create`、`bots.max`、`bots.share_scope`（不允许 / 本部门 / 全企业） |
| 模型 | `models.default`、`models.fallback`、`models.max_tokens_per_turn` |
| 连接器 | `connectors.allowlist`、`connectors.custom_mcp`、`connectors.personal_oauth` |
| 执行 | `exec.local_ceiling`、`exec.local_dirs`、`exec.local_apps`、`computer.*` |
| 数据 | `data.export_allowed`、`data.thread_share_external`（对外分享链接）、`data.retention.*`、`data.watermark` |
| 额度 | `quota.monthly_credits`（写回灵策 `periodQuotaUnits`）、`quota.alert_at` |

### 7.7 用量、额度和计费

- **计费口径以灵策 `UsageLedger` 为准**。Octop 的 `usage_log` 做明细（哪个 Bot、哪个会话、哪个模型），给员工和管理员看分析；对账时按 `metadata.botId` 和 `userId` 关联（见 `lynxce-admin-usage-by-product` 的对账方法）。
- **成员额度**：后台「额度」页直接读写灵策成员额度（`PATCH enterprise/members/:userId/quota`），可以按部门批量设。员工客户端显示「本月企业额度：已用 / 总额」，即灵策的 `effectiveCreditsRemaining`。超额时灵策返回 402，Octop 显示「本月企业额度已用完，请联系管理员」，而不是「去充值」。
- **企业版的客户端里不出现充值、会员、加油包**；企业所有者和有 `billing.manage` 的人看到「企业账户」入口，跳到灵策企业空间的余额、席位、发票页面。
- **企业自带 Key 的模型**：灵策不计费，Octop 的 `usage_log` 照常记 Token，后台按模型显示「估算成本」（管理员填单价，可选）。
- **个人云账号冲突**（§2.3 第 7 条）：员工加入企业后，他在 bot.lynxce.cn 个人云上用灵策模型也会扣企业钱包。处理：灵策侧加「按产品范围改记」：`moveUserToOrganization` 只改 Octop 企业实例签发的 Key（`ApiKey.metadata.octopInstance`）和灵策本身的 Key，个人云的 Octop Key 停用，个人云提示「你已加入企业，请在企业空间使用」。这需要灵策改动（§11 L3）。

### 7.8 审计与数据

- **审计**：`audit_log` 加 `category`（`auth`、`admin`、`resource`、`bot_action`）和 `department_id`。后台审计页按人、部门、类别、时间筛选，可导出 CSV；E4 加 SIEM 推送（syslog / webhook）。
- **动作记录**（E2，默认关）：Bot 的工具调用元数据（工具名、目标、结果状态，不含参数原文和输出原文；命令中的密钥脱敏），保留 90 天。对标 Grok Action Recording。
- **对话内容**：默认管理员**看不到**员工对话。企业可开启「对话留存与审查」（合规场景），开启时员工客户端顶部常驻提示，这一项写入审计。
- **数据保留**：空闲 Bot、空闲云电脑、旧消息的自动清理（30–365 天，默认关），不可恢复，开启要二次确认。
- **水印**（E2）：网页和桌面的对话区加员工姓名水印（灵策已有 `watermarkEnabled` 开关但服务端未实现，两边一起做）。
- **数据归属**：企业空间里产生的一切归企业；员工离职按 §5.4 交接。

## 8. 员工客户端体验

### 8.1 首次登录（灵策云专属实例）

1. 员工收到邀请短信或管理员发的链接（`https://<企业>.ent.lynxce.cn/join?code=…`，E2）。
2. 打开 Octop Bot 桌面或手机 App → 「登录」→ 灵策手机号验证码（现有流程）。
3. 登录成功后客户端调 `GET /api/octop-bot/enterprise/discover`（bot.lynxce.cn 提供，读灵策 `my-enterprise` 和实例注册表），发现他属于企业 A，实例地址是 `a.ent.lynxce.cn`。
4. 客户端显示「你已加入 A 公司，切换到企业空间」，一键切换（桌面复用「切换服务器」，手机复用自建服务器入口）。企业实例用 OIDC 静默登录（灵策会话已在），不用再输验证码。
5. 进来就是企业配好的样子：侧边栏有「IT 服务台」「行政助手」「销售助理（我的）」，模型选择器只有企业允许的几个，默认选好。
6. 首次引导换成企业版本：介绍企业下发的 Bot，告诉员工额度和隐私规则（管理员看得到什么、看不到什么）。

### 8.2 私有化

- 桌面安装包支持**预配置文件** `octop-enterprise.json`（IT 用 MDM 或安装参数下发）：实例地址、登录方式、是否锁定只能连这个实例、是否禁用个人模式。员工安装后打开就是企业登录页。
- 也可以手动输入企业地址或**企业码**（短码换地址，E3）。
- 登录走企业微信扫码、飞书、钉钉、LDAP 账号密码或 OIDC（现有）。
- 实现和部署手册：`docs/octop-bot-enterprise-onprem.md`（许可证、企业码、预配置文件、离线安装包）。

### 8.3 企业标识和边界

- 头像旁边、Bot 卡片上显示「企业」标；托管 Bot 的锁定字段旁显示「由管理员管理」。
- 账户菜单显示「A 公司 · 企业空间」，以及「本月额度 3,200 / 10,000」。
- 策略不允许的东西**不显示**，而不是显示了再报错；如果员工从别处触发（例如斜杠命令），提示「A 公司的管理员关闭了这个功能」。

### 8.4 遵守「Octop 模式和 Bot 模式分开」

- Bot 模式（Bot 桌面、Bot 网页、手机）：企业管理放在设置中心新分区「企业管理」，只对管理员和分管管理员显示。
- Octop 模式（经典 Agent 模式和原版控制台）：企业相关页面放在原有 `/admin/*` 下，不出现任何 Bot 入口。
- 两边调同一套 `/api/enterprise/*`。

## 9. 管理后台信息架构

设置中心 → **企业管理**（Bot 模式）：

| 页面 | 内容 | 来源 |
|---|---|---|
| 概览 | 席位已用、本月消耗、活跃成员、Top Bot、待处理事项（待交接、待审批加入、额度告警） | Octop + 灵策 |
| 成员与部门 | 部门树、成员列表、角色、分管管理员；灵策云上「邀请、移除、改部门」跳转到灵策企业空间（E1），E2 内嵌 | 灵策为主 |
| 模型 | 企业模型目录、展示名、白名单（按部门/角色）、默认模型和兜底链、企业自带 Key | Octop |
| 专家与 Bot | 企业专家库（从市场导入、发布、版本、锁定字段）、企业共享 Bot、下发规则 | Octop |
| 知识库 | 企业 / 部门知识库、维护人、授权、只能引用、下发 | Octop |
| 技能与连接器 | 企业技能、企业连接器（企业凭据）、员工连接器白名单、团队密钥 | Octop |
| 电脑与执行 | 本机执行上限、授权目录、云电脑规格和数量、网络策略、批量回收 | Octop |
| 策略 | 账号、个人空间、数据、保留期、水印；按部门覆盖 | Octop |
| 用量与额度 | 按成员 / 部门 / Bot / 模型的用量；成员额度批量设置；预算告警 | 灵策计费 + Octop 明细 |
| 审计 | 管理操作、登录、资源变更、Bot 动作记录；导出 | Octop |
| 企业账户 | 余额、席位、发票、套餐 → 跳转灵策企业空间 | 灵策 |

**下发规则**是每类资源详情页里的同一个组件：「谁能用」——选全企业 / 部门 / 分组 / 角色 / 个人，再选可用 / 默认 / 必选 / 禁用，底下实时显示「将影响 132 人」。复用并扩展现有 `dashboard/src/components/ResourceVisibilityFields/`。

还要一个**「以员工身份预览」**：管理员选一个员工，看他的客户端会是什么样（哪些 Bot、哪些模型、哪些策略），解释每一项来自哪条规则。下发规则一多，没有这个功能管理员会很难排查。

## 10. 数据模型与接口

### 10.1 迁移 036（SQLite + PG 各一份）

| 表 | 说明 |
|---|---|
| `org_settings` | 单行：企业名、灵策 `organization_id`、目录提供方、版本信息、许可证（私有化） |
| `org_departments` | `department_id`（公开 id）、`parent_id`、`name`、`external_id`（灵策/企微/飞书 id）、`order`、`manager_user_id` |
| `org_department_members` | 兼职部门 |
| `users` 加列 | `department_id`、`employment_status`（active/suspended/left）、`external_id` |
| `org_assignments` | §6.2 |
| `org_assignment_applied` | `(assignment_id, user_id, applied_at, removed_by_user)`，保证幂等、不重复装回 |
| `org_policies` | §7.6 |
| `knowledge_base_acl` | §7.3 |
| `knowledge_bases` 加列 | `scope`（personal/department/org）、`member_file_access` |
| `published_experts` 加列 | `version`、`changelog`、`locked_fields`、`scope` |
| `agents` 加列 | `managed_expert_id`、`managed_version`（托管 Bot） |
| `org_handovers` | 离职交接记录 |
| `audit_log` 加列 | `category`、`department_id` |
| `usage_log` 加列 | `department_id`（写入时快照，换部门后历史不变） |

按 AGENTS.md 规则：`org_departments` 是资源表，用整数 `id` + 字符串 `department_id`；`org_policies`、`org_assignments` 是配置表，不强求。`resource_group_grant` 迁移成 `org_assignments` 时保留原表一个版本，读新表，下个版本再删。

### 10.2 代码位置

| 路径 | 内容 |
|---|---|
| `infra/enterprise/`（新） | `directory/`（目录提供方）、`assignments.py`（下发解析与执行）、`policies.py`（策略解析）、`handover.py`、`managed_bots.py`（托管 Bot 版本升级）、`edition.py`（`is_enterprise()`，收拢 `is_cloud_tenant` 三处副本） |
| `infra/db/repos/` | `org_departments.py`、`org_assignments.py`、`org_policies.py`、`knowledge_acl.py` |
| `api/routers/enterprise/`（新） | `departments`、`assignments`、`policies`、`usage`、`audit`、`handover`、`preview`、`discover`（只在 bot.lynxce.cn 上开） |
| `dashboard/src/pages/OctopBot/settings/enterprise/`（新） | §9 各页面 |
| `octop-bot-production`（私有仓库） | 企业实例编排：开通、升级、缩容、删除 |

不改 octop-harness 等四个运行时库。托管 Bot 的锁定字段、知识库 ACL、策略检查都在 Octop 这一层，harness 只拿到最终配置。唯一可能要上游配合的是「团队密钥只注入脚本环境」，如果 harness 现有的环境变量注入不够用，再单独提。

### 10.3 新权限键

`org.overview`、`org.members`、`org.models`、`org.bots`、`org.knowledge`、`org.skills`、`org.connectors`、`org.computers`、`org.policies`、`org.usage`、`org.quota`、`org.audit`、`org.handover`。加进 `infra/users/permissions.py` 的 admin 类，中英文文案进 i18n。

### 10.4 主要接口

| 接口 | 说明 |
|---|---|
| `GET /api/enterprise/me` | 员工视角：所在企业、部门、角色、额度、生效策略（客户端据此隐藏功能） |
| `GET/PUT /api/enterprise/assignments?resource_type=&resource_key=` | 读写某资源的下发规则 |
| `POST /api/enterprise/assignments/preview` | 规则会影响谁 |
| `GET /api/enterprise/preview/{user_id}` | 以员工身份预览，带每项的来源规则 |
| `GET/PUT /api/enterprise/policies?scope_type=&scope_id=` | 策略 |
| `GET /api/enterprise/departments` | 部门树（灵策云只读） |
| `POST /api/enterprise/directory/sync` | 手动触发同步；灵策 webhook 打 `POST /api/enterprise/directory/webhook` |
| `GET /api/enterprise/usage?group_by=member|department|bot|model` | 用量 |
| `PUT /api/enterprise/quota` | 批量设成员额度（转发灵策） |
| `POST /api/enterprise/handovers` | 离职交接 |
| `POST /api/enterprise/experts/{id}/publish` | 发布新版本，选择推送方式 |
| `GET /api/octop-bot/enterprise/discover` | 仅 bot.lynxce.cn：根据灵策会话返回所属企业实例地址 |

所有路由带 `summary`、Pydantic 模型、`enterprise` 标签，按 AGENTS.md 检查 `/api/docs`。

## 11. 灵策侧改动

灵策是另一个团队的仓库，改动要走 Codex 评审和发版列车（`lynxce-release-rules`）。按优先级：

| 编号 | 改动 | 期 | 说明 |
|---|---|---|---|
| L1 | 企业实例注册为 `CenterApp` | E1 | 每个实例一个 OIDC 客户端，`billingOrganizationId` = 企业，`accessPolicy=allowlist` 只放企业成员。可能只需要后台操作和一个开通接口 |
| L2 | 成员变更 webhook | E1 | 成员加入、移除、改角色、改部门时推给实例（签名 + 重试）。没有它就只能登录时刷新加定时轮询 |
| L3 | Key 计费归属按产品范围 | E1 | §7.7：加入企业时不把个人云的 Octop Key 改记到企业 |
| L4 | Octop 企业套餐 | E1 | 二选一（§15 Q2）：灵策企业订阅直接包含 Octop Bot；或者 `ProductSubscription` 加 `audience`、`seats`。价格老板定 |
| L5 | 服务端实现 `member.approve`、`openInvite`、邀请链接 | E2 | 权限键已有，服务端未实现 |
| L6 | 企业预算可选「到额拦截」 | E2 | 现在只告警 |
| L7 | 水印、审计开关的服务端实现 | E2 | 字段已有 |
| L8 | 企微 / 飞书 / 钉钉通讯录同步 | E3 | 灵策和 Octop 私有化都要，可以共用一套实现思路，但代码各写各的 |

## 12. 安全

- **实例隔离**：独立数据库（或独立 PG 库 + 独立角色）、独立 OSS 前缀、独立 AGS/CVM 标签、独立 JWT 密钥。编排脚本要有「实例间零共享」检查。
- **凭据不下发**：企业 Key、连接器凭据、团队密钥只在实例上；员工桌面只拿会话。
- **最小权限**：分管管理员只看自己那类资源；部门负责人只看本部门用量。管理员看不到员工对话（除非开启留存并公示）。
- **策略在服务端生效**：客户端隐藏只是体验，所有策略在 API 和每回合检查（参考现在模型白名单的四个检查点）。
- **下发执行的边界**：后台任务批量给员工装资源时，以「企业」身份写入、以员工为属主，写审计；不能借此把一个员工的私人资源推给别人（下发对象只能是属主为企业的资源）。
- **离职**：吊销会话、API Token、本机执行节点；云电脑暂停；连接器的个人 OAuth 令牌删除。
- **安全评审**：E1 合并前做一次自审（参照 #207 的做法），重点是下发解析、知识库 ACL、`cite_only`、托管 Bot 锁定字段。

## 13. 分期

| 期 | 内容 | 验收 |
|---|---|---|
| **E0 地基**（约 1 周） | `edition=enterprise`（`server-info` 只加 `enterprise` 字段，`edition` 仍是 `cloud`，避免前端几十处 `edition === "cloud"` 判断失效）；`is_cloud_tenant` 三处收拢；迁移 036 只建 E0 用得上的 `org_assignments`（其余表随各自功能进后续迁移）；`org_assignments` 解析器替换 `GroupAccess`（行为不变）；角色模板改为引用；内置「企业所有者」「企业管理员」角色模板和 `org.*` 权限键；企业管理分区空壳 | 现有测试全绿；非企业实例行为不变（加回归测试） |
| **E1 最小可用：集中配置，员工直接用**（约 3–4 周） | 灵策目录提供方（登录刷新 + webhook）；部门；模型目录 + 白名单 + 默认模型；企业专家库（市场导入、发布、版本、锁定、托管 Bot、推送）；企业共享 Bot 下发到侧边栏；知识库 ACL + 下发 + 只能引用；用量按成员/部门/Bot；成员额度设置与显示；客户端企业发现与切换；以员工身份预览；一个企业实例的手工开通脚本 | 用一个测试企业（3 个部门、10 个成员）走完：管理员配置 → 员工手机和桌面登录即用 → 额度用完提示 → 换部门资源变化 → 离职交接 |
| **E2 策略与安全**（约 3 周） | 策略引擎全量；本机执行上限；云电脑策略；连接器白名单、企业连接器、团队密钥；审计分类与导出；动作记录；邀请链接与审批加入；水印；企业实例自动开通、升级、缩容 | 每条策略有服务端测试；安全自审通过 |
| **E3 私有化与目录同步**（约 3–4 周） | 私有化安装包和 Docker 版的企业模式；许可证（按席位）；企微 / 飞书 / 钉钉通讯录同步；LDAP 组映射到部门；企业码；桌面预配置文件与静默安装 | 在一台内网机器上无外网完成部署和使用（内网模型） |
| **E4 合规增强** | SAML、SCIM、SIEM 推送、数据保留自动清理、对话留存与审查、灵策知识库互通、数据驻留说明 | 按客户需求排 |

E1 的工作量估计基于现有基础较多（模型白名单、共享 Bot、发布专家、知识库、角色、分组都在），主要新增是下发引擎、托管 Bot 版本和客户端发现。

### 13.1 E1a 目录与成员（实现说明）

- 灵策云专属实例同时开 `OCTOP_BOT_CLOUD=1`、`OCTOP_BOT_ENTERPRISE=1`，并用 `OCTOP_BOT_ENTERPRISE_ORG_ID` 指定它服务的灵策企业 id。没配这个 id 时，所有灵策账号都登录不进来（失败即关闭）。
- 目录用成员自己的灵策会话读取：`/api/user/my-enterprise` 拿企业、本人角色、成员的部门和状态，`/api/user/enterprise/departments` 拿部门树。这两个接口所有成员都能读，所以 E1a 不需要灵策侧改动；L2 webhook 到位前，目录在成员登录时和「从灵策同步」时刷新。
- 登录准入：只有配置的企业里状态为在职的成员能进；其他账号会被停用（原因 `enterprise_left`），重新入职后下次登录自动恢复。
- 角色映射：owner → 「企业所有者」，admin → 「企业管理员」，member → `user`（成员原本是管理员模板时降回 `user`，其余自定义模板保留）。角色变化会签发新会话。运营者的 `admin` 账号从不被目录改动。
- 部门（迁移 037）：`org_departments` 存部门树，`path` 是从根到本部门的 id 链；`users` 加 `department_id`、`employment_status`。部门下发默认含子部门，Python 和 SQL 两条判断路径一致。
- 部门在灵策里被删掉后，指向它的规则保留：它不再匹配任何人，所以原来收窄的资源继续收窄，不会因为「没有规则」变成全员可见。管理员在规则编辑器里自己删掉这条。同一个灵策部门始终沿用本地已经存的 id，两位成员同时首次登录也不会生成两份；部门成环时，环里的部门都按根处理。
- 已离职成员重新登录：账号只在目录确认他重新在职后才恢复；读目录失败时账号保持停用。
- 属主在资源上用「用户组」选择器保存时，只改自己选的那些可用分组；企业控制台写的规则（带 `created_by`）和禁用、默认、必选规则都不动，选「所有人」也一样。
- 账号管理边界：持有 `users` 权限不等于能管所有人。只有 admin 能改 admin 账号；只有 admin 或企业所有者能改企业所有者、或把别人设为企业所有者；按模板改角色时，模板里的权限编辑者自己也得有。

### 13.2 E1b 下发规则与企业模型（实现说明）

- 下发规则按资源整体编辑：`PUT /api/enterprise/assignments` 一次替换某个资源的全部规则，空列表表示重新对全员开放。改哪类资源要对应的 `org.*` 权限：模型 `org.models`，专家和共享 Bot `org.bots`，知识库 `org.knowledge`，技能包和插件 `org.skills`，连接器 `org.connectors`，存储 `org.computers`。
- 规则里点名的部门、分组、角色（模板 id 或内置 `user`）和成员必须存在，同一对象不能写两条，每个资源最多 200 条。
- `POST /api/enterprise/assignments/preview` 不保存，按在职、非运营者 admin 的成员数出「将影响 N 人」，并分成必选、默认、可用、未设规则、看不到五类。
- 企业默认模型：成员命中某个模型的 `required` 或 `default` 规则时，这个模型排在「成员自己选的模型」之后、全局兜底之前；同时命中多个时必选优先，再按规则先建的优先。成员不能用或模型当前不可用时跳过。
- `GET /api/providers/resolved` 在企业实例上给每个模型加 `enterprise_mode`（`default`、`required` 或 `null`），客户端的模型选择器用它标「企业默认」。
- 设置 → 企业里按权限分「成员与部门」「模型」两个标签；模型页每个模型一行，「谁能用」打开规则编辑器。编辑器是通用组件，E1c 的专家、知识库沿用。

### 13.3 E1c 企业 Bot 库与托管 Bot（实现说明）

- 迁移 040：`published_experts` 加 `version`（每次重新发布加一）和 `locked_fields`；新表 `org_installs` 记录「哪位成员的哪个 Bot 是从哪个模板、哪个版本装的」，成员删掉后保留一行（`removed`），用来区分「默认」和「必选」。
- 企业实例上已发布的 Bot 就是企业模板，资源类型 `expert_template`，按 `published_expert_id` 写规则，归 `org.bots` 管。规则决定谁在 Bot 库里看得到（列表、详情、安装都按规则过滤，看不到的返回 404）；有 `org.bots` 的人看得到全部。
- 「默认」和「必选」：成员登录后在后台自动装好；管理员点「立即推送」也会给缺的成员装。成员删掉「默认」Bot 后不再补发；「必选」会补回来，成员删除时返回 `ENTERPRISE_MANAGED_LOCKED`。
- 锁定内容 E1c 只有两项：人设（`SOUL.md`、`IDENTITY.md`、`AGENTS.md`、`TOOLS.md`、`HEARTBEAT.md`、`PROACTIVE.md` 和 `agents/*.md`，以及系统提示词和 MBTI）、技能（`skills/`、`.octop/skills/`、技能包选择和技能接口）。锁住的部分成员改不了，工作区写入、改名、删除、上传都会被拒；`USER.md`、成员自己的文件和名字等仍可改。模型走 E1b 的模型规则，知识库放 E1d。
- 推送：管理员重新发布模板后版本加一，「立即推送」把新版本里被锁定的那几部分写进还在旧版本的托管 Bot，没锁的部分不动。模板里删掉的技能目前不会从成员的 Bot 里删掉。
- 锁定只拦成员走的接口（工作区读写、压缩包导入、子 Agent 安装、技能、人设）。对话里 Bot 自己用文件工具改人设或技能，走的是 octop-harness 的工具，这一期没拦；下次推送会改回模板版本。要在工具层拦，需要 harness 提供按路径拒写的钩子，单独提。
- `/api/agents` 每行多出 `managed_by`（`enterprise` 或 `null`）、`managed_template_id`、`locked_fields`、`enterprise_mode`。
- 发布、重新发布、下架模板：运营者 admin 之外，企业实例上有 `org.bots` 的人也可以。下架后已装的 Bot 留给成员，变成普通 Bot，规则和安装记录一起清掉。
- 设置 → 企业多一个「Bot」标签：每个模板一行，显示版本、规则摘要、多少成员已是最新版，可以改「分发给谁」、勾选锁定内容、立即推送。

### 13.4 E1d 企业知识库（实现说明）

- 迁移 041：新表 `knowledge_base_acl(kb_id, subject_type, subject_id, permission)` 记录谁还能编辑（`edit`：上传、改名、整理目录、重建索引）或管理（`manage`：另外还能改知识库设置和头像）；`knowledge_bases` 加 `member_file_access`（`download` 默认 / `cite_only`）。
- 谁能看仍然走 E1b 的下发规则（资源类型 `knowledge_base`，归 `org.knowledge`），不另建一套。§7.3 设想的 ACL 里的 `read` 就是这些规则；ACL 表只放编辑和管理。部门授权一律含下级部门。
- 企业知识库就是共享的知识库，属主仍是建它的人，没有另设 `__org__` 账号；离职交接（E1g）时转给接手人。后台只列共享的知识库，私有的不归企业管（改授权、改文件权限都返回 404）。
- 删除知识库只有属主和 Octop admin 能做，`manage` 授权不行。
- 只能引用：不能编辑的读者打开原文件、预览全文、读文本、看分段列表都返回 `KNOWLEDGE_CITE_ONLY`（403）；对话里的 `search_knowledge` 只返回检索片段和出处，不受影响。能编辑的人不受限制。
- 下发：「默认」的知识库在员工没选知识库时自动打开（和属主自己的「默认打开」一样）；「必选」的每次对话都打开，员工手动选了别的也会加上。网页、IM、定时任务和团队对话都按这个规则选。`/api/knowledge-bases/default-open` 也带上这两类。
- `/api/knowledge-bases` 每行多出 `my_access`（`manage` / `edit` / `read`）和 `member_file_access`，知识库页面据此显示编辑、删除和下载按钮。
- 设置 → 企业多一个「知识库」标签：每个共享知识库一行，可以改「谁能看」（规则编辑器）、「谁能编辑」（同一个编辑器，权限列换成编辑 / 管理）、开关「只能引用」。改授权和文件权限写审计（`enterprise.knowledge.grants`、`enterprise.knowledge.file_access`）。

### 13.5 E2e 审计分类与导出（实现说明）

- 不新建表。迁移给 `audit_log` 加两列：`category`、`department_id`。旧记录按动作名回填类别，并按操作者回填当时的部门。记录版本已越过这次迁移的数据库，启动时也会补上这两列。
- 写入时，类别由 `infra/utils/audit_categories.py` 的 `category_for` 按动作名前缀推导，所以现有写入点都不用改。新动作取名时沿用「领域.动作」的写法即可，比如 `knowledge.upload`，会自动落进对应类别。迁移里的回填规则和 `category_for` 由测试保证一致。
- 类别共 12 个：登录 `auth`、成员 `members`、权限 `permissions`、资源下发 `resource`、模型 `models`、Bot `bots`、知识库 `knowledge`、连接器 `connectors`、安全 `security`、Bot 动作 `bot_action`、系统 `system`、其他 `other`。
- `department_id` 记录写入那一刻操作者的主部门。员工换部门后，历史记录仍留在原部门下。操作者可以是用户名，也可以是 API 令牌事件写的 `user:<id>`，两种都对应到同一个成员，按成员筛选时也一并列出。按部门筛选时包含其下所有子部门，判断方式是比对 `org_departments.path` 的前缀，LIKE 已转义。
- 接口（都需要 `org.audit` 权限，只在企业实例上开放）：
  - `GET /api/enterprise/audit`：可按类别（可多选）、成员、部门、时间筛选，按写入顺序（id）从新到旧排列，用 `before_id` 翻页，服务器时钟回拨也不会漏行。
  - `GET /api/enterprise/audit/export?format=csv|json`：筛选条件与上一个接口相同，单次最多导出 50,000 行。CSV 带 BOM；以 `= + - @` 开头的单元格会加单引号，防止表格软件把内容当公式执行。
  - 导出操作本身记一条 `audit.export`，类别为 `security`。
- 设置 → 企业里新增「审计」标签。

### 13.6 E2f 动作记录（实现说明）

- 默认关闭。持有 `org.policies` 的管理员在「企业 → 审计」页顶部打开（`PATCH /api/enterprise/settings`），开关的修改和这条 `enterprise.settings.update` 审计都在 `infra/enterprise/settings.py` 里一起完成，任何入口都绕不过审计。只有 `org.policies`、没有 `org.audit` 的成员进这个页面，只能看到开关，看不到日志。开关只通过 `infra/enterprise/action_recording.py` 的 `action_recording_enabled` 读取；策略引擎（E2a）上线后，由那一处改为读 `data.action_recording`。
- 记录点在 `AgentManager.stream` 和 `resume_hitl`。网页聊天、IM、定时任务、团队对话都经过 `stream`，审批后继续执行的工具调用走 `resume_hitl`。外部 ACP runner 的回合不经过这两处，目前不记录。 审批暂停时，回合会把还没拿到结果的调用按 Bot 和对话暂存在本进程内（最多 256 个对话），恢复后的回合接着记录，耗时从恢复时算起；对话里来了新消息就丢弃暂存。
- 每次工具调用写一行 `audit_log`：类别 `bot_action`，动作 `bot.tool`，操作者是发起这一回合的成员，`target` 是工具名。payload 只有 Bot、会话 id、工具名、一个目标、成功或失败、耗时。
- 目标只取三种：文件路径、URL 的域名、命令的程序名。不存参数原文、输出和对话内容。已知前缀的密钥（如 `sk-` 开头的）、`token=` 一类的键值对，以及字母数字混排的长串，都会被遮盖。
- 只记本回合流里发起过的调用，每个调用只记一次；harness 把整段历史工具结果再交回来时，历史调用不会被算进本回合。目标解析不出来（比如格式错误的 URL）就留空，记录逻辑出错也不会打断回合。一个回合结束时（包括被中途停止的回合）批量写入，在线程里执行，不阻塞事件循环。写入失败只打日志，不影响对话。
- 保留 90 天。写入时顺带清理，每个进程每 6 小时最多清理一次。

### 13.7 E2g 水印（实现说明）

- 默认关闭。在「企业 → 审计」页顶部和动作记录放在一起，改开关需要 `org.policies` 权限，每次改动都记入审计。开关只通过 `infra/enterprise/watermark.py` 的 `watermark_enabled` 读取，E2a 上线后由这一处改为读 `data.watermark`。
- `GET /api/enterprise/me` 末尾新增两个字段：`watermark` 和 `watermark_label`。`watermark_label` 的内容是「姓名 · 账号」；没有姓名时只显示账号。不显示手机号。
- 网页和桌面（同一套前端）在 Bot 窗口上铺一层不接收点击的水印：倾斜平铺的 SVG，标签和服务器时区的当前时间分两行居中，平铺块按文字宽度放大，长名字不会被截断；时间每分钟刷新，开关每 5 分钟以及窗口重新获得焦点时重新读取，深浅色主题各用一种透明度。
- 手机原生客户端还没接；接的时候读 `/me` 的这两个字段即可。
- 灵策自己的 `watermarkEnabled`（L7）只管灵策的客户端。Octop 实例不镜像这个值，因为它在灵策默认是开，镜像过来会让所有企业突然全开水印。

### 13.8 E2h 邀请链接与审批加入（实现说明）

- 只在私有化部署（本地目录、没有 `OCTOP_BOT_ENTERPRISE_ORG_ID`）上开放。灵策托管的企业由灵策管理成员，这些接口在托管实例上返回 404，设置页也不显示「邀请与审批」标签。灵策 L5（邀请码、加入申请、审批）上线后，托管实例改为用当事人自己的灵策会话转发，接口约定已和灵策侧对齐。
- 迁移 042 给 `user_invites` 加两列：`require_approval` 和 `department_id`。记录版本已越过这次迁移的数据库，启动时也会补上这两列。
- 管理员（`org.members`）在「企业 → 邀请与审批」生成链接 `<站点>/join?code=…`，可以选择是否需要审批、新成员加入哪个部门、有效期。链接指定的角色必须是创建者有权授予的（`may_manage_account`，非系统管理员不能给出系统管理员角色，也不能给出比自己更多的权限）。
- 用需要审批的链接注册，账号会先停用，状态记为 `employment_status = 'pending'`。注册接口返回 `{"status": "pending"}`，不给登录令牌，也不创建 Bot。待审批的账号不占席位。
- 管理员批准时，走 `UserManager.enable` 启用账号（席位已满会被拒绝，账号继续等待），把状态改为 active，然后创建第一个 Bot。拒绝时删除这个账号，用户名可以重新使用。两种操作分别记为 `user.join_approve` 和 `user.join_reject`，归入「成员」类别。
- 灵策目录同步只处理灵策 SSO 账号，不会启用本地正在等待审批的账号（有测试覆盖）。
- 接口：`GET/POST /api/enterprise/invites`、`POST /api/enterprise/invites/{id}/disable`、`GET /api/enterprise/join-requests`、`POST /api/enterprise/join-requests/{user_id}/approve|reject`。
- 网页版和桌面版都新增 `/join` 页，沿用原有的邀请注册页；遇到需要审批的链接，页面显示「申请已提交」，管理员通过后再登录。

### 13.9 E1e 企业发现（实现说明）

- `GET /api/octop-bot/enterprise/discover`（仅 bot.lynxce.cn，需开 `OCTOP_BOT_ENTERPRISE_OFFER`）在原有的企业身份字段之外，加 `instance_url` 和 `instance_status`，用来告诉成员他公司的专属实例在哪、现在能不能进。
- 实例地址来自编排脚本在主机上写的公开索引（不含任何凭据），云端 slot 通过 `OCTOP_BOT_ENTERPRISE_INSTANCES` 只读读取。格式：`{"version":1,"instances":[{"org_id","url","status"}]}`，按灵策企业 id 查找。索引文件改动后会重新读取，不用重启。
- `instance_status` 四种：`active` 可以登录；`sleeping` 首次访问约一分钟唤醒；`suspended` 企业空间已暂停；`preparing` 还没对成员开放。只接受 https 地址和这四种状态；没配索引、文件缺失或格式不对时两项都是 `null`。灵策企业 id 只在服务端用，不出现在响应里。
- 网页和桌面的「设置 → 企业」页在有实例时显示「进入企业空间」（`active`、`sleeping`）或原因说明（`suspended`、`preparing`）。手机端按同一组字段做切换。

### 13.10 E1e 用量、额度和以员工身份预览（实现说明）

- `GET /api/enterprise/usage?group_by=member|department|bot|model&window=…`（`org.usage`）：本实例 `usage_log` 的 token 用量，窗口别名和 `/api/usage` 一样，按服务器时区算。部门按成员现在所在的部门算；已删的 Bot 和成员沿用用量记录里的名字。
- `GET /api/enterprise/quota` 和 `PUT /api/enterprise/quota`（`org.quota`）：用管理员本人的灵策登录读灵策 `enterprise/member-usage`、写 `enterprise/members/:userId/quota`，所以只有在灵策企业空间里是所有者或管理员的人才能看和改。`PUT` 收 `{account_ids, monthly_credits}`，`monthly_credits: null` 表示共享企业积分，`0` 表示本月禁止使用。灵策拒绝的成员（所有者；管理员给其他管理员或给自己设）放在 `refused` 里返回，其余照常生效。每次设置写一条审计 `enterprise.quota.set`。
- 灵策代调白名单只多放了这一个 GET 和这一个 PATCH，PATCH 的请求体只能是 `{"periodQuotaUnits": 数字或 null}`。
- `GET /api/enterprise/me/quota`：成员自己的月额度，来自灵策 `/api/user/quota` 的 `effectiveCredits*`；没设个人额度（共享企业积分）时 `limited=false`。单独成一个接口，不放进 `/me`，免得灵策慢或出错拖住 `/me` 和水印。账户菜单在托管企业实例上显示「本月企业额度 已用 / 总额」。
- 超额：企业实例上，用灵策积分的对话遇到 402（成员额度用完或企业积分不足）时，错误码是 `ENTERPRISE_QUOTA_EXHAUSTED`，提示「本月企业额度已用完，请联系管理员。」，不再引导充值。
- `GET /api/enterprise/preview/{user_id}`（`org.members`）：列出这个成员看到的模型、企业 Bot 模板、有规则或授权的知识库，以及公司给 TA 设的默认模型。每项带 `source`：`rules`（附上命中的规则）、`open`（没设规则，所有人都有）、`not_named`（有规则但没有一条包含 TA）。不改任何东西；运营者的 `admin` 账号不是企业成员，返回 404。
- 后台「用量与额度」页（`org.usage` 或 `org.quota`）：上半部分按四个维度看用量，下半部分勾选成员批量设额度；私有化部署没有灵策，不显示额度部分。「成员与部门」页每个成员后面有「以员工身份预览」。
- 没有新迁移。

### 13.11 E1g 离职交接（实现说明）

- 后台「离职交接」标签（需要 `org.handover`）列出已离职（`employment_status = left`）、还没交接的成员，以及最近的交接记录。管理员为每人选一个在职成员做接收人，或者选「全部归档」。接口：`GET /api/enterprise/handovers`、`POST /api/enterprise/handovers`，只在企业实例上开放。
- **Bot 是复制，不是改属主。** Bot 的对话不只在对话记录里：记忆库存着原始对话，工作区 `.octop` 里有会话检查点，文件检查点、定时任务的运行输出、IM 会话也挂在 Bot 名下。直接改属主，接收人就能从记忆、文件浏览、终端读到离职员工的对话。所以接收人拿到的是一个新 Bot，只复制人设和配置（名字、说明、提示词、模型、技能包、知识库、连接器名）以及工作区里的人设文件、技能、子代理、头像和普通文件。不复制 `MEMORY.md`、`USER.md`、每日记忆、`inbound`/`outbound`/`uploads`/`media`/`generated` 和其他以点开头的目录（判定见 `handed_over()`）。重名时新 Bot 名字后加离职者的名字。
- 不复制的 Bot：员工自己的 Chief（接收人有自己的）、团队、企业下发的 Bot（接收人按规则自己会拿到）。
- 知识库改归接收人。定时任务复制到对应的新 Bot 上，原任务停用。IM 渠道全部断开。个人连接器连同授权令牌删除。企业连接器（E2d 的 `org_owned`）统一交给做交接的管理员维护：维护人要有 `org.connectors`，接收人不一定有；而且交接时就换走维护人，以后删除账号时才不会被连带删掉。管理员名下已有同名连接器时，交接在改动任何东西之前就返回 `ENTERPRISE_HANDOVER_CONNECTOR_NAME`，列出重名的连接器，改名后重试。会话和 API Token 全部吊销。
- 交接中途失败可以直接重试：已复制的 Bot 和定时任务记在设置里，不会再复制一份。
- 员工回来：目录同步（灵策或 LDAP）把状态改回在职并重新启用账号，`UserManager.enable` 当场取消这次交接的归档，90 天到了也不删。之后再离职会重新出现在「待交接」里，再交接一次；`org_handovers` 每次离职一行，同一个人最多一行未结束（没删也没取消）。已复制的记号按离职次数区分，第二次交接会重新复制。
- 离职员工的账号保持停用，原 Bot、对话、记忆都留在这个账号里，就是「归档」。每天的系统任务在交接 90 天后删除整个账号（`UserManager.remove`：Bot、工作区、对话、记忆、对话消息一起删），交接记录保留。如果员工在这之前重新入职（目录把状态改回 active），就不删，记录标为已取消。
- 交接记录在 `org_handovers`（迁移 043），每次离职一条，同一个人最多一条未结束；交接未结束时重复提交返回 409。
- 「对话留存与审查」打开时对话跟着转，这次没做：留存开关属于 E2a 策略引擎，开关上线后再补这个变体。

### 13.12 E2d 团队密钥（实现说明）

- 设置 → 企业 →「团队密钥」，需要 `org.connectors`。管理员写名称和值；`GET /api/enterprise/secrets` 只返回名称和更新时间，没有任何接口返回值。审计记 `security.team_secret.set` / `.delete`，目标是名称，不含值。
- 值用 Fernet（用途 `team_secret_fernet`）封存在 `secrets` 表的 `team_secret:<NAME>` 行，不加表、不加迁移。实例启动时（只在 `OCTOP_BOT_ENTERPRISE=1`）和每次改动后写进实例进程的环境变量，所以 Bot 在实例上跑的 `execute` 脚本能读到；模型上下文、聊天记录和任何响应里都没有。
- 名称限 2–64 位大写字母、数字、下划线。`OCTOP_*`、代理、`PATH`、加载器和语言区域这类会改变实例自身行为的名称拒绝；实例自己已经设置的名称（配置、`~/.octop/env`）也拒绝，团队密钥绝不覆盖实例环境。最多 100 个，单个值不超过 8 KB。
- 工具结果在最外层中间件 `TeamSecretRedactMiddleware` 里把出现的值替换成 `[team secret 名称]`，再交给历史、记忆和模型。少于 6 个字符的值不替换，编码或拆开打印的值也抓不到；子代理内部的工具结果不经过这层，子代理交回的结果会经过。
- 限制：只进实例主机上的 shell。Docker 沙箱、云电脑、Cube 和成员自己的电脑拿不到。多副本部署时，其他副本重启后才看到改动。

### 13.13 E1f 企业中台应用：目录与 Webhook（实现说明）

E1f 分三步。这一步只换目录的读法，登录方式不变；第二步改成用企业的中台应用在浏览器里授权登录（2026-12-09 用户定：浏览器授权），员工的模型密钥扣企业钱包；第三步改网页版、桌面、iOS、Android 的登录入口。对接约定见灵策仓库 `docs/integration/octop-enterprise.md` §5、§6。

- 灵策把每个企业实例登记成一个中台应用（`octop-<slug>`）。开通编排把凭据写进实例环境变量：`OCTOP_BOT_ENTERPRISE_CLIENT_ID`、`OCTOP_BOT_ENTERPRISE_CLIENT_SECRET`、`OCTOP_BOT_ENTERPRISE_WEBHOOK_SECRET`，可选 `OCTOP_BOT_ENTERPRISE_ISSUER`（默认 `https://center.lynxce.cn`）。管理员在后台看不到、也改不了这些值。
- 配了应用凭据后，目录一律用应用密钥读（`infra/enterprise/lynxce_app.py`），不再借成员自己的灵策会话：登录准入只读这一个人（§5.2，404 = 已离开企业，`suspended` = 账号被封、拒绝登录）；「从灵策同步」和每 15 分钟一次的对账读全量（§5.1）。没配凭据的实例照旧用成员会话读，行为不变。
- 全量快照是对账的依据，但两种快照不应用：企业 id 对不上，或者一个在职成员都没有（企业总有所有者，这种列表一定是读坏了）。这时返回 `ENTERPRISE_DIRECTORY_UNAVAILABLE`（502），谁的账号都不动。
- Webhook：`POST /api/enterprise/directory/webhook`，不走登录，只认签名：`X-Lynxce-Signature: t=<秒>,v1=<hex>`，HMAC-SHA256 覆盖 `<t>.<原始请求体>`，任一 `v1` 匹配即可（轮换宽限期内会带两个），时间差超过 5 分钟拒绝，用常量时间比较。签名不对返回 401；还没配 webhook 密钥返回 502，让灵策稍后重试；非企业实例 404。
- 签名对了就回 202，在后台处理。成员事件不用事件里的快照，而是按 §5.2 回读这个人现在的状态再应用，所以乱序、重投都不会多改；成员换到本地还没有的部门，或收到 `org.departments.changed`，就重拉全量。事件的企业 id 或应用 id 不是本实例的，回 202 并忽略（`received: false`），免得灵策一直重试。后台处理失败只记日志，15 分钟对账会补上。没有本地账号的成员不处理，等他第一次登录时再建号。

### 13.14 E2a 策略引擎（实现说明）

- 迁移 044：新表 `org_policies(scope_type, scope_id, policy_key, value_json, locked)`，`(scope_type, scope_id, policy_key)` 唯一，写入一律 upsert。`settings` 里原来的两个开关 `enterprise.watermark`、`enterprise.action_recording` 迁成全企业范围的 `data.watermark`、`data.action_recording`，读写接口（`/api/enterprise/settings`、`/me` 的 `watermark`）形状不变。
- 解析在 `infra/enterprise/policies.py`。范围从宽到窄：全企业 → 主部门路径上的每一级部门（从根开始）→ 本人所在的已启用分组 → 角色 → 本人。窄范围覆盖宽范围，有两个例外：「上限」类键往下只能更严；带 `locked` 的值，更窄的范围都改不了。同一层有多个分组时取更严的值。没有任何行设置的键取默认值。
- 只约束企业实例上的成员。运营者的 `admin` 账号和非企业实例取每个键的「宽松值」，也就是没有策略时服务器原来的行为。库里存的值校验不过时按最严的值处理；执行点读策略出错时也按最严的值处理（收窄，不放开）。
- 第一批键（都在服务端执行，客户端只用 `/me` 的 `effective_policies` 隐藏入口）：

  | 键 | 类型 | 默认 | 执行点 |
  |---|---|---|---|
  | `data.watermark` | 开关，只能全企业设 | 关 | `/me` 的 `watermark` |
  | `data.action_recording` | 开关，只能全企业设 | 关 | 每回合的动作记录 |
  | `bots.self_create` | 开关，上限 | 开 | `AgentManager.create`：新建、市场安装、导入、Bot 在对话里建 Bot 都经过这里 |
  | `bots.max` | 整数或不限，上限 | 不限 | 同上；和原有的 `user_policies.max_agents` 同时生效 |
  | `personal.own_keys_allowed` | 开关，上限 | 关 | 加个人 Key、选个人 Key 模型的接口返回 `ENTERPRISE_POLICY_DENIED`（403）；每回合选模型时跳过个人 Key，每次请求取 Key 时再查一次，所以正在用的个人 Key 在下一次请求就停 |

- 首个 Bot（服务器替新成员建）和企业下发的 Bot（E1c 安装）不受 `bots.self_create`、`bots.max` 约束，用 `policies.company_action()` 标出。
- `user_policies`（Token 配额、Bot 上限、后端类型）这一期没有搬进 `org_policies`，原接口照旧；`bots.max` 和它取更严的一个。
- 接口（都要 `org.policies`，只在企业实例开放）：`GET /api/enterprise/policies/catalog`（键、类型、默认值、是否上限、是否只能全企业设）、`GET /api/enterprise/policies/scopes`、`GET/PUT /api/enterprise/policies?scope_type=&scope_id=`（整组替换，没列出的键清除；范围对象必须存在；写审计 `enterprise.policies.update`，类别 `security`）、`GET /api/enterprise/policies/effective/{user_id}`（每个键的最终值、决定它的范围、锁定它的范围）。
- `GET /api/enterprise/me` 新增 `effective_policies`（`{键: 值}`）。
- 设置 → 企业新增「策略」标签：选范围，逐键勾「在此设置」、填值、勾「锁定」；下方「以成员预览」显示某位成员每个键的最终值和来源。
- 新的键在 `policies.register(PolicySpec(...))` 注册，接口、页面和预览自动带上；E2b（`exec.*`）、E2c（`computer.*`）和连接器白名单（`connectors.*`）都走这条路。

### 13.15 E3 LDAP 目录同步（实现说明）

- 只在私有化企业部署（`license_enforced()`：企业版、非灵策云、没有 `OCTOP_BOT_ENTERPRISE_ORG_ID`）生效；灵策云实例仍走灵策目录。细则见 `docs/ldap.md`「企业目录同步」。
- 部门来源是 LDAP 配置里的开关：`ou`（新装默认）或 `group`。`department_base_dn` 留空只同步在职和离开。切换来源时按目录标识、再按同名对上已有部门，沿用 id；对不上的标停用（迁移 045：`org_departments.disabled_at`），不删除，规则照旧指向它；停用部门不能再用于邀请链接。
- 触发：本人登录（用登录已读到的条目）、管理员「从目录同步」（`POST /api/enterprise/directory/sync`，私有化走 LDAP，`force=true` 确认大量离开）、系统定时任务每小时检查是否到了 `directory_sync_hours`（默认 6，0 关闭）。只更新已有的目录账号，不建号，不映射用户组。
- 离开：列表里没有了，或被管理员禁用（AD `ACCOUNTDISABLE`、`nsAccountLock`、ppolicy 永久锁定；临时锁定不算）。处理和灵策目录一致：`employment_status=left`、停用（`enterprise_left`）、会话和 API 令牌失效、保留部门和数据，进入 E1g 的离职交接列表。回来时恢复，占席位；管理员手动停用的账号不动。
- 防误删：分页读取，任何错误整次失败；一次 ≥3 人且 ≥50% 离开或列表为空时返回 409 `ENTERPRISE_DIRECTORY_MASS_LEAVE`，定时任务跳过，管理员确认后带 `force` 执行。审计 `enterprise.directory.ldap_sync`；上次结果存在设置 `enterprise.ldap_sync.last`，LDAP 面板显示。

### 13.16 E1f 浏览器授权登录与企业扣费密钥（实现说明）

第二步和第三步。配了企业中台应用的实例（`app_login.available()`），员工一律在浏览器里授权登录，不再在 App 里输灵策验证码。

- **入口**：`GET /api/enterprise/login`（公开）生成 PKCE（S256）、state 和 nonce，state 写进 cookie，302 跳到灵策授权页，scope 固定为 `openid profile org offline_access model`。`/api/octop-bot/server-info` 的 `sign_in` 变成 `["lynxce_browser"]`，客户端据此只显示「用灵策企业账号登录」按钮。
- **回调**：仍用灵策登记的 `/api/auth/oidc/callback`，在这类实例上交给企业登录处理：
  1. 用应用密钥换令牌。
  2. 验 id_token，包括签名、iss、aud、nonce，并核对 `org_id` 是本企业。
  3. 用 `sub` 找到或新建账号（与目录同步用的是同一个绑定）。
  4. 用目录准入：离职的人进不来；离职后又回来的人重新启用，准入失败就恢复停用。
  5. 签发 2 分钟有效的一次性登录码。网页跳 `/login/oidc/complete#code=…`；App 发起的（`client=app`）跳 `octop-bot://enterprise-login#code=…`；失败时带 `error`，取值 denied、not_member、disabled、state、invalid_token、exchange、generic。一次性登录码照常在 `POST /api/auth/oidc/exchange` 换成会话。
- **员工密钥**：换令牌时拿到的 `lynxce_api_key`（扣企业钱包，受成员额度约束，1 小时有效）和 refresh_token 一起加密存进 secrets。聊天、媒体、语音都通过 `cloud_model_key` 取密钥，离过期不到 5 分钟时用 refresh_token 续期。续期按员工加锁串行，因为两者都会轮换，旧 refresh_token 超过 10 秒再用，灵策会判定泄露。续期被拒（`invalid_grant`，即离职、退出所有设备或应用停用）就删掉密钥和令牌，员工要重新登录。
- **旧登录方式**：这类实例上 App 内的验证码登录返回 `ENTERPRISE_BROWSER_SIGN_IN`（403），免得员工拿到扣个人钱包的密钥。运营的密码登录不受影响。
- **客户端**：
  - 网页登录页显示按钮，并把回来的 `oidc_error` 显示成中文提示。
  - 桌面的远程窗口拦下这次跳转，另开一个独立会话的登录窗口，接住 `octop-bot://enterprise-login`，再让主窗口打开 `/login/oidc/complete`。
  - iOS 用 ASWebAuthenticationSession，Android 用 Custom Tabs，打开 `?client=app`，由手机端单独的 PR 实现。
- **还没做**：单点登出（灵策的 `end_session_endpoint`，吊销本应用的 refresh_token）。现在退出只清 Octop 自己的会话，已存的 refresh_token 等员工离职、或灵策侧续期失败时才会清掉。

### 13.17 E2d 企业连接器（实现说明）

- 迁移 046 给 `connectors` 加 `org_owned`。值为 1 的连接器归公司所有，`user_id` 不再表示「谁的」，改作维护人。
- 创建方式：管理员先在自己的「连接器」页用公司账号连好，再到「企业 → 连接器」点「交给企业」。只能交自己连的连接器，不能把员工的私人连接器拿过来；自定义 MCP 暂不支持。交给企业后，所有成员默认都看不到，要等管理员设了规则才看得到。
- 谁能用走 E1b 的下发规则（资源类型 `connector`，归 `org.connectors`）。和其他资源有一处不同：企业连接器没有「可用」「默认」「必选」规则时谁都用不了，只有「禁用」规则时也一样。成员自己共享的连接器没有规则时仍然全员可见，行为不变。
- 「默认」：成员没自己选连接器时，对话自动带上；「必选」：不管成员选了什么都带上。Octop Bot 模式下，这两档都会进成员每个 Bot 的每次对话。「默认」和「必选」只对企业连接器生效；写在成员私人共享连接器上的同档规则只能收窄谁看得到，不会把它推给别人（§12）。
- 凭据不下发：成员的连接器列表只有名称、类型、是否已连接和「企业」标记。打开详情、改名、换凭据、删除、测试、刷新令牌都只有维护人能做，成员调用一律 403/404，测试里逐条校验响应不含凭据。维护人可以在自己的连接器页重新授权，但不能改共享范围，也不能删除，返回 `ENTERPRISE_MANAGED_LOCKED`。
- 企业控制台（都需要 `org.connectors`，只在企业实例上开放）：`GET/POST /api/enterprise/connectors` 列出企业连接器并交给企业，`PUT …/{id}/rules` 改谁能用，`PATCH …/{id}` 停用、启用或换维护人（新维护人必须在职且有 `org.connectors`），`DELETE …/{id}` 退回维护人（规则一并删除，成员立即失去它）。每次改动都写审计（`connector.enterprise.*`，归「连接器」类），并在后台重载 Bot，让新规则在下一回合生效。
- `connectors.user_id` 是 `ON DELETE CASCADE`，删掉维护人的账号会连带删掉企业连接器。离职交接（§13.11）会先把企业连接器换给做交接的管理员；其他删账号的路径也要先换维护人。
- 设置 → 企业多一个「连接器」标签。规则编辑器的人数预览里，没被规则点到的成员算作「看不到」。
- **员工自己连的连接器**走策略引擎的三个键（都是「上限」类，下级只能更严）：`connectors.personal_oauth`（能不能用自己的账号连连接器，默认允许）、`connectors.allowlist`（能连哪些，填连接器 ID，不填不限）、`connectors.custom_mcp`（能不能加自定义 MCP，默认允许）。企业连接器不受这三个键影响，操作员 `admin` 和非企业实例也不受影响。
- 检查点：新增连接器和新增自定义 MCP 服务器时拒绝，返回 `ENTERPRISE_POLICY_DENIED`；删除不拦。已经加过的连接器不删，成员的连接器列表里标「公司策略不允许」（`usable: false`），每回合都不带上。同事共享的连接器要同时满足同事和使用者两个人的策略。
- 每回合的过滤装在 `ConnectorRepo.list_visible` 上（启动时 `set_usage_policy` 装入 `infra/connectors/policy.py`），所以组装 MCP 的各条路径都经过它；自定义 MCP 另外在 `custom_harness_configs` 和可选名单里检查。读策略失败按最严处理。

### 13.18 E2b 本机执行上限（实现说明）

- 两个新键，注册在 `infra/enterprise/policies.py`，判断在 `infra/enterprise/local_exec.py`，没有迁移：

  | 键 | 类型 | 默认 | 说明 |
  |---|---|---|---|
  | `exec.local_ceiling` | `never` / `ask` / `always`，上限 | `ask` | `never` 时不能连接本机，已连接的电脑下一步就停。桌面端每一步都请员工确认，所以 `ask` 和 `always` 目前效果相同 |
  | `exec.local_dirs` | 文件夹列表或不限，上限 | 不限 | 员工连接时选的文件夹必须是其中之一或它的子文件夹。填绝对路径（`/…`、`C:/…`）或 `~/…`，含 `.`、`..` 的拒收；下级只能填上级列表里的文件夹或其子文件夹；Windows 盘符不分大小写 |

- 服务端三处检查，都读当时的策略：`POST /api/octop-bot/local-devices/ticket`（桌面端带上所选文件夹 `root` 和用户目录 `home`，不允许就返回 `ENTERPRISE_POLICY_DENIED`）；`DeviceHub.request` 在每一步发给桌面端之前（拒绝时把原因告诉模型，桌面端收不到这一步；读策略出错同样拒绝）；`LocalDesktopTools` 每次调模型时，`never` 就把本机工具从这一回合拿掉。`PUT /local-devices/placement/{agent_id}` 在 `never` 时不能选 `local` / `auto`。
- 文件夹是桌面端连接时报上来的。员工若改装客户端报别的文件夹，桌面端每一步的确认框仍会显示真实路径；服务端无法核实本机路径，这一点写明。
- 桌面端原来只信任灵策云。现在也信任 IT 预置的企业服务器（`enterprise-preconfig.ts` 里的 `server`）：菜单在这台服务器上也显示「连接本机文件夹」，配对请求只发给当前窗口所在的这个来源，被策略拒绝时弹出服务器给的原因。
- 这期不做：「本机应用控制」（`exec.local_apps`），桌面端目前没有操作本机应用的动作，等有了再加键。

### 13.19 E2c 云电脑策略（实现说明）

- 四个新键，没有迁移：

  | 键 | 类型 | 默认 | 说明 |
  |---|---|---|---|
  | `computer.allowed` | 开关，上限 | 开 | 关掉后不能开机或恢复，正在运行的在下一轮巡检（30 秒）暂停，文件保留 |
  | `computer.max_spec` | `standard` / `pro`，上限 | `standard` | 规格超出就不能开机或恢复；正在运行的同样被暂停 |
  | `computer.max_running` | 1–100 或不限，上限 | 1 | 一位员工同时运行的台数；服务器自己的上限（每人 2 台）照旧，取更严的；超出返回 `ENTERPRISE_POLICY_DENIED`，`details` 带 `limit`、`running` |
  | `computer.idle_pause_minutes` | 1–10 分钟或不限，上限 | 不限 | 比服务器的 10 分钟短才有效 |

- 执行点在 `ComputerManager`：`ensure_running`（Bot 每次用云电脑、命令、看屏幕都经过这里）在开机前检查；`_tick_one`（每 30 秒巡检）对不再允许的电脑直接暂停、按更短的空闲时间暂停。读策略出错按最严处理，即拒绝开机、暂停在跑的。非企业实例和运营者的 `admin` 账号不读策略。规则在 `infra/enterprise/computer_policy.py`。
- 管理（都要 `org.computers`，只在企业实例开放）：`GET /api/enterprise/computers` 列出员工的云电脑（运行中在前）；`POST /api/enterprise/computers/pause`、`/delete` 批量暂停或删除（每次最多 500 台），返回 `done`、`failed`，各写一条审计 `enterprise.computers.pause` / `.delete`，类别 `security`。删除会连同文件一起删掉，Bot 下次使用时会拿到一台新的（策略允许时）。运营者 `admin` 的电脑不在列表里，也删不了。
- 设置 → 企业新增「云电脑」标签（只在托管版显示，私有化部署没有云电脑）：勾选、全选、暂停、删除（删除要二次确认）。
- 这期不做：云电脑网络黑名单、白名单。AGS 只能整体选公网、VPC 或沙箱网络，不能按域名放行或拦截，等有出口代理再做。

## 14. 风险

1. **实例数量上来以后的运维成本**：升级要滚动到所有实例，迁移要逐个跑（`octop-bot-release-hosted-gotchas`：PG 槽位不会自动迁移）。缓解：E2 前把实例编排做成一条命令，升级前先在一个金丝雀企业上跑。
2. **和上游同步冲突**：`users`、`published_experts`、`knowledge_bases` 都是上游表，加列容易和上游迁移撞号。缓解：企业新表尽量独立；加列集中在一个迁移里；同步上游时按 `octop-bot-upstream-sync` 的规则处理编号。
3. **灵策单企业限制**：一个人只能在一家企业，顾问、外包、集团多子公司会碰到。E1 接受这个限制，在 §15 记录。
4. **下发规则太复杂**：五种对象 × 四种档位，管理员会搞不清。缓解：后台默认只露「全企业 / 部门」两种对象，分组、角色、个人放在「高级」；每条规则显示影响人数；有「以员工身份预览」。
5. **托管 Bot 升级伤到员工的改动**：锁定字段之外的员工改动要保留，升级要有预览和回滚（保留上一个版本快照）。
6. **计费错位**：员工加入企业后个人云的费用改记企业（L3 没上线前），会引起投诉。L3 没上线时，E1 的客户端在员工加入企业后提示并停用个人云上的灵策模型。
7. **企业版和个人会员的关系**：企业成员的个人会员（`ProductSubscription` 在个人组织上）在加入企业后组织切换，会员权益怎么算，需要灵策确认（§15 Q2 一起定）。

## 15. 已定（2026-12-08 用户：全按建议定）

下面每题的「建议」即为决定。

**Q1 企业的组织和计费用灵策的，还是 Octop 自建？**
已定：**用灵策的**。成员、部门、席位、钱包、成员额度、发票、OIDC 灵策都有，自建要重复几个月的工作，还会和灵策企业空间两套数据。私有化不连灵策时用 Octop 自带的手工目录或企业目录。

**Q2 Octop 企业版怎么卖？**
A. 灵策企业订阅直接包含 Octop Bot（一个席位两个产品都能用）；B. 单独的 Octop Bot 企业套餐（`ProductSubscription` 加席位）。
已定：**A**，灵策企业版现在就按席位卖，加一项权益改动最小，也能拿灵策现有企业客户做第一批用户。价格你定。

**Q3 企业版是每家企业一个专属实例，还是放进 bot.lynxce.cn 多租户？**
已定：**专属实例**（§4.2），和私有化同一套代码，隔离最好。代价是运维，用自动化和缩容到零解决。

**Q4 企业成员还能有「个人空间」吗？**
A. 不能，登录企业后只有企业空间；B. 能，但只能用自己的 Key 或本地模型，不能用企业额度；C. 能，也用企业额度。
已定：**默认 A，管理员可以打开 B**。C 会让企业为员工私事付费，而且企业看不到个人空间的内容，审计上说不清。

**Q5 E1 先做灵策云专属实例，还是先做私有化？**
已定：**先做灵策云专属实例**。灵策的组织和计费能直接用，开通快，能尽早拿到真实企业反馈；私有化放 E3，私有化要的目录同步、许可证、离线安装都比较重。

**Q6 员工离职后，他在企业空间建的 Bot 和对话归谁？**
已定：**归企业**，进入待交接，管理员指定接收人或归档，归档保留 90 天后删除。员工个人空间（如果 Q4 打开）的数据跟员工走。

补充（2026-12-09 用户定：「不转，归档90天」）：接收人拿到员工的 Bot（人设、技能、文件）、知识库和定时任务；**对话不转**，留在归档里，90 天后删除。只有企业开了「对话留存与审查」（Q7）时，对话才跟着一起转（这个变体等留存开关上线后再做）。IM 渠道断开，个人连接器的授权令牌删除，云端文件跟着 Bot 走，云电脑改按接收人计费。实现见 §13.11。

**Q7 管理员能不能看员工的对话？**
已定：**默认不能**。企业可以开「对话留存与审查」，开了以后员工客户端常驻提示，开关本身写审计。这和 Grok Bot、灵策的做法一致，也是员工愿意用的前提。

### 13.14 共享云上的企业管理（实现说明，2026-12-14）

- 没有专属实例时，企业的所有者和管理员也能在 bot.lynxce.cn 的「设置 → 企业版」里管理成员、部门和成员额度。这是 §4.2 方案 B 之外的补充，只放数据本来就在灵策企业里的几页，不碰本服务器自己的表，所以不会跨租户串数据。
- 接口（只在共享云、开了 `OCTOP_BOT_ENTERPRISE_OFFER` 且没开 `OCTOP_BOT_ENTERPRISE` 时存在）：`GET /api/octop-bot/enterprise/cloud/directory`、`GET` 和 `PUT /api/octop-bot/enterprise/cloud/quota`。每次请求都用当事人自己的灵策会话重新读 `my-enterprise`（不走 5 分钟缓存），只有企业套餐有效、`myRole` 是 owner 或 admin 才放行；灵策对 `member-usage` 和改额度也会再查一遍。
- 成员名字和部门来自灵策目录，不查本服务器的账号；手机号等联系方式不出这个模块。
- `discover` 多返回 `cloud_manage`，客户端据此显示「概览」「成员与部门」「用量与额度」三个标签，并隐藏「企业空间正在准备中」。
- 12/22 补充：`GET /api/octop-bot/enterprise/cloud/overview` 给概览页一次返回套餐和本期到期日、在职和停用人数、部门数、本期企业总花费、单独设额度和被禁用的人数、额度用到 80% 以上的成员、本期花费前五。成员页可以按名字搜索、按部门筛选；用量页可以按成员或按部门看本期花费。模型、Bot、知识库、策略、审计等仍只在专属实例上。
