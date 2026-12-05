package com.khin.vtuber

import android.Manifest
import android.annotation.SuppressLint
import android.content.pm.PackageManager
import android.graphics.Color as AColor
import android.os.Build
import android.os.Bundle
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.clickable
import androidx.compose.foundation.border
import androidx.compose.foundation.Image
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.ClosedCaption
import androidx.compose.material.icons.filled.ClosedCaptionDisabled
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.webkit.WebViewAssetLoader

private val Pink = Color(0xFFFF4F8B)
private val Bg = Color(0xFF15131C)
private val Card = Color(0xFF221F2C)
private val Muted = Color(0xFFA39DB5)

class MainActivity : ComponentActivity() {
    private val avatar by lazy { createAvatarWebView(this) }

    override fun onDestroy() {
        (avatar.parent as? ViewGroup)?.removeView(avatar)
        avatar.destroy()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Engine.init(this)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Pink, background = Bg, surface = Card)) {
                Surface(Modifier.fillMaxSize(), color = Bg) {
                    // first run: the API key panel; afterwards the live screen
                    var screen by remember { mutableStateOf(if (Engine.settings.hasAnyKey) "live" else "keys") }
                    when (screen) {
                        "keys" -> ApiKeysScreen(onDone = { screen = if (Engine.settings.hasAnyKey) "setup" else "keys" })
                        "setup" -> SetupScreen(onDone = { screen = "live" }, onKeys = { screen = "keys" })
                        else -> LiveScreen(avatar, onSettings = { screen = "setup" })
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- API key panel

/** All API keys in their own panel (like the Mac studio's "API key" section). */
@Composable
fun ApiKeysScreen(onDone: () -> Unit) {
    val s = Engine.settings
    var gemini by remember { mutableStateOf(s.geminiKey) }
    var groq by remember { mutableStateOf(s.groqKey) }
    var fishKey by remember { mutableStateOf(s.fishKey) }
    var elevenKey by remember { mutableStateOf(s.elevenKey) }
    var youtubeKey by remember { mutableStateOf(s.youtubeKey) }
    var showKeys by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }

    fun save() {
        s.geminiKey = gemini; s.groqKey = groq; s.fishKey = fishKey; s.elevenKey = elevenKey; s.youtubeKey = youtubeKey
    }

    Column(
        Modifier.fillMaxSize().safeDrawingPadding().imePadding().verticalScroll(rememberScrollState()).padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("API key", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = Pink)
        Text("Key disimpan terenkripsi di HP ini saja. Isi minimal Gemini atau Groq.", color = Muted, fontSize = 14.sp)

        SectionCard("Gemini (otak utama, bisa searching Google)") {
            KeyField("API key Gemini", gemini, showKeys) { gemini = it }
            OutlinedButton(onClick = {
                save(); status = "Ngetes Gemini..."
                Engine.testLlm("Gemini") { err -> status = if (err == null) "Gemini OK ✓" else "Gemini gagal: $err" }
            }) { Text("Tes Gemini") }
        }
        SectionCard("Groq (cadangan)") {
            KeyField("API key Groq (boleh kosong)", groq, showKeys) { groq = it }
            OutlinedButton(onClick = {
                save(); status = "Ngetes Groq..."
                Engine.testLlm("Groq") { err -> status = if (err == null) "Groq OK ✓" else "Groq gagal: $err" }
            }) { Text("Tes Groq") }
        }
        SectionCard("Fish Audio (suara utama)") {
            KeyField("API key Fish Audio (boleh kosong)", fishKey, showKeys) { fishKey = it }
        }
        SectionCard("ElevenLabs (suara cadangan)") {
            KeyField("API key ElevenLabs (boleh kosong)", elevenKey, showKeys) { elevenKey = it }
        }
        SectionCard("YouTube (request lagu, opsional)") {
            Text("Tanpa key, Khin nyari lewat halaman pencarian YouTube; dengan key hasilnya lebih stabil.", color = Muted, fontSize = 13.sp)
            KeyField("API key YouTube Data (boleh kosong)", youtubeKey, showKeys) { youtubeKey = it }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Switch(checked = showKeys, onCheckedChange = { showKeys = it })
            Spacer(Modifier.width(8.dp)); Text("Tampilkan key", color = Muted)
        }
        if (status.isNotBlank()) Text(status, color = if (status.contains("gagal")) Color(0xFFFF8A8A) else Muted)
        Button(
            onClick = { save(); if (s.hasAnyKey) onDone() else status = "Isi minimal Gemini atau Groq dulu" },
            modifier = Modifier.fillMaxWidth().height(52.dp),
        ) { Text("Simpan key", fontSize = 16.sp) }
        Spacer(Modifier.height(24.dp))
    }
}

// ---------------------------------------------------------------- settings

@Composable
fun SetupScreen(onDone: () -> Unit, onKeys: () -> Unit) {
    val s = Engine.settings
    var geminiModel by remember { mutableStateOf(s.geminiModel) }
    var groqModel by remember { mutableStateOf(s.groqModel) }
    var persona by remember { mutableStateOf(s.persona) }
    var voice by remember { mutableStateOf(s.voice) }
    var proactive by remember { mutableStateOf(s.proactiveSeconds.toString()) }
    var status by remember { mutableStateOf("") }
    var characterName by remember { mutableStateOf(s.characterName) }
    var personaModeId by remember { mutableStateOf(s.personaMode) }
    var ttsEngine by remember { mutableStateOf(s.ttsEngine) }
    val character by Engine.character.collectAsState()
    val background by Engine.background.collectAsState()
    val showSubtitle by Engine.showSubtitle.collectAsState()
    val showMusicVideo by Engine.showMusicVideo.collectAsState()
    var fishVoice by remember { mutableStateOf(s.fishVoice) }
    var fishModel by remember { mutableStateOf(s.fishModel) }
    var elevenVoice by remember { mutableStateOf(s.elevenVoice) }
    var elevenModel by remember { mutableStateOf(s.elevenModel) }

    fun save() {
        s.characterName = characterName.ifBlank { "Khin" }
        s.personaMode = personaModeId
        s.ttsEngine = ttsEngine
        s.fishVoice = fishVoice.ifBlank { "cf196d44989049b9a3d94a96072da5fe" }
        s.fishModel = fishModel.ifBlank { "s3-pro" }
        s.elevenVoice = elevenVoice.ifBlank { "WAotVoK2Yv2ufjocfYYs" }
        s.elevenModel = elevenModel.ifBlank { "eleven_v3" }
        s.geminiModel = geminiModel.ifBlank { "gemini-3.5-flash" }
        s.groqModel = groqModel.ifBlank { "openai/gpt-oss-120b" }
        s.persona = persona.ifBlank { DEFAULT_PERSONA }
        s.voice = voice.ifBlank { "id-ID-GadisNeural" }
        s.proactiveSeconds = proactive.toIntOrNull()?.coerceIn(0, 600) ?: 10
    }

    Column(
        Modifier.fillMaxSize().safeDrawingPadding().imePadding().verticalScroll(rememberScrollState()).padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("Pengaturan", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = Pink)
        OutlinedButton(onClick = { save(); onKeys() }, modifier = Modifier.fillMaxWidth()) { Text("🔑  API key (Gemini, Groq, Fish, ElevenLabs, YouTube)") }

        SectionCard("Karakter") {
            Text("Avatar yang tampil (langsung ganti). AI-nya juga pakai nama di bawah buat dirinya sendiri.", color = Muted, fontSize = 13.sp)
            ChipRow(CHARACTERS.map { it.first to it.second }, character) { Engine.setCharacter(it) }
            Field("Nama karakter", characterName) { characterName = it }
        }

        SectionCard("Kepribadian") {
            Text(personaMode(personaModeId).desc, color = Muted, fontSize = 13.sp)
            ChipRow(PERSONA_MODES.map { it.id to it.label }, personaModeId) { id ->
                personaModeId = id
                persona = personaMode(id).persona          // the persona box below shows the mode's text
            }
        }

        SectionCard("Tampilan") {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = showSubtitle, onCheckedChange = { Engine.setShowSubtitle(it) })
                Spacer(Modifier.width(8.dp)); Text("Caption (teks omongan Khin)", color = Muted, fontSize = 13.sp)
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = showMusicVideo, onCheckedChange = { Engine.setShowMusicVideo(it) })
                Spacer(Modifier.width(8.dp)); Text("Tampilkan video lagu di avatar", color = Muted, fontSize = 13.sp)
            }
            Text("Background (ketuk fotonya, langsung kepakai)", color = Muted, fontSize = 13.sp)
            BackgroundGrid(background) { Engine.setBackground(it) }
        }

        SectionCard("Otak AI") {
            Field("Model Gemini", geminiModel) { geminiModel = it }
            Field("Model Groq (cadangan)", groqModel) { groqModel = it }
        }

        SectionCard("Suara Khin") {
            Text("Mesin suara utama. Kalau gagal / saldo habis, otomatis pindah ke cadangan, terakhir Edge.", color = Muted, fontSize = 13.sp)
            ChipRow(listOf("fish" to "Fish Audio", "eleven" to "ElevenLabs", "edge" to "Edge (gratis)"), ttsEngine) { ttsEngine = it }
            Text("Fish Audio: model s3-pro = paling natural (butuh saldo). Saldo habis? pakai s2.1-pro-free (gratis, logat agak kaku).", color = Muted, fontSize = 13.sp)
            Field("Fish voice ID", fishVoice) { fishVoice = it }
            Field("Fish model (s3-pro, s2.1-pro, s2.1-pro-free)", fishModel) { fishModel = it }
            Field("ElevenLabs voice ID", elevenVoice) { elevenVoice = it }
            Field("ElevenLabs model (eleven_v3, eleven_multilingual_v2, eleven_flash_v2_5)", elevenModel) { elevenModel = it }
            Field("Suara Edge (cadangan terakhir)", voice) { voice = it }
            OutlinedButton(onClick = {
                save(); status = "Ngetes suara..."
                Engine.testVoice { err -> status = if (err == null) "Suara OK ✓" else "Suara gagal: $err" }
            }) { Text("Tes suara") }
        }

        SectionCard("Ngobrol") {
            Field("Ngomong sendiri kalau sepi (detik, 0 = mati)", proactive, KeyboardType.Number) { proactive = it }
            OutlinedTextField(
                value = persona, onValueChange = { persona = it }, label = { Text("Persona (teks mode kepribadian, boleh diedit)") },
                modifier = Modifier.fillMaxWidth().height(220.dp),
            )
        }

        if (status.isNotBlank()) Text(status, color = if (status.contains("gagal")) Color(0xFFFF8A8A) else Muted)

        Button(
            onClick = {
                save()
                if (s.hasAnyKey) onDone() else { status = "Isi API key dulu"; onKeys() }
            },
            modifier = Modifier.fillMaxWidth().height(52.dp),
        ) { Text("Simpan & lanjut ke TikTok", fontSize = 16.sp) }
        Spacer(Modifier.height(24.dp))
    }
}

