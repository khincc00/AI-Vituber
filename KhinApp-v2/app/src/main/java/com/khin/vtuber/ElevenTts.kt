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

class ElevenHttpException(val code: Int, msg: String) : IOException(msg)

/**
 * ElevenLabs text-to-speech, set up like the Mac server (conf.yaml elevenlabs_tts):
 * voice settings stability 0.5, similarity 0.8, style 0, speaker boost, MP3 44.1 kHz.
 * - At most 2 requests at once (small plans reject more).
 * - Up to 3 tries on "too many requests" / server errors.
 */
class ElevenTts(private val http: OkHttpClient) {
    private val parallel = Semaphore(2)

    suspend fun synthesize(text: String, key: String, voiceId: String, model: String): ByteArray {
        var last: Exception? = null
        for (attempt in 0 until 3) {
            try {
                return parallel.withPermit { once(text, key, voiceId, model) }
            } catch (e: ElevenHttpException) {
                last = e
                if (e.code != 429 && e.code < 500) break      // bad key / no credits: not worth retrying
            } catch (e: IOException) {
                last = e
            }
            delay(800L * (attempt + 1))
        }
        throw last ?: IOException("ElevenLabs gagal")
    }

    private suspend fun once(text: String, key: String, voiceId: String, model: String): ByteArray =
        withContext(Dispatchers.IO) {
            val body = JSONObject()
                .put("text", text)
                .put("model_id", model)
                .put("voice_settings", JSONObject()
                    .put("stability", 0.5)
                    .put("similarity_boost", 0.8)
                    .put("style", 0.0)
                    .put("use_speaker_boost", true))
            val req = Request.Builder()
                .url("https://api.elevenlabs.io/v1/text-to-speech/$voiceId?output_format=mp3_44100_128")
                .header("xi-api-key", key)
                .header("Accept", "audio/mpeg")
                .post(body.toString().toRequestBody("application/json".toMediaType()))
                .build()
            http.newCall(req).execute().use { r ->
                if (!r.isSuccessful) {
                    val msg = r.body?.string().orEmpty()
                    val detail = runCatching {
                        JSONObject(msg).optJSONObject("detail")?.optString("message")
                    }.getOrNull() ?: msg.take(160)
                    throw ElevenHttpException(r.code, "ElevenLabs HTTP ${r.code} $detail")
                }
                val bytes = r.body?.bytes() ?: ByteArray(0)
                if (bytes.isEmpty()) throw IOException("ElevenLabs tidak mengirim suara")
                bytes
            }
        }
}
