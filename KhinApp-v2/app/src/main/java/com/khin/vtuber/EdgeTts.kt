package com.khin.vtuber

import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID
import kotlin.coroutines.resume

/**
 * Microsoft Edge read-aloud TTS (same service and protocol as the edge-tts Python
 * package). Returns MP3 bytes (24 kHz, 48 kbit/s mono).
 */
class EdgeTts(private val http: OkHttpClient) {
    companion object {
        private const val CHROMIUM_FULL = "143.0.3650.75"
        private const val CHROMIUM_MAJOR = "143"
        private const val WSS = "wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1"
        private const val UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) " +
            "Chrome/$CHROMIUM_MAJOR.0.0.0 Safari/537.36 Edg/$CHROMIUM_MAJOR.0.0.0"
    }

    private fun connectId() = UUID.randomUUID().toString().replace("-", "")

    private fun dateString(): String {
        val f = SimpleDateFormat("EEE MMM dd yyyy HH:mm:ss 'GMT+0000 (Coordinated Universal Time)'", Locale.US)
        f.timeZone = TimeZone.getTimeZone("UTC")
        return f.format(Date())
    }

    private fun escape(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace("\"", "&quot;").replace("'", "&apos;")

    private fun muid(): String {
        val b = ByteArray(16).also { SecureRandom().nextBytes(it) }
        return b.joinToString("") { "%02X".format(it.toInt() and 0xFF) }
    }

    suspend fun synthesize(text: String, voice: String, rate: String = "+0%"): ByteArray =
        suspendCancellableCoroutine { cont ->
            val url = "$WSS?TrustedClientToken=${SecMsGec.TRUSTED_CLIENT_TOKEN}&ConnectionId=${connectId()}" +
                "&Sec-MS-GEC=${SecMsGec.generate()}&Sec-MS-GEC-Version=2-$CHROMIUM_FULL"
            val req = Request.Builder().url(url)
                .header("Pragma", "no-cache")
                .header("Cache-Control", "no-cache")
                .header("Origin", "chrome-extension://jdiccldimpdaibmpdkjnbmckianbfold")
                .header("User-Agent", UA)
                .header("Accept-Language", "en-US,en;q=0.9")
                .header("Cookie", "muid=${muid()};")
                .build()
            val audio = ByteArrayOutputStream()
            val ws = http.newWebSocket(req, object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    webSocket.send(
                        "X-Timestamp:${dateString()}\r\n" +
                            "Content-Type:application/json; charset=utf-8\r\n" +
                            "Path:speech.config\r\n\r\n" +
                            "{\"context\":{\"synthesis\":{\"audio\":{\"metadataoptions\":{" +
                            "\"sentenceBoundaryEnabled\":\"true\",\"wordBoundaryEnabled\":\"false\"}," +
                            "\"outputFormat\":\"audio-24khz-48kbitrate-mono-mp3\"}}}}\r\n"
                    )
                    val ssml = "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>" +
                        "<voice name='$voice'><prosody pitch='+0Hz' rate='$rate' volume='+0%'>" +
                        escape(text) + "</prosody></voice></speak>"
                    webSocket.send(
                        "X-RequestId:${connectId()}\r\n" +
                            "Content-Type:application/ssml+xml\r\n" +
                            "X-Timestamp:${dateString()}Z\r\n" +
                            "Path:ssml\r\n\r\n" + ssml
                    )
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    if (text.contains("Path:turn.end")) {
                        webSocket.close(1000, null)
                        if (cont.isActive) {
                            if (audio.size() == 0) cont.resumeWith(Result.failure(IOException("TTS tidak mengirim suara")))
                            else cont.resume(audio.toByteArray())
                        }
                    }
                }

                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    val b = bytes.toByteArray()
                    if (b.size < 2) return
                    val headerLen = ((b[0].toInt() and 0xFF) shl 8) or (b[1].toInt() and 0xFF)
                    if (headerLen + 2 > b.size) return
                    val headers = String(b, 2, headerLen, Charsets.UTF_8)
                    if (headers.contains("Path:audio")) {
                        audio.write(b, 2 + headerLen, b.size - 2 - headerLen)
                    }
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    if (cont.isActive) cont.resumeWith(Result.failure(IOException("TTS gagal: ${response?.code ?: t.message}", t)))
                }
            })
            cont.invokeOnCancellation { ws.cancel() }
        }
}