/** Background photos as tappable thumbnails (3 per row). */
@Composable
private fun BackgroundGrid(selected: String, onPick: (String) -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val photos = remember { BACKGROUNDS.filter { it.id.startsWith("img:") } }
    val thumbs = remember {
        photos.associate { bg ->
            bg.id to runCatching {
                ctx.assets.open("avatar/bg/" + bg.id.removePrefix("img:")).use { input ->
                    android.graphics.BitmapFactory.decodeStream(input, null,
                        android.graphics.BitmapFactory.Options().apply { inSampleSize = 4 })?.asImageBitmap()
                }
            }.getOrNull()
        }
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for (row in photos.chunked(3)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (bg in row) {
                    val on = bg.id == selected
                    Box(
                        Modifier.weight(1f).height(64.dp)
                            .background(Card, RoundedCornerShape(10.dp))
                            .border(if (on) 3.dp else 1.dp, if (on) Pink else Muted.copy(alpha = 0.4f), RoundedCornerShape(10.dp))
                            .padding(if (on) 3.dp else 1.dp)
                            .clickable { onPick(bg.id) },
                    ) {
                        thumbs[bg.id]?.let {
                            Image(it, bg.label, contentScale = ContentScale.Crop,
                                modifier = Modifier.fillMaxSize().clip(RoundedCornerShape(8.dp)))
                        }
                    }
                }
                repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
}

/** A row of choices (like the Mac studio's chips); scrolls sideways when it does not fit. */
@Composable
private fun ChipRow(options: List<Pair<String, String>>, selected: String, onPick: (String) -> Unit) {
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((id, label) in options) {
            if (id == selected) Button(onClick = { onPick(id) }) { Text(label, fontSize = 13.sp) }
            else OutlinedButton(onClick = { onPick(id) }) { Text(label, fontSize = 13.sp) }
        }
    }
}

@Composable
private fun SectionCard(title: String, content: @Composable () -> Unit) {
    Column(
        Modifier.fillMaxWidth().background(Card, RoundedCornerShape(16.dp)).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(title, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
        content()
    }
}

@Composable
private fun KeyField(label: String, value: String, show: Boolean, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = onChange, label = { Text(label) }, singleLine = true,
        visualTransformation = if (show) VisualTransformation.None else PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun Field(label: String, value: String, type: KeyboardType = KeyboardType.Text, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = onChange, label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = type),
        modifier = Modifier.fillMaxWidth(),
    )
}

// ----------------------------------------------------------------- live screen

private val STATE_LABEL = mapOf(
    "idle" to "Belum terhubung", "connecting" to "Menghubungkan...", "live" to "LIVE · membaca chat",
    "offline" to "Belum live, nunggu...", "error" to "Koneksi putus, nyambung lagi...",
    "not_found" to "Akun tidak ditemukan", "live_ended" to "Live selesai",
)

@Composable
fun LiveScreen(avatar: WebView, onSettings: () -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val state by Engine.state.collectAsState()
    val speaking by Engine.speaking.collectAsState()
    val subtitle by Engine.subtitle.collectAsState()
    val mood by Engine.mood.collectAsState()
    val showSubtitle by Engine.showSubtitle.collectAsState()
    val overlays by Engine.overlays.collectAsState()
    val music by Engine.music.collectAsState()
    val background by Engine.background.collectAsState()
    val showMusicVideo by Engine.showMusicVideo.collectAsState()
    val character by Engine.character.collectAsState()
    var username by remember { mutableStateOf(Engine.settings.username) }
    var showPanel by rememberSaveable { mutableStateOf(true) }
    var showHeader by rememberSaveable { mutableStateOf(true) }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val connected = state != "idle" && state != "not_found"

    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        if (showHeader) Row(
            Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Khin", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = Pink)
            Spacer(Modifier.width(10.dp))
            val live = state == "live"
            Box(Modifier.size(9.dp).background(if (live) Color(0xFF3DDC84) else Muted, RoundedCornerShape(50)))
            Spacer(Modifier.width(6.dp))
            Text(STATE_LABEL[state] ?: state, color = Muted, fontSize = 13.sp, maxLines = 1, modifier = Modifier.weight(1f))
            IconButton(onClick = { Engine.setShowSubtitle(!showSubtitle) }) {
                Icon(
                    if (showSubtitle) Icons.Filled.ClosedCaption else Icons.Filled.ClosedCaptionDisabled,
                    if (showSubtitle) "Matikan subtitle" else "Nyalakan subtitle",
                    tint = if (showSubtitle) Pink else Muted,
                )
            }
            IconButton(onClick = { showPanel = !showPanel }) {
                Icon(
                    if (showPanel) Icons.Filled.VisibilityOff else Icons.Filled.Visibility,
                    if (showPanel) "Sembunyikan panel" else "Tampilkan panel", tint = Muted,
                )
            }
            IconButton(onClick = { showHeader = false }) { Icon(Icons.Filled.ExpandLess, "Sembunyikan header", tint = Muted) }
            IconButton(onClick = onSettings) { Icon(Icons.Filled.Settings, "Pengaturan", tint = Muted) }
        }

        val landscape = androidx.compose.ui.platform.LocalConfiguration.current.orientation ==
            android.content.res.Configuration.ORIENTATION_LANDSCAPE
        val avatarArea: @Composable (Modifier) -> Unit = { mod -> Box(mod) {
            AvatarView(avatar, speaking, mood, music, Modifier.fillMaxSize(), background, showMusicVideo, character)
            OverlayLayer(
                overlays,
                onMoved = { id, x, y -> Engine.setOverlays(Engine.overlays.value.map { if (it.id == id) it.copy(x = x, y = y) else it }) },
                modifier = Modifier.fillMaxSize(),
                subtitle = if (showSubtitle && subtitle.isNotBlank() && speaking) {
                    {
                        Text(
                            subtitle, color = Color.White, fontSize = 15.sp,
                            modifier = Modifier.padding(horizontal = 12.dp)
                                .background(Color(0xB3000000), RoundedCornerShape(12.dp)).padding(10.dp),
                        )
                    }
                } else null,
            )
            // Small button to bring the header back once it is hidden.
            if (!showHeader) IconButton(
                onClick = { showHeader = true },
                modifier = Modifier.align(Alignment.TopEnd).padding(6.dp).size(34.dp)
                    .background(Color(0x66221F2C), RoundedCornerShape(50)),
            ) { Icon(Icons.Filled.ExpandMore, "Tampilkan header", tint = Color(0xB3FFFFFF)) }
        } }

        val panel: @Composable (Modifier, Modifier) -> Unit = { mod, bodyMod -> Column(
            mod.background(Card, if (landscape) RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp)
                else RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp))
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = username, onValueChange = { username = it.trim().removePrefix("@") },
                    label = { Text("Username TikTok") }, prefix = { Text("@") }, singleLine = true,
                    enabled = !connected, modifier = Modifier.weight(1f),
                )
                Spacer(Modifier.width(10.dp))
                if (!connected) {
                    Button(onClick = { if (username.isNotBlank()) KhinService.start(ctx, username) }) { Text("Hubungkan") }
                } else {
                    Button(
                        onClick = { KhinService.stop(ctx) },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF55505F)),
                    ) { Text("Putuskan") }
                }
            }
            TabRow(selectedTabIndex = tab, containerColor = Card) {
                listOf("Chat", "Lagu", "Teks").forEachIndexed { i, label ->
                    Tab(selected = tab == i, onClick = { tab = i }, text = { Text(label) })
                }
            }
            Box(bodyMod.fillMaxWidth()) {
                when (tab) {
                    0 -> ChatTab()
                    1 -> SongTab()
                    else -> Column(Modifier.verticalScroll(rememberScrollState())) {
                        OverlayEditor(overlays) { Engine.setOverlays(it) }
                    }
                }
            }
        } }

        if (landscape) {
            // Side by side: avatar on the left, controls on the right.
            Row(Modifier.fillMaxWidth().weight(1f)) {
                avatarArea(Modifier.weight(1f).fillMaxHeight())
                if (showPanel) panel(Modifier.fillMaxWidth(0.42f).fillMaxHeight(), Modifier.weight(1f))
            }
        } else {
            avatarArea(Modifier.fillMaxWidth().weight(1f))
            if (showPanel) panel(Modifier.fillMaxWidth(), Modifier.height(210.dp))
        }
    }
}

