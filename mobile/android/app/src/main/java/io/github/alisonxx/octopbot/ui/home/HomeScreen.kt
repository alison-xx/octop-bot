package io.github.alisonxx.octopbot.ui.home

import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.draw.rotate
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.foundation.layout.heightIn
import androidx.compose.animation.core.animateFloatAsState
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.CloudOff
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.Groups
import androidx.compose.material.icons.rounded.Palette
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.SmartToy
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material.icons.rounded.SystemUpdate
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.app.BalanceState
import io.github.alisonxx.octopbot.app.SessionState
import io.github.alisonxx.octopbot.character.BotCharacter
import io.github.alisonxx.octopbot.character.GroupCharacter
import io.github.alisonxx.octopbot.model.BotMotion
import io.github.alisonxx.octopbot.model.BotProfile
import io.github.alisonxx.octopbot.model.DirectoryLayout
import io.github.alisonxx.octopbot.model.GroupActivity
import io.github.alisonxx.octopbot.model.GroupSummary
import io.github.alisonxx.octopbot.model.Look
import io.github.alisonxx.octopbot.store.BotPreview
import io.github.alisonxx.octopbot.store.Previews
import io.github.alisonxx.octopbot.ui.chat.ChatScreen
import io.github.alisonxx.octopbot.ui.common.AccountAvatar
import io.github.alisonxx.octopbot.ui.common.BalanceText
import io.github.alisonxx.octopbot.ui.common.DrawerButton
import io.github.alisonxx.octopbot.ui.common.LocalDrawerBadge
import io.github.alisonxx.octopbot.ui.common.LocalOpenDrawer
import io.github.alisonxx.octopbot.ui.common.SearchField
import io.github.alisonxx.octopbot.ui.common.accentOf
import io.github.alisonxx.octopbot.ui.common.accountName
import io.github.alisonxx.octopbot.ui.common.relativeTime
import io.github.alisonxx.octopbot.ui.common.rememberHaptics
import io.github.alisonxx.octopbot.ui.friends.AddFriendSheet
import io.github.alisonxx.octopbot.ui.friends.BlockedSheet
import io.github.alisonxx.octopbot.ui.friends.DirectoryTabs
import io.github.alisonxx.octopbot.ui.friends.FriendChatScreen
import io.github.alisonxx.octopbot.ui.friends.FriendProfileScreen
import io.github.alisonxx.octopbot.ui.friends.FriendsDirectory
import io.github.alisonxx.octopbot.ui.friends.RequestsSheet
import io.github.alisonxx.octopbot.ui.group.GroupRoomScreen
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import io.github.alisonxx.octopbot.ui.theme.OctopTheme
import io.github.alisonxx.octopbot.update.UpdatePhase
import io.github.alisonxx.octopbot.update.UpdateSelection
import kotlinx.coroutines.launch

/** Everything the directory shows; separate from the ViewModel so previews can feed it. */
data class DirectoryState(
    val bots: List<BotProfile>,
    val groups: List<GroupSummary>,
    val previews: Map<String, BotPreview>,
    val replying: Set<String>,
    val showGroups: Boolean,
    /** Shown as a banner when a refresh failed and cached Bots are on screen. */
    val error: String? = null,
    /** A newer version, until its banner is closed. */
    val update: UpdateBanner? = null,
    /** Who is signed in, at the foot of the drawer. */
    val accountName: String = "",
    val avatarImage: Any? = null,
    /** The Lynxce wallet; null on a self-hosted server or on the phone alone, which have none. */
    val balance: BalanceState? = null,
    /** The conversation on screen: "bot:<id>" or "group:<id>". */
    val selected: String? = null,
    /** Server mode: each group's @me count and latest message. */
    val groupActivity: Map<String, GroupActivity> = emptyMap(),
    /** Server mode: the web sidebar's sections and pins. */
    val layout: DirectoryLayout = DirectoryLayout(),
)

data class UpdateBanner(val version: String, val versionCode: Int, val urgent: Boolean, val phase: UpdatePhase)

/**
 * The signed-in app, laid out like bot.lynxce.cn on a phone: the open conversation fills the screen and the Bot
 * directory slides in from the left (Chief, groups, Bots, then the account, which opens Settings).
 */
