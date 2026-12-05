package com.khin.vtuber

import java.math.BigDecimal

/**
 * Sec-MS-GEC v2 token for the Edge read-aloud TTS service.
 * Direct port of edge_tts 7.4.2 drm.py (generate_sec_ms_gec_v2).
 *
 * All arithmetic is done in ULong (mod 2^64). Python uses unbounded ints, but every
 * result is masked to 32 bits and no intermediate value needs more than 64 bits,
 * so the low 32 bits are identical.
 */
object SecMsGec {
    const val TRUSTED_CLIENT_TOKEN = "6A5AA1D4EAFF4E9FB37E23D68491D6F4"
    private const val WIN_EPOCH = 11644473600.0
    private const val MASK = 0xFFFFFFFFuL

    private val SHA256_INITIAL = ulongArrayOf(
        0x6A09E667u, 0xBB67AE85u, 0x3C6EF372u, 0xA54FF53Au,
        0x510E527Fu, 0x9B05688Cu, 0x1F83D9ABu, 0x5BE0CD19u,
    )
    private val SHA256_STATE = ulongArrayOf(
        0xFD9FBEA2u, 0x91243CE7u, 0xBE499094u, 0xCD2E1E0Au,
        0x6C006F49u, 0x04BD35ABu, 0xFEB0A7E4u, 0x03EFFBD2u,
    )
    private val SHA256_SCHEDULE = ulongArrayOf(
        0xEB24BF9Eu, 0x1558691Fu, 0xA0C09EE2u, 0x0CFA32BAu, 0xA622EE8Cu, 0xD1DD9491u, 0xC0DD25A0u,
        0xF9E70AB6u, 0xF0C31573u, 0x7058CE4Eu, 0x7188E606u, 0x00E5AB33u, 0xD258B060u, 0x72766564u,
    )
    private val K = ulongArrayOf(
        0x428A2F98u, 0x71374491u, 0xB5C0FBCFu, 0xE9B5DBA5u, 0x3956C25Bu, 0x59F111F1u, 0x923F82A4u, 0xAB1C5ED5u,
        0xD807AA98u, 0x12835B01u, 0x243185BEu, 0x550C7DC3u, 0x72BE5D74u, 0x80DEB1FEu, 0x9BDC06A7u, 0xC19BF174u,
        0xE49B69C1u, 0xEFBE4786u, 0x0FC19DC6u, 0x240CA1CCu, 0x2DE92C6Fu, 0x4A7484AAu, 0x5CB0A9DCu, 0x76F988DAu,
        0x983E5152u, 0xA831C66Du, 0xB00327C8u, 0xBF597FC7u, 0xC6E00BF3u, 0xD5A79147u, 0x06CA6351u, 0x14292967u,
        0x27B70A85u, 0x2E1B2138u, 0x4D2C6DFCu, 0x53380D13u, 0x650A7354u, 0x766A0ABBu, 0x81C2C92Eu, 0x92722C85u,
        0xA2BFE8A1u, 0xA81A664Bu, 0xC24B8B70u, 0xC76C51A3u, 0xD192E819u, 0xD6990624u, 0xF40E3585u, 0x106AA070u,
        0x19A4C116u, 0x1E376C08u, 0x2748774Cu, 0x34B0BCB5u, 0x391C0CB3u, 0x4ED8AA4Au, 0x5B9CCA4Fu, 0x682E6FF3u,
        0x748F82EEu, 0x78A5636Fu, 0x84C87814u, 0x8CC70208u, 0x90BEFFFAu, 0xA4506CEBu, 0xBEF9A3F7u, 0xC67178F2u,
    )
    private const val SHA256_ADJUSTMENT = 0xC9DC06A7uL
    private val BLOCK_K = K.copyOf().also { it[14] = SHA256_ADJUSTMENT }
    private const val SIGMA0_ADJUSTMENT = 0x059C0B80uL
    private const val SIGMA1_ADJUSTMENT = 0x000B92C0uL