@Composable
private fun ChatTab() {
    val feed by Engine.feed.collectAsState()
    val pending by Engine.pending.collectAsState()
    val autoChat by Engine.autoChat.collectAsState()
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Switch(checked = autoChat, onCheckedChange = { Engine.setAutoChat(it) })
            Spacer(Modifier.width(8.dp))
            Text("Ngomong sendiri kalau sepi", color = Muted, fontSize = 13.sp, modifier = Modifier.weight(1f))
            Text("Antrean: $pending", color = Muted, fontSize = 13.sp)
        }
        val listState = rememberLazyListState()
        LaunchedEffect(feed.size) { if (feed.isNotEmpty()) listState.animateScrollToItem(feed.size - 1) }
        LazyColumn(Modifier.fillMaxWidth().weight(1f), state = listState) {
            items(feed) { item ->
                val color = when (item.kind) {
                    "gift" -> Color(0xFFFFD36E); "join" -> Color(0xFF8FD9FF); "ai" -> Pink
                    "song" -> Color(0xFFB9F27C); "error" -> Color(0xFFFF8A8A); else -> Color(0xFFE6E1F0)
                }
                Text("${item.time}  ${item.text}", color = color, fontSize = 13.sp, modifier = Modifier.padding(vertical = 2.dp))
            }
        }
    }
}

