package com.khin.vtuber

/**
 * What Khin says next, one item at a time (same rules as the Mac server):
 * 1. thank-yous for gifts
 * 1b. notes from the app (song requests)
 * 2. comments from viewers who already sent a gift (at least 1 coin)
 * 3. all other comments, oldest first (none are skipped)
 * 4. greetings, only for viewers who already sent a gift, grouped every [greetIntervalMs]
 */
class LiveQueue(
    private val greetIntervalMs: Long = 15_000,
    /** From this many waiting comments on, up to [batchSize] are answered in one reply so the backlog shrinks. */
    private val batchFrom: Int = 3,
    private val batchSize: Int = 3,
    private val now: () -> Long = System::currentTimeMillis,
    private val random: kotlin.random.Random = kotlin.random.Random.Default,
) {
    /** What Khin knows about one supporter, so a greeting can mention something real. */
    private class Fan(var name: String) {
        var gifts = 0
        var coins = 0
        val giftNames = LinkedHashSet<String>()
        var visits = 0
        var lastComment: String? = null
    }

    private data class Comment(val user: TikTokUser, val text: String)
    private data class GiftItem(val user: TikTokUser, val gift: String, val count: Int)

    private val comments = ArrayList<Comment>()
    private val gifts = ArrayList<GiftItem>()
    private val joins = ArrayList<TikTokUser>()
    private val notes = ArrayList<String>()
    private val gifters = HashSet<String>()
    private val fans = HashMap<String, Fan>()
    private var lastGreet = 0L
    private val recentStyles = ArrayDeque<Int>()

    @Synchronized fun isGifter(user: TikTokUser) = user.key in gifters

    @Synchronized fun addComment(user: TikTokUser, text: String) {
        val clean = text.split(Regex("\\s+")).joinToString(" ").take(200)
        comments.add(Comment(user, clean))
        if (user.key in gifters) fans.getOrPut(user.key) { Fan(user.name) }.lastComment = clean.take(80)
    }

    /** Every gift costs at least 1 coin, so the sender counts as a supporter right away. */
    @Synchronized fun addGift(user: TikTokUser, gift: String, count: Int, streaking: Boolean, coins: Int = 0) {
        if (user.key.isNotBlank()) gifters.add(user.key)
        if (streaking) return
        gifts.add(GiftItem(user, gift, count))
        if (user.key.isBlank()) return
        val fan = fans.getOrPut(user.key) { Fan(user.name) }
        fan.name = user.name
        fan.gifts += count
        fan.coins += coins * count
        fan.giftNames.add(gift)
    }

    /** A ready-made prompt for Khin (for example a song-request confirmation). Spoken after gifts. */
    @Synchronized fun addNote(prompt: String) { notes.add(prompt) }

    /** Returns true when the viewer will be greeted. */
    @Synchronized fun addJoin(user: TikTokUser): Boolean {
        if (user.key !in gifters) return false
        fans.getOrPut(user.key) { Fan(user.name) }.visits++
        if (joins.none { it.key == user.key }) joins.add(user)
        return true
    }

    @Synchronized fun pendingCount() = comments.size + gifts.size + joins.size + notes.size

    /** Something a viewer is waiting for (greetings wait for their interval, so they don't count). */
    @Synchronized fun hasUrgent() = comments.isNotEmpty() || gifts.isNotEmpty() || notes.isNotEmpty()

    @Synchronized fun clear() {
        comments.clear(); gifts.clear(); joins.clear(); notes.clear()
    }

    @Synchronized fun next(): String? {
        if (gifts.isNotEmpty()) {
            val batch = gifts.take(5)
            repeat(batch.size) { gifts.removeAt(0) }
            val lines = batch.joinToString(" | ") { g ->
                "penonton bernama ${g.user.name} ngasih gift '${g.gift}'" + if (g.count > 1) " sebanyak ${g.count}" else ""
            }
            return "Ada gift masuk di live: $lines\n" +
                "Bilang makasih dengan HEBOH ke NAMA PENGIRIMNYA (bukan nama gift-nya), manjain dia kayak sultan, " +
                "boleh pake aksi [jump] atau [dance]. Maksimal 2 kalimat."
        }
        if (notes.isNotEmpty()) return notes.removeAt(0)
        if (comments.size >= batchFrom) {
            val picked = ArrayList<Comment>()
            while (picked.size < batchSize && comments.isNotEmpty()) {
                val i = comments.indexOfFirst { it.user.key.isNotBlank() && it.user.key in gifters }
                picked.add(comments.removeAt(if (i >= 0) i else 0))
            }
            val lines = picked.joinToString("\n") {
                "- ${it.user.name}" + (if (it.user.key in gifters) " (pendukung, udah kirim gift)" else "") + ": \"${it.text}\""
            }
            return "Chat lagi rame, ada ${picked.size} komen sekaligus:\n$lines\n" +
                "Jawab SEMUANYA satu per satu, jangan ada yang dilewatin: tiap orang 1 kalimat, " +
                "sebut namanya tanpa @, tanpa halo. Pendukung dijawab duluan."
        }
        if (comments.isNotEmpty()) {
            val i = comments.indexOfFirst { it.user.key.isNotBlank() && it.user.key in gifters }
            val c = comments.removeAt(if (i >= 0) i else 0)
            if (c.user.key in gifters) {
                return "${c.user.name} (dia pendukung live, udah kirim gift) komen: \"${c.text}\"\n" +
                    "Jawab isinya dengan manis dan niat karena dia VIP, panggil namanya tanpa @, tanpa halo, maksimal 2 kalimat."
            }
            return "${c.user.name} (belum pernah kirim gift) komen: \"${c.text}\"\n" +
                "Langsung jawab isinya, panggil namanya tanpa @, tanpa halo, maksimal 2 kalimat. " +
                "Boleh roasting lucu atau selipin minta gift kalo pas, jangan tiap kali."
        }
        if (joins.isNotEmpty() && now() - lastGreet >= greetIntervalMs) {
            val users = joins.toList()
            joins.clear()
            lastGreet = now()
            return greeting(users)
        }
        return null
    }

    /** Greeting styles. One is picked at random, never one of the last few, so greetings don't sound the same. */
    private val styles = listOf(
        "sambut kayak MC acara yang heboh ngumumin tamu VIP datang",
        "pura-pura kaget dan nuduh dia baru inget sama kamu",
        "langsung todong dia, tanya lagi ngapain atau abis dari mana",
        "sambut sambil pamer atau nyombong dikit soal live kamu sekarang",
        "sambut kayak ketemu bestie lama, akrab dan sok dramatis",
        "roasting tipis soal gift atau kebiasaan dia (pakai info di atas kalau ada)",
        "sambut dengan gaya bisik-bisik rahasia, kayak dia orang dalam",
        "kasih dia 'jabatan' lucu di live ini (misal satpam live, sultan, penjaga chat)",
        "sambut pakai pantun pendek atau rima ngaco",
        "sambut sambil nyambungin ke obrolan yang lagi rame di live",
    )

    private fun greeting(users: List<TikTokUser>): String {
        val info = users.take(5).joinToString("\n") { u ->
            val f = fans[u.key]
            val facts = ArrayList<String>()
            if (f != null) {
                if (f.giftNames.isNotEmpty()) facts.add("udah ngasih ${f.giftNames.take(3).joinToString("/")} (total ${f.gifts} gift" +
                    (if (f.coins > 0) ", ${f.coins} koin" else "") + ")")
                if (f.visits > 1) facts.add("ini udah masuk ke-${f.visits} kalinya")
                f.lastComment?.let { facts.add("terakhir komen: \"$it\"") }
            }
            "- ${u.name}" + if (facts.isEmpty()) "" else ": " + facts.joinToString("; ")
        }
        val extra = if (users.size > 5) "\n(plus ${users.size - 5} pendukung lain ikut masuk)" else ""

        val choices = styles.indices.filter { it !in recentStyles }
        val style = choices[random.nextInt(choices.size)]
        recentStyles.addLast(style)
        while (recentStyles.size > 4) recentStyles.removeFirst()

        return "Pendukung (pernah kirim gift) baru masuk ke live:\n$info$extra\n" +
            "Sapa mereka: ${styles[style]}. Sebut namanya tanpa @, pakai minimal satu info spesifik di atas kalau ada. " +
            "JANGAN buka dengan 'halo', 'hai', atau 'selamat datang', dan jangan pakai kalimat pembuka yang sama kayak sapaan kamu sebelumnya. " +
            "Boleh pake aksi [wave]. 1-2 kalimat aja."
    }
}
