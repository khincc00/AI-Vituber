package com.khin.vtuber

import java.io.ByteArrayOutputStream

/** Minimal protobuf reader/writer: just enough for the TikTok webcast messages. */
class ProtoMsg(private val fields: List<Pair<Int, Any>>) {
    fun bytes(n: Int): ByteArray? = fields.firstOrNull { it.first == n }?.second as? ByteArray
    fun str(n: Int): String = bytes(n)?.toString(Charsets.UTF_8) ?: ""
    fun long(n: Int): Long = (fields.firstOrNull { it.first == n }?.second as? Long) ?: 0L
    fun msg(n: Int): ProtoMsg = bytes(n)?.let { parse(it) } ?: EMPTY
    fun allBytes(n: Int): List<ByteArray> = fields.filter { it.first == n }.mapNotNull { it.second as? ByteArray }

    companion object {
        val EMPTY = ProtoMsg(emptyList())

        fun parse(b: ByteArray): ProtoMsg {
            val out = ArrayList<Pair<Int, Any>>()
            var i = 0
            fun varint(): Long {
                var r = 0L
                var s = 0
                while (true) {
                    val x = b[i++].toInt() and 0xFF
                    r = r or ((x and 0x7F).toLong() shl s)
                    s += 7
                    if (x < 0x80) return r
                }
            }
            try {
                while (i < b.size) {
                    val key = varint()
                    val n = (key ushr 3).toInt()
                    when ((key and 7).toInt()) {
                        0 -> out.add(n to varint())
                        2 -> {
                            val len = varint().toInt()
                            out.add(n to b.copyOfRange(i, i + len)); i += len
                        }
                        1 -> i += 8
                        5 -> i += 4
                        else -> return ProtoMsg(out)
                    }
                }
            } catch (_: IndexOutOfBoundsException) {
            }
            return ProtoMsg(out)
        }
    }
}

class ProtoWriter {
    private val buf = ByteArrayOutputStream()

    private fun varint(v: Long) {
        var x = v
        while (true) {
            val b = (x and 0x7F).toInt()
            x = x ushr 7
            if (x != 0L) buf.write(b or 0x80) else { buf.write(b); return }
        }
    }

    fun int(n: Int, v: Long) = apply { varint((n shl 3).toLong()); varint(v) }
    fun bytes(n: Int, v: ByteArray) = apply { varint(((n shl 3) or 2).toLong()); varint(v.size.toLong()); buf.write(v) }
    fun str(n: Int, v: String) = bytes(n, v.toByteArray(Charsets.UTF_8))
    fun toBytes(): ByteArray = buf.toByteArray()
}
