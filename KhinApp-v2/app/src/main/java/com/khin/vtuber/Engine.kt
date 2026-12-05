package com.khin.vtuber

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

data class FeedItem(val time: String, val kind: String, val text: String)

/** What the avatar shows for the line being spoken. [id] changes with every new line. */
data class Mood(val emotion: String = "neutral", val action: String? = null, val id: Int = 0)

/** What the YouTube player in the avatar page should do. [token] changes every time a new song starts. */
data class MusicState(val token: Int = 0, val song: Song? = null, val paused: Boolean = false, val volume: Int = 60)

/**
 * The co-host brain: reads the TikTok live, decides what to say next (one item at a
 * time), asks the AI, and speaks the reply with the Edge voice. Lives as long as the
 * app process; the foreground service keeps that process alive while connected.
 */
@SuppressLint("StaticFieldLeak")
object Engine {
    private lateinit var appContext: Context
    lateinit var settings: Settings
        private set
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(40, TimeUnit.SECONDS)
        .build()
    private lateinit var llm: Llm
    private lateinit var tts: EdgeTts
    private lateinit var eleven: ElevenTts
    private lateinit var fish: FishTts
    private lateinit var youtube: YouTubeSearch
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private val _state = MutableStateFlow("idle")
    val state: StateFlow<String> = _state
    private val _feed = MutableStateFlow<List<FeedItem>>(emptyList())
    val feed: StateFlow<List<FeedItem>> = _feed
    private val _speaking = MutableStateFlow(false)
    val speaking: StateFlow<Boolean> = _speaking
    private val _subtitle = MutableStateFlow("")
    val subtitle: StateFlow<String> = _subtitle
    /** Expression + body action of the line being spoken; the avatar reacts to every new line. */
    private val _mood = MutableStateFlow(Mood())
    val mood: StateFlow<Mood> = _mood
    private val _pending = MutableStateFlow(0)
    val pending: StateFlow<Int> = _pending
    private val _autoChat = MutableStateFlow(true)
    val autoChat: StateFlow<Boolean> = _autoChat

    private val _showSubtitle = MutableStateFlow(true)
    val showSubtitle: StateFlow<Boolean> = _showSubtitle
    // like the Mac studio: avatar background and the song's video box (hidden by default)
    private val _character = MutableStateFlow("ababa2d")
    val character: StateFlow<String> = _character
    private val _background = MutableStateFlow(DEFAULT_BACKGROUND)
    val background: StateFlow<String> = _background
    private val _showMusicVideo = MutableStateFlow(false)
    val showMusicVideo: StateFlow<Boolean> = _showMusicVideo
    private val _overlays = MutableStateFlow<List<OverlayItem>>(emptyList())
    val overlays: StateFlow<List<OverlayItem>> = _overlays
    private val _songRequests = MutableStateFlow(true)
    val songRequests: StateFlow<Boolean> = _songRequests
    private val _music = MutableStateFlow(MusicState())
    val music: StateFlow<MusicState> = _music
    private val _songQueue = MutableStateFlow<List<Song>>(emptyList())
    val songQueue: StateFlow<List<Song>> = _songQueue
    private val _autoPlay = MutableStateFlow(true)
    val autoPlay: StateFlow<Boolean> = _autoPlay
    private var autoJob: Job? = null
    private val recentAuto = ArrayDeque<String>()
    private const val MAX_SONGS = 20
    private const val MAX_SONGS_PER_VIEWER = 2

    private var queue = LiveQueue()
    private var tiktok: TikTokLive? = null
    private var watchJob: Job? = null
    private var dispatchJob: Job? = null
    private var lastActivity = System.currentTimeMillis()
    private var player: MediaPlayer? = null
    @Volatile private var busy = false

    fun init(context: Context) {
        if (::appContext.isInitialized) return
        appContext = context.applicationContext
        settings = Settings(appContext)
        llm = Llm(http, settings)
        tts = EdgeTts(http)
        eleven = ElevenTts(http)
        fish = FishTts(http)
        youtube = YouTubeSearch(http, settings)
        _showSubtitle.value = settings.showSubtitle
        _background.value = settings.background
        _character.value = settings.character
        _showMusicVideo.value = settings.showMusicVideo
        _overlays.value = overlaysFromJson(settings.overlaysJson)
        _songRequests.value = settings.songRequests
        _autoPlay.value = settings.autoPlay
        _music.value = MusicState(volume = settings.musicVolume)
        // Like the Mac: background music starts when the app opens, not only after going live
        scope.launch { kotlinx.coroutines.delay(2500); startAutoPlay() }
    }

