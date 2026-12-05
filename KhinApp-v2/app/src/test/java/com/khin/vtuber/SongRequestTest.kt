package com.khin.vtuber

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SongRequestTest {
    @Test
    fun parsesCommands() {
        assertEquals("tulus hati-hati di jalan", parseSongCommand("!lagu tulus hati-hati di jalan"))
        assertEquals("noah", parseSongCommand("  !SR noah "))
        assertEquals("dewa 19", parseSongCommand("/request dewa 19"))
        assertNull(parseSongCommand("lagu apa ini kak"))
        assertNull(parseSongCommand("!lagu"))
    }

    @Test
    fun extractsVideoIds() {
        assertEquals("dQw4w9WgXcQ", extractVideoId("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10"))
        assertEquals("dQw4w9WgXcQ", extractVideoId("https://youtu.be/dQw4w9WgXcQ"))
        assertEquals("dQw4w9WgXcQ", extractVideoId("youtube.com/shorts/dQw4w9WgXcQ"))
        assertNull(extractVideoId("tulus monokrom"))
    }

    @Test
    fun picksFirstNormalVideoFromSearchPage() {
        val live = """"videoRenderer":{"videoId":"LIVExxxxxx1","title":{"runs":[{"text":"Live 24 jam"}]},"badges":[]},"""
        val long = """"videoRenderer":{"videoId":"LONGxxxxxx1","title":{"runs":[{"text":"Full album"}]},"lengthText":{"accessibility":{"accessibilityData":{"label":"1 jam"}},"simpleText":"1:02:03"}},"""
        val ok = """"videoRenderer":{"videoId":"OKxxxxxxxx1","title":{"runs":[{"text":"Tulus - Monokrom \"Official\""}]},"lengthText":{"accessibility":{"accessibilityData":{"label":"3 menit"}},"simpleText":"3:45"}}"""
        assertEquals("OKxxxxxxxx1" to "Tulus - Monokrom \"Official\"", parseSearchHtml(live + long + ok))
        assertNull(parseSearchHtml("<html></html>"))
        assertEquals(3723, parseDuration("1:02:03"))
    }
}