    private val CS64_COEFFICIENTS = arrayOf(
        ulongArrayOf(0xE82E91B1u, 0xB32700D0u), ulongArrayOf(0x44DE24C6u, 0x88DFF51Du),
        ulongArrayOf(0x3BEB65BCu, 0x29514038u), ulongArrayOf(0xC89C5933u, 0xB328CBDFu),
        ulongArrayOf(0x8D1EC211u, 0xD405B4D5u), ulongArrayOf(0x314EF5D5u, 0x26E55F3Cu),
        ulongArrayOf(0xE92491B1u, 0x607801C6u), ulongArrayOf(0xF0A5B9D5u, 0x82B2C1FBu),
        ulongArrayOf(0x06064CF3u, 0xFA51A3DAu), ulongArrayOf(0xDA79FA60u, 0x207CC464u),
        ulongArrayOf(0xBED20560u, 0x3C3C74F3u), ulongArrayOf(0x89F9C9F8u, 0xD2D14B61u),
        ulongArrayOf(0x35FA38C6u, 0xBB04A2C1u), ulongArrayOf(0xCB49E3C6u, 0xC5626167u),
    )
    private const val CS64_FACTOR = 0x82893933uL
    private const val CS64_ADJUSTMENT0 = 0xF2F90B1AuL
    private const val CS64_ADJUSTMENT1 = 0x0B1A0000uL

    private fun rol16(v: ULong): ULong {
        val x = v and MASK
        return ((x shl 16) or (x shr 16)) and MASK
    }

    private fun sigma0(v: ULong) = ((v shr 7) xor (v shl 25) xor (v shr 18) xor (v shl 14) xor (v shr 3)) and MASK
    private fun sigma1(v: ULong) = ((v shr 17) xor (v shl 15) xor (v shr 19) xor (v shl 13) xor (v shr 10)) and MASK

    private fun bigS(x: ULong, a: Int, b: Int, c: Int): ULong {
        val r = x * 0x100000001uL
        return (r shr a) xor (r shr b) xor (r shr c)
    }

    /** Plain (unrolled-equivalent) SHA-256 rounds, optionally resuming at [firstRound]. */
    private fun rounds(state: ULongArray, w: List<ULong>, firstRound: Int = 0): ULongArray {
        var a = state[0]; var b = state[1]; var c = state[2]; var d = state[3]
        var e = state[4]; var f = state[5]; var g = state[6]; var h = state[7]
        val k = if (firstRound == 14) BLOCK_K else K
        for (i in firstRound until 64) {
            val t1 = h + bigS(e, 6, 11, 25) + (g xor (e and (f xor g))) + k[i] + w[i]
            val t2 = bigS(a, 2, 13, 22) + ((a and b) or (c and (a or b)))
            h = g; g = f; f = e; e = (d + t1) and MASK
            d = c; c = b; b = a; a = (t1 + t2) and MASK
        }
        return ulongArrayOf(a, b, c, d, e, f, g, h)
    }

    private fun expand(w: MutableList<ULong>, firstWord: Int = 16) {
        for (i in firstWord until 64) {
            val x = w[i - 2]; val y = w[i - 15]
            val s1 = (x shr 17) xor (x shl 15) xor (x shr 19) xor (x shl 13) xor (x shr 10)
            val s0 = (y shr 7) xor (y shl 25) xor (y shr 18) xor (y shl 14) xor (y shr 3)
            w.add((s1 + w[i - 7] + s0 + w[i - 16]) and MASK)
        }
    }

    private fun beUInt(b: ByteArray, from: Int, len: Int): ULong {
        var v = 0uL
        for (i in from until from + len) v = (v shl 8) or (b[i].toULong() and 0xFFuL)
        return v
    }

    private fun sha256Init(data: ByteArray): ULongArray {
        val w = MutableList(14) { 0uL }
        w.add(beUInt(data, 0, 3))
        w.add(beUInt(data, 3, 4))
        for (i in 16 until 30) {
            var v = SHA256_SCHEDULE[i - 16]
            if (i - 2 >= 14) v += if (i == 16) sigma1(w[i - 2]) xor SIGMA1_ADJUSTMENT else sigma1(w[i - 2])
            if (i - 7 >= 14) v += w[i - 7]
            if (i - 15 >= 14) v += if (i == 29) sigma0(w[i - 15]) xor SIGMA0_ADJUSTMENT else sigma0(w[i - 15])
            w.add(v and MASK)
        }
        w.add((sigma1(w[28]) + w[23] + sigma0(w[15]) + w[14] + SHA256_ADJUSTMENT - K[14]) and MASK)
        expand(w, 31)
        val working = rounds(SHA256_STATE, w, 14)
        return ULongArray(8) { (SHA256_INITIAL[it] + working[it]) and MASK }
    }

