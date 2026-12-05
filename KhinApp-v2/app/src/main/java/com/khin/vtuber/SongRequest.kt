package com.khin.vtuber

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.IOException

/**
 * A YouTube video in the song queue. [byKey] is the requester's stable id (to limit requests
 * per viewer). [auto] songs come from the auto playlist and give way to any request.
 */
data class Song(val id: String, val title: String, val by: String, val byKey: String = "", val auto: Boolean = false)

/** Chat commands that request a song: !lagu, !request, !req, !sr, !song, !play, !putar (also with / or .). */
private val SONG_CMD = Regex("^\\s*[!/.](lagu|request|req|sr|song|play|putar)\\s+(.+)$", RegexOption.IGNORE_CASE)
private val VIDEO_ID = Regex("(?:youtu\\.be/|[?&]v=|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})")

/** Returns what the viewer asked for ("!lagu tulus hati-hati di jalan" -> "tulus hati-hati di jalan"), or null. */
fun parseSongCommand(text: String): String? =
    SONG_CMD.find(text.trim())?.groupValues?.get(2)?.trim()?.take(120)?.ifBlank { null }

/** The 11-character video id from a YouTube link, or null when [text] is not a link. */
fun extractVideoId(text: String): String? = VIDEO_ID.find(text)?.groupValues?.get(1)

/** "3:45" -> 225, "1:02:03" -> 3723. */
fun parseDuration(text: String): Int? {
    val parts = text.trim().split(':', '.').map { it.toIntOrNull() ?: return null }
    return parts.fold(0) { acc, p -> acc * 60 + p }.takeIf { parts.isNotEmpty() }
}

private fun unescapeJson(raw: String): String =
    runCatching { JSONObject("{\"t\":\"$raw\"}").getString("t") }.getOrDefault(raw)

/**
 * Normal videos (not live, at most [maxSeconds] long) on a YouTube results page, in order.
 * Field order inside a videoRenderer changes between YouTube versions, so each field is
 * looked up inside the renderer's block (same as the Mac server).
 */
fun parseSearchResults(html: String, maxSeconds: Int = MAX_SONG_SECONDS, limit: Int = 6): List<Pair<String, String>> {
    val marker = "\"videoRenderer\":{"
    val starts = ArrayList<Int>()
    var at = html.indexOf(marker)
    while (at >= 0) { starts.add(at); at = html.indexOf(marker, at + marker.length) }
    val out = ArrayList<Pair<String, String>>()
    val idRe = Regex("\"videoId\":\"([A-Za-z0-9_-]{11})\"")
    val titleRe = Regex("\"title\":\\{\"runs\":\\[\\{\"text\":\"((?:[^\"\\\\]|\\\\.)*)\"")
    val lenRe = Regex("\"simpleText\":\"([0-9:.]+)\"")
    for ((n, start) in starts.withIndex()) {
        val end = if (n + 1 < starts.size) starts[n + 1] else html.length
        val block = html.substring(start, minOf(end, start + 30_000))
        val id = idRe.find(block)?.groupValues?.get(1) ?: continue
        val title = titleRe.find(block)?.groupValues?.get(1)?.let(::unescapeJson) ?: continue
        val lenAt = block.indexOf("\"lengthText\"")
        if (lenAt < 0) continue                                // live stream or premiere
        val seconds = lenRe.find(block, lenAt)?.groupValues?.get(1)?.let(::parseDuration) ?: continue
        if (seconds > maxSeconds) continue
        out.add(id to title)
        if (out.size >= limit) break
    }
    return out
}

/** The first normal video on a YouTube results page, or null. */
fun parseSearchHtml(html: String, maxSeconds: Int = MAX_SONG_SECONDS): Pair<String, String>? =
    parseSearchResults(html, maxSeconds, 1).firstOrNull()

const val MAX_SONG_SECONDS = 10 * 60

class SongNotFound(msg: String) : IOException(msg)

/**
 * Finds a YouTube video for a request. A direct link is checked with oEmbed (which also
 * tells us when the owner blocks embedding). Otherwise it searches: with the YouTube
 * Data API when a key is set, or by reading the public search results page.
 */
class YouTubeSearch(private val http: OkHttpClient, private val settings: Settings) {
    private val ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) " +
        "Chrome/131.0 Safari/537.36"

    suspend fun find(query: String): Pair<String, String> = withContext(Dispatchers.IO) {
        extractVideoId(query)?.let { return@withContext it to titleOf(it) }
        val key = settings.youtubeKey
        if (key.isNotBlank()) searchApi(query, key) else searchPage(query)
    }

    private fun get(url: okhttp3.HttpUrl): Pair<Int, String> {
        val req = Request.Builder().url(url)
            .header("User-Agent", ua)
            .header("Accept-Language", "id-ID,id;q=0.9,en;q=0.8")
            .header("Cookie", "CONSENT=YES+1; SOCS=CAI")
            .build()
        http.newCall(req).execute().use { return it.code to (it.body?.string() ?: "") }
    }

    private fun titleOf(id: String): String {
        val url = "https://www.youtube.com/oembed".toHttpUrl().newBuilder()
            .addQueryParameter("format", "json")
            .addQueryParameter("url", "https://www.youtube.com/watch?v=$id").build()
        val (code, body) = get(url)
        if (code == 401 || code == 403) throw SongNotFound("video ini nggak boleh diputar di luar YouTube")
        if (code != 200) throw SongNotFound("video nggak ketemu")
        return JSONObject(body).optString("title", "video YouTube")
    }

    private fun searchApi(query: String, key: String): Pair<String, String> {
        val url = "https://www.googleapis.com/youtube/v3/search".toHttpUrl().newBuilder()
            .addQueryParameter("part", "snippet")
            .addQueryParameter("type", "video")
            .addQueryParameter("videoEmbeddable", "true")
            .addQueryParameter("maxResults", "1")
            .addQueryParameter("q", query)
            .addQueryParameter("key", key).build()
        val (code, body) = get(url)
        if (code != 200) throw IOException("YouTube API error $code")
        val item = JSONObject(body).optJSONArray("items")?.optJSONObject(0)
            ?: throw SongNotFound("lagu nggak ketemu")
        val id = item.getJSONObject("id").getString("videoId")
        val title = item.getJSONObject("snippet").optString("title")
            .replace("&amp;", "&").replace("&quot;", "\"").replace("&#39;", "'")
        return id to title
    }

    private fun searchPage(query: String): Pair<String, String> {
        // YouTube sometimes serves a page layout without normal video results; ask again.
        var candidates: List<Pair<String, String>> = emptyList()
        for (hl in listOf("id", "en", "id")) {
            val url = "https://www.youtube.com/results".toHttpUrl().newBuilder()
                .addQueryParameter("search_query", query)
                .addQueryParameter("hl", hl).build()
            val (code, body) = get(url)
            if (code != 200) throw IOException("YouTube error $code")
            candidates = parseSearchResults(body)
            if (candidates.isNotEmpty()) break
            Thread.sleep(500)
        }
        if (candidates.isEmpty()) throw SongNotFound("lagu nggak ketemu")
        // Many official uploads block playing outside YouTube; oEmbed answers 401/403 for those,
        // so take the first one that may be embedded.
        for ((id, title) in candidates) {
            val url = "https://www.youtube.com/oembed".toHttpUrl().newBuilder()
                .addQueryParameter("format", "json")
                .addQueryParameter("url", "https://www.youtube.com/watch?v=$id").build()
            if (get(url).first == 200) return id to title
        }
        throw SongNotFound("semua hasilnya nggak boleh diputar di luar YouTube")
    }
}
