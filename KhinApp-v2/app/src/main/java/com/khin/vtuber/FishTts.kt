package com.khin.vtuber

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException

class FishHttpException(val code: Int, msg: String) : IOException(msg)

/**
 * Fish Audio text-to-speech, set up like the Mac server (conf.yaml fish_api_tts):
 * POST https://api.fish.audio/v1/tts, model in a header (s3-pro), voice = reference_id, MP3.
 * - At most 2 requests at once.
 * - Up to 3 tries on "too many requests" / server errors. 402 = no credit left (no retry).
 */
class FishTts(private val http: OkHttpClient) {
    private val parallel = Semaphore(2)

    suspend fun synthesize(text: String, key: String, voiceId: String, model: String): ByteArray {
        var last: Exception? = null
        for (attempt in 0 until 3) {
            try {
                return parallel.withPermit { once(text, key, voiceId, model) }
            } catch (e: FishHttpException) {
                last = e
                if (e.code != 429 && e.code < 500) break      // bad key / no credit: not worth retrying
            } catch (e: IOException) {
                last = e
            }
            delay(800L * (attempt + 1))
        }
        throw last ?: IOException("Fish Audio gagal")
    }

    private suspend fun once(text: String, key: String, voiceId: String, model: String): ByteArray =
        withContext(Dispatchers.IO) {
            val body = JSONObject()
                .put("text", text)
                .put("format", "mp3")
                .put("latency", "balanced")
            if (voiceId.isNotBlank()) body.put("reference_id", voiceId)
            val req = Request.Builder()
                .url("https://api.fish.audio/v1/tts")
                .header("Authorization", "Bearer $key")
                .header("model", model)
                .post(body.toString().toRequestBody("application/json".toMediaType()))
                .build()
            http.newCall(req).execute().use { r ->
                if (!r.isSuccessful) {
                    val msg = r.body?.string().orEmpty()
                    val detail = runCatching { JSONObject(msg).optString("message") }.getOrNull().orEmpty().ifBlank { msg.take(160) }
                    val hint = if (r.code == 402) " (saldo Fish habis — isi saldo atau pakai model s2.1-pro-free)" else ""
                    throw FishHttpException(r.code, "Fish Audio HTTP ${r.code} ${detail.take(120)}$hint")
                }
                val bytes = r.body?.bytes() ?: ByteArray(0)
                if (bytes.isEmpty()) throw IOException("Fish Audio tidak mengirim suara")
                bytes
            }
        }
}
