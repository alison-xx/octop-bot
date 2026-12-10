# Octop Bot mobile — wire protocol

Both native apps (`ios/`, `android/`) speak to one of two backends. This file is the contract they
implement; keep it in sync with the backend when routes change.

Server-connected desktop, web, iOS and Android clients read the same history endpoint. Their tests
use `mobile/fixtures/server-chat-history.json`. The release rehearsal replaces the example with the
responses from both server slots and the expected transcript from its controlled chat stream. Keep
changes to existing fields compatible with installed clients. New optional fields should work with
older servers and with clients that ignore them.

## A. Lynxce account (default)

Origin `https://api.lynxce.cn`. Every request sends `X-Lynxce-Client: web` (Lynxce's multi-session
channel — signing in on the phone must not sign the user out elsewhere) and, when signed in,
`Authorization: Bearer <accessToken>`.

JSON responses are wrapped: `{"code": 0, "data": …}`. `code != 0` or a non-2xx status is a failure;
`message` carries the reason. HTTP or code `402` means the account is out of credits.

| Purpose | Request | `data` |
|---|---|---|
| Send sign-in code | `POST /api/auth/phone-code` `{phone}` (as typed, trimmed) or `POST /api/auth/email-code` `{email, locale:"zh-CN"\|"en"}`; email when the input has `@` | `{isRegister, devCode?}` — never show or log `devCode`. 400 `validation_error` (show `message`), 429 too many sends |
| Sign in with code (default) | `POST /api/auth/phone-login` `{phone, code}` or `POST /api/auth/email-login` `{email, code}`; code = 6 digits; new accounts are created | same as password sign-in; 401 `sms_code_invalid`/`sms_code_expired`/`email_code_invalid` → "code wrong or expired" |
| Sign in with password | `POST /api/auth/password-login` `{account, password}` (account = phone or email) | `{accessToken, refreshToken, user:{id, displayName?}}` |
| Refresh (on any 401, once) | `POST /api/auth/refresh` `{refreshToken}` | `{accessToken, refreshToken?}` |
| Sign out | `POST /api/auth/logout` `{}` | — |
| Balance | `GET /api/user/quota` | show `availableCredits` (the wallet plus Octop-only membership and trial credits; fall back to `creditsRemaining`, the wallet alone, on older servers; `effectiveCreditsRemaining` can be an enterprise member's monthly allowance), up to 2 decimals |
| Recharge (Android) | `POST /api/billing/recharge/checkout-link` `{}` | `{url, token, expiresAt}`; open only if `url` is exactly `https://admin.lynxce.cn/recharge?token=<token>`, the token matches `x.`-style ticket shape and expires within 16 min; system browser; refresh balance on return |
| Credit packs (iOS) | `GET /api/billing/app/recharge-packages`, header `X-Lynxce-Iap-App: cn.lynxce.octopbot` | `{packages:[{id,name,credits,appleProductId?}], balance, payment:{apple:{enabled}}}`; list only packs with `appleProductId` |
| Buy a pack (iOS) | `POST /api/billing/apple/purchase-intents` `{packageId}` (same header) → StoreKit 2 `purchase(appAccountToken)` → `POST /api/billing/apple/transactions` `{signedTransaction}` | intent `{productId, appAccountToken}`; finish the transaction only after Lynxce accepts it; resend unfinished ones on launch. Lynxce (`submitTransaction` → `assertAppleTransactionBelongsToUser`) credits a transaction only to the account its `appAccountToken` was issued to: 403 `apple_account_token_mismatch` otherwise (keep it queued: that account may sign in on this phone later), 409 `apple_account_token_missing` when it has no token and no earlier order. Finish without crediting, and say why, when Lynxce refuses it for good: `apple_jws_malformed`, `apple_jws_invalid`, `apple_app_mismatch`, `apple_family_sharing_unsupported`, `apple_sandbox_rejected`, `apple_transaction_owned_by_other_account`, `apple_account_token_missing`. Anything else (offline, 5xx, `apple_product_unknown` before the operator maps the product) stays queued |
| Delete account | `POST /api/user/account/deletion-request` `{confirm:"注销账号"}` | `{status:"deactivated", coolingDays}`; signed out everywhere, then sign out locally |
| Models | `GET /api/models/available` | array (or `{items}`/`{models}`) of `{modelId, modelName, supportsImage?}`; no model = server routing ("智能路由") |
| Chat (stream) | `POST /api/proxy/v1/chat/completions` (see below) | raw SSE, not wrapped |
| List conversations | `GET /api/user/web-chat-sessions?limit=50` | `{items:[{id,title,model,updatedAt,messageCount}], nextCursor}` |
| Read conversation | `GET /api/user/web-chat-sessions/{id}` | `{id,title,model,updatedAt,items:[{role,content,thinking?,createdAt?,status?}]}` |
| Save a finished turn | `POST /api/user/web-chat-sessions/{id}/items` `{title(≤80), model, items:[{role,content,createdAt,thinking?,model?}]}` | idempotent append; creates the session |
| Delete conversation | `DELETE /api/user/web-chat-sessions/{id}` | — |
| Speech → text | `POST /api/asr/recognize` multipart, **`langType` (`zh`/`en`) before `file`** | `{text}` |
| Text → speech | `POST /api/tts/synthesize` `{text(≤600 per call), format:"mp3"}` | `{audioBase64, mimeType}` |
| Push device | `POST /api/user/push-devices` `{platform:"ios"|"android", token, bundleId, appVersion, deviceName}` | `{ok}` |

**Chat body**

```json
{"messages":[{"role":"system","content":"<bot persona>"}, …last ≤20 turns…, {"role":"user","content":"hi"}],
 "stream":true, "stream_options":{"include_usage":true},
 "sessionId":"octop-bot-v1-<uuid>", "model":"<optional>",
 "metadata":{"client":"octop-bot-ios|octop-bot-android","turnId":"<uuid>"}}
```

With images the user `content` is `[{"type":"text","text":…},{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,…"}}]`.
The reply is OpenAI SSE: `data: {"choices":[{"delta":{"content":"…","reasoning_content":"…"}}]}` … `data: [DONE]`.
A chunk with `error` is a failure; a stream that ends without `[DONE]` is an interrupted reply.

**Conversation ids** are `octop-bot-v1-<lowercase uuid>` — the same prefix the desktop Bot uses, so
phone and desktop list each other's conversations. The apps list only sessions with that prefix.
Which local Bot owns a conversation is remembered on the device; unknown ids belong to Chief.
Strip a trailing `\n\n[Octop Bot role/v1] {…}` block from user messages written by the desktop.

## B. Self-hosted Octop Bot server (NAS / Docker web build)

Base URL typed by the user (e.g. `https://nas.local:8080`). Errors are
`{"error":{"code","message","details"}}` (message localized by `Accept-Language`).

**Auth.** `Authorization: Bearer <jwt>`. There is no refresh endpoint: whenever a response carries
`X-Octop-Access-Token`, replace the stored token with it. WebSockets pass `?token=<jwt>`.

| Purpose | Request | Response |
|---|---|---|
| Describe (public) | `GET /api/octop-bot/server-info` | `{product:"octop-bot", version, edition:"desktop"\|"web"\|"server", setup_required, sign_in:["lynxce"?,"password"]\|["lynxce_browser"], enterprise?, capabilities:{wallet, cloud_computer, file_store, enterprise_offer?}}`; older servers 404 |
| Probe | `GET /api/setup/status` | `{setup_required, lynxce_login, local_account, …}` |
| Lynxce identity state | `GET /api/auth/lynxce/status` | `{enabled, claimed}` |
| Send Lynxce sign-in code (web build) | `POST /api/auth/lynxce/code` `{target, locale?}` (target = phone or email) | `{channel:"phone"\|"email"}`; 422 `LYNXCE_CODE_TARGET_INVALID`, 429 `LYNXCE_CODE_THROTTLED` (5 sends / 10 min per IP, plus Lynxce's own limit) |
| Sign in with Lynxce code (web build, default) | `POST /api/auth/lynxce/code-login` `{target, code, locale?}` | same as `/lynxce/login`; 401 `LYNXCE_CODE_INVALID`, 403 `LYNXCE_OWNER_MISMATCH` |
| Sign in with Lynxce password (web build) | `POST /api/auth/lynxce/login` `{account, password, locale}` | `{access_token, expires_in, user}`; 403 `LYNXCE_OWNER_MISMATCH` if another account owns the server |
| Sign in with password (private deployment, `sign_in == ["password"]` with `lynxce_login:false`; Bot web build: username `local`) | `POST /api/auth/login` `{username, password}` | same; `{mfa_required, mfa_token, methods}` → `POST /api/auth/mfa/verify {mfa_token, method:"totp", code}` |
| Company sign-in (enterprise instance, `sign_in == ["lynxce_browser"]`) | open `GET /api/enterprise/login?client=app` in the system browser (iOS `ASWebAuthenticationSession`, not ephemeral; Android Custom Tab) | returns to `octop-bot://enterprise-login#code=<one-time code>` or `#error=state\|denied\|invalid_token\|exchange\|not_member\|disabled\|generic` (the path may carry a trailing `/`). The code form and `/lynxce/login` answer 403 `ENTERPRISE_BROWSER_SIGN_IN` there |
| Trade the company code | `POST /api/auth/oidc/exchange` `{code}` (2 min, single use) | `{access_token, token_type, expires_in, user}`, stored like a sign-in |
| Me | `GET /api/auth/me` | `{id, username, display_name, …}` |

**Directory.** `GET /api/octop-bot/workspace` → `{chief_id, bots:[Bot], groups:[{group_id,name,admin_id,member_ids,reply_mode}], sections, pinned}`.
`Bot = {agent_id, name, description, icon_url, avatar:{shape,color,source}, is_main, enabled, default_model}`.
Normalize looks like the dashboard: `whale` → Chief? `octop/rose` : `gumdrop`; color `deepseek` → `blue`.
Change a look: `PUT /api/octop-bot/bots/{agent_id}/appearance {shape, color}`.
New Bot: `POST /api/agents {name, description, system_prompt}` → `{agent_id}`, then set its look.

**Threads.**
- `GET /api/agents/{id}/threads?limit=50` → `[{thread_id, title, last_active, has_messages, turn_active, …}]` (show `has_messages`, newest first)
- `POST /api/agents/{id}/threads` → `{thread_id}`
- `GET /api/agents/{id}/threads/{tid}/history?limit=50` → `{messages:[{role, content:[Block], timestamp}], history_loading, history_retry_after_ms, turn_active}`
  - Block: `{type:"text",text}` · `{type:"thinking",thinking}` · `{type:"tool_use",id,name}`; skip `role:"tool"` rows,
    except files a Bot sent: a `role:"tool"` row whose `tool_result` block `name` (after the last `/`) is
    `send_file` or `send_file_to_user` carries `output` = a JSON block or array of blocks;
    `{type:"file",path,filename?,media_type?}` → `/api/agents/{id}/workspace/download?path=<path>`,
    `{type:"image",preview_url|path,…}` → `preview_url` (or the download of `path`). Show them on that turn's reply.
  - `history_loading=true` → retry after `history_retry_after_ms`.
- `DELETE /api/agents/{id}/threads/{tid}`

**Send / stream (WebSocket)** `wss://…/api/agents/{id}/chat/ws?token=<jwt>`

- Send `{"type":"user_turn","thread_id":tid,"text":t,"messages":[{"role":"user","content":t | [Block]}]}`.
- Receive, until `turn.ended`:
  - `turn.started {turn_id, thread_id}`
  - `token {content}` → text; `reasoning {content}` → thinking
  - `tool_call_chunk {id, name?, display_name?}` → tool step running; `tool_result {messages:[{tool_call_id|id,…}]}` → step done
  - `attachment {kind:"file"|"image"|"video"|"audio", url, filename?, path?, mime_type?}` → a file the Bot sent
    (`url` is server-relative: a `…/workspace/download?path=…` or `…/media/preview?source=…` link)
  - `error {message, error_code}` → failed reply
  - `done` (may repeat per segment); `turn.ended {failed?}` = finished
- Stop: `{"type":"cancel","thread_id":tid}`. Keep-alive: `{"type":"ping"}` every 25 s.
- Close codes: 4001 token, 4003 forbidden, 4404 no such Bot.

**Questions and approvals (HITL).** A turn can pause for the user: frame
`hitl_required {request:{pending_id?, action_requests:[{name, args, description?}], review_configs?:[{action_name, allowed_decisions:[…]}]}}`
(unwrap `request.value` up to 3 times if `action_requests` is not top-level), then `turn.ended {hitl_paused:true}`.
This is not a failure: finish the reply normally and show a card.
- `name == "ask_user_question"` → a question. `args` (object or JSON string) holds `questions` (or is one
  question): `[{question | prompt | text, header?, options?:[{label, description?}], multi_select?}]`.
  Card: each question with its options as choices (one, or several when `multi_select`), plus a free-text
  "Something else" answer; questions without options are free text. Answer text: one line per question,
  `"{header or question}: {answer}"`, several choices joined with `"; "`. While a question is open, the
  composer's text is sent as the answer instead of starting a new turn. "You decide" sends
  "You decide — pick the best default and tell me what you assumed." (zh: "你决定吧——按最优默认方案继续，并告诉我你依据的假设。").
  Closing the card sends "The user closed these questions without answering. Do not ask again — wrap up this turn."
  (zh: "用户关闭了这些问题，没有作答。不要再追问，请就此结束本轮。").
- Any other name → an approval: show each action's name (localized via `/api/i18n/tools`), its `description`
  if any, and the key args (`command`/`cmd`, `url`, `path`/`file_path`, `query`), with Approve / Reject.
  Never block the composer: a new message written while an approval is open declines it with
  `{"type":"reject","message":<that text>}` so the Bot sees what the user wants instead.
- Answer: `POST /api/agents/{id}/chat/hitl/resume` `{thread_id, pending_id?, decisions:[…]}` with one
  decision per action: `{"type":"respond","message":answer}` (question), `{"type":"approve"}` or
  `{"type":"reject","message":"Rejected by user"}` (approval). The response is SSE: `event: chunk` with
  `data:` frames of the same types as the socket (`token`, `reasoning`, `tool_call_chunk`, `tool_result`,
  `hitl_required` for a follow-up pause, `error`), ending with `{"type":"done"}` (`hitl_paused:true` if
  paused again). Stream it into a new assistant reply.
- After reopening a conversation, `history.hitl_pending` (`{pending_id, action_requests, review_configs}` or
  null) restores the open card.

**Images.** Upload first: `POST /api/agents/{id}/upload` multipart field `file` →
`{workspace_path, url, filename, media_type}`. Then content blocks
`[{"type":"text","text":…},{"type":"image","source":{"type":"url","url":url,"media_type":mt},"workspace_path":wp,"filename":fn}]`.

**Files.** A file card needs the size: `HEAD /api/agents/{id}/workspace/download?path=…` (same query and auth
as the download) → `Content-Length`, no body; older servers answer 405 (show the type instead). To open or
thumbnail a file, fetch it with `GET` on that link (Octop Bot cloud: get a signed link first, see below).

**Groups** (`/api/octop-bot/groups`). Polled, no socket.
- `GET ""` → `[{group_id, name, admin_id, member_ids, reply_mode, is_owner, collaborative, allow_member_invite}]`
  (also `GET /{gid}` for one). `reply_mode`: `admin_first` | `all_members` | `mention_only`; `admin_id` may be `""`
  (only with `mention_only`). `is_owner`: I own it; `collaborative`: people besides the owner are in it or invited.
  Older servers send neither: treat `is_owner` as true and `collaborative` as false. `member_ids` holds every Bot,
  including other people's (not in my directory).
- `POST ""` `{name, admin_id, member_ids, reply_mode, people?:[lynxce_id]}`. `people` = my Lynxce friends (Octop Bot
  cloud only, ≤ 49); with people the phones default to `mention_only`, do not offer `all_members` (rejected), and
  allow `admin_id: ""`.
- `GET /{gid}/messages?after_id=<last message_id>` → `[{message_id, role:"user"|"assistant"|"error"|"event", agent_id,
  sender_id, from_me, event, text, request_id, created_at}]` ascending. `role:"user"`: `sender_id` = the writer's Lynxce
  id, `from_me` = I wrote it (missing on older servers: mine). Mine on the right; others' on the left with name and
  avatar from Members by `sender_id`. `role:"event"` is a centred system line (`event`: `people` / `bots` = someone
  joined, left, brought or took away Bots → reload Members; also `limit`, `no_progress`, `stopped`, `continued`).
  Messages from people I blocked in Lynxce are left out.
- `POST /{gid}/messages` `{request_id:<uuid>, text, mention_ids:[agent_id], mention_people?:[lynxce_id]}` — blocks
  until all replies finish (timeout ≥ 10 min); idempotent per `request_id`. `mention_ids` = Bots to call (someone
  else's Bot runs as a guest, billed to me; a closed one → 403 `BOT_GROUP_BOT_CLOSED`); `mention_people` only
  notifies. In `mention_only` (or with no admin) a message without a Bot @ runs no Bot. 20 messages per minute per
  person → 429 `BOT_GROUP_RATE_LIMITED`.
- `POST /{gid}/read` (204) moves my read cursor to the newest message (the room calls it when messages arrive).
- `GET /{gid}/drafts` → `[{agent_id, request_id, text}]` (live partial replies)
- `GET|PUT /{gid}/memory` `{text}`, `GET /{gid}/goal` → `{title, criteria, status, stages}` | null. Settings
  (`PATCH /{gid}`), delete, memory edits and the Goal are the owner's (403 `BOT_GROUP_OWNER_ONLY`); the phones show
  memory and the Goal to the owner only.
- Poll messages + drafts every 2.5 s while drafts exist or right after sending, else every 10 s.

**Group people** (协作群, Octop Bot cloud). People are keyed by Lynxce id, the id friends use.
- `GET /{gid}/members` → `{people:[{lynxce_id, display_name, avatar_url, role:"owner"|"member",
  state:"active"|"pending", is_me}], bots:[{agent_id, name, description, avatar:{shape,color,source}, owner_id, mine,
  accepts_guests}], allow_member_invite, can_invite}`. Others' Bots never carry a photo; draw them from
  `shape`/`color`. Older servers 404: show my Bots only.
- `POST /{gid}/people` `{lynxce_ids}` → Members + `pending:[lynxce_id]` (friends who have not opened Octop Bot get a
  Lynxce invitation and join later). Only my friends (`FRIEND_NOT_FRIENDS`), the owner or anyone when
  `allow_member_invite` (`BOT_GROUP_OWNER_ONLY`), ≤ 50 people (`BOT_GROUP_PEOPLE_LIMIT`).
- `DELETE /{gid}/people/{lynxce_id}` (204): the owner removes someone; `POST /{gid}/leave` (204): leave a group I
  joined (the owner deletes instead). Bots a person brought leave with them.
- `POST /{gid}/bots {agent_ids}` → Members: bring my own Bots (a non-owner ≤ 5); `DELETE /{gid}/bots/{agent_id}`
  (204): the Bot's owner or the group owner.
- `PATCH /{gid}` `{allow_member_invite}` (owner): 成员可邀请.
- `POST /{gid}/messages/{message_id}/report` `{reason}` (204); reason is one of 骚扰辱骂, 色情低俗, 诈骗广告, 暴力威胁,
  其他违规 (sent in Chinese). Long-press someone else's message.
- `GET|PUT /groups/bots/{agent_id}/guests` `{accepts_guests}`: my Bot open (default) or closed to others' @
  (Bot editor: 允许别人在群里 @ 它).
- Room labels: a Bot someone else brought is "<owner>的 · <Bot>"; a reply gets 访客 when the turn was not started by
  the Bot's owner (the `user` message with the reply's `request_id` has a `sender_id` other than the Bot's
  `owner_id`; without one, when the Bot is not mine). @ list: people (notify), my Bots (完整能力 · 我付), others'
  Bots (访客 · 我付; disabled 主人未开放 when `accepts_guests` is false). A name two members share is reached only
  by `@id`.
- Directory: `GET /api/octop-bot/activity` → `groups:[{group_id, unread_count, mention_count, last_message}]`
  (`unread_count` counts Bot replies and other people's messages; `mention_count` = unread messages that @ me).
  Show "[有人@我]" before the preview while `mention_count` > 0. Older servers: no activity, show the members.

**Bot profile** (Activity / Library, reached from the Bot editor).
- `GET /api/octop-bot/bots/{id}/upcoming` → `{timezone, jobs:[{id, name, enabled, trigger, schedule, next_run_at, can_toggle}]}`,
  already sorted (enabled by next run, then enabled without a clock time, then paused). `schedule` is one
  localized line in the server timezone ("工作日 8:50", "Every 15 min, 8:00 – 18:45"). Show the first 5, then
  "Show more". The switch is `PATCH /api/agents/{id}/cron/{job id}` `{enabled}` (disabled when `can_toggle` is false),
  then reload.
- `GET /api/octop-bot/bots/{id}/library` → `{files:[{name, path, size, mime, created_at, thread_id, period, url}]}`,
  newest first; group by `period` (`today` / `week` = the last seven days / `older`). `url` is a
  `/api/agents/{id}/workspace/download?path=…` link: fetch it with the session, or on Octop Bot cloud trade it for a
  signed link (`…/download-link`, above).
- Both answer 404 for a Bot that is not the signed-in user's.

**Voice.** `GET /api/voice/active` → `{stt, tts}`. If `stt` is set: `POST /api/voice/stt` multipart
`audio` (file) + `language` (`zh-CN`/`en-US`) → `{text}`. If `tts` is set: `POST /api/voice/tts`
`{text}` → audio bytes. Otherwise use on-device speech recognition and synthesis.

**Octop Bot cloud** (`https://bot.lynxce.cn`, `edition:"cloud"` in server-info; `cloud:true` in `/api/auth/lynxce/status` and in the sign-in response). Every Lynxce account signs in with `/api/auth/lynxce/code` + `/code-login` (or `/login`) and gets its own account; probe it as `.lynxce(claimed: true)`. A phone's "Lynxce account" sign-in goes here when server-info answers `cloud`, otherwise straight to Lynxce (section A). The server keeps the Lynxce session, so the wallet goes through it:

| Purpose | Request | Response |
|---|---|---|
| Balance | `GET /api/octop-bot/wallet?source=cloud` | `{credits, account_id}` |
| Recharge (Android) | `POST /api/octop-bot/wallet/recharge` `{source:"cloud", expected_account_id}` | `{url, expires_at}`; open only `https://admin.lynxce.cn/recharge?token=…` |
| Credit packs (iOS) | `GET /api/octop-bot/wallet/packs` | Lynxce's recharge-packages body (section A) |
| Buy a pack (iOS) | `POST /api/octop-bot/wallet/apple/intent` `{package_id}` → StoreKit → `POST /api/octop-bot/wallet/apple/transaction` `{signed_transaction}` | Lynxce's `{productId, appAccountToken}` / transaction result |
| Enterprise standing | `GET /api/octop-bot/enterprise/discover` (only when server-info has `capabilities.enterprise_offer`) | `{offer, is_enterprise, active, can_manage, organization_name, plan_name, pricing_url, instance_url?, instance_status?}`; `offer:false` = an active plan. Android opens `pricing_url` (https only) with `from=android`; iOS never links to it. `instance_url` (https origin) with `instance_status` `active`/`sleeping` offers to sign in there through the server form; `suspended`/`preparing` only explain; anything else is ignored |
| Company space | `GET /api/enterprise/me` (only when server-info has `enterprise: true`) | `{organization_name, watermark, watermark_label, …}`: Settings shows "A 公司 · 企业空间"; with `watermark` the chat screens draw `watermark_label` and the time. Read again every 5 min and on returning to the foreground |
| Member quota | `GET /api/enterprise/me/quota` (company instance, not `capabilities.enterprise_license`) | `{limited, monthly_credits?, used_credits?, remaining_credits?}`: with `limited`, Settings shows「本月企业额度 used / monthly」 |
| Delete account | `POST /api/octop-bot/account/delete` | `{cooling_days}`; the account is disabled on the server too |
| Open a file a Bot linked to | `POST /api/agents/{id}/workspace/download-link?path=…` (same query as the `…/workspace/download` link in the reply) | `{url, expires_in}`: a signed object-store URL, opened in the system browser |

**Not available to phones** (desktop-shell + loopback only): `/api/octop-bot/lynxce/*`, `/wallet`,
`/cloud/*`, `/api/auth/device/*`, Bot computer control.

## C. Device connectors (Health, Calendar, Reminders)

The phone runs a few tools for its Bots against the system's own data: Apple Health / Health
Connect, the calendar, and Reminders (iOS only; Android has no system to-do store). Both backends
use one tool list, [`src/octop/infra/agents/device_tools.json`](../src/octop/infra/agents/device_tools.json),
copied into the apps by `mobile/scripts/sync-assets.sh` (`device_tools.json` in iOS `Resources/`
and Android `assets/`). Each entry is `{name, capability: health|calendar|reminders, writes, description, parameters}`
where `parameters` is a JSON Schema.

**Settings.** Settings → *Device connectors* lists Health, Calendar and Reminders, all off by
default. Turning one on asks for the system permission (Health: read only; Calendar and Reminders:
full access); if it is denied the switch stays off and the footer offers "Open system settings".
A tool is offered to the Bot only while its capability is on and permitted.

**Running a call.** Arguments follow the schema. Times are ISO 8601; without an offset they are in
the phone's time zone; a bare date is a whole day. The result is a JSON object (see each tool's
description) or `{"error": "<reason>"}` — never throw; the Bot reads the error and carries on.
- `writes:false` tools run as soon as they are asked for, with a tool chip as usual.
- `writes:true` tools wait for the user: the approval card shows a preview (title, time, place,
  list, notes) with Add / Cancel. Cancel = `reject`.
- Health results are daily values only (`device_health_summary`), never raw samples.

**Server mode.** On every `user_turn` send `"device_tools": [names]` — the tools of the connectors
that are on (omit or `[]` when none). The server shows those tools to the model on this thread
until a turn arrives without them. A call pauses the turn like a question: `hitl_required` whose
`action_requests[].name` starts with `device_` and `review_configs[].allowed_decisions` is
`["respond", "reject"]` (`approve` is refused with 400). Run the tools and resume with one decision
per action, in order: `{"type":"respond","message":"<result JSON>"}` or
`{"type":"reject","message":"The user declined."}`. A pause can mix device actions and ordinary
approvals; approving the card answers device actions with `respond` and the others with `approve`.
A pause with only `writes:false` device actions is resumed right away without showing a card.
After reopening a conversation, an open `history.hitl_pending` with device actions is handled the
same way (reads run again, writes show the card).

**Lynxce mode.** The phone runs the tool loop itself with OpenAI function calling. When any tool
is on, the chat body adds `"tools": [{"type":"function","function":{name, description, parameters}}]`
and `"tool_choice":"auto"`, and a system line `"Now: <local ISO time> (<IANA zone>)."`. Stream
`delta.tool_calls[] {index, id, function:{name, arguments}}` (arguments arrive in pieces; join by
`index`). When the stream ends with tool calls, append the assistant message
`{"role":"assistant","content":<text so far or null>,"tool_calls":[…]}` and one
`{"role":"tool","tool_call_id":id,"content":<result JSON>}` per call (a declined write:
`{"error":"The user declined."}`), then request again; at most 6 rounds per turn. Writes pause the
loop for the same card before they run. If the gateway answers 400 to a body with `tools`, retry
once without them. Only the user's text and the final answer are saved to the web-chat session.

## D. Health check-ins (server mode)

Chief can check in on the user's health on its own: the phone copies daily health totals to the
server, and the server's proactive care (`infra/proactive/`) gives them to Chief when it writes a
check-in. Only the user's Chief does this; other Bots never see the uploaded data.

**Settings.** Under Settings → *Device connectors*, while Health is on and the app is signed in to a
server (cloud or self-hosted), a second switch: *Chief checks in on my health* (off by default).
Turning it on first shows a consent sheet: the daily totals of the last 14 days (steps, active
energy, exercise minutes, sleep hours, average and resting heart rate, weight) are stored on that
server, Chief's AI model reads them when it writes a check-in, nothing else is uploaded, and turning
the switch off deletes them. Agree → switch on and upload at once; Cancel → stays off. Turning it
off, turning Health off, or signing out calls `DELETE /api/me/health/days` (best effort) and stops
syncing. The switch is remembered per account.

**Upload.** `PUT /api/me/health/days`

```json
{"timezone": "Asia/Shanghai", "source": "ios",
 "days": [{"date": "2026-12-01", "steps": 8123, "active_energy": 420.5, "exercise_minutes": 35,
           "sleep_hours": 6.8, "heart_rate": 72, "resting_heart_rate": 58, "weight": 63.2}]}
```

- `days`: up to 31 entries, each a local calendar day (`YYYY-MM-DD`) with the same metric keys and
  units as `device_health_summary` (count, kcal, min, h, bpm, bpm, kg). A missing key = no data that
  day; days without any value are left out. The phone sends the last 14 days, today included.
- `source`: `ios` or `android`. `timezone`: the phone's IANA zone.
- The server keeps at most the last 31 days per user (by date), replaces a day it already has, drops
  dates older than that or later than tomorrow, and drops values outside sane ranges.
- `200 {"stored": <days stored>}`. `429` when the user uploads more than 30 times an hour.

`GET /api/me/health/days` → `{"days": [...same shape, oldest first], "updated_at": <unix seconds or null>}`.
`DELETE /api/me/health/days` → `204`, removes all of the user's health days.

**When to sync.** When the app becomes active (at most once every 2 hours) and from background work:
iOS `BGAppRefreshTask` `cn.lynxce.octopbot.health-sync` (earliest begin 4 hours, rescheduled every
run); Android a WorkManager periodic job (6 hours, needs network). Android reads Health Connect in
the background only with `android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND`; ask for it with
the switch when Health Connect offers the feature, otherwise sync only while the app is open.

**Check-in notifications.** `GET /api/me/care-messages?after=<unix seconds>` →
`{"messages": [{"agent_id", "thread_id", "message_id", "text", "pushed_at"}]}`: the user's proactive
messages from any Bot pushed after `after`, oldest first, at most 20. After each sync the phone fetches
those after the last `pushed_at` it has seen (kept per account; on the first run it starts from now
so old ones never notify) and posts one local notification each — title the Bot's name (from the
cached Bot list, else "Octop Bot"), body the text; tapping opens that Bot's chat. The message itself
is already in the Bot's conversation history.

## E. Connectors (server mode)

Settings gets a *Connections* row (server mode only) that opens the user's connectors: the same
third-party accounts the web app manages under Connectors (`src/octop/api/routers/connectors.py`,
catalog `src/octop/infra/connectors/catalog.json`). Connectors belong to the account, not to one
Bot: a connector whose `default_open` is true is offered to every Bot in every chat (a phone
`user_turn` sends no `mcp_servers`, so the server applies the account's `default_open` set).

**Screen.** Two sections.
- *Connected*: `GET /api/connector-instances`, rows whose `can_manage` is true and whose
  `instance_id` does not start with `custom:` (custom MCP servers are managed on the web). Each row:
  a rounded square in the catalog `color` with the name's first character, `display_name`, and a
  line for the state (`status` `active` → "Available in chats" when `default_open`, else "Off in
  chats"; any other status → "Needs attention", in the warning color). Tapping opens a sheet:
  *Use in chats* switch (`PATCH /api/connector-instances/{id}` `{"default_open": bool}`),
  *Test* (`POST /api/connector-instances/{id}/test` → `{"ok": bool, "error"?: str}`; show success or the error), *Reconnect* (runs
  the add flow below and finishes with `PATCH {credentials}` instead of POST), *Disconnect*
  (confirmed; `DELETE /api/connector-instances/{id}`).
- *Add*: `GET /api/connectors/catalog`, entries with `phase == "available"` not connected yet,
  grouped by `category` (the catalog order), each with name and `description`.

**Adding** (the first `display_name` is the catalog `name`; `default_open: true` so the Bots can
use it straight away):
- `oauth2` with `oauth_ready` true: `POST /api/connectors/oauth/start`
  `{"target": {"type": "catalog", "kind": <kind>}}` → `{authorize_url, state_id}`. Open
  `authorize_url` in the system browser sheet (iOS `ASWebAuthenticationSession` with no callback
  scheme, or `SFSafariViewController`; Android Custom Tabs). Poll
  `GET /api/connectors/oauth/pending/{state_id}` every 1.5 s (404 = not yet) for at most 5 minutes
  or until the user closes the sheet; on `status == "ok"` build `credentials` from
  `tokens` (`access_token`, `refresh_token`, `expires_at`, `oauth_client_id`,
  `oauth_client_secret`, `openid`, only those present) and
  `POST /api/connector-instances {kind, display_name, credentials, default_open: true}`.
  Any other status shows `message`.
- A form for: `personal_token` → `token` (secret); `api_key` → `api_key` (secret), plus optional
  `client_id` for `tencent-ima` and `tencent-lexiang`; `imap_app_password` → `email` and
  `password` (secret); `custom_fields` → the entry's `credential_fields` (`text`, `url`,
  `password` = secret, `tags` = comma-separated text sent as a string array; required ones must be
  filled). Trim values and leave out empty ones. The form shows `auth_hint` and a "How to get it"
  link to `guide_url` (opened in the browser). Save → `POST /api/connector-instances`.
- Everything else is set up on the web or desktop app: `oauth2` without `oauth_ready`,
  `auth_code`, `api_credentials`, kinds ending in `-cli`, and `mcp_mode == "stdio"`. Those rows
  show "Set up on the web" and open `guide_url` (or the server's `/connectors` page) in the browser.

Errors use the usual envelope (`message` is localized by `Accept-Language`); show it under the form
or in a toast. A cloud tenant's server refuses private-network URLs in credentials.

## F. Friends and friend chats (server mode)

The server forwards the signed-in account's Lynxce friends and one-to-one Lynxce IM chats
(`src/octop/api/routers/bot_friends.py`). Ids match `[A-Za-z0-9_-]{1,64}`; errors are the usual Octop envelope
with `FRIEND_*` codes and a localized message.

| What | Request | Response |
|------|---------|----------|
| Available? | `GET /api/octop-bot/friends/status` | `{available}`; false without a Lynxce session |
| Friends | `GET /api/octop-bot/friends` | `[{user_id, display_name, avatar_url, same_org, relation, blocked, remark, source, created_at}]` |
| Find by phone | `GET /api/octop-bot/friends/search?phone=` | a card (`relation`: self, friend, pending_out, pending_in, none) or `null` |
| My card | `GET /api/octop-bot/friends/me/card` | `{user_id, display_name, avatar_url, invite_url, qr_payload}` |
| Someone's card | `GET /api/octop-bot/friends/users/{id}` | card |
| Requests | `GET /api/octop-bot/friends/requests?box=inbox\|outbox` | `[{id, direction, peer:card, message, status, created_at}]` |
| Ask | `POST /api/octop-bot/friends/requests` `{to_user_id, message, source?: phone\|qr\|link}` | `{request, auto_accepted}` |
| Answer / withdraw | `POST …/requests/{id}/accept`, `…/reject`, `DELETE …/requests/{id}` | `{ok}` |
| Remark | `PATCH /api/octop-bot/friends/{id}` `{remark}` (≤ 40) | friend |
| Remove | `DELETE /api/octop-bot/friends/{id}` | `{ok}` |
| Block list / block / unblock | `GET …/friends/blocked`, `POST` / `DELETE …/friends/blocked/{id}` | peers / `{ok}` |
| Report | `POST /api/octop-bot/friends/reports` `{user_id, reason, details}`; reason is one of 骚扰辱骂, 色情低俗, 诈骗广告, 暴力威胁, 其他违规 (sent in Chinese) | `{ok}` |
| Chats | `GET /api/octop-bot/friend-chats` | `[{id, peer, last_message:{id, preview, sender_name, created_at}, unread_count, last_message_at, muted}]` |
| Unread | `GET /api/octop-bot/friend-chats/unread` | `{total, friend_requests}` |
| Open a chat | `POST /api/octop-bot/friend-chats/with/{user_id}` | chat |
| Messages | `GET /api/octop-bot/friend-chats/{chat}/messages?limit=30&before=<message id>` | `{items, has_more}` (sort by `created_at`; `before` pages back); message `{id, conversation_id, sender_id, sender_kind: user\|system, content, attachments:[{kind:"image", key, url, name, mime_type, size_bytes, width, height}], client_message_id, recalled, created_at}` |
| Send | `POST …/{chat}/messages` `{content ≤ 4000, client_message_id [A-Za-z0-9_-]{8,64}, images:[{key, name, mime_type, size_bytes, width, height}] ≤ 9}` | message |
| Upload an image | `POST …/{chat}/images` multipart `file` (image, ≤ 20 MB) | attachment with `key` |
| Unsend (2 min) | `POST …/{chat}/messages/{id}/recall` | `{ok}` |
| Mark read | `POST …/{chat}/read` `{up_to_message_id}` | `{ok}` |
| Live events | `GET /api/octop-bot/friend-chats/events` (SSE, `data:` JSON) | `message.created {conversation_id, message}`, `message.recalled {conversation_id, message_id}`, `read.updated`, `conversation.*`, `friend.request`, `friend.accepted`, `heartbeat` |

A message is mine when `sender_kind` is `user` and `sender_id` is not the friend's id.

## N. Notifications (scheduled tasks; friend events via Lynxce)

A scheduled task's result, or the question a paused run asks, notifies the owner's phones even when
the app is closed. Every notification is stored on the server for three days; the server also
pushes it when it holds Octop Bot's credentials (environment only, see
`src/octop/infra/push/senders.py`): APNs `OCTOP_PUSH_APNS_KEY_ID` / `_TEAM_ID` / `_KEY_FILE`
(`.p8`), Umeng `OCTOP_PUSH_UMENG_APP_KEY` / `_MASTER_SECRET` (+ `_CHANNEL_ACTIVITY` for vendor
channels). Self-hosted servers usually have neither, so their phones poll.

| Method | Path | Notes |
|--------|------|-------|
| `POST` | `/api/me/push-devices` | `{platform: ios\|android, token, bundle_id, environment: production\|sandbox, app_version?, device_name?}` → `{push}`. `push: false`: this server cannot push to the phone; poll instead. A token another user had moves to the caller. |
| `DELETE` | `/api/me/push-devices/{token}` | 204; on sign-out. |
| `GET` | `/api/me/notifications?after=` | `{notifications: [{id, kind, title, body, data: {kind, agent_id, thread_id}, created_at}], latest_id}`; ids increase, oldest first, ≤ 20. |

- **Push payload.** APNs: `{aps: {alert: {title, body}, sound, thread-id}, kind, agent_id,
  thread_id, notification_id}`. Umeng: the same fields as string `extra`. Server alerts and the
  polling inbox use generic localized text, without reply text, scheduled results, or custom
  Bot/task names. Tapping opens the signed-in Bot's chat
  at `thread_id` (an empty `thread_id` opens the Bot's chat as it is). Kinds:
  - `cron`: a scheduled task's result, or a question it waits on.
  - `cron_failed`: a scheduled task did not finish (only the first failure in a row; no thread).
  - `reply`: a 1:1 chat reply finished, or paused on a question, after every socket on its thread
    closed (the phone left mid-reply). While the app is open the phone posts its own reply notices.
  On iOS these show a banner while the app is open, except a `reply` for the chat on screen.
- **Polling.** On a new account the first poll only stores `latest_id` (nothing old notifies). Then
  each background refresh (iOS `BGAppRefreshTask` `cn.lynxce.octopbot.notifications`, Android
  WorkManager every 15 minutes) fetches `after=<last id>` and posts one local notification each.
  Polling stops while the server reports `push: true`.
- **Friend messages and requests** come from Lynxce itself, not Octop: `POST /api/me/push-devices`
  also registers the token with the user's Lynxce account (`/api/user/push-devices`), and in direct
  Lynxce mode the app registers there itself (`{platform, token, bundleId, appVersion?,
  deviceName?}`). Lynxce's payload (APNs top-level `data`, Umeng `extra`) is
  `{type: im_message, groupId, kind: direct|group, messageId}`, `{type: friend_request, requestId}`
  or `{type: friend_accepted, userId}`; tapping opens that friend chat or the requests list.
  Lynxce only delivers to bundle ids it allows (today only its own app), so this waits on a Lynxce
  change that accepts `cn.lynxce.octopbot` and `io.github.alisonxx.octopbot`.

## V. Voice calls (server mode)

Real-time phone calls with a Bot (Qwen `qwen-audio-3.1-realtime-flash`). The phone (or the web app)
talks only to the Octop server. The server reaches the model one of two ways (`mode`):

- `lynxce`: through the Lynxce gateway, which holds the model key and bills the account's credits
  (10 credits a minute). Always on Octop Bot cloud; on a local/self-hosted server when its user signed
  in with Lynxce and has no own key.
- `own_key`: local/self-hosted servers only. The server connects straight to Alibaba Cloud DashScope
  with the user's own 千问 API key (stored encrypted on the server, never sent to any client). No
  Lynxce credits; Alibaba bills the key.

With neither, the call button still shows; tapping it explains that local mode needs a 千问 API key
and opens the voice-call settings (`unavailable_code: VOICE_CALL_KEY_REQUIRED`). The phone-only modes
(direct Lynxce gateway, no server) show no call button.

| Purpose | Request | Response |
|---|---|---|
| Voices | `GET /api/voice-call/voices` | `{default, voices:[{id, name, style, gender:"female"\|"male", language:"zh"\|"en", avatar}]}`; `avatar` is a server path (`/api/voice-call/avatars/{id}.webp?v=<hash>`, versioned by content); use the field as is, do not build it |
| Voice avatar | `GET /api/voice-call/avatars/{id}.webp` (no auth) | `image/webp`, 512×512, the voice's portrait; cache by the full URL (a new image gets a new `v`) |
| Voice preview | `GET /api/voice-call/voices/{id}/preview` (Bearer) | `audio/mp4` (AAC, ~5 s); cache by id |
| Call settings | `GET /api/agents/{id}/voice-call` | `{voice, voice_is_default, available, unavailable_code?, credits_per_minute?, mode, credits_left?, greeting}` |
| Change voice | `PUT /api/agents/{id}/voice-call {voice}` (`voice:null` = account default) | same as GET |
| Account default voice | `PUT /api/voice-call/default {voice}` | `{voice}` |
| Call preferences | `GET /api/voice-call/preferences` | `{voice, greeting, mode:"lynxce"\|"own_key"\|"none", own_key:{allowed, configured, key_hint?}, key_help_url}` |
| Change preferences | `PUT /api/voice-call/preferences {voice?, greeting?}` | same as GET |
| Save own 千问 key | `PUT /api/voice-call/own-key {api_key}` | same as preferences; `403 FORBIDDEN` on cloud (`own_key.allowed:false`: hide the key settings) |
| Remove own key | `DELETE /api/voice-call/own-key` | same as preferences |
| Test a key | `POST /api/voice-call/own-key/test {api_key?}` (absent = the saved key) | `{ok, code?, message?}`; `code` is `VOICE_CALL_KEY_INVALID`, `VOICE_CALL_KEY_NO_BALANCE`, `VOICE_CALL_KEY_REQUIRED` or `NETWORK_ERROR`, `message` localized |

`available:false` comes with `unavailable_code` (`LYNXCE_ACCOUNT_REQUIRED`, `VOICE_CALL_UNAVAILABLE`,
`AGENT_NOT_RUNNING`, `VOICE_CALL_KEY_REQUIRED`): keep the call button visible but dimmed; tapping it
shows the localized reason. For `VOICE_CALL_KEY_REQUIRED` the sheet says "本地模式需要配置千问 API Key",
with a button to the voice-call settings and a link to `key_help_url` (the Bailian console).
`credits_per_minute` (Lynxce's rate, 10 since 12-08; null in `own_key` mode and from servers that cannot
tell) is used for the pre-dial balance check only. **Do not show credits on the call screen or the call
card** (user decision 12-08): a call's usage appears in 用量 (source `voice_call`, like chats) and its
credits on the Lynxce credit ledger.

**Before dialing** (`mode:"lynxce"`): `credits_left` is the account's spendable credits (null when the
server could not read it — dial anyway). If it is below `credits_per_minute`, don't dial: show the
top-up sheet as for chats. `greeting:true` means the Bot speaks first as soon as the call connects
(account setting, on by default; "接通后 Bot 先打招呼").

**Call socket.** `wss://<server>/api/agents/{id}/voice-call/ws?token=<jwt>[&thread_id=<tid>][&voice=<id>]`
(resume: add `&call_id=<id>&resume=<token>`). Binary frames are audio only; text frames are JSON.

- Up (phone → server): binary = PCM16LE mono **16 kHz**, 20–100 ms per frame, sent in real time.
  While muted keep sending frames of zeros (the model's VAD and timing need a steady stream).
- Down (server → phone): binary = PCM16LE mono **24 kHz**, the Bot's voice, in order.

Phone → server JSON:

| Frame | Meaning |
|---|---|
| `{"type":"interrupt"}` | Stop the Bot now (tap on the character). |
| `{"type":"voice","voice":"<id>"}` | Change voice mid-call; the server reconnects upstream with the text history (~1 s, `notice reconnecting`/`reconnected`). The new voice is also saved for this Bot. |
| `{"type":"hangup"}` | End the call; the server answers `ended` and closes. |
| `{"type":"ping","t":<ms>}` | Server answers `{"type":"pong","t":<same>}`; RTT > 800 ms or no pong for 3 s → show "网络不佳". Send every 2 s. 4 pings in a row without a pong: the socket is half-open; drop it without a close frame and resume (below). |
| `{"type":"task.confirm","approve":bool}` | The approve / refuse buttons on a task waiting for approval (the user can also just say yes or no). |
| `{"type":"task.cancel"}` | Stop the running task (the 取消 button on the task chip). |

Server → phone JSON:

| Frame | Meaning |
|---|---|
| `{"type":"ready","call_id","resume","voice","input_rate":16000,"output_rate":24000,"thread_id","resumed":bool,"elapsed","max_seconds","credits_per_minute","mode"}` | Start sending audio (on resume, continue the timer from `elapsed`). `credits_per_minute` is the rate Lynxce quoted for this call, or null (`own_key`); not displayed. |
| `{"type":"state","state":"listening"\|"user_speaking"\|"thinking"\|"bot_speaking"}` | Drives the character: listening/user_speaking → `searching`, thinking → `thinking`, bot_speaking → `working`. |
| `{"type":"interrupted"}` | The user cut in: drop every queued Bot sample immediately (also do this on `state:user_speaking`). Audio after this frame belongs to the next reply. |
| `{"type":"user.transcript","id","text","final":bool}` | The user's words; replace the line with the same `id`. A pause splits one sentence into several ids. |
| `{"type":"bot.transcript","id","text","final":bool}` | The Bot's words (full text, not a delta); replace by `id`. Sent once its voice starts, so an answer the user cut off before hearing it never shows. |
| `{"type":"notice","code":"low_balance","minutes_left":n}` · `{"code":"reconnecting"}` · `{"code":"reconnected","voice"}` · `{"code":"time_limit","seconds_left":n}` | Non-fatal banners. |
| `{"type":"error","code","message"}` | Fatal; `message` is localized. Codes: `LYNXCE_ACCOUNT_REQUIRED`, `INSUFFICIENT_CREDITS`, `VOICE_CALL_UNAVAILABLE`, `VOICE_CALL_BUSY`, `AGENT_NOT_FOUND`, `NETWORK_ERROR`, and in `own_key` mode `VOICE_CALL_KEY_REQUIRED`, `VOICE_CALL_KEY_INVALID` (rejected by DashScope), `VOICE_CALL_KEY_NO_BALANCE` (the Alibaba account is in arrears). `INSUFFICIENT_CREDITS` → offer top-up as for chats; the three key codes → offer the voice-call settings. |
| `{"type":"task","task_id","status":"running"\|"confirm"\|"done"\|"failed"\|"cancelled","title","step","summary"}` | The Bot task the call started (see **Tasks** below); the full state each time, replace the chip. Re-sent after a resume. |
| `{"type":"ended","reason":"hangup"\|"balance"\|"time_limit"\|"error"\|"timeout","seconds","thread_id"}` | Last frame, then the server closes the socket; the transcript is already in `thread_id` (refresh that chat). A new call from the same account ends the old one with `reason:"error"`. |

**Tasks.** On a call the Bot can do real work: when the user asks for something that needs its
skills, connectors, files, scheduled tasks, cloud computer or team, the model hands it over and the
server runs it as an ordinary chat turn in the call's thread (the user's words become the user message,
the Bot's answer the reply, as if typed in the chat). One task at a time. The call screen shows one chip:

- `running`: `title` (the task, one line) and `step` (the tool the Bot is using now, localized, may be
  empty), a spinner and a 取消 button (`task.cancel`).
- `confirm`: the task needs approval; `summary` says what (e.g. "发送邮件"). Show 同意 / 拒绝
  (`task.confirm`). The Bot also asks out loud; either way works.
- `done` / `failed` / `cancelled`: `summary` is the start of the answer (or the error); show it for about
  6 seconds, then fold the chip. The full answer is in the chat the call belongs to; the Bot says the gist.

Hanging up does not stop a task: it finishes in the chat, and the server pushes its answer like any
chat reply the user is not watching. The task's model usage counts as chat usage, apart from the call.

**Resume.** If the socket drops without `hangup`, the server keeps the call for 30 s. Reconnect with
`call_id` and `resume` (backoff 0.5, 1, 2, 4 s); `ready` then has `resumed:true` and `elapsed`. After 30 s
the server ends the call and saves the transcript; a late resume gets close code 4404. Hanging up while
reconnecting: open a resume socket only to send `hangup` (best effort, give up after ~3 s), so the server
does not keep (and bill) the call for the rest of the window.

**Close codes.** 4001 auth failed, 4003 not the Bot's owner, 4404 unknown/expired call, 1000 normal.

**After the call** the thread gets a "📞 语音通话 · m:ss" line followed by the call's sentences as normal
user/assistant messages; open that thread (or refresh it) to show them.

Clients that draw a call card read the metadata the server puts on those history entries (top-level
fields of each entry in `GET …/threads/{tid}/history` `messages`; stored in the message's
`additional_kwargs`):

- The "📞" entry (id `call:<call_id>:0`) has `octop_voice_call =
  {call_id, seconds, credits, mode, voice, lines:[{role:"user"|"bot", text}]}`. `credits` is the
  estimate at the call's rate (null in `own_key` mode); do not display it. Draw one card: phone icon,
  "语音通话", duration, the voice's avatar, and the transcript collapsed to two lines with "展开全文".
- Every transcript entry has `octop_voice_call_turn = <call_id>`: hide it when the
  card for that call is drawn. Older clients ignore both fields and show the plain messages.

**Client cues.** Every client plays the same original cue sounds (`mobile/shared/voice-call-tones/*.wav`,
made by `scripts/voice_call_tones.py`): `dialing` (loop while connecting), `connected`, `ended`,
`mute_on`, `mute_off`, `reconnecting`, `reconnected`, `warning` (low balance / time limit), `failed`.
Each pairs with a haptic where the platform has one. Cues obey the ringer/silent switch and Do Not
Disturb (no cue, haptic only), and never play while the Bot is speaking.