@Composable
fun HomeScreen(
    model: AppViewModel,
    onEditBot: (String) -> Unit,
    onNewBot: () -> Unit,
    onSettings: () -> Unit,
    onVoice: (String) -> Unit,
    onCall: () -> Unit = {},
) {
    var newGroup by rememberSaveable { mutableStateOf(false) }
    /** "bot:<id>" or "group:<id>"; null follows the last Bot (Chief on a first launch). */
    var current by rememberSaveable { mutableStateOf<String?>(null) }
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val session by model.session.collectAsStateWithLifecycle()
    val backend = (session as? SessionState.Ready)?.backend ?: return
    val bots by model.bots.collectAsStateWithLifecycle()
    val groups by model.groups.collectAsStateWithLifecycle()
    val groupActivity by model.groupActivity.collectAsStateWithLifecycle()
    val layout by model.layout.collectAsStateWithLifecycle()
    val previews by model.previews.collectAsStateWithLifecycle()
    val replying by model.replying.collectAsStateWithLifecycle()
    val lastBot by model.lastBotId.collectAsStateWithLifecycle()
    val error by model.directoryError.collectAsStateWithLifecycle()
    val refreshing by model.refreshing.collectAsStateWithLifecycle()
    val update by model.update.collectAsStateWithLifecycle()
    val dismissedUpdate by model.dismissedUpdate.collectAsStateWithLifecycle()
    val balance by model.balance.collectAsStateWithLifecycle()
    val photo by model.accountPhoto.collectAsStateWithLifecycle()
    val friendsApi by model.friends.api.collectAsStateWithLifecycle()
    val friendList by model.friends.friends.collectAsStateWithLifecycle()
    val friendChats by model.friends.chats.collectAsStateWithLifecycle()
    val pendingRequests by model.friends.pendingRequests.collectAsStateWithLifecycle()
    val friendsLoaded by model.friends.loaded.collectAsStateWithLifecycle()
    val friendsBadge by model.friends.badge.collectAsStateWithLifecycle()
    var friendsTab by rememberSaveable { mutableStateOf(false) }
    var friendSheet by rememberSaveable { mutableStateOf<String?>(null) }
    val friendsOn = friendsApi != null
    // A deleted Bot or group falls back to the last Bot, then Chief; friends' pages need friends.
    val shown = current?.takeIf { route ->
        when {
            route.startsWith("bot:") -> bots.any { "bot:" + it.id == route }
            route.startsWith("group:") -> groups.any { "group:" + it.id == route }
            route.startsWith("friend:") || route.startsWith("profile:") -> friendsOn
            else -> false
        }
    } ?: (lastBot?.takeIf { id -> bots.any { it.id == id } } ?: bots.firstOrNull { it.isChief }?.id ?: bots.firstOrNull()?.id)
        ?.let { "bot:$it" }
    fun closeDrawer() = scope.launch { drawer.close() }
    fun openFriendPage(route: String) {
        current = route
        closeDrawer()
    }
    BackHandler(drawer.isOpen) { closeDrawer() }
    ModalNavigationDrawer(
        drawerState = drawer,
        drawerContent = {
            ModalDrawerSheet(
                drawerContainerColor = LocalPalette.current.sidebar,
                drawerShape = RectangleShape,
                windowInsets = androidx.compose.foundation.layout.WindowInsets(0),
                modifier = Modifier.width(320.dp),
            ) {
                Directory(
                    state = DirectoryState(
                        bots = bots,
                        groups = groups,
                        previews = previews,
                        replying = replying,
                        showGroups = backend.supportsGroups,
                        error = error,
                        update = update.offer?.takeIf { UpdateSelection.showBanner(it, dismissedUpdate) }
                            ?.let { UpdateBanner(it.version, it.versionCode, it.urgent, update.phase) },
                        accountName = photo?.name ?: accountName(backend),
                        avatarImage = photo?.localImage ?: photo?.url,
                        balance = balance,
                        selected = shown,
                        groupActivity = groupActivity,
                        layout = layout,
                    ),
                    onToggleSection = model::toggleSection,
                    refreshing = refreshing,
                    onRefresh = {
                        model.refreshDirectory()
                        model.friends.refreshAll()
                    },
                    friendsBadge = if (friendsOn) friendsBadge else null,
                    friendsTab = friendsTab && friendsOn,
                    onFriendsTab = { friendsTab = it },
                    friendsContent = { query ->
                        FriendsDirectory(
                            friends = friendList,
                            chats = friendChats,
                            pendingRequests = pendingRequests,
                            loaded = friendsLoaded,
                            query = query,
                            selected = shown,
                            onChat = { openFriendPage("friend:$it") },
                            onProfile = { openFriendPage("profile:$it") },
                            onRequests = { friendSheet = "requests"; closeDrawer() },
                            onAdd = { friendSheet = "add"; closeDrawer() },
                            onBlocked = { friendSheet = "blocked"; closeDrawer() },
                        )
                    },
                    onOpenBot = {
                        model.noteBotOpened(it)
                        current = "bot:$it"
                        closeDrawer()
                    },
                    onOpenGroup = {
                        current = "group:$it"
                        closeDrawer()
                    },
                    onEditBot = onEditBot,
                    onNewBot = onNewBot,
                    onSettings = onSettings,
                    onVoice = { botId -> if (bots.firstOrNull { it.id == botId }?.canSend == true) onVoice(botId) },
                    onDeleteBot = model::deleteBot,
                    onNewGroup = { newGroup = true },
                    onUpdate = model::startUpdate,
                    onCancelUpdate = model::cancelUpdateDownload,
                    onDismissUpdate = { model.dismissUpdate(it) },
                    onRetryBalance = model::refreshBalance,
                    onRetryBot = model::retryBot,
                )
            }
        },
    ) {
        CompositionLocalProvider(
            LocalOpenDrawer provides { scope.launch { drawer.open() } },
            LocalDrawerBadge provides (friendsOn && friendsBadge > 0),
        ) {
            when {
                shown?.startsWith("bot:") == true -> key(shown) {
                    val id = shown.removePrefix("bot:")
                    ChatScreen(model, id, onBack = {}, onEditBot = { onEditBot(id) }, onVoice = { onVoice(id) }, onCall = onCall)
                }
                shown?.startsWith("group:") == true -> key(shown) {
                    GroupRoomScreen(model, shown.removePrefix("group:"), onBack = {})
                }
                shown?.startsWith("friend:") == true -> key(shown) {
                    val id = shown.removePrefix("friend:")
                    FriendChatScreen(model, id, onProfile = { current = "profile:$id" })
                }
                shown?.startsWith("profile:") == true -> key(shown) {
                    FriendProfileScreen(
                        model,
                        shown.removePrefix("profile:"),
                        onChat = { current = "friend:$it" },
                        onRequests = { friendSheet = "requests" },
                    )
                }
                else -> Waiting(error, onRetry = model::refreshDirectory)
            }
        }
    }
    if (newGroup) {
        NewGroupSheet(
            bots,
            // Friends join groups only where the friends feature is on (Octop Bot cloud).
            friends = friendList.takeIf { friendsOn },
            onCreate = { model.createGroup(it.name, it.bots, it.people, it.adminId, it.replyMode) },
            onDismiss = { newGroup = false },
        )
    }
    when (friendSheet.takeIf { friendsOn }) {
        "add" -> AddFriendSheet(model, onDismiss = { friendSheet = null }, onOpenProfile = { openFriendPage("profile:$it") })
        "requests" -> RequestsSheet(model, onDismiss = { friendSheet = null }, onProfile = { openFriendPage("profile:$it") })
        "blocked" -> BlockedSheet(model, onDismiss = { friendSheet = null })
    }
}

