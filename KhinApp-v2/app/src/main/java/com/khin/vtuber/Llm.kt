package com.khin.vtuber

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

data class Provider(val name: String, val baseUrl: String, val key: String, val models: List<String>)

class LlmException(msg: String) : IOException(msg)

/** [action] is a body action tag ([dance], [jump], ...) or null. */
data class Reply(val emotion: String, val text: String, val action: String? = null)

/** Same expression tags as the Mac server (model_dict.json emotionMap of BatGirl). */
val EMOTIONS = listOf("joy", "proud", "laugh", "smirk", "think", "confused", "sadness", "pout", "shy", "surprise", "fear", "anger", "disgust", "love", "heart", "neutral")
/** Body actions; each plays its own motion group (Dance, Jump, Sing, Wave, Magic). */
val ACTIONS = listOf("dance", "jump", "sing", "wave", "magic")

/**
 * Two OpenAI-compatible providers, set up like the Mac server: Gemini answers everything,
 * Groq is only the backup.
 * - Fallback: each provider tries its own backup model, then the other provider.
 * - Memory: the last [maxHistory] messages are sent with every request.
 */
class Llm(private val http: OkHttpClient, private val settings: Settings) {
    private val history = ArrayList<JSONObject>()
    /** A slow model must not hold up the live: give up after 12 s and try the next model / provider. */
    private val fastHttp = http.newBuilder().callTimeout(12, java.util.concurrent.TimeUnit.SECONDS).build()
    /** Gemini with Google Search grounding searches first, so it gets a little longer. */
    private val searchHttp = http.newBuilder().callTimeout(20, java.util.concurrent.TimeUnit.SECONDS).build()
    private val maxHistory = 20

    var lastProvider: String = ""
        private set

    private fun providers(): Pair<Provider?, Provider?> {
        val gemini = settings.geminiKey.takeIf { it.isNotBlank() }?.let {
            Provider("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", it,
                listOf(settings.geminiModel, settings.geminiFallback).filter { m -> m.isNotBlank() }.distinct())
        }
        val groq = settings.groqKey.takeIf { it.isNotBlank() }?.let {
            Provider("Groq", "https://api.groq.com/openai/v1/", it,
                listOf(settings.groqModel, settings.groqFallback).filter { m -> m.isNotBlank() }.distinct())
        }
        return gemini to groq
    }

    fun clearMemory() = synchronized(history) { history.clear() }

    /** The persona texts say "Khin"; use the character's name from the settings (like the Mac). */
    private fun withName(text: String): String {
        val name = settings.characterName.ifBlank { "Khin" }
        return if (name == "Khin") text else text.replace(Regex("\\bKhin\\b"), name)
    }

    fun idlePrompt(): String = withName(personaMode(settings.personaMode).idle)

    private fun systemPrompt() = withName(settings.persona.trim()) +
        "\n\nCatatan: jawabanmu langsung dibacakan suara, jadi tulis teks biasa saja: " +
        "tanpa emoji, tanpa tanda bintang, tanpa format markdown. " +
        "Tag dalam kurung siku BOLEH (nggak dibacain): WAJIB mulai jawaban dengan SATU tag ekspresi: " +
        EMOTIONS.joinToString(", ") { "[$it]" } + ". Tag aksi badan (opsional, maksimal 1): " +
        ACTIONS.joinToString(", ") { "[$it]" } + ". Contoh: [laugh] Like, apaan sih Budi, so cringe, you know!"

    /** Send [userText] with recent memory, return the reply (already cleaned for speech). */
    suspend fun chat(userText: String): Reply = withContext(Dispatchers.IO) {
        val (gemini, groq) = providers()
        val order = listOfNotNull(gemini, groq)
        if (order.isEmpty()) throw LlmException("Belum ada API key. Isi dulu di halaman pengaturan.")

        val messages = JSONArray().put(JSONObject().put("role", "system").put("content", systemPrompt()))
        val recent = synchronized(history) { history.toList() }
        recent.forEach { messages.put(it) }
        messages.put(JSONObject().put("role", "user").put("content", userText))

        var lastError: Exception? = null
        for (p in order) for (model in p.models) {
            try {
                val raw = request(p, model, messages)
                val reply = clean(raw)
                if (reply.isBlank()) continue
                val emotion = emotionOf(raw, reply)
                val action = actionOf(raw)
                synchronized(history) {
                    history.add(JSONObject().put("role", "user").put("content", userText))
                    history.add(JSONObject().put("role", "assistant").put("content", "[$emotion] " + (action?.let { "[$it] " } ?: "") + reply))
                    while (history.size > maxHistory) history.removeAt(0)
                }
                lastProvider = "${p.name} · $model"
                return@withContext Reply(emotion, reply, action)
            } catch (e: Exception) {
                lastError = e
            }
        }
        throw LlmException(lastError?.message ?: "Semua AI gagal menjawab")
    }