    val isRunning get() = watchJob?.isActive == true

    private fun log(kind: String, text: String) {
        val t = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
        _feed.value = (_feed.value + FeedItem(t, kind, text)).takeLast(80)
    }

    private fun setState(s: String) { _state.value = s }

    fun setAutoChat(on: Boolean) { _autoChat.value = on }

    fun setShowSubtitle(on: Boolean) { _showSubtitle.value = on; settings.showSubtitle = on }
    fun setBackground(id: String) { _background.value = id; settings.background = id }
    fun setCharacter(id: String) { _character.value = id; settings.character = id }
    fun setShowMusicVideo(on: Boolean) { _showMusicVideo.value = on; settings.showMusicVideo = on }
    /** Pick a personality mode (like the Mac): its persona text becomes the active persona. */
    fun setPersonaMode(id: String) {
        val m = personaMode(id)
        settings.personaMode = m.id
        settings.persona = m.persona
    }

    fun setOverlays(items: List<OverlayItem>) { _overlays.value = items; settings.overlaysJson = overlaysToJson(items) }

    fun setSongRequests(on: Boolean) { _songRequests.value = on; settings.songRequests = on }

    // ------------------------------------------------------------- song requests

    /**
     * Find [query] on YouTube and add it to the song queue. From chat ([fromChat]) Khin
     * also confirms out loud; the host's own requests are added silently.
     */
    fun requestSong(query: String, by: String, byKey: String = "", fromChat: Boolean = false) {
        if (fromChat) {
            val mine = _songQueue.value.count { it.byKey == byKey } + (if (_music.value.song?.byKey == byKey) 1 else 0)
            if (byKey.isNotBlank() && mine >= MAX_SONGS_PER_VIEWER) {
                log("info", "Request $by ditolak: udah punya $MAX_SONGS_PER_VIEWER lagu di antrean")
                return
            }
            if (_songQueue.value.size >= MAX_SONGS) {
                log("info", "Antrean lagu penuh ($MAX_SONGS)")
                return
            }
        }
        log("song", "Nyari lagu \"$query\" (dari $by)...")
        scope.launch {
            try {
                val (id, title) = youtube.find(query)
                val song = Song(id, title, by, byKey)
                val position = addSong(song)
                log("song", if (position == 0) "Memutar: $title" else "Antrean #$position: $title")
                if (fromChat) {
                    queue.addNote(
                        "$by request lagu \"$title\"" +
                            (if (position == 0) " dan langsung diputar sekarang." else ", masuk antrean nomor $position.") +
                            "\nKonfirmasi singkat dengan semangat, sebut namanya, 1 kalimat."
                    )
                    _pending.value = queue.pendingCount()
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                log("error", "Lagu \"$query\" gagal: ${e.message}")
                if (fromChat && e is SongNotFound) {
                    queue.addNote("$by request lagu \"$query\" tapi ${e.message}. Minta maaf singkat dan suruh coba judul lain, 1 kalimat.")
                    _pending.value = queue.pendingCount()
                }
            }
        }
    }

    /** Returns 0 when the song starts right away, otherwise its place in the queue. */
    @Synchronized private fun addSong(song: Song): Int {
        val current = _music.value.song
        // A request replaces a song from the auto playlist right away.
        if (current == null || (current.auto && !song.auto)) {
            autoJob?.cancel()
            _music.value = _music.value.copy(token = _music.value.token + 1, song = song, paused = false)
            return 0
        }
        _songQueue.value = _songQueue.value + song
        return _songQueue.value.size
    }

    @Synchronized fun skipSong() {
        val next = _songQueue.value.firstOrNull()
        _songQueue.value = _songQueue.value.drop(1)
        _music.value = _music.value.copy(token = _music.value.token + 1, song = next, paused = false)
        if (next != null) log("song", "Memutar: ${next.title}") else startAutoPlay()
    }

    fun setAutoPlay(on: Boolean) {
        _autoPlay.value = on; settings.autoPlay = on
        if (on) startAutoPlay()
        else {
            autoJob?.cancel()
            if (_music.value.song?.auto == true) skipSong()
        }
    }

    fun setAutoPlaylist(text: String) { settings.autoPlaylist = text }

    fun autoPlaylistLines(): List<String> =
        settings.autoPlaylist.lines().map { it.trim() }.filter { it.isNotEmpty() }

    /** Nothing playing and nothing requested: pick a song from the auto playlist (avoiding recent ones). */
    private fun startAutoPlay() {
        if (!_autoPlay.value || _music.value.song != null || _songQueue.value.isNotEmpty()) return
        if (autoJob?.isActive == true) return
        val lines = autoPlaylistLines()
        if (lines.isEmpty()) return
        autoJob = scope.launch {
            val fresh = lines.filter { it !in recentAuto }.ifEmpty { lines }
            for (query in fresh.shuffled().take(3)) {
                try {
                    val (id, title) = youtube.find(query)
                    synchronized(this@Engine) {
                        if (_music.value.song != null || _songQueue.value.isNotEmpty() || !_autoPlay.value) return@launch
                        recentAuto.addLast(query)
                        while (recentAuto.size > minOf(4, lines.size - 1)) recentAuto.removeFirst()
                        _music.value = _music.value.copy(
                            token = _music.value.token + 1, song = Song(id, title, "otomatis", auto = true), paused = false,
                        )
                    }
                    log("song", "Lagu otomatis: $title")
                    return@launch
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    log("error", "Lagu otomatis \"$query\" gagal: ${e.message}")
                }
            }
        }
    }

    fun togglePause() { _music.value = _music.value.copy(paused = !_music.value.paused) }

    fun setMusicVolume(v: Int) {
        _music.value = _music.value.copy(volume = v.coerceIn(0, 100)); settings.musicVolume = _music.value.volume
    }

    @Synchronized fun removeSong(index: Int) {
        _songQueue.value = _songQueue.value.filterIndexed { i, _ -> i != index }
    }

    /** The player command as JSON for the avatar page; [duck] lowers the music while Khin talks. */
    fun musicJson(state: MusicState = _music.value, duck: Boolean = _speaking.value): String =
        org.json.JSONObject().put("token", state.token).put("id", state.song?.id ?: "")
            .put("paused", state.paused).put("volume", state.volume).put("duck", duck).toString()

    /** Called by the player page. Old tokens are ignored so one "ended" never skips two songs. */
    fun songEnded(token: Int) { if (token == _music.value.token) skipSong() }

    fun songFailed(token: Int, code: Int) {
        if (token != _music.value.token) return
        val why = when (code) {
            101, 150 -> "pemilik video melarang diputar di luar YouTube"
            100 -> "video sudah dihapus / private"
            else -> "error pemutar $code"
        }
        log("error", "Lagu \"${_music.value.song?.title}\" dilewati: $why")
        skipSong()
    }

    private val listener = object : TikTokListener {
        override fun onState(state: String, detail: String) {
            setState(state)
            if (state == "live") {
                log("info", "Terhubung ke live @${settings.username}")
                startAutoPlay()
            }
        }

        override fun onComment(user: TikTokUser, text: String) {
            log("comment", "${user.name}: $text")
            val song = parseSongCommand(text)
            if (song != null && _songRequests.value) {
                requestSong(song, user.name, user.key, fromChat = true)
                return
            }
            queue.addComment(user, text)
            _pending.value = queue.pendingCount()
        }

        override fun onGift(user: TikTokUser, giftName: String, count: Int, coins: Int, streaking: Boolean) {
            queue.addGift(user, giftName, count, streaking, coins)
            if (!streaking) log("gift", "${user.name} kirim $giftName x$count")
            _pending.value = queue.pendingCount()
        }

        override fun onJoin(user: TikTokUser) {
            if (queue.addJoin(user)) log("join", "${user.name} masuk (pernah gift, disapa)")
            _pending.value = queue.pendingCount()
        }

        override fun onLiveEnd() {
            log("info", "Live selesai")
            setState("live_ended")
        }
    }

    /** Start reading [username]'s live. Only one reader ever runs. */
    @Synchronized fun connect(username: String) {
        disconnect()
        val user = username.trim().removePrefix("@")
        settings.username = user
        queue = LiveQueue()
        llm.clearMemory()
        lastActivity = System.currentTimeMillis()
        val client = TikTokLive(http, listener)
        tiktok = client
        watchJob = scope.launch {
            while (isActive) {
                var retryMs = 30_000L
                try {
                    withContext(Dispatchers.IO) { client.run(this@launch, user) }
                    if (_state.value == "live_ended") retryMs = 30_000L
                } catch (e: CancellationException) {
                    throw e
                } catch (e: UserOfflineException) {
                    setState("offline")
                    log("info", "@$user belum live, cek lagi tiap 30 detik")
                } catch (e: UserNotFoundException) {
                    setState("not_found")
                    log("error", "Akun @$user tidak ditemukan")
                    break
                } catch (e: Exception) {
                    setState("error")
                    log("error", "Koneksi TikTok putus, nyambung lagi 5 detik (${e.message})")
                    retryMs = 5_000L
                }
                delay(retryMs)
            }
        }
        dispatchJob = scope.launch { dispatchLoop() }
    }

    @Synchronized fun disconnect() {
        watchJob?.cancel(); watchJob = null
        dispatchJob?.cancel(); dispatchJob = null
        tiktok?.close(); tiktok = null
        stopAudio()
        busy = false
        queue.clear()
        _pending.value = 0
        autoJob?.cancel()
        if (_music.value.song?.auto == true) {
            _music.value = _music.value.copy(token = _music.value.token + 1, song = null)
        }
        if (_state.value != "idle") log("info", "Terputus")
        setState("idle")
    }

    /** A reply that is ready to be spoken: AI text plus its synthesized voice. */
    private class Line(
        val text: String, val emotion: String, val action: String?, val file: File, val provider: String,
        /** Khin talking on her own because the live is quiet; a new comment may cut it off. */
        val proactive: Boolean = false,
    )

    private fun proactiveDue() = _autoChat.value && _state.value == "live" && settings.proactiveSeconds > 0 &&
        System.currentTimeMillis() - lastActivity >= settings.proactiveSeconds * 1000L

    /**
     * Speaks one item at a time, but prepares the next reply (AI + voice) while the
     * current one is playing, so viewers wait much less between answers.
     */
    private suspend fun dispatchLoop() = coroutineScope {
        var next: Deferred<Line?>? = null
        while (isActive) {
            if (next == null) {
                val prompt = queue.next()
                _pending.value = queue.pendingCount()
                if (prompt != null) next = async { prepare(prompt) }
                else if (proactiveDue()) next = async { prepare(llm.idlePrompt(), proactive = true) }
                else { delay(250); continue }
            }
            val line = next.await()
            next = null
            if (line == null) { lastActivity = System.currentTimeMillis(); continue }
            queue.next()?.let { prompt ->
                _pending.value = queue.pendingCount()
                next = async { prepare(prompt) }
            }
            log("ai", "Khin (${line.emotion}${line.action?.let { ", $it" } ?: ""}): ${line.text}  [${line.provider}]")
            busy = true
            // Like the Mac server: Khin's own filler talk stops as soon as a viewer needs an answer.
            val cutter = if (line.proactive) launch {
                while (isActive) {
                    if (queue.hasUrgent() || next != null) { interruptAudio(); break }
                    delay(300)
                }
            } else null
            try {
                playLine(line.text, line.emotion, line.file, line.action)
            } finally {
                cutter?.cancel()
                busy = false
                lastActivity = System.currentTimeMillis()
            }
        }
    }

    /** Ask the AI and synthesize the voice. One retry, so a hiccup doesn't drop a viewer's comment. */
    private suspend fun prepare(prompt: String, proactive: Boolean = false): Line? {
        var lastError: Exception? = null
        repeat(2) { attempt ->
            try {
                val reply = llm.chat(prompt)
                val file = synth(reply.text)
                return Line(reply.text, reply.emotion, reply.action, file, llm.lastProvider, proactive)
            } catch (e: TimeoutCancellationException) {
                lastError = IOException("suara kelamaan (timeout)")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                lastError = e
            }
            if (attempt == 0) delay(800)
        }
        log("error", (lastError?.message ?: "AI gagal menjawab") + " — dilewati")
        return null
    }

    private var ttsSeq = 0

    private var elevenWarned = false
    private var fishWarned = false

    /**
     * Voice for [text] as an MP3 file, like the Mac server: Fish Audio (s3-pro) when a key is
     * set, then ElevenLabs, and the Edge voice when those fail (no credit, outage) or are empty.
     */
    private suspend fun synth(text: String): File {
        var mp3: ByteArray? = null
        val engine = settings.ttsEngine
        if (engine == "fish" && settings.fishKey.isNotBlank()) {
            try {
                mp3 = withTimeout(30_000) {
                    fish.synthesize(text, settings.fishKey, settings.fishVoice, settings.fishModel)
                }
                fishWarned = false
            } catch (e: TimeoutCancellationException) {
                if (!fishWarned) log("error", "Fish Audio kelamaan, pakai suara cadangan dulu")
                fishWarned = true
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (!fishWarned) log("error", "${e.message} — pakai suara cadangan dulu")
                fishWarned = true
            }
        }
        if (mp3 == null && engine != "edge" && settings.elevenKey.isNotBlank()) {
            try {
                mp3 = withTimeout(30_000) {
                    eleven.synthesize(text, settings.elevenKey, settings.elevenVoice, settings.elevenModel)
                }
                elevenWarned = false
            } catch (e: TimeoutCancellationException) {
                if (!elevenWarned) log("error", "ElevenLabs kelamaan, pakai suara Edge dulu")
                elevenWarned = true
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (!elevenWarned) log("error", "${e.message} — pakai suara Edge dulu")
                elevenWarned = true
            }
        }
        if (mp3 == null) mp3 = withTimeout(20_000) { tts.synthesize(text, settings.voice, settings.rate) }
        // Several files in turn: the next line is written while the current one plays.
        return File(appContext.cacheDir, "khin_tts_${ttsSeq++ % 3}.mp3").apply { writeBytes(mp3) }
    }

    /** Speak [text] with the configured voice and wait until playback ends. */
    suspend fun say(text: String, emotion: String = "joy") = playLine(text, emotion, synth(text))

    private suspend fun playLine(text: String, emotion: String, file: File, action: String? = null) {
        _subtitle.value = text
        _mood.value = Mood(emotion, action, _mood.value.id + 1)
        _speaking.value = true
        try {
            // Safety net: a stuck player must never block the queue.
            withTimeoutOrNull(60_000) { withContext(Dispatchers.Main) { play(file) } }
        } finally {
            _speaking.value = false
        }
    }

    /** Resumes the line that is playing now, so [interruptAudio] can end it early. */
    private var playing: kotlin.coroutines.Continuation<Unit>? = null

    /** Stop the line being spoken (used to cut off Khin's own filler talk). */
    private fun interruptAudio() {
        scope.launch(Dispatchers.Main) {
            stopAudio()
            playing?.let { playing = null; runCatching { it.resume(Unit) } }
        }
    }

    private suspend fun play(file: File) = suspendCancellableCoroutine { cont ->
        stopAudio()
        val mp = MediaPlayer()
        player = mp
        playing = cont
        mp.setAudioAttributes(
            AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
        )
        mp.setDataSource(file.absolutePath)
        mp.setOnCompletionListener { stopAudio(); if (playing === cont) playing = null; if (cont.isActive) cont.resume(Unit) }
        mp.setOnErrorListener { _, _, _ -> stopAudio(); if (playing === cont) playing = null; if (cont.isActive) cont.resume(Unit); true }
        mp.setOnPreparedListener { it.start() }
        mp.prepareAsync()
        cont.invokeOnCancellation { scope.launch(Dispatchers.Main) { stopAudio() } }
    }

    private fun stopAudio() {
        player?.let { runCatching { it.stop() }; runCatching { it.release() } }
        player = null
    }

    /** "Test voice" button on the setup screen. */
    fun testVoice(onDone: (String?) -> Unit) {
        scope.launch {
            val err = try {
                say("Halo guys, queen-nya udah dateng nih, literally suara gua udah jalan, period."); null
            } catch (e: Exception) {
                e.message ?: "gagal"
            }
            withContext(Dispatchers.Main) { onDone(err) }
        }
    }

    fun testLlm(provider: String, onDone: (String?) -> Unit) {
        scope.launch {
            val err = llm.test(provider)
            withContext(Dispatchers.Main) { onDone(err) }
        }
    }
}