/** While the first Bots load (or could not), with the drawer button still there. */
@Composable
private fun Waiting(error: String?, onRetry: () -> Unit) {
    val palette = LocalPalette.current
    Box(Modifier.fillMaxSize()) {
        Box(Modifier.statusBarsPadding().padding(4.dp)) { LocalOpenDrawer.current?.let { DrawerButton(it) } }
        Column(Modifier.align(Alignment.Center).padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            if (error == null) {
                CircularProgressIndicator(Modifier.size(28.dp), strokeWidth = 2.dp)
            } else {
                Icon(Icons.Rounded.CloudOff, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(36.dp))
                Spacer(Modifier.height(12.dp))
                Text(error, style = MaterialTheme.typography.bodyMedium, color = palette.secondary)
                TextButton(onClick = onRetry) { Text(stringResource(R.string.chat_retry)) }
            }
        }
    }
}

/** The Bot directory in the drawer: Chief on a tile of its own, the server's groups, every other Bot, the account. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Directory(
    state: DirectoryState,
    refreshing: Boolean,
    onRefresh: () -> Unit,
    onOpenBot: (String) -> Unit,
    onOpenGroup: (String) -> Unit,
    onEditBot: (String) -> Unit,
    onNewBot: () -> Unit,
    onSettings: () -> Unit,
    onVoice: (String) -> Unit,
    onDeleteBot: (BotProfile) -> Unit,
    onNewGroup: () -> Unit,
    onUpdate: () -> Unit = {},
    onCancelUpdate: () -> Unit = {},
    /** The version code whose banner was closed. */
    onDismissUpdate: (Int) -> Unit = {},
    onRetryBalance: () -> Unit = {},
    onRetryBot: (BotProfile) -> Unit = {},
    /** Opens or folds one of the owner's sections. */
    onToggleSection: (String) -> Unit = {},
    /** The red count on the 好友 switch; null hides the switch (no friends on this account). */
    friendsBadge: Int? = null,
    friendsTab: Boolean = false,
    onFriendsTab: (Boolean) -> Unit = {},
    /** The 好友 side, filtered by the search text. */
    friendsContent: @Composable (query: String) -> Unit = {},
) {
    val palette = LocalPalette.current
    var query by rememberSaveable { mutableStateOf("") }
    var searching by rememberSaveable { mutableStateOf(false) }
    val trimmedQuery = query.trim()
    val bots = Previews.directoryOrder(state.bots, state.previews).filter { bot ->
        trimmedQuery.isEmpty() ||
            bot.name.contains(trimmedQuery, ignoreCase = true) ||
            bot.subtitle?.contains(trimmedQuery, ignoreCase = true) == true ||
            state.previews[bot.id]?.text?.contains(trimmedQuery, ignoreCase = true) == true
    }
    val groups = state.groups.filter { group ->
        trimmedQuery.isEmpty() ||
            group.name.contains(trimmedQuery, ignoreCase = true) ||
            group.memberIds.any { id ->
                state.bots.firstOrNull { it.id == id }?.name?.contains(trimmedQuery, ignoreCase = true) == true
            }
    }
    val chief = bots.firstOrNull { it.isChief }
    val others = bots.filter { !it.isChief }
    var deleting by remember { mutableStateOf<BotProfile?>(null) }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 4.dp, top = 4.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            BotCharacter(Look.chief, 26.dp, seed = "drawer")
            Spacer(Modifier.width(6.dp))
            Text("Octop Bot", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            IconButton(onClick = {
                searching = !searching
                if (!searching) query = ""
            }) {
                Icon(if (searching) Icons.Rounded.Close else Icons.Rounded.Search, contentDescription = stringResource(R.string.home_search))
            }
            // On a server "+" also creates groups.
            var addMenu by remember { mutableStateOf(false) }
            Box {
                IconButton(onClick = { if (state.showGroups) addMenu = true else onNewBot() }) {
                    Icon(Icons.Rounded.Add, contentDescription = stringResource(R.string.bot_new))
                }
                DropdownMenu(expanded = addMenu, onDismissRequest = { addMenu = false }) {
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.bot_new)) },
                        leadingIcon = { Icon(Icons.Rounded.SmartToy, null) },
                        onClick = { addMenu = false; onNewBot() },
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.groups_new)) },
                        leadingIcon = { Icon(Icons.Rounded.Groups, null) },
                        onClick = { addMenu = false; onNewGroup() },
                    )
                }
            }
        }
        AnimatedVisibility(searching) {
            SearchField(
                query = query,
                onQueryChange = { query = it },
                placeholder = stringResource(R.string.home_search),
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
            )
        }
        if (friendsBadge != null) {
            DirectoryTabs(friendsTab, friendsBadge, onFriendsTab, Modifier.padding(horizontal = 12.dp, vertical = 4.dp))
        }
        state.update?.let { UpdateBannerRow(it, onUpdate, onCancelUpdate, onDismiss = { onDismissUpdate(it.versionCode) }) }
        state.error?.takeIf { !friendsTab }?.let { ErrorBanner(it, onRetry = onRefresh) }
        PullToRefreshBox(isRefreshing = refreshing, onRefresh = onRefresh, modifier = Modifier.weight(1f)) {
            if (friendsTab) friendsContent(query) else LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 8.dp, end = 8.dp, top = 4.dp, bottom = 12.dp)) {
                chief?.let { bot ->
                    item(key = bot.id) {
                        Box(Modifier.fillMaxWidth().padding(vertical = 6.dp), contentAlignment = Alignment.Center) {
                            ChiefTile(
                                bot = bot,
                                unread = state.previews[bot.id]?.unread == true && bot.id !in state.replying,
                                replying = bot.id in state.replying,
                                selected = state.selected == "bot:" + bot.id,
                                onClick = { onOpenBot(bot.id) },
                                menu = { dismiss -> BotMenu(bot, state, dismiss, onEditBot, onVoice) { deleting = it } },
                            )
                        }
                    }
                }
                if (state.showGroups && state.groups.isEmpty() && query.isBlank()) {
                    item(key = "groups-header") { DrawerSection(stringResource(R.string.groups_title), 0) }
                    item(key = "groups-empty") {
                        Text(
                            stringResource(R.string.groups_empty),
                            style = MaterialTheme.typography.bodySmall,
                            color = palette.secondary,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        )
                    }
                }
                // Pinned, groups, the owner's sections, then Bots in none, as on the web.
                val blocks = state.layout.blocks(others, if (state.showGroups) groups else emptyList(), searching = trimmedQuery.isNotEmpty())
                for (block in blocks) {
                    item(key = "header-" + block.key) {
                        when (block.kind) {
                            DirectoryLayout.Kind.Pinned -> DrawerSection(stringResource(R.string.home_pinned), block.entries.size)
                            DirectoryLayout.Kind.Groups -> DrawerSection(stringResource(R.string.groups_title), block.entries.size)
                            DirectoryLayout.Kind.Bots -> DrawerSection(stringResource(R.string.home_bots), block.entries.size)
                            DirectoryLayout.Kind.Section -> SectionHeader(
                                block,
                                // Up to three of its Bots, counting the members of its groups.
                                faces = block.entries.flatMap { entry ->
                                    when (entry) {
                                        is DirectoryLayout.Entry.Bot -> listOf(entry.bot)
                                        is DirectoryLayout.Entry.Group -> entry.group.memberIds.mapNotNull { id -> state.bots.firstOrNull { it.id == id } }
                                    }
                                }.distinctBy { it.id }.take(3).map { it.id to it.look },
                                unread = block.entries.count { entry ->
                                    when (entry) {
                                        is DirectoryLayout.Entry.Bot -> state.previews[entry.bot.id]?.unread == true
                                        is DirectoryLayout.Entry.Group -> (state.groupActivity[entry.group.id]?.unread ?: 0) > 0
                                    }
                                },
                                folding = trimmedQuery.isEmpty(),
                                onToggle = { onToggleSection(block.name) },
                            )
                        }
                    }
                    if (!block.collapsed) items(block.entries, key = { block.key + "/" + it.key }) { entry ->
                        when (entry) {
                            is DirectoryLayout.Entry.Group -> {
                                val group = entry.group
                                GroupRow(
                                    group,
                                    group.memberIds.mapNotNull { id -> state.bots.firstOrNull { it.id == id } },
                                    state.groupActivity[group.id],
                                    selected = state.selected == "group:" + group.id,
                                    onClick = { onOpenGroup(group.id) },
                                    // A team's own chat under the team's heading: don't repeat the name.
                                    title = if (block.kind == DirectoryLayout.Kind.Section && group.name == block.name) {
                                        stringResource(R.string.home_team_chat)
                                    } else {
                                        group.name
                                    },
                                )
                            }
                            is DirectoryLayout.Entry.Bot -> {
                                val bot = entry.bot
                                BotRow(
                                    bot = bot,
                                    preview = state.previews[bot.id],
                                    replying = bot.id in state.replying,
                                    selected = state.selected == "bot:" + bot.id,
                                    onClick = { onOpenBot(bot.id) },
                                    onRetry = { onRetryBot(bot) },
                                    menu = { dismiss -> BotMenu(bot, state, dismiss, onEditBot, onVoice) { deleting = it } },
                                )
                            }
                        }
                    }
                }
                if (query.isNotBlank() && bots.isEmpty() && (!state.showGroups || groups.isEmpty())) {
                    item {
                        Text(stringResource(R.string.home_no_match), color = palette.secondary,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 16.dp))
                    }
                }
            }
        }
        HorizontalDivider(color = palette.hairline)
        AccountRow(state, onSettings, onRetryBalance)
    }
    deleting?.let { bot ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            text = { Text(stringResource(R.string.bot_delete_confirm, bot.name)) },
            confirmButton = {
                TextButton(onClick = { deleting = null; onDeleteBot(bot) }) {
                    Text(stringResource(R.string.common_delete), color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text(stringResource(R.string.common_cancel)) } },
        )
    }
}

