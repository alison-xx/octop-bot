package io.github.alisonxx.octopbot.model

/**
 * The owner's directory sections and pins (`sections` / `pinned` of `/api/octop-bot/workspace`), the same layout the
 * web app's sidebar shows. Entries are keyed `bot:<id>` and `group:<id>`.
 */
data class DirectoryLayout(
    val sections: List<Section> = emptyList(),
    val pinned: List<String> = emptyList(),
    val revision: Long = 0,
) {
    /** [color]: blue, orange, green, purple or pink. */
    data class Section(val name: String, val items: List<String>, val collapsed: Boolean = false, val color: String? = null)

    /** One Bot or group in the drawer. */
    sealed interface Entry {
        val key: String

        data class Bot(val bot: BotProfile) : Entry {
            override val key get() = "bot:" + bot.id
        }

        data class Group(val group: GroupSummary) : Entry {
            override val key get() = "group:" + group.id
        }
    }

    enum class Kind { Pinned, Groups, Section, Bots }

    /** A drawer heading and what sits under it; [name] is the section's own name, empty for the fixed blocks. */
    data class Block(
        val kind: Kind,
        val entries: List<Entry>,
        val name: String = "",
        val color: String? = null,
        val collapsed: Boolean = false,
    ) {
        val key: String get() = if (kind == Kind.Section) "section:$name" else kind.name
    }

    /**
     * The web sidebar's order: pinned, groups, each section, then Bots in no section. [bots] excludes Chief and is
     * already in the drawer's order; pinned entries lead every block. Blocks with nothing to show are left out. While
     * [searching], sections stay open so every match is visible.
     */
    fun blocks(bots: List<BotProfile>, groups: List<GroupSummary>, searching: Boolean = false): List<Block> {
        val pins = pinned.toSet()
        val assigned = sections.flatMap { it.items }.toSet()
        val groupEntries = groups.map { Entry.Group(it) }
        val botEntries = bots.map { Entry.Bot(it) }
        val loose = groupEntries + botEntries
        val blocks = mutableListOf(
            Block(Kind.Pinned, loose.filter { it.key in pins && it.key !in assigned }),
            Block(Kind.Groups, groupEntries.filter { it.key !in pins && it.key !in assigned }),
        )
        for (section in sections) {
            val members = section.items.toSet()
            // Group chats first, then Bots, each in the drawer's order.
            val (pinnedHere, rest) = loose.filter { it.key in members }.partition { it.key in pins }
            blocks += Block(Kind.Section, pinnedHere + rest, section.name, section.color, section.collapsed && !searching)
        }
        blocks += Block(Kind.Bots, botEntries.filter { it.key !in pins && it.key !in assigned })
        return blocks.filter { it.entries.isNotEmpty() }
    }
}