@Composable
private fun SongTab() {
    val music by Engine.music.collectAsState()
    val songs by Engine.songQueue.collectAsState()
    val requests by Engine.songRequests.collectAsState()
    val autoPlay by Engine.autoPlay.collectAsState()
    val showVideo by Engine.showMusicVideo.collectAsState()
    var query by remember { mutableStateOf("") }
    var playlist by remember { mutableStateOf(Engine.settings.autoPlaylist) }
    var editPlaylist by remember { mutableStateOf(false) }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = requests, onCheckedChange = { Engine.setSongRequests(it) })
                Spacer(Modifier.width(8.dp))
                Text("Terima request dari chat: !lagu judul", color = Muted, fontSize = 13.sp)
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = showVideo, onCheckedChange = { Engine.setShowMusicVideo(it) })
                Spacer(Modifier.width(8.dp))
                Text("Tampilkan video lagu di avatar (kalau mati, lagu tetap jalan)", color = Muted, fontSize = 13.sp)
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = autoPlay, onCheckedChange = { Engine.setAutoPlay(it) })
                Spacer(Modifier.width(8.dp))
                Text("Putar lagu otomatis kalau nggak ada request", color = Muted, fontSize = 13.sp, modifier = Modifier.weight(1f))
                TextButton(onClick = { editPlaylist = !editPlaylist }) { Text(if (editPlaylist) "Tutup" else "Daftar lagu") }
            }
        }
        if (editPlaylist) item {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedTextField(
                    value = playlist, onValueChange = { playlist = it },
                    label = { Text("Lagu otomatis (satu judul / link per baris)") },
                    modifier = Modifier.fillMaxWidth().height(180.dp),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { Engine.setAutoPlaylist(playlist); editPlaylist = false }) { Text("Simpan daftar") }
                    OutlinedButton(onClick = { playlist = DEFAULT_AUTO_PLAYLIST }) { Text("Pakai bawaan") }
                }
            }
        }
        item {
            val song = music.song
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.MusicNote, null, tint = Pink)
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(song?.title ?: "Nggak ada lagu", maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 14.sp)
                    if (song != null) Text("request: ${song.by}", color = Muted, fontSize = 11.sp)
                }
                IconButton(enabled = song != null, onClick = { Engine.togglePause() }) {
                    Icon(if (music.paused) Icons.Filled.PlayArrow else Icons.Filled.Pause, if (music.paused) "Putar" else "Jeda")
                }
                IconButton(enabled = song != null || songs.isNotEmpty(), onClick = { Engine.skipSong() }) {
                    Icon(Icons.Filled.SkipNext, "Lewati")
                }
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.AutoMirrored.Filled.VolumeUp, "Volume", tint = Muted)
                Slider(
                    value = music.volume.toFloat(), onValueChange = { Engine.setMusicVolume(it.toInt()) },
                    valueRange = 0f..100f, modifier = Modifier.weight(1f).padding(horizontal = 8.dp),
                )
                Text("${music.volume}", color = Muted, fontSize = 12.sp)
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = query, onValueChange = { query = it }, singleLine = true,
                    label = { Text("Judul lagu / link YouTube") }, modifier = Modifier.weight(1f),
                )
                Spacer(Modifier.width(8.dp))
                Button(enabled = query.isNotBlank(), onClick = {
                    Engine.requestSong(query.trim(), "host"); query = ""
                }) { Text("Tambah") }
            }
        }
        if (songs.isEmpty()) item { Text("Antrean kosong", color = Muted, fontSize = 13.sp) }
        itemsIndexed(songs) { i, song ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${i + 1}.", color = Muted, fontSize = 13.sp, modifier = Modifier.width(24.dp))
                Column(Modifier.weight(1f)) {
                    Text(song.title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 13.sp)
                    Text("request: ${song.by}", color = Muted, fontSize = 11.sp)
                }
                IconButton(onClick = { Engine.removeSong(i) }) { Icon(Icons.Filled.Close, "Hapus", tint = Muted) }
            }
        }
    }
}