/** Who is signed in, with the Lynxce balance; opens Settings. */
@Composable
private fun AccountRow(state: DirectoryState, onSettings: () -> Unit, onRetryBalance: () -> Unit) {
    val palette = LocalPalette.current
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onSettings)
            .navigationBarsPadding()
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        AccountAvatar(state.accountName, state.avatarImage, 34.dp)
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(state.accountName, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            state.balance?.let { balance ->
                if (balance == BalanceState.Failed) {
                    Text(
                        stringResource(R.string.chat_retry),
                        style = MaterialTheme.typography.bodySmall,
                        color = palette.accent,
                        modifier = Modifier.clickable(onClick = onRetryBalance),
                    )
                } else {
                    BalanceText(balance, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        Icon(Icons.Rounded.Settings, contentDescription = stringResource(R.string.settings_title), tint = palette.secondary)
    }
}

@Composable
private fun DrawerSection(title: String, count: Int) {
    Row(Modifier.padding(start = 10.dp, top = 16.dp, bottom = 4.dp).semantics(mergeDescendants = true) { heading() }) {
        Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = LocalPalette.current.text)
        Spacer(Modifier.width(6.dp))
        Text(count.toString(), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = LocalPalette.current.secondary)
    }
}

/**
 * One of the owner's sections (a team, a project): tap to fold it, here and on the web. Folded, it shows a few of its
 * Bots ([faces]) and how many entries are unread. [folding] is false while searching: every match stays visible.
 */
@Composable
private fun SectionHeader(
    block: DirectoryLayout.Block,
    faces: List<Pair<String, Look>>,
    unread: Int,
    folding: Boolean,
    onToggle: () -> Unit,
) {
    val palette = LocalPalette.current
    val state = stringResource(if (block.collapsed) R.string.home_section_collapsed else R.string.home_section_expanded)
    val rotation by animateFloatAsState(if (block.collapsed) 0f else 90f, label = "chevron")
    Row(
        Modifier
            .fillMaxWidth()
            .padding(top = 8.dp)
            .clip(RoundedCornerShape(12.dp))
            .clickable(enabled = folding, onClick = onToggle)
            .heightIn(min = 40.dp)
            .padding(horizontal = 6.dp)
            .semantics(mergeDescendants = true) {
                heading()
                stateDescription = state
            },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Rounded.ChevronRight,
            contentDescription = null,
            tint = palette.secondary.copy(alpha = if (folding) 1f else 0.4f),
            modifier = Modifier.size(20.dp).rotate(rotation),
        )
        Spacer(Modifier.width(6.dp))
        sectionTint(block.color)?.let { tint ->
            Box(Modifier.size(8.dp).background(tint, CircleShape))
            Spacer(Modifier.width(8.dp))
        }
        Text(
            block.name,
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.SemiBold,
            color = palette.text,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f, fill = false),
        )
        Spacer(Modifier.width(6.dp))
        Text(block.entries.size.toString(), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = palette.secondary)
        Spacer(Modifier.weight(1f))
        if (block.collapsed) {
            Row(horizontalArrangement = Arrangement.spacedBy((-6).dp)) {
                faces.forEach { (id, look) -> BotCharacter(look, 20.dp, seed = id) }
            }
            if (unread > 0) {
                Spacer(Modifier.width(6.dp))
                Text(
                    if (unread > 99) "99+" else unread.toString(),
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Bold,
                    color = palette.onAccent,
                    modifier = Modifier.background(palette.accent, CircleShape).padding(horizontal = 6.dp, vertical = 1.dp),
                )
            }
            Spacer(Modifier.width(4.dp))
        }
    }
}

