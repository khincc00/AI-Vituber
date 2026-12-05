package com.khin.vtuber

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class EmotionTest {
    private fun e(raw: String) = Llm.emotionOf(raw, Llm.clean(raw))

    @Test
    fun tagFromAiWins() {
        assertEquals("laugh", e("[laugh] Like, apaan sih, so cringe"))
        assertEquals("pout", e("[pout] Yaudah, I don't wanna talk anymore"))
        assertEquals("proud", e("[dance] [proud] Literally I'm the prettiest"))   // action tag skipped
        assertEquals("joy", e("[senang] Makasih ya"))                              // old Indonesian tag mapped
        assertEquals("Wkwk sumpah lucu banget", Llm.clean("[laugh] Wkwk sumpah lucu banget"))
    }

    @Test
    fun actionTags() {
        assertEquals("dance", Llm.actionOf("[joy] [dance] Makasih bestie!"))
        assertEquals("wave", Llm.actionOf("[wave] Halo Budi"))
        assertNull(Llm.actionOf("[joy] Halo"))
    }

    @Test
    fun guessedFromWordsWhenTagMissing() {
        assertEquals("laugh", e("Wkwkwk kamu ada-ada aja"))
        assertEquals("surprise", e("Wah serius kamu udah level 100?"))
        assertEquals("shy", e("Ih jadi malu deh dipuji gitu"))
        assertEquals("anger", e("Excuse me? Like, who are you?"))
        assertEquals("joy", e("Selamat datang ya di live"))
    }
}
