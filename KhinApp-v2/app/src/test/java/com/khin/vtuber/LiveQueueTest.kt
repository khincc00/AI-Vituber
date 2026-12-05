package com.khin.vtuber

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveQueueTest {
    private fun u(id: String) = TikTokUser(id, id)

    @Test
    fun giftsThenGifterCommentsThenOthersThenGreetings() {
        val q = LiveQueue(greetIntervalMs = 0, batchFrom = 100)
        repeat(12) { q.addComment(u("biasa$it"), "halo $it") }
        assertFalse(q.addJoin(u("andi")))              // never gifted: not greeted
        q.addGift(u("budi"), "Rose", 1, streaking = true) // combo still running
        q.addComment(u("budi"), "kak semangat")
        q.addGift(u("budi"), "Rose", 5, streaking = false)
        assertTrue(q.addJoin(u("budi")))

        val full = generateSequence { q.next() }.toList()
        val out = full.map { it.lineSequence().first() }
        assertTrue(out[0].startsWith("Ada gift masuk di live: penonton bernama budi ngasih gift 'Rose' sebanyak 5"))
        assertTrue(out[1].startsWith("budi (dia pendukung live, udah kirim gift) komen: \"kak semangat\""))
        for (i in 0 until 12) assertTrue(out[2 + i].startsWith("biasa$i (belum pernah kirim gift) komen: \"halo $i\""))
        assertTrue(out[14].startsWith("Pendukung (pernah kirim gift) baru masuk"))
        assertTrue(full[14].contains("- budi: udah ngasih Rose (total 5 gift)"))
        assertTrue(full[14].contains("terakhir komen: \"kak semangat\""))
        assertEquals(15, out.size)
        assertFalse(out.any { it.contains("andi") })
        assertNull(q.next())
    }

    @Test
    fun greetingsWaitForInterval() {
        var t = 0L
        val q = LiveQueue(greetIntervalMs = 15_000, now = { t })
        q.addGift(u("sari"), "Rose", 1, false); q.next()
        t = 20_000
        q.addJoin(u("sari"))
        assertTrue(q.next()!!.contains("sari"))
        q.addJoin(u("sari"))
        t = 25_000
        assertNull(q.next())       // only 5 s since last greeting
        t = 36_000
        assertTrue(q.next()!!.contains("sari"))
    }

    @Test
    fun backlogIsAnsweredInBatches() {
        val q = LiveQueue()                                 // Mac default: batch from 3 waiting comments
        q.addGift(u("p1"), "Rose", 1, false); q.next()
        repeat(5) { q.addComment(u("p$it"), "halo $it") }
        val first = q.next()!!
        assertTrue(first.startsWith("Chat lagi rame, ada 3 komen sekaligus"))
        assertTrue(first.contains("p1 (pendukung, udah kirim gift): \"halo 1\""))   // supporter first
        assertTrue(first.contains("p0: \"halo 0\"") && first.contains("p2: \"halo 2\""))
        assertTrue(q.next()!!.startsWith("p3 (belum pernah kirim gift) komen"))      // 2 left: below the batch limit
        assertTrue(q.next()!!.startsWith("p4 (belum pernah kirim gift) komen"))
        assertNull(q.next())
    }

    @Test
    fun notesComeAfterGiftsBeforeComments() {
        val q = LiveQueue()
        q.addComment(u("a"), "hai")
        q.addNote("NOTE")
        q.addGift(u("b"), "Rose", 1, false)
        assertTrue(q.next()!!.startsWith("Ada gift"))
        assertEquals("NOTE", q.next())
        assertTrue(q.next()!!.startsWith("a (belum pernah kirim gift) komen"))
    }

    @Test
    fun greetingsVaryAndUseContext() {
        val q = LiveQueue(greetIntervalMs = 0, random = kotlin.random.Random(1))
        q.addGift(u("rina"), "Rose", 3, false, coins = 1); q.next()
        val styles = ArrayList<String>()
        repeat(5) {
            q.addJoin(u("rina"))
            val g = q.next()!!
            assertTrue(g.contains("3 koin"))
            assertTrue(g.contains("JANGAN buka dengan 'halo'"))
            styles.add(g.substringAfter("Sapa mereka: ").substringBefore(". Sebut"))
        }
        assertNull(q.next())
        assertEquals(5, styles.toSet().size) // never repeats within the last 4
        q.addJoin(u("rina"))
        assertTrue(q.next()!!.contains("masuk ke-6 kalinya"))
    }
}