/** The web's section colors. */
private fun sectionTint(name: String?): Color? = when (name) {
    "blue" -> Color(0xFF3879D9)
    "orange" -> Color(0xFFD98032)
    "green" -> Color(0xFF28865D)
    "purple" -> Color(0xFF8E57C9)
    "pink" -> Color(0xFFCD5988)
    else -> null
}

/** Long-press on a Bot: mark read, edit, voice, delete. */
@Composable
private fun BotMenu(
    bot: BotProfile,
    state: DirectoryState,
    dismiss: () -> Unit,
    onEditBot: (String) -> Unit,
    onVoice: (String) -> Unit,
    onDelete: (BotProfile) -> Unit,
) {
    DropdownMenuItem(
        text = { Text(stringResource(R.string.bot_edit)) },
        leadingIcon = { Icon(Icons.Rounded.Palette, null) },
        onClick = { dismiss(); onEditBot(bot.id) },
    )
    DropdownMenuItem(
        text = { Text(stringResource(R.string.voice_title)) },
        leadingIcon = { Icon(Icons.Rounded.GraphicEq, null) },
        enabled = bot.canSend,
        onClick = { dismiss(); onVoice(bot.id) },
    )
    if (bot.isLocal) {
        DropdownMenuItem(
            text = { Text(stringResource(R.string.bot_delete), color = MaterialTheme.colorScheme.error) },
            leadingIcon = { Icon(Icons.Rounded.Delete, null, tint = MaterialTheme.colorScheme.error) },
            onClick = { dismiss(); onDelete(bot) },
        )
    }
}

