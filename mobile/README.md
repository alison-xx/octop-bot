# Octop Bot for iOS and Android

Native phone clients for Octop Bot: SwiftUI (`ios/`) and Jetpack Compose (`android/`).
They share no code, only this design and the wire contract in [PROTOCOL.md](PROTOCOL.md).

## Ways to connect

The start page follows the desktop sign-in (brand banner with Chief, then the Lynxce account): one
"phone or email" field whose icon follows what is typed, a code field with "Get code" inside it, and
a "Sign in with password" link to switch. A new phone or email is registered on first sign-in. There
is no third-party sign-in on the phones. Below a divider: "Use without signing in", and "Connect my own
server" as a quiet link at the bottom. Signing in with a field missing shakes that field and focuses it.

1. **Lynxce account (default).** Sign in with a 灵策智算 phone/email and a code or password. When Octop Bot
   cloud (`https://bot.lynxce.cn`) answers, the phone signs in there and gets the cloud's Bots, groups and
   schedules; otherwise it talks to the Lynxce model gateway directly, with Bots defined on the phone and
   conversations synced to the account.
2. **Without signing in.** The user picks a model first (their own vendor API key, or Ollama / LM Studio
   on a computer on the same Wi-Fi), then gets the phone's Bots. The phone calls that OpenAI-compatible
   endpoint itself: nothing goes through Lynxce or the cloud, and conversations stay on the phone
   (`DeviceBackend`). The vendor list ships with the app (`own-key-vendors.json`, made from the server's
   catalog by `scripts/vendor-catalog.py`, OpenAI-protocol vendors only). Keys are sealed on the phone
   (iOS Keychain, Android Keystore) and checked with the vendor's `/models` before they are kept.
3. **Your own server.** Enter the URL of an Octop Bot web/NAS build and sign in with the Lynxce account
   that owns it (or the local password). You then get that server's Bots, their tools, skills, memory and
   MCP connectors, and Bot groups.

### Settings → Models

Three groups, like the desktop:

- **灵策智算 · 积分.** Direct Lynxce: "Auto" and the Lynxce models, plus 积分与充值 (App Store purchase on
  iOS, the recharge Custom Tab on Android). Octop Bot cloud: a line saying chats are paid with credits.
  Not signed in: "Sign in to Lynxce" (back to the start page; keys and chats stay). While a cloud
  user chats on their own key, "Use Lynxce models" goes back to credits (`DELETE
  /api/octop-bot/model-keys/in-use`; the key is kept).
  On a self-hosted server this group is **这台服务器 · 管理员配置** instead: the models the server's admin
  set up, with "Use the server's models" to leave one's own key the same way.