    private fun sha256Digest(data: ByteArray): ByteArray {
        require(data.size >= 7)
        val length = 57 + data.size
        val padLen = Math.floorMod(55 - length, 64)
        val body = data.copyOfRange(7, data.size) + byteArrayOf(0x80.toByte()) + ByteArray(padLen)
        val bits = length.toLong() * 8
        val padded = body + ByteArray(8) { ((bits shr (56 - 8 * it)) and 0xFF).toByte() }
        var state = sha256Init(data.copyOfRange(0, 7))
        var off = 0
        while (off < padded.size) {
            val w = MutableList(16) { beUInt(padded, off + 4 * it, 4) }
            expand(w)
            val working = rounds(state, w)
            state = ULongArray(8) { (state[it] + working[it]) and MASK }
            off += 64
        }
        val out = ByteArray(32)
        for (i in 0 until 8) for (j in 0 until 4) out[4 * i + j] = ((state[i] shr (24 - 8 * j)) and 0xFFuL).toByte()
        return out
    }

    private fun leUInt(b: ByteArray, from: Int): ULong {
        var v = 0uL
        for (j in 3 downTo 0) v = (v shl 8) or (b[from + j].toULong() and 0xFFuL)
        return v
    }

    private fun cs64(data: ByteArray, digest: ByteArray): Pair<ULong, ULong> {
        val keyA = leUInt(digest, 0) or 1uL
        val keyB = leUInt(digest, 4) or 1uL
        val factors = ulongArrayOf((keyA * CS64_FACTOR) and MASK, (keyB * CS64_FACTOR) and MASK)
        val terms = ArrayList<ULong>()
        val offsets = ArrayList<ULong>()
        CS64_COEFFICIENTS.forEachIndexed { i, co ->
            terms.add((co[0] * factors[i % 2]) and MASK)
            offsets.add(co[1])
        }
        // words of b"\x00" + data, little-endian, zero padded to an even word count
        val raw = byteArrayOf(0) + data
        val padded = raw + ByteArray(Math.floorMod(-raw.size, 4))
        val words = ArrayList<ULong>()
        for (i in padded.indices step 4) words.add(leUInt(padded, i))
        if (words.size % 2 == 1) words.add(0uL)
        words.forEachIndexed { i, word ->
            var term = word * (if (i % 2 == 0) keyA else keyB)
            var offset = rol16(word) * (if (i % 2 == 0) 0xEF0569FBuL else 0xC31713DBuL)
            if (i == 0) {
                term += CS64_ADJUSTMENT0 * factors[0]
                offset += CS64_ADJUSTMENT1
            }
            terms.add(term and MASK)
            offsets.add(offset and MASK)
        }
        var swapAcc = 0uL; var swapLast = 0uL; var state = 0uL; var acc = 0uL
        var i = 0
        while (i < terms.size) {
            val x = terms[i]; val y = terms[i + 1]
            var t = rol16((offsets[i] + x) and MASK)
            var q = (t * 0x76F50F34uL) and MASK
            swapAcc += (rol16(q) * 0xC3EFEA97uL + q) and MASK
            t = rol16((offsets[i + 1] + y) and MASK)
            q = (t * 0x1881CE3CuL) and MASK
            swapLast = (rol16(q) * 0x35BD1EC9uL + q) and MASK
            swapAcc = (swapAcc + swapLast) and MASK
            state = (state * keyA + x) and MASK
            state = (rol16(state) * 0xCF98B111uL) and MASK
            state = (rol16(state) * 0x87085B9FuL) and MASK
            state = (rol16(state) * 0x12CEB96DuL) and MASK
            state = (rol16(state) * 0x257E1D83uL) and MASK
            acc += state
            t = (state * keyB + y) and MASK
            t = (rol16(t) * 0xA27416F5uL) and MASK
            t = (rol16(t) * 0xD38396FFuL) and MASK
            state = (rol16((rol16(t) * 0x7C932B89uL) and MASK) * 0xBFA49F69uL) and MASK
            acc = (acc + state) and MASK
            i += 2
        }
        return Pair((swapLast xor state) and MASK, (swapAcc xor acc) and MASK)
    }

    private fun hexUpper(b: ByteArray) = b.joinToString("") { "%02X".format(it.toInt() and 0xFF) }

    private fun leBytes(v: ULong) = ByteArray(4) { ((v shr (8 * it)) and 0xFFuL).toByte() }

    /** Token for the given unix time (seconds). */
    fun generate(unixSeconds: Double = System.currentTimeMillis() / 1000.0): String {
        var ticks = unixSeconds + WIN_EPOCH
        ticks -= ticks % 300
        ticks *= 1e9 / 100
        val ticksStr = BigDecimal(ticks).setScale(0, java.math.RoundingMode.HALF_EVEN).toPlainString()
        val data = (ticksStr + TRUSTED_CLIENT_TOKEN).toByteArray(Charsets.US_ASCII)
        val digest = sha256Digest(data)
        val (c0, c1) = cs64(data, digest)
        return hexUpper(leBytes(c0) + leBytes(c1)) + "-" + hexUpper(digest)
    }
}
