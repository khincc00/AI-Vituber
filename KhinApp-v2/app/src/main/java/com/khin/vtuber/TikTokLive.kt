package com.khin.vtuber

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.TimeUnit
import java.util.zip.GZIPInputStream
import kotlin.coroutines.resume

data class TikTokUser(val id: String, val nickname: String) {
    /** Stable key: @handle, falling back to nickname. */
    val key: String get() = (id.ifBlank { nickname }).trim().lowercase()
    val name: String get() = nickname.ifBlank { id }.split(Regex("\\s+")).joinToString(" ").take(40).ifBlank { "seseorang" }
}

interface TikTokListener {
    fun onState(state: String, detail: String = "")
    fun onComment(user: TikTokUser, text: String)
    fun onGift(user: TikTokUser, giftName: String, count: Int, coins: Int, streaking: Boolean)
    fun onJoin(user: TikTokUser)
    fun onLiveEnd()
}

class UserOfflineException : Exception("offline")
class UserNotFoundException : Exception("not found")

/**
 * Read-only TikTok LIVE client (comments, gifts, joins).
 * Same flow as the TikTokLive Python library: room id from the profile page,
 * a signed WebSocket URL from the Euler sign server, then the webcast WebSocket
 * with protobuf push frames, acks and heartbeats.
 */
class TikTokLive(private val http: OkHttpClient, private val listener: TikTokListener) {
    companion object {
        const val UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        private const val SIGN_URL = "https://api.eulerstream.com/webcast/fetch"
        private val SIGI = Regex("<script id=\"SIGI_STATE\" type=\"application/json\">(.*?)</script>", RegexOption.DOT_MATCHES_ALL)
    }