/** Bridge for the YouTube player inside the avatar page. */
private class MusicBridge {
    @JavascriptInterface fun onSongEnded(token: Int) = Engine.songEnded(token)
    @JavascriptInterface fun onSongError(token: Int, code: Int) = Engine.songFailed(token, code)
    @JavascriptInterface fun musicState(): String = Engine.musicJson()
}

/** The avatar page lives as long as the activity, so music keeps playing on the settings screen. */
@SuppressLint("SetJavaScriptEnabled")
fun createAvatarWebView(context: android.content.Context): WebView {
    val loader = WebViewAssetLoader.Builder()
        .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(context))
        .build()
    return WebView(context).apply {
        setBackgroundColor(AColor.rgb(0x15, 0x13, 0x1C))
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        addJavascriptInterface(MusicBridge(), "KhinApp")
        webChromeClient = object : android.webkit.WebChromeClient() {
            override fun onConsoleMessage(m: android.webkit.ConsoleMessage): Boolean {
                android.util.Log.d("KhinAvatar", "${m.messageLevel()} ${m.message()} @${m.sourceId()}:${m.lineNumber()}")
                return true
            }
        }
        webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                loader.shouldInterceptRequest(request.url)
        }
        loadUrl("https://appassets.androidplatform.net/assets/avatar/index.html")
    }
}

@Composable
fun AvatarView(
    web: WebView, speaking: Boolean, mood: Mood, music: MusicState, modifier: Modifier = Modifier,
    background: String = DEFAULT_BACKGROUND, showMusicVideo: Boolean = false, character: String = "ababa2d",
) {
    AndroidView(
        modifier = modifier,
        factory = { (web.parent as? ViewGroup)?.removeView(web); web },
        update = { w ->
            w.evaluateJavascript(
                "window.setMood && window.setMood('${mood.emotion}', ${mood.id}, ${mood.action?.let { "'$it'" } ?: "null"}); " +
                    "window.setSpeaking && window.setSpeaking($speaking); " +
                    "window.music && window.music(${Engine.musicJson(music, speaking)}); " +
                    "window.setBg && window.setBg(${org.json.JSONObject.quote(backgroundCss(background))}); " +
                    "window.setMusicVisible && window.setMusicVisible($showMusicVideo); " +
                    "window.setCharacter && window.setCharacter('$character')",
                null,
            )
        },
    )
}