    private fun request(p: Provider, model: String, messages: JSONArray): String {
        if (p.name == "Gemini") return requestGeminiSearch(p, model, messages)
        val body = JSONObject()
            .put("model", model)
            .put("messages", messages)
            .put("temperature", settings.temperature.toDouble())
        // No max_tokens, like the Mac server: a low cap cut replies short (thinking models spend part of it).
        if (model.startsWith("openai/gpt-oss")) body.put("reasoning_effort", "low")
        // Like the Mac server: Gemini answers right away (first word ~1s instead of ~6s of thinking).
        if (p.name == "Gemini") body.put("reasoning_effort", "none")
        val req = Request.Builder()
            .url(p.baseUrl + "chat/completions")
            .header("Authorization", "Bearer ${p.key}")
            .post(body.toString().toRequestBody("application/json".toMediaType()))
            .build()
        fastHttp.newCall(req).execute().use { r ->
            val text = r.body?.string().orEmpty()
            if (!r.isSuccessful) {
                val msg = runCatching { JSONObject(text).optJSONObject("error")?.optString("message") }.getOrNull()
                throw LlmException("${p.name} $model: HTTP ${r.code} ${msg.orEmpty().take(160)}")
            }
            return JSONObject(text).getJSONArray("choices").getJSONObject(0)
                .getJSONObject("message").optString("content")
        }
    }

    /**
     * Gemini through its native API with Google Search grounding, like the Mac server
     * (search_llm.py): Khin looks up today's memes / news while answering. The OpenAI-compatible
     * Gemini endpoint cannot search, so this calls generateContent directly.
     */
    private fun requestGeminiSearch(p: Provider, model: String, messages: JSONArray): String {
        val system = StringBuilder()
        val contents = JSONArray()
        var lastRole = ""
        for (i in 0 until messages.length()) {
            val m = messages.getJSONObject(i)
            val text = m.optString("content")
            if (text.isBlank()) continue
            when (m.optString("role")) {
                "system" -> { if (system.isNotEmpty()) system.append("\n\n"); system.append(text) }
                else -> {
                    val role = if (m.optString("role") == "assistant") "model" else "user"
                    if (role == lastRole) {          // Gemini wants alternating roles
                        contents.getJSONObject(contents.length() - 1).getJSONArray("parts").put(JSONObject().put("text", text))
                    } else {
                        contents.put(JSONObject().put("role", role).put("parts", JSONArray().put(JSONObject().put("text", text))))
                        lastRole = role
                    }
                }
            }
        }
        if (contents.length() > 0 && contents.getJSONObject(0).optString("role") == "model") {
            val fixed = JSONArray().put(JSONObject().put("role", "user").put("parts", JSONArray().put(JSONObject().put("text", "(mulai)"))))
            for (i in 0 until contents.length()) fixed.put(contents.get(i))
            return requestGeminiBody(p, model, fixed, system.toString())
        }
        return requestGeminiBody(p, model, contents, system.toString())
    }