    private var ws: WebSocket? = null
    private var heartbeat: Job? = null
    /** Chat sent before we connected (TikTok replays recent history) is ignored. */
    @Volatile private var connectedAtMs = 0L
    /** TikTok server clock minus phone clock, from the HTTP Date header (phones are often minutes off). */
    @Volatile private var clockOffsetMs = 0L
    /** Last time anything arrived on the WebSocket; used to spot a connection that died silently. */
    @Volatile private var lastFrameMs = 0L
    /** TikTok sometimes delivers the same chat twice (re-sends); remember recent message ids. */
    private val seenIds = object : LinkedHashMap<Long, Boolean>(256, 0.75f, false) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Long, Boolean>?) = size > 1000
    }

    private fun get(url: String): Response = http.newCall(
        Request.Builder().url(url)
            .header("User-Agent", UA)
            .header("Accept-Language", "en-US,en;q=0.9")
            .header("Referer", "https://www.tiktok.com/")
            .build()
    ).execute().also { r ->
        r.headers.getDate("Date")?.let { clockOffsetMs = it.time + 500 - System.currentTimeMillis() }
    }

    /** Returns the live room id, or throws UserOfflineException / UserNotFoundException. */
    fun fetchRoomId(username: String): String {
        try {
            get("https://www.tiktok.com/@$username/live").use { r ->
                val html = r.body?.string().orEmpty()
                SIGI.find(html)?.groupValues?.get(1)?.let { json ->
                    val user = JSONObject(json).optJSONObject("LiveRoom")
                        ?.optJSONObject("liveRoomUserInfo")?.optJSONObject("user")
                    val roomId = user?.optString("roomId").orEmpty()
                    if (roomId.isNotBlank()) {
                        // status 2 = live
                        if (user!!.optInt("status", 2) != 2) throw UserOfflineException()
                        return roomId
                    }
                }
            }
        } catch (e: UserOfflineException) {
            throw e
        } catch (_: Exception) {
        }
        val url = "https://www.tiktok.com/api-live/user/room/".toHttpUrl().newBuilder()
            .addQueryParameter("aid", "1988").addQueryParameter("app_name", "tiktok_web")
            .addQueryParameter("device_platform", "web_pc").addQueryParameter("uniqueId", username)
            .addQueryParameter("sourceType", "54").build().toString()
        get(url).use { r ->
            val j = JSONObject(r.body?.string().orEmpty())
            if (j.optString("message") == "user_not_found") throw UserNotFoundException()
            val user = j.optJSONObject("data")?.optJSONObject("user") ?: throw UserNotFoundException()
            val roomId = user.optString("roomId")
            if (roomId.isBlank() || user.optInt("status", 2) != 2) throw UserOfflineException()
            return roomId
        }
    }

    private class FetchResult(m: ProtoMsg) {
        val messages: List<Pair<String, ByteArray>> = m.allBytes(1).map { val b = ProtoMsg.parse(it); b.str(1) to (b.bytes(2) ?: ByteArray(0)) }
        val internalExt = m.str(5)
        val routeParams: Map<String, String> = m.allBytes(7).associate { val e = ProtoMsg.parse(it); e.str(1) to e.str(2) }
        val needAck = m.long(9) != 0L
        val pushServer = m.str(10)
    }

    private fun pushFrame(type: String, payload: ByteArray, logId: Long = 0): ByteString {
        val w = ProtoWriter()
        if (logId != 0L) w.int(2, logId)
        return w.str(6, "pb").str(7, type).bytes(8, payload).toBytes().toByteString()
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    /**
     * Connect and read events until the connection closes. Suspends until then.
     * Throws on errors so the caller can retry.
     */
    suspend fun run(scope: CoroutineScope, username: String) {
        listener.onState("connecting")
        val roomId = fetchRoomId(username)

        val signUrl = SIGN_URL.toHttpUrl().newBuilder()
            .addQueryParameter("client", "ttlive-other")
            .addQueryParameter("room_id", roomId)
            .addQueryParameter("user_agent", UA)
            .addQueryParameter("client_enter", "true").build()
        val (initial, cookie) = http.newCall(Request.Builder().url(signUrl).build()).execute().use { r ->
            val body = r.body?.bytes() ?: ByteArray(0)
            if (r.code == 429) throw IOException("Server tanda tangan TikTok sibuk (limit), coba lagi sebentar")
            if (r.code != 200 || body.isEmpty()) throw IOException("Sign server error ${r.code}")
            val raw = r.header("X-Set-TT-Cookie").orEmpty()
            val cookie = raw.split(Regex(",(?=\\s*[\\w-]+=)")).mapNotNull { c ->
                c.split(";").first().trim().takeIf { it.contains("=") }
            }.joinToString("; ")
            FetchResult(ProtoMsg.parse(body)) to cookie
        }
        if (initial.pushServer.isBlank()) throw IOException("TikTok tidak memberi alamat WebSocket")

        val params = linkedMapOf<String, String>()
        initial.routeParams.forEach { (k, v) -> if (v.isNotEmpty()) params[k] = enc(v) }
        mapOf(
            "aid" to "1988", "app_language" to "en", "app_name" to "tiktok_web", "browser_platform" to "Win32",
            "browser_language" to "en-US", "browser_name" to "Mozilla", "browser_version" to UA.substring(8),
            "browser_online" to "true", "cookie_enabled" to "true", "tz_name" to "Asia/Jakarta",
            "device_platform" to "web", "identity" to "audience", "live_id" to "12", "sup_ws_ds_opt" to "1",
            "update_version_code" to "2.0.0", "version_code" to "180800", "client_enter" to "1", "ws_direct" to "1",
            "did_rule" to "3", "webcast_language" to "en", "screen_height" to "1080", "screen_width" to "1920",
            "heartbeat_duration" to "10000", "resp_content_type" to "protobuf", "history_comment_count" to "6",
            "last_rtt" to "150", "room_id" to roomId, "compress" to "gzip",
        ).forEach { (k, v) -> params[k] = enc(v) }
        val wsUrl = initial.pushServer + "?" + params.entries.joinToString("&") { "${it.key}=${it.value}" } + "&version_code=270000"

        // Events included in the first response (recent chat) are skipped on purpose:
        // they happened before we connected.
        connectedAtMs = System.currentTimeMillis()
        lastFrameMs = connectedAtMs
        suspendCancellableCoroutine { cont ->
            val req = Request.Builder().url(wsUrl)
                .header("User-Agent", UA)
                .header("Cookie", cookie)
                .header("Sec-WebSocket-Protocol", "echo-protocol")
                .build()
            val socket = http.newBuilder().pingInterval(0, TimeUnit.SECONDS).readTimeout(0, TimeUnit.SECONDS).build()
                .newWebSocket(req, object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) {
                        val interval = Regex("ping-interval=(\\d+)").find(response.header("Handshake-Options").orEmpty())
                            ?.groupValues?.get(1)?.toLongOrNull() ?: 10L
                        val rid = roomId.toLong()
                        val enter = ProtoWriter().int(1, rid).str(2, "").int(4, 12).str(5, "audience").str(6, "").str(9, "0").toBytes()
                        webSocket.send(pushFrame("im_enter_room", enter))
                        heartbeat = scope.launch {
                            var seq = 1L
                            while (isActive) {
                                // Nothing received for 75 s: the network changed and the socket is dead.
                                // Cancel it so the engine reconnects instead of waiting forever.
                                if (System.currentTimeMillis() - lastFrameMs > 75_000) {
                                    webSocket.cancel()
                                    break
                                }
                                webSocket.send(pushFrame("hb", ProtoWriter().int(1, rid).int(2, seq++).toBytes()))
                                delay(interval.coerceIn(5, 30) * 1000)
                            }
                        }
                        listener.onState("live")
                    }

                    override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                        lastFrameMs = System.currentTimeMillis()
                        try {
                            handleFrame(webSocket, bytes.toByteArray())
                        } catch (_: Exception) {
                        }
                    }

                    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                        heartbeat?.cancel()
                        if (cont.isActive) cont.resumeWith(Result.failure(IOException(t.message ?: "koneksi putus", t)))
                    }

                    override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                        heartbeat?.cancel()
                        if (cont.isActive) cont.resume(Unit)
                    }

                    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                        webSocket.close(1000, null)
                    }
                })
            ws = socket
            cont.invokeOnCancellation {
                heartbeat?.cancel()
                socket.cancel()
            }
        }
    }

    private fun handleFrame(socket: WebSocket, data: ByteArray) {
        val frame = ProtoMsg.parse(data)
        if (frame.str(7) != "msg") return
        var payload = frame.bytes(8) ?: return
        val compressed = frame.allBytes(5).any {
            val h = ProtoMsg.parse(it); h.str(1) == "compress_type" && h.str(2) == "gzip"
        }
        if (compressed) payload = GZIPInputStream(payload.inputStream()).use { it.readBytes() }
        val res = FetchResult(ProtoMsg.parse(payload))
        if (res.needAck) {
            socket.send(pushFrame("ack", res.internalExt.ifEmpty { "-" }.toByteArray(), frame.long(2)))
        }
        for ((method, body) in res.messages) dispatch(method, body)
    }

    private fun user(m: ProtoMsg) = TikTokUser(id = m.str(38), nickname = m.str(3))

    private fun dispatch(method: String, body: ByteArray) {
        val m = ProtoMsg.parse(body)
        when (method) {
            "WebcastChatMessage" -> {
                val text = m.str(3).trim()
                val common = m.msg(1)
                val msgId = common.long(2)
                if (msgId != 0L) synchronized(seenIds) {
                    if (seenIds.containsKey(msgId)) return
                    seenIds[msgId] = true
                }
                var created = common.long(4)
                if (created in 1 until 100_000_000_000L) created *= 1000 // seconds -> ms
                // Compare in TikTok's clock, with slack, so a wrong phone clock never drops new chat.
                val old = created > 0 && created < connectedAtMs + clockOffsetMs - 15_000
                if (text.isNotEmpty() && !old) listener.onComment(user(m.msg(2)), text)
            }
            "WebcastGiftMessage" -> {
                val gift = m.msg(15)
                val streakable = gift.long(11) == 1L
                val streaking = streakable && m.long(9) == 0L
                listener.onGift(
                    user(m.msg(7)),
                    gift.str(16).ifBlank { "gift" },
                    m.long(5).toInt().coerceAtLeast(1),
                    gift.long(12).toInt(),
                    streaking,
                )
            }
            "WebcastMemberMessage" -> listener.onJoin(user(m.msg(2)))
            "WebcastControlMessage" -> {
                val action = m.long(2)
                if (action == 3L || action == 4L) listener.onLiveEnd()
            }
        }
    }

    fun close() {
        heartbeat?.cancel()
        ws?.close(1000, null)
        ws = null
    }
}