- **我的 API Key · 厂商直接收费.** On Octop Bot cloud and on a self-hosted server the keys live on the
  server (`/api/octop-bot/model-keys`, docs/octop-bot-cloud-plan.md §12.9; errors come back localized;
  only a self-hosted server's admins may add a custom URL); otherwise they stay on the phone. Each row:
  vendor logo, name, `****` + last four and the model count, then the model in use (green dot) or "Use" with the key's models; swipe or the trash button removes it.
  "Add" opens the add sheet: vendors grouped by company (Tencent Cloud, Bailian, Ark, DeepSeek, Zhipu,
  Kimi, MiniMax, SiliconFlow first, "More vendors" for the rest, a custom OpenAI-compatible URL where
  allowed), then the plan and key with the endpoint and a "Get a key" link, then the models found.
  A key the vendor refuses (401/403) shows "The vendor rejected this key"; a vendor's quota error during
  a chat is an ordinary error, never the Lynxce top-up card, and never signs the user out.
- **本地模型 · 免费** (phone only). Ollama or LM Studio by address (`192.168.1.8` → `:11434/v1`); the
  phone talks to it directly. Not shown when signed in to a server, which runs the chat itself.

After registration, the mobile apps show the trial credits actually granted by Lynxce. When the login response includes an expiry, the account card keeps the UTC date for that session. Older server responses and restored sessions skip this notice.

The chat balance warning appears below 1,000 credits. Closing it hides it for that wallet for 24 hours,
across app restarts. Out-of-credits cards follow the server's code and `details`: chat, images and video
show what the step needs and the balance, starting a cloud computer shows what it needs, and a computer
paused for credits says its files are kept; missing details fall back to the generic text. A personal API
key's balance error points to the provider and never shows our top-up. Android: the first shortage adds a
one-time note on top-ups versus monthly member credits; top-up from a card sends `need` (rounded up) and
`reason` to the cloud checkout, other entry points send neither, and direct Lynxce checkout opens the
top-up tab (`tab=boost`) after the URL check. iOS: the card offers only the App Store packs, and only
while `CreditPurchases.inApp` is on (off in this build); no web checkout or external links.

The desktop app's built-in server listens on `127.0.0.1` only, so phones connect to a NAS/Docker
deployment (`deploy/docker`, `fnos/`), not to the desktop app.

## Design

Grok-style: dark-first, chat-first, one big character.

- **Colors.** Follow the system theme. Dark: background `#000000`, surface `#141416`, raised
  `#1E1E22`, hairline `#2A2A30`, text `#F4F4F5`, secondary `#9A9AA3`. Light: `#FFFFFF`, `#F4F4F5`,
  `#ECECEF`, `#E4E4E7`, `#111113`, `#6B6B73`. Accent = the current Bot's ink (`inks[color][0]`).
- **Launch.** One piece of art, `splash_art` (the coral octopus with the built-in role characters
  around it, generated with Lynxce `gpt-image-2.5`, transparent PNG), on the launch background
  (black in dark mode, white in light). iOS: `LaunchScreen.storyboard` shows the art at 240 pt,
  centered in the whole screen (plain bundled `Launch/LaunchSplash@Nx.png`: asset-catalog images did not
  render into the launch snapshot; the in-app screen uses the `LaunchArt` asset); Android 12+: `core-splashscreen` with `splash_art` as the icon (288 dp canvas, art
  inside the 192 dp circle, no icon background). The app's first screen then shows the same art in the
  same place and fades in "Octop Bot" and the tagline below it, while the directory loads (at most
  1.2 s, never an artificial delay), then crossfades to Home or the sign-in screen.
- **Home = Bot directory.** Like a messenger full of characters: large title "Octop Bot", account
  button (Settings) on the left, `+` on the right (New Bot; on a server also New group). Chief is
  pinned first, then the other Bots — each row is its animated character (52 pt, `working` while that
  Bot is replying), name, last reply snippet (cached on the device; else the Bot's subtitle) and time.
  Server mode adds a Groups section with member-character clusters. Long-press a row: edit look (and
  persona/delete for phone-local Bots), voice mode. A floating waveform button opens voice mode with
  the last Bot. Every Bot keeps its own live chat, so several can reply at once.
  A server Bot being imported shows “Getting ready…” in place of its preview; a Bot whose agent
  failed (`state` "failed", which also covers a missing or broken model) shows "Couldn't start" and Retry. The directory refreshes every 1.5 seconds while any Bot is
  preparing and the app is in the foreground. Older servers and phone-local Bots remain ready.
- **Chat screen** (pushed from the directory). Top bar: back · mini character + name ("Replying…"
  while it works; tap to edit the look) · history (that Bot's conversations as a sheet: New chat,
  swipe to delete) · voice · new chat.
  Empty conversation: the character at 168 pt breathing in the center, "I'm {name}" and its subtitle,
  then 3 suggestion chips.
  Messages: user = right-aligned bubble (surface color, 20 pt radius); assistant = no bubble,
  full-width Markdown with a 26 pt character beside the first line; a collapsible "Thought for a
  moment" row for reasoning; small chips for tool steps ("Using web_search…" / "Used web_search").
  Long-press a message: copy, read aloud, retry (assistant, last one).
  While a server Bot is preparing or failed, the composer and voice entry are disabled. The chat
  shows "This Bot is getting ready…", or "Couldn't start" with the server's `last_error` under it and
  Retry; it becomes available after a refresh.
- **Composer.** Floating pill at the bottom: `+` (photo library / camera) · multiline field ("Ask
  anything") · mic when empty / send (filled arrow) when there is text / stop (square) while
  streaming. Picked photos show as removable thumbnails above the field.
- **Character motion.** idle = breathe + blink; reply streaming = `working` (bob); reasoning =
  `thinking` (lean); voice listening = `searching` (scan + pupils look around); waiting for the user =
  `waiting` (nod). Chief is the octopus mascot bitmap (`octop-mascot.webp`) animated with the same
  transforms; every other Bot is drawn from `characters.json` (see below).
- **Bot editor.** Live character preview on top, name and persona (phone-local Bots, and any new Bot),
  shape grid (all shapes in `characters.json`), color swatches (all `inks`, `aurora` uses the gradient).
  On a server a new Bot is created there (`POST /api/agents`) and existing Bots change only their look.
- **Voice mode.** The waveform button in the top bar opens a full-screen view: the character large in
  the center, tap the big round button to talk, tap again to send. The transcript appears, the reply
  streams in and is read aloud; the character listens (`searching`) and talks (`working`).
- **Group room** (server mode). Timeline with each Bot's character and name over its messages, live
  drafts shown as streaming bubbles, `@` in the composer opens a member list and inserts `@Name`
  (sent as `mention_ids`). Header shows member characters; info sheet shows goal and shared memory.
  New group: name + pick members; Chief (or the first member) is the admin.
  On Octop Bot cloud with friends available, a group can also hold Lynxce friends (协作群): the new
  group sheet switches 好友 | 我的 Bot, replies default to 被 @ 时回复, other people's messages sit on the
  left with their name, Bots I don't own show "<owner>的 · <Bot>" and a 访客 tag, `@` lists people
  (`mention_people`) and Bots (`mention_ids`), long-press reports a message, and the info sheet manages
  people and Bots (invite friends, bring my Bots, remove, leave). The directory marks "[有人@我]".
- **Friends** (Octop Bot cloud, where every Lynxce sign-in on the phones goes, or a server whose account signed
  in with Lynxce; the drawer asks `GET /api/octop-bot/friends/status` and shows nothing new when it says
  `available:false`, or on the phone without an account). The same friends and one-to-one chats as the web and the Lynxce app
  ([PROTOCOL.md](PROTOCOL.md) §F); copy follows the web's `botFriends.*` strings.
  - *Drawer.* Under the header a two-way switch "Bot · 好友"; the 好友 side carries a red count of unread
    friend messages (muted chats excluded) plus pending requests, capped at 99, and the title bar's drawer
    button shows a red dot while that count is above zero. The 好友 side lists three rows (新的朋友 with the
    pending count, 添加好友, 黑名单), then 最近聊天 (peer avatar, remark or name, last preview, time, unread
    count), then every friend A–Z by remark or name (Chinese by pinyin initial, "#" last).
  - *Friend chat* (opens in the main area like a Bot). Title bar: drawer · avatar + name · profile.
    Theirs on the left with the avatar, mine on the right in the accent bubble; images in the bubble (tap to
    view); system lines and "你撤回了一条消息 / {name} 撤回了一条消息" centred. "Show earlier messages" at the
    top loads 30 more. Long-press: copy; on my message within 2 minutes, unsend; on theirs, report.
    Composer: photo button · field ("发消息给 {name}") · emoji · send. The emoji button swaps the keyboard for a
    panel of common emoji (the same list on iOS, Android and the web) with a delete key; the keyboard button,
    tapping the field or tapping the messages closes it. Sending shows the bubble at once ("发送中…") with
    a fresh `client_message_id`; a failed send removes it and puts the text back. While on screen the chat is
    marked read up to its newest message.
  - *Profile* (main area): avatar, remark or name ("昵称：…" under a remark), how you met, then Message,
    a remark field with Save; Remove friend, Block / Unblock (each confirmed) and Report. A stranger's card
    shows Add friend with an optional note, or "去处理" when they asked first.
  - *Sheets.* 添加好友: Find (phone number search, or paste an invite link
    `lynxce://friend/<id>` / `https://download.lynxce.cn/f/<id>`) and My card (QR of `qr_payload`, the invite
    link with Copy and Share). 新的朋友: Received / Sent with Accept, Decline, Withdraw. 黑名单 with Unblock.
    Report: the five reasons and optional details.
  - *Live updates.* While the app is in the foreground it holds the events stream and reconnects after
    2 s, doubling to 30 s; while it is down the chat list is polled every 30 s. `friend.*` events reload the
    friends, every event reloads the chat list (debounced), and the open chat applies `message.created`
    and `message.recalled` for its own conversation. A 403 on the stream hides the 好友 side.
- **Settings.** A grouped list, top to bottom:
  - *Account card* (not a row). Signed in to Lynxce: avatar, account name, membership tier and
    Lynxce id, the balance in large type with the part that expires (and when) and the permanent part,
    and "Credits and usage". Until Lynxce's member profile arrives only the name and total show.
    Android adds renew/join and top-up buttons that open the website's pricing page (top-up opens its
    packs, `#credits`); its 个人中心 link stays hidden until the website's account centre is live
    (`ACCOUNT_CENTRE_OPEN`). iOS has no 个人中心 entry and never mentions the website (App Store 3.1.1).
    Otherwise: Chief character 56 pt, account name and connection line ("this phone" or the server's
    host:port).
  - *Enterprise* (Octop Bot cloud, only when server-info has `capabilities.enterprise_offer`): one row,
    "开通企业版" / "Get Enterprise", or "企业版" / "Enterprise" with the company's name once its plan is
    active. The page reads `GET /api/octop-bot/enterprise/discover`: a personal account sees the benefits,
    and on Android "See plans", which opens `pricing_url` (the website's enterprise plans) with
    `from=android`; a lapsed company plan adds a renewal notice, worded for owners/admins
    (`can_manage`) or for members; an active plan shows its status only. The copy mirrors the web's
    `botSettings.enterprise.*`. iOS has no plans button and no footnote: it describes the plans only
    and never mentions the website (App Store 3.1.1).
    Once discover names the company's own space (`instance_url` + `instance_status`), both apps show
    its state (`botSettings.enterprise.instance.*`); for `active` and `sleeping` they add "进入企业空间" /
    "Open the enterprise space". After a confirmation it signs out of the personal space and opens the
    server form filled in with `instance_url`, where the member signs in with their Lynxce account
    (code or password); a non-member gets the server's `ENTERPRISE_NOT_MEMBER` message there. "Switch
    account or server" leads back to the personal space.
  - *Enterprise space* (signed in to a company's own instance, server-info `enterprise: true`): the
    enterprise row becomes "A 公司 · 企业空间" / "A · Enterprise space", named by
    `GET /api/enterprise/me` (`organization_name`).
    Members sign in to a company's instance in the system browser: when server-info has
    `sign_in == ["lynxce_browser"]` (or the code form gets 403 `ENTERPRISE_BROWSER_SIGN_IN`), the server
    form shows one button, 「用灵策企业账号登录」 / "Sign in with your company's Lynxce account". It opens
    `/api/enterprise/login?client=app` (iOS: a non-ephemeral `ASWebAuthenticationSession`, because the
    state lives in a cookie; Android: a Custom Tab), which returns to `octop-bot://enterprise-login`
    with `#code=` or `#error=`. Android catches the return in `EnterpriseLoginReturnActivity`, which
    hands it to `MainActivity` and closes the tab. The one-time code is traded for a token at
    `/api/auth/oidc/exchange`; an `#error=` reason shows as `enterprise.login.error.*`.
    When the company turned the watermark on (`/me` `watermark`), the chat screens carry
    `watermark_label` (「姓名 · 账号」) and the phone's time, tiled at -22° like the web's, faint and
    untouchable. `/me` is read again every five minutes and whenever the app comes back to the
    foreground, so an administrator's switch reaches open phones; a failed read keeps what is shown.
    On a hosted company instance (not a private deployment, server-info `capabilities.enterprise_license`)
    a member with a monthly quota also sees "本月企业额度 37.50 / 100" / "Company quota this month",
    from `GET /api/enterprise/me/quota`; sharing the company credits (`limited: false`) shows nothing.
  - *General*: language (follow system / 简体中文 / English — switches live, also drives
    `Accept-Language` and speech recognition), appearance (follow system / dark / light), chat text
    size (small / standard / large = 0.9 / 1.0 / 1.15 × body), haptics (on by default).
  - *Chat*: model (Settings → Models above, with the model in use as the row's value;
    each model's name), expand reasoning by default (off), read replies aloud (off), speaking speed
    (slow / normal / fast = 0.85 / 1.0 / 1.2; applies to the backend voice and the system voice).
  - *Connections* (server mode only): the account's third-party connectors — connected ones with
    "Use in chats", test, reconnect and disconnect; add OAuth or key-based ones on the phone, the rest
    open "Set up on the web" ([PROTOCOL.md](PROTOCOL.md) §E). Android shows it as a row in *Chat*
    below the model and signs in to OAuth ones in a Custom Tab.
  - *Device connectors*: Health (read only), Calendar and Reminders (iOS; Android has Health and
    Calendar), each off until switched on, which asks for the system permission. Bots then read these
    on request and write only after a preview card is confirmed ([PROTOCOL.md](PROTOCOL.md) §C).
    iOS builds Health in again: `project.yml` sets the `HEALTH_CONNECTOR` Swift flag, the app has the
    HealthKit entitlement and `NSHealthShareUsageDescription`, so archiving needs a profile with
    HealthKit and the privacy policy must cover health data.
  - *Chief checks in on my health* (under Health, server mode only, off by default, remembered per
    account): after a consent sheet, the phone uploads the last 14 days' daily totals to the server
    and shows Chief's check-ins as notifications that open the Bot's chat. It syncs when the app
    becomes active (at most every 2 hours) and in the background: iOS `BGAppRefreshTask`
    `cn.lynxce.octopbot.health-sync`; Android a 6-hour WorkManager job that reads Health Connect only
    with the background-read permission (asked for with the switch when offered). Turning it or
    Health off, or signing out, deletes the server's copy ([PROTOCOL.md](PROTOCOL.md) §D).
  - *Notifications*: notify when a reply finishes. If the system permission is denied, the footer
    says so and offers "Open system settings".
  - *Storage*: "Clear local cache" (reply previews, unread marks, temporary voice and image files;
    keeps sign-in and the remembered server address), with a confirmation.
  - *Account*: signed in as, connection (server: full address, tap to copy), "Switch account or
    server" (signs out and returns to the first screen; for a server, reopens the server sheet with
    the address filled), "Sign out" (destructive, confirmed; also clears previews and unread marks).
  - *About*: version "1.0.0 (1)", project page (GitHub), report a problem (GitHub new issue), Lynxce
    website.
- **Polish.** Home has a search field and swipe actions (edit look, voice, delete phone-local Bot) and an
  inline banner when a refresh fails. Chat shows a "jump to latest" button when scrolled up, follows the
  stream only while at the bottom, gives built-in Bots their own suggestion chips, collapses more than two
  tool steps into "Used N tools · M steps", and shows the server's localized tool names
  (`GET /api/i18n/tools`). Haptics on send / reply done / copy. The server sheet remembers the last
  address, tries https then http when no scheme is typed, and focuses the next field.
- **Details.**
  - *Directory order and unread.* Chief stays pinned; the other Bots sort by their last reply (newest
    first), then directory order. A reply that finishes while that Bot's chat is not on screen marks
    it unread: an accent dot after the time and the preview in the primary color, semibold. Opening
    the chat clears it. Unread marks are kept with the previews.
  - *Chat top bar.* Under the Bot's name: "Replying…" / "Thinking…" while it works, otherwise the open
    conversation's title (one line, secondary).
  - *Reply actions.* Under every finished assistant reply a row of small icon buttons (secondary
    color): copy, read aloud (becomes stop while speaking), share, and retry on the last reply.
    Long-press keeps the same menu. A user message long-press offers copy and "Edit" (puts the text
    back into the composer).
  - *Time separators.* Before the first message, and before any message more than 10 minutes after
    the previous one, a centered caption: today "14:05", yesterday "Yesterday 14:05", this year
    "Nov 20 14:05", older with the year. Same in group rooms.
  - *Images.* Tapping an image in a message opens a full-screen viewer (pinch to zoom, double-tap to
    zoom, share, close / swipe down).
  - *Files* (server mode). Files a Bot sends (`send_file_to_user`) or links to show under the reply as
    cards, like Grok: a page glyph whose bottom band is colored by type (red PDF, blue Word, green
    Excel/CSV, orange PowerPoint, purple archives, gray otherwise) with the type on it, the name
    shortened in the middle with the extension kept, and the size (`HEAD` on the download link).
    Pictures are the card themselves (rounded 16, at most 320 wide); a PDF shows its first page and a
    small CSV / text file its first lines (iOS draws thumbnails with Quick Look). Several files scroll
    sideways. Tap opens the file (iOS Quick Look, Android "Open with"); long-press offers share and
    save (Files on iOS, Downloads on Android).
  - *Errors.* The chat error banner hides by itself after 4 s or on tap; a microphone failure shown
    in the composer clears after 4 s too.
  - *History sheet.* A search field (titles), conversations grouped into Today / Yesterday / Previous
    7 days / Earlier, a checkmark on the open one, swipe to delete.
  - *Group room.* Time separators, long-press copy on any message, haptic on send. Sending is never
    disabled while earlier posts wait for replies; a post that fails stays in the timeline marked
    "Not sent — tap to retry" (same `request_id`, so the server never doubles it). Poll with
    `after_id` = the last server message id, never a local echo's id.
  - *Never block the user.* Typing and sending always work. While a reply streams, the send button
    shows when there is text (stop when the field is empty); the message is queued, shown as a dashed
    "Queued" bubble that can be cancelled, and sent when the reply ends. A newer reply run never lets
    a cancelled older one change its state.
  - *Questions and approvals* (server mode; PROTOCOL.md B "Questions and approvals"). A card docks
    above the composer: question card (choices / multi-choice / free text, "You decide", close) or
    approval card (action, description, key args, Approve / Reject). Typing in the composer answers an
    open question, or declines an open approval with that text as the reason. A centered caption notes
    "Approved: …" / "Declined: …". Paused or finished replies never leave a tool chip spinning.
  - *Bot editor.* A shuffle button under the preview picks a random shape and color; phone-local Bots
    get a "Delete Bot" button at the bottom (confirmed).
  - Text size, reasoning default, haptics and speaking speed from Settings apply everywhere at once.
- **Notifications.** When a reply finishes while the app is in the background, post a local
  notification with the Bot's name and the first line. Scheduled-task results and questions reach
  the phone while the app is closed (PROTOCOL.md §N): iOS through APNs, Android through Umeng
  U-Push (works in mainland China; no Firebase), both only when the server holds Octop Bot's keys;
  otherwise the app polls the server in background refreshes. The token is registered with the
  server and with Lynxce (`/api/user/push-devices`), which pushes friend messages and requests
  itself once it accepts this app. Tapping opens that Bot's chat.

### Characters

`characters.json` (copied from `dashboard/src/vendor/ds-bot`, Apache-2.0, see
`dashboard/public/licenses/ds-bot.txt`) has `shapes`, `inks` and `gradients`. Each shape is drawn in
a 100×100 box, `evenodd` fill:

1. `body` filled with `inks[color][0]` (or the `aurora` linear gradient from (18,10) to (78,92));
2. each `paints` entry `[d, color, opacity]`;
3. `shade` in black at 7 %; `light` in white at 36 %;
4. for each eye `[x, y, w, h, angleDeg]`: translate (x,y), rotate angle, a capsule `w×h` (radius
   `w/2`) in `#FFFCF5`, and a pupil ellipse at (`0.07w`, `0.05h`) with radii (`0.28w`, `0.22h`) in
   `#2D2833` (pupils only when the character is ≥ 24 pt).

Paths use only absolute `M`, relative `l` and `z`, with compact numbers (`-.4`, `.1`).
Animations (period, transform-origin 50 % 84 %): breathe 3.8–4.9 s `translateY(-2%) scale(1.012,1.027)`;
blink every 5.8 s (eyes scaleY → 0.12 for ~120 ms); bob 1.05 s `translateY(-4%) scale(.99,1.025)`;
think 2.8 s rotate −4°; scan 2.2 s ±3 % x with pupils shifting; nod 3.8 s small rotate.
Seed the phase from the Bot id so a row of Bots doesn't move in lockstep.

### Soft characters

Servers built from the newer dashboard give Bots soft, flat characters (`orb`, `heart`, `sparkle`,
`drop`, `cloud`, `bean`, from `dashboard/src/pages/OctopBot/softShapes.ts`). `soft-characters.json`
(made by `scripts/soft-characters.py`, run by `sync-assets.sh`) holds them as `{shapes: {id: {body, eyes,
flat: true}}, inks: {id: [light, dark]}}`. Merge like the dashboard: soft shapes first, then DS shapes;
soft inks override DS inks of the same name and come first in pickers. A flat shape is the body in its
ink plus plain white capsule eyes (no shade, light or pupils). Every ink uses its second color in dark
mode (soft `black` is white there).

### Built-in Bots (Lynxce mode)

| id | Name zh / en | Look | Persona (zh; en is the translation) |
|---|---|---|---|
| chief | Chief | octopus | 你是 Chief，Octop Bot 的主助理。回答准确、简洁、友好，需要时分步骤说明。 |
| researcher | 研究员 / Researcher | acorn · green | 你是研究员。先澄清问题，再给出有依据、结构清晰的分析，注明不确定之处。 |
| engineer | 工程师 / Engineer | beacon · cobalt | 你是资深软件工程师。给出可运行的代码和简明解释，指出边界情况。 |
| translator | 翻译官 / Translator | wave · sky | 你是专业翻译。中文译成地道英文，其他语言译成中文，保留格式，只输出译文。 |
| writer | 写作助手 / Writer | cushion · violet | 你是写作助手。帮用户起草、润色和改写文字，语气自然，贴合用户要的风格。 |
| companion | 小伙伴 / Buddy | bunny · tangerine | 你是一个温暖、幽默的聊天伙伴。像朋友一样轻松交流，记住对话里用户说过的事。 |

Subtitles: Chief "你的主助理 / Your main assistant"; researcher "查资料、做分析 / Research and
analysis"; engineer "写代码、排查问题 / Code and debugging"; translator "中英互译 / Translation";
writer "起草与润色 / Drafting and editing"; companion "随便聊聊 / Just chat".

## Build and run

```bash
mobile/scripts/sync-assets.sh          # after characters.json or the mascot changes
```

**iOS** (Xcode 26+, iOS 17+). The project is generated from `ios/project.yml` with XcodeGen and the
generated `OctopBot.xcodeproj` is committed.

```bash
cd mobile/ios && xcodegen generate
xcodebuild -project mobile/ios/OctopBot.xcodeproj -scheme OctopBot -destination 'platform=iOS Simulator,name=iPhone 17' test
```

**Android** (JDK 17, Android SDK 36, min SDK 26).

```bash
cd mobile/android && ./gradlew testDebugUnitTest assembleDebug
```

Application id / bundle id: iOS `cn.lynxce.octopbot`, Android `io.github.alisonxx.octopbot`.