    private fun requestGeminiBody(p: Provider, model: String, contents: JSONArray, system: String): String {
        val body = JSONObject()
            .put("contents", contents)
            .put("tools", JSONArray().put(JSONObject().put("google_search", JSONObject())))
            .put("generationConfig", JSONObject()
                .put("temperature", settings.temperature.toDouble())
                .put("thinkingConfig", JSONObject().put("thinkingBudget", 0)))
        if (system.isNotBlank()) body.put("system_instruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", system))))
        val req = Request.Builder()
            .url("https://generativelanguage.googleapis.com/v1beta/models/$model:generateContent")
            .header("x-goog-api-key", p.key)
            .post(body.toString().toRequestBody("application/json".toMediaType()))
            .build()
        searchHttp.newCall(req).execute().use { r ->
            val text = r.body?.string().orEmpty()
            if (!r.isSuccessful) {
                val msg = runCatching { JSONObject(text).optJSONObject("error")?.optString("message") }.getOrNull()
                throw LlmException("${p.name} $model: HTTP ${r.code} ${msg.orEmpty().take(160)}")
            }
            val cand = JSONObject(text).optJSONArray("candidates")?.optJSONObject(0)
                ?: throw LlmException("${p.name} $model: jawaban kosong")
            val parts = cand.optJSONObject("content")?.optJSONArray("parts") ?: JSONArray()
            val out = StringBuilder()
            for (i in 0 until parts.length()) {
                val part = parts.getJSONObject(i)
                if (!part.optBoolean("thought")) out.append(part.optString("text"))
            }
            return out.toString()
        }
    }

    /** Quick key check used by the setup screen. Returns null on success, or an error message. */
    suspend fun test(provider: String): String? = withContext(Dispatchers.IO) {
        val (gemini, groq) = providers()
        val p = (if (provider == "Gemini") gemini else groq) ?: return@withContext "Key kosong"
        val messages = JSONArray().put(JSONObject().put("role", "user").put("content", "Jawab satu kata: halo"))
        try {
            request(p, p.models.first(), messages); null
        } catch (e: Exception) {
            e.message ?: "gagal"
        }
    }

    companion object {
        private val TAG = Regex("\\[(\\p{L}+)\\]")

        /** Expression from the AI's first expression tag, or guessed from the words when there is none. */
        fun emotionOf(raw: String, text: String): String {
            for (m in TAG.findAll(raw)) {
                val mapped = when (val tag = m.groupValues[1].lowercase()) {
                    "happy", "senang", "seneng" -> "joy"
                    "ketawa", "lucu" -> "laugh"
                    "sad", "sedih" -> "sadness"
                    "malu", "blush", "salting" -> "shy"
                    "kaget", "surprised" -> "surprise"
                    "angry", "marah", "kesel" -> "anger"
                    "mikir" -> "think"
                    "bingung" -> "confused"
                    "sayang", "gemes" -> "love"
                    "ngambek" -> "pout"
                    "netral" -> "neutral"
                    else -> tag
                }
                if (mapped in EMOTIONS) return mapped
            }
            val t = text.lowercase()
            return when {
                Regex("wk|haha|hehe|ngakak|lucu").containsMatchIn(t) -> "laugh"
                Regex("\\b(wah|waduh|hah|serius|astaga|anjir|loh|oh my god|no way)\\b").containsMatchIn(t) -> "surprise"
                Regex("cringe|jijik|ew+\\b").containsMatchIn(t) -> "disgust"
                Regex("excuse me|who are you|kesel|marah|sebel|ngeselin").containsMatchIn(t) -> "anger"
                Regex("ngambek|bye|i'm so sad|sedih|huhu|nangis").containsMatchIn(t) -> "pout"
                Regex("malu|salting|baper|blush").containsMatchIn(t) -> "shy"
                Regex("queen|slay|prettiest|the best|period").containsMatchIn(t) -> "proud"
                Regex("hmm|mikir|bingung|kayaknya|nggak yakin").containsMatchIn(t) -> "think"
                else -> "joy"
            }
        }

        /** The first body-action tag ([dance], [jump], [sing], [wave], [magic]) in the reply, or null. */
        fun actionOf(raw: String): String? =
            TAG.findAll(raw).map { it.groupValues[1].lowercase() }.firstOrNull { it in ACTIONS }

        fun clean(s: String): String = s
            .replace(Regex("<think>.*?</think>", RegexOption.DOT_MATCHES_ALL), "")
            .replace(Regex("\\[[^\\]]{0,30}\\]"), "")
            .replace(Regex("[*_#`~]"), "")
            .replace(Regex("[\\p{So}\\p{Cn}\\x{1F000}-\\x{1FAFF}\\x{2600}-\\x{27BF}\\x{FE0F}]"), "")
            .replace(Regex("\\s+"), " ")
            .trim()
    }
}