/** Chief at the top of the drawer: its character on a tile, the name under it. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ChiefTile(
    bot: BotProfile,
    unread: Boolean,
    replying: Boolean,
    selected: Boolean,
    onClick: () -> Unit,
    menu: @Composable (dismiss: () -> Unit) -> Unit,
) {
    val palette = LocalPalette.current
    val haptics = rememberHaptics()
    val accent = accentOf(bot.look)
    var open by remember { mutableStateOf(false) }
    Box {
        Column(
            Modifier
                .size(116.dp)
                .clip(RoundedCornerShape(22.dp))
                .background(palette.raised)
                .border(1.5.dp, if (selected) accent.copy(alpha = 0.7f) else Color.Transparent, RoundedCornerShape(22.dp))
                .combinedClickable(onClick = onClick, onLongClick = { haptics.longPress(); open = true }),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Box {
                BotCharacter(bot.look, 64.dp, motion = if (replying) BotMotion.Working else BotMotion.Idle, seed = bot.id)
                Box(
                    Modifier
                        .align(Alignment.BottomEnd)
                        .size(18.dp)
                        .clip(CircleShape)
                        .background(palette.raised)
                        .padding(2.dp)
                        .clip(CircleShape)
                        .background(Color(0xFFFF9500)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Rounded.Star, contentDescription = null, tint = Color.White, modifier = Modifier.size(10.dp))
                }
            }
            Spacer(Modifier.height(4.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(bot.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                if (unread) {
                    Spacer(Modifier.width(4.dp))
                    Box(Modifier.size(7.dp).clip(CircleShape).background(accent))
                }
            }
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) { menu { open = false } }
    }
}

/** One Bot in the drawer: its character, name, and what it last said (or is doing). */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun BotRow(
    bot: BotProfile,
    preview: BotPreview?,
    replying: Boolean,
    selected: Boolean,
    onClick: () -> Unit,
    onRetry: () -> Unit,
    menu: @Composable (dismiss: () -> Unit) -> Unit,
) {
    val palette = LocalPalette.current
    val haptics = rememberHaptics()
    val accent = accentOf(bot.look)
    val unread = preview?.unread == true && !replying
    val failed = !bot.isLocal && bot.state == "failed"
    var open by remember { mutableStateOf(false) }
    Box {
        Row(
            Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(if (selected) palette.raised else Color.Transparent)
                .combinedClickable(onClick = onClick, onLongClick = { haptics.longPress(); open = true })
                .padding(horizontal = 10.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            BotCharacter(bot.look, 40.dp, motion = if (replying) BotMotion.Working else BotMotion.Idle, seed = bot.id)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(bot.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(
                    // Previews saved by older versions may still hold Markdown marks.
                    when {
                        failed -> stringResource(R.string.bot_start_failed)
                        !bot.isLocal && bot.preparing -> stringResource(R.string.bot_preparing)
                        replying -> stringResource(R.string.chat_replying)
                        else -> preview?.text?.let(Previews::snippet) ?: bot.subtitle.orEmpty()
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = when {
                        replying -> accent
                        unread -> palette.text
                        else -> palette.secondary
                    },
                    fontWeight = if (unread) FontWeight.Medium else null,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Spacer(Modifier.width(6.dp))
            when {
                failed -> TextButton(onClick = onRetry) { Text(stringResource(R.string.chat_retry)) }
                unread -> {
                    val label = stringResource(R.string.home_unread)
                    Box(Modifier.size(9.dp).clip(CircleShape).background(accent).semantics { contentDescription = label })
                }
                preview != null -> Text(relativeTime(preview.at), style = MaterialTheme.typography.labelSmall, color = palette.secondary)
            }
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, offset = DpOffset(56.dp, 0.dp)) { menu { open = false } }
    }
}

@Composable
private fun GroupRow(
    group: GroupSummary,
    members: List<BotProfile>,
    activity: GroupActivity?,
    selected: Boolean,
    onClick: () -> Unit,
    title: String = group.name,
) {
    val palette = LocalPalette.current
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(if (selected) palette.raised else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        GroupCharacter(members.map { it.id to it.look }, 40.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val preview = activity?.lastText ?: if (members.isNotEmpty()) {
                members.joinToString(" · ") { it.name }
            } else {
                pluralStringResource(R.plurals.groups_member_count, group.memberIds.size, group.memberIds.size)
            }
            val mentioned = stringResource(R.string.groups_mentioned_me)
            Text(
                if ((activity?.mentionCount ?: 0) > 0) {
                    buildAnnotatedString {
                        withStyle(SpanStyle(color = MaterialTheme.colorScheme.error)) { append(mentioned) }
                        append(" ")
                        append(preview)
                    }
                } else {
                    AnnotatedString(preview)
                },
                style = MaterialTheme.typography.bodySmall,
                color = palette.secondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ErrorBanner(message: String, onRetry: () -> Unit) {
    val palette = LocalPalette.current
    Row(
        Modifier
            .padding(horizontal = 12.dp, vertical = 6.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(palette.raised)
            .padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Rounded.CloudOff, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(10.dp))
        Text(message, style = MaterialTheme.typography.bodyMedium, color = palette.secondary, modifier = Modifier.weight(1f))
        TextButton(onClick = onRetry) { Text(stringResource(R.string.chat_retry)) }
    }
}

/** "Version X is available" with Update, download progress, and a close button that hides this version for good. */
@Composable
private fun UpdateBannerRow(banner: UpdateBanner, onUpdate: () -> Unit, onCancel: () -> Unit, onDismiss: () -> Unit) {
    val palette = LocalPalette.current
    val phase = banner.phase
    Column(
        Modifier
            .padding(horizontal = 12.dp, vertical = 6.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(palette.raised)
            .padding(start = 12.dp, top = 4.dp, bottom = 4.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Rounded.SystemUpdate,
                contentDescription = null,
                tint = if (banner.urgent) MaterialTheme.colorScheme.error else palette.text,
                modifier = Modifier.size(20.dp),
            )
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    stringResource(if (banner.urgent) R.string.update_banner_urgent else R.string.update_banner, banner.version),
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.SemiBold,
                    color = palette.text,
                )
                val detail = when (phase) {
                    is UpdatePhase.Downloading -> if (phase.percent < 0) {
                        stringResource(R.string.update_status_downloading_plain)
                    } else {
                        stringResource(R.string.update_status_downloading, phase.percent)
                    }
                    is UpdatePhase.DownloadFailed -> stringResource(
                        if (phase.integrity) R.string.update_status_verify_failed else R.string.update_status_download_failed,
                    )
                    else -> null
                }
                detail?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = palette.secondary) }
            }
            when (phase) {
                is UpdatePhase.Downloading -> TextButton(onClick = onCancel) { Text(stringResource(R.string.common_cancel)) }
                is UpdatePhase.DownloadFailed -> TextButton(onClick = onUpdate) { Text(stringResource(R.string.chat_retry)) }
                else -> TextButton(onClick = onUpdate) { Text(stringResource(R.string.update_action)) }
            }
            IconButton(onClick = onDismiss) {
                Icon(Icons.Rounded.Close, contentDescription = stringResource(R.string.common_close), tint = palette.secondary)
            }
        }
        if (phase is UpdatePhase.Downloading) {
            val progress = Modifier.fillMaxWidth().padding(end = 12.dp, top = 2.dp, bottom = 6.dp)
            if (phase.percent < 0) {
                LinearProgressIndicator(progress, color = palette.text, trackColor = palette.hairline)
            } else {
                LinearProgressIndicator(
                    progress = { phase.percent / 100f },
                    modifier = progress,
                    color = palette.text,
                    trackColor = palette.hairline,
                )
            }
        }
    }
}

private val previewBots = listOf(
    BotProfile("chief", "Chief", "Your main assistant", Look.chief, isChief = true),
    BotProfile("researcher", "Researcher", "Research and analysis", Look("acorn", "green")),
    BotProfile("engineer", "Engineer", "Code and debugging", Look("beacon", "cobalt")),
    BotProfile("translator", "Translator", "Translation", Look("wave", "sky")),
    BotProfile("writer", "Writer", "Drafting and editing", Look("cushion", "violet")),
    BotProfile("companion", "Buddy", "Just chat", Look("bunny", "tangerine")),
)

@Preview(showBackground = true, backgroundColor = 0xFF000000, heightDp = 800, widthDp = 320)
@Composable
private fun DirectoryPreview() {
    val now = System.currentTimeMillis()
    OctopTheme(dark = true) {
        Directory(
            state = DirectoryState(
                bots = previewBots,
                groups = listOf(GroupSummary("g1", "Launch crew", "chief", listOf("chief", "researcher", "engineer"))),
                previews = mapOf(
                    "chief" to BotPreview("Here's a plan for your week, split into three focus blocks.", now - 4 * 60_000),
                    "engineer" to BotPreview("The crash comes from a null adapter in onResume().", now - 3 * 3_600_000, unread = true),
                ),
                replying = setOf("researcher"),
                showGroups = true,
                update = UpdateBanner("0.2.0", 2, urgent = false, phase = UpdatePhase.Downloading(42)),
                accountName = "Octo",
                selected = "bot:chief",
            ),
            refreshing = false,
            onRefresh = {},
            onOpenBot = {},
            onOpenGroup = {},
            onEditBot = {},
            onNewBot = {},
            onSettings = {},
            onVoice = {},
            onDeleteBot = {},
            onNewGroup = {},
        )
    }
}
