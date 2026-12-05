package com.khin.vtuber

/** The two avatars, the same as the Mac studio (Karakter): id to label. */
val CHARACTERS: List<Pair<String, String>> = listOf("batgirl" to "BatGirl (Live2D)", "ababa2d" to "Ababa 2D")

/** Avatar backgrounds, the same choices as the Mac studio (Tampilan -> Background). */
data class Background(val id: String, val label: String, val css: String)

val BACKGROUNDS: List<Background> = listOf(
    Background("img:cartoon-night-landscape-moon.jpeg", "cartoon night landscape moon", "url(bg/cartoon-night-landscape-moon.jpeg) center / cover no-repeat"),
    Background("img:ceiling-window-room-night.jpeg", "ceiling window room night", "url(bg/ceiling-window-room-night.jpeg) center / cover no-repeat"),
    Background("img:cityscape.jpeg", "cityscape", "url(bg/cityscape.jpeg) center / cover no-repeat"),
    Background("img:computer-room-illustration.jpeg", "computer room illustration", "url(bg/computer-room-illustration.jpeg) center / cover no-repeat"),
    Background("img:congress.jpg", "congress", "url(bg/congress.jpg) center / cover no-repeat"),
    Background("img:field-night-painting-moon.jpeg", "field night painting moon", "url(bg/field-night-painting-moon.jpeg) center / cover no-repeat"),
    Background("img:lernado-diff-classroom-center.jpeg", "lernado diff classroom center", "url(bg/lernado-diff-classroom-center.jpeg) center / cover no-repeat"),
    Background("img:moon-over-mountain.jpeg", "moon over mountain", "url(bg/moon-over-mountain.jpeg) center / cover no-repeat"),
    Background("img:mountain-range-illustration.jpeg", "mountain range illustration", "url(bg/mountain-range-illustration.jpeg) center / cover no-repeat"),
    Background("img:night-landscape-grass-moon.jpeg", "night landscape grass moon", "url(bg/night-landscape-grass-moon.jpeg) center / cover no-repeat"),
    Background("img:night-scene-cartoon-moon.jpeg", "night scene cartoon moon", "url(bg/night-scene-cartoon-moon.jpeg) center / cover no-repeat"),
    Background("img:painting-valley-night-sky-2.jpeg", "painting valley night sky 2", "url(bg/painting-valley-night-sky-2.jpeg) center / cover no-repeat"),
    Background("img:room-interior-illustration.jpeg", "room interior illustration", "url(bg/room-interior-illustration.jpeg) center / cover no-repeat"),
    Background("img:sdxl-classroom-door-view.jpeg", "sdxl classroom door view", "url(bg/sdxl-classroom-door-view.jpeg) center / cover no-repeat"),
    Background("transparent", "Gelap (tanpa gambar)", "#15131C"),
    Background("green", "Green screen", "#00b140"),
    Background("blue", "Blue screen", "#0047bb"),
    Background("white", "Putih", "#ffffff"),
    Background("pink", "Pink pastel", "#ffd6e5"),
    Background("sunset", "Senja", "linear-gradient(160deg,#ffb88c 0%,#ff6a88 55%,#8e44ad 100%)"),
    Background("galaxy", "Galaksi", "radial-gradient(ellipse at 30% 20%,#5b2a86 0%,#1a1033 55%,#05040c 100%)"),
    Background("ocean", "Laut", "linear-gradient(180deg,#4facfe 0%,#00c6fb 50%,#005bea 100%)"),
    Background("pastel", "Pastel", "linear-gradient(135deg,#a8edea 0%,#fed6e3 100%)"),
    Background("mint", "Mint", "linear-gradient(160deg,#d4fc79 0%,#96e6a1 100%)"),
    Background("tiktok", "TikTok", "linear-gradient(135deg,#25f4ee 0%,#111 45%,#111 55%,#fe2c55 100%)"),
)

const val DEFAULT_BACKGROUND = "img:moon-over-mountain.jpeg"

fun backgroundCss(id: String): String = (BACKGROUNDS.firstOrNull { it.id == id } ?: BACKGROUNDS.first { it.id == DEFAULT_BACKGROUND }).css
