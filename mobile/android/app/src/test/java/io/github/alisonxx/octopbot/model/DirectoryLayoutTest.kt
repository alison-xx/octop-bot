package io.github.alisonxx.octopbot.model

import io.github.alisonxx.octopbot.net.Http
import io.github.alisonxx.octopbot.net.ServerProtocol
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DirectoryLayoutTest {
    private fun bot(id: String) = BotProfile(id, id, look = Look("acorn", "violet"))
    private fun group(id: String) = GroupSummary(id, id, adminId = null, memberIds = emptyList())

    @Test fun blocksFollowTheWebSidebar() {
        val layout = ServerProtocol.layout(
            Http.parse(
                """{"revision": 4, "pinned": ["bot:p", "bot:s2"], "sections": [
                    {"name": "Shop", "items": ["bot:s1", "group:team", "bot:s2", "bot:gone"], "color": "orange"},
                    {"name": "Trade", "items": ["bot:t1"], "collapsed": true},
                    {"name": "Empty", "items": []}]}""",
            ),
        )
        assertEquals(4L, layout.revision)
        val blocks = layout.blocks(
            listOf(bot("s1"), bot("loose"), bot("p"), bot("s2"), bot("t1")),
            listOf(group("team"), group("trip")),
        )
        assertEquals(listOf("Pinned", "Groups", "section:Shop", "section:Trade", "Bots"), blocks.map { it.key })
        assertEquals(listOf("bot:p"), blocks[0].entries.map { it.key })
        assertEquals(listOf("group:trip"), blocks[1].entries.map { it.key })
        // Pinned first, then group chats, then Bots; a stale key is ignored.
        assertEquals(listOf("bot:s2", "group:team", "bot:s1"), blocks[2].entries.map { it.key })
        assertEquals("orange", blocks[2].color)
        assertTrue(blocks[3].collapsed)
        assertEquals(listOf("bot:loose"), blocks[4].entries.map { it.key })
    }

    @Test fun searchKeepsSectionsOpenAndDropsEmptyOnes() {
        val layout = DirectoryLayout(sections = listOf(DirectoryLayout.Section("Trade", listOf("bot:t1"), collapsed = true)))
        val found = layout.blocks(listOf(bot("t1")), emptyList(), searching = true)
        assertEquals(listOf("section:Trade"), found.map { it.key })
        assertFalse(found[0].collapsed)
        assertTrue(layout.blocks(emptyList(), emptyList(), searching = true).isEmpty())
    }

    @Test fun noLayoutKeepsGroupsThenBots() {
        assertEquals(listOf("Groups", "Bots"), DirectoryLayout().blocks(listOf(bot("a")), listOf(group("g"))).map { it.key })
    }

    @Test fun layoutBodyRoundTrips() {
        val layout = DirectoryLayout(
            sections = listOf(DirectoryLayout.Section("Shop", listOf("bot:a"), collapsed = true, color = "pink"), DirectoryLayout.Section("Plain", emptyList())),
            pinned = listOf("group:g"),
            revision = 2,
        )
        val body = ServerProtocol.layoutBody(layout)
        assertEquals(layout, ServerProtocol.layout(body))
        assertFalse("color" in body.toString().substringAfter("Plain"))
    }
}
