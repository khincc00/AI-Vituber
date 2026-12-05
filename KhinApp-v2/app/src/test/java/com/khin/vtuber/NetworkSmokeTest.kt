package com.khin.vtuber

import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * Real-network checks, skipped unless KHIN_SMOKE=1.
 * KHIN_TIKTOK_USER=<username of someone live> also reads that live for 40 s (read-only).
 */
class NetworkSmokeTest {
    private val http = OkHttpClient.Builder().readTimeout(40, TimeUnit.SECONDS).build()

    @Test
    fun edgeTtsSpeaksIndonesian() = runBlocking {
        assumeTrue(System.getenv("KHIN_SMOKE") == "1")
        val mp3 = EdgeTts(http).synthesize("Halo guys, aku Khin! Suaraku udah jalan nih.", "id-ID-GadisNeural", "+10%")
        File(System.getenv("KHIN_OUT") ?: "build/khin_test.mp3").writeBytes(mp3)
        println("TTS bytes: ${mp3.size}")
        check(mp3.size > 10_000)
    }

    @Test
    fun tiktokReadsLive() = runBlocking {
        assumeTrue(System.getenv("KHIN_SMOKE") == "1")
        val user = System.getenv("KHIN_TIKTOK_USER") ?: return@runBlocking
        val events = ArrayList<String>()
        val client = TikTokLive(http, object : TikTokListener {
            override fun onState(state: String, detail: String) { println("STATE $state") }
            override fun onComment(user: TikTokUser, text: String) { events.add("COMMENT ${user.name} (@${user.id})"); println(events.last()) }
            override fun onGift(user: TikTokUser, giftName: String, count: Int, coins: Int, streaking: Boolean) {
                events.add("GIFT ${user.name} $giftName x$count coins=$coins streaking=$streaking"); println(events.last())
            }
            override fun onJoin(user: TikTokUser) { events.add("JOIN ${user.name}"); println(events.last()) }
            override fun onLiveEnd() { println("LIVE END") }
        })
        withTimeoutOrNull(40_000) { client.run(this, user) }
        client.close()
        println("events: ${events.size}")
    }
}
