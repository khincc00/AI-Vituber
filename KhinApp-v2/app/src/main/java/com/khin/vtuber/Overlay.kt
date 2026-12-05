package com.khin.vtuber

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.runtime.key
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import kotlin.math.roundToInt
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONArray
import org.json.JSONObject

/**
 * A text shown on top of the avatar. [style] is one of [OVERLAY_STYLES], [position] one of
 * [OVERLAY_POSITIONS]. Once dragged by hand, [x]/[y] hold its top-left corner as a fraction
 * of the avatar area and [position] is ignored.
 */
data class OverlayItem(
    val id: Long,
    val text: String,
    val style: String = "banner",
    val position: String = "top",
    val visible: Boolean = true,
    val x: Float? = null,
    val y: Float? = null,
)

val OVERLAY_STYLES = listOf("banner" to "Banner", "neon" to "Neon", "marquee" to "Running text", "note" to "Sticky note", "plain" to "Polos")
val OVERLAY_POSITIONS = listOf("top" to "Atas", "center" to "Tengah", "bottom" to "Bawah")

/** Ready-made texts the host can pick and then edit. */
val TEXT_TEMPLATES = listOf(
    "Jangan lupa FOLLOW ya! 💖",
    "Tap-tap layarnya dong ❤️",
    "Request lagu: ketik !lagu judul 🎵",
    "Komen apa aja, Khin jawab! 💬",
    "Target gift hari ini: 1000 koin 🎁",
    "Selamat datang di live aku ✨",
    "Share live ini ke temen kamu ya 🔗",
)

fun overlaysFromJson(json: String): List<OverlayItem> = runCatching {
    val arr = JSONArray(json)
    (0 until arr.length()).map { i ->
        val o = arr.getJSONObject(i)
        OverlayItem(
            o.getLong("id"), o.getString("text"), o.optString("style", "banner"),
            o.optString("position", "top"), o.optBoolean("visible", true),
            if (o.has("x")) o.getDouble("x").toFloat() else null,
            if (o.has("y")) o.getDouble("y").toFloat() else null,
        )
    }
}.getOrDefault(emptyList())

fun overlaysToJson(items: List<OverlayItem>): String = JSONArray(items.map {
    JSONObject().put("id", it.id).put("text", it.text).put("style", it.style)
        .put("position", it.position).put("visible", it.visible)
        .apply { if (it.x != null && it.y != null) put("x", it.x.toDouble()).put("y", it.y.toDouble()) }
}).toString()

private val Pink = Color(0xFFFF4F8B)
private val Muted = Color(0xFFA39DB5)

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun OverlayText(item: OverlayItem, modifier: Modifier = Modifier) {
    when (item.style) {
        "neon" -> Text(
            item.text, color = Color(0xFF8AF9FF), fontSize = 20.sp, fontWeight = FontWeight.ExtraBold,
            textAlign = TextAlign.Center,
            style = TextStyle(shadow = Shadow(Color(0xFF00E5FF), blurRadius = 18f)),
            modifier = modifier.padding(horizontal = 12.dp)
                .background(Color(0xCC0B0A12), RoundedCornerShape(12.dp))
                .border(2.dp, Color(0xFF00E5FF), RoundedCornerShape(12.dp))
                .padding(horizontal = 14.dp, vertical = 8.dp),
        )
        "marquee" -> Box(modifier.fillMaxWidth().background(Color(0xD9FF4F8B))) {
            Text(
                List(4) { item.text }.joinToString("        •        "),
                color = Color.White, fontSize = 17.sp, fontWeight = FontWeight.Bold, maxLines = 1,
                modifier = Modifier.basicMarquee(iterations = Int.MAX_VALUE, repeatDelayMillis = 0, initialDelayMillis = 0)
                    .padding(vertical = 6.dp),
            )
        }
        "note" -> Text(
            item.text, color = Color(0xFF3A2E00), fontSize = 16.sp, fontWeight = FontWeight.SemiBold,
            textAlign = TextAlign.Center,
            modifier = modifier.padding(horizontal = 16.dp).rotate(-3f)
                .background(Color(0xFFFFE27A), RoundedCornerShape(4.dp)).padding(12.dp),
        )
        "plain" -> Text(
            item.text, color = Color.White, fontSize = 21.sp, fontWeight = FontWeight.Bold,
            textAlign = TextAlign.Center,
            style = TextStyle(shadow = Shadow(Color.Black, Offset(2f, 2f), 6f)),
            modifier = modifier.padding(horizontal = 12.dp),
        )
        else -> Text(
            item.text, color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.Bold,
            textAlign = TextAlign.Center,
            modifier = modifier.padding(horizontal = 12.dp)
                .background(Brush.horizontalGradient(listOf(Pink, Color(0xFFB44CFF))), RoundedCornerShape(50))
                .padding(horizontal = 18.dp, vertical = 8.dp),
        )
    }
}

/** "Teks" tab: list of overlays plus a form to add or edit one from a template. */
@Composable
fun OverlayEditor(items: List<OverlayItem>, onChange: (List<OverlayItem>) -> Unit) {
    var editingId by remember { mutableStateOf<Long?>(null) }
    var text by remember { mutableStateOf("") }
    var style by remember { mutableStateOf("banner") }
    var position by remember { mutableStateOf("top") }
    var positionPicked by remember { mutableStateOf(false) }

    fun reset() { editingId = null; text = ""; style = "banner"; position = "top"; positionPicked = false }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (items.isEmpty()) Text("Belum ada teks. Pilih template di bawah atau tulis sendiri.", color = Muted, fontSize = 13.sp)
        items.forEach { item ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(
                    checked = item.visible,
                    onCheckedChange = { on -> onChange(items.map { if (it.id == item.id) it.copy(visible = on) else it }) },
                )
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f).clickable {
                    editingId = item.id; text = item.text; style = item.style; position = item.position
                    positionPicked = false
                }) {
                    Text(item.text, maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 14.sp)
                    Text(
                        "${OVERLAY_STYLES.firstOrNull { it.first == item.style }?.second} · " +
                            (if (item.x != null) "digeser manual"
                            else OVERLAY_POSITIONS.firstOrNull { it.first == item.position }?.second) +
                            " · ketuk untuk edit",
                        color = Muted, fontSize = 11.sp,
                    )
                }
                IconButton(onClick = {
                    onChange(items.filter { it.id != item.id }); if (editingId == item.id) reset()
                }) { Icon(Icons.Filled.Delete, "Hapus", tint = Muted) }
            }
        }

        Text(if (editingId == null) "Tambah teks" else "Edit teks", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
        Text("Template", color = Muted, fontSize = 12.sp)
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            TEXT_TEMPLATES.forEach { t -> FilterChip(selected = text == t, onClick = { text = t }, label = { Text(t, fontSize = 12.sp) }) }
        }
        OutlinedTextField(
            value = text, onValueChange = { text = it.take(120) }, label = { Text("Teks") },
            modifier = Modifier.fillMaxWidth(),
        )
        Text("Gaya", color = Muted, fontSize = 12.sp)
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            OVERLAY_STYLES.forEach { (k, label) -> FilterChip(selected = style == k, onClick = { style = k }, label = { Text(label) }) }
        }
        Text("Posisi (atau geser teksnya langsung di layar)", color = Muted, fontSize = 12.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            OVERLAY_POSITIONS.forEach { (k, label) ->
                FilterChip(selected = position == k, onClick = { position = k; positionPicked = true }, label = { Text(label) })
            }
        }
        if (text.isNotBlank()) {
            Text("Pratinjau", color = Muted, fontSize = 12.sp)
            Box(Modifier.fillMaxWidth().background(Color(0xFF15131C), RoundedCornerShape(12.dp)).padding(vertical = 12.dp),
                contentAlignment = Alignment.Center) {
                OverlayText(OverlayItem(0, text, style, position))
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = text.isNotBlank(), onClick = {
                val id = editingId
                onChange(
                    if (id == null) items + OverlayItem(System.currentTimeMillis(), text.trim(), style, position)
                    else items.map {
                        if (it.id != id) it
                        else if (positionPicked) it.copy(text = text.trim(), style = style, position = position, x = null, y = null)
                        else it.copy(text = text.trim(), style = style, position = position)
                    }
                )
                reset()
            }) { Text(if (editingId == null) "Tambah" else "Simpan") }
            if (editingId != null) OutlinedButton(onClick = { reset() }) { Text("Batal") }
        }
    }
}

/**
 * All visible overlays on top of the avatar. Texts sit at their preset spot (stacked when
 * several share one) until dragged; then they stay where they were dropped. [subtitle] is
 * drawn at the very bottom and cannot be dragged.
 */
@Composable
fun OverlayLayer(
    items: List<OverlayItem>,
    onMoved: (id: Long, x: Float, y: Float) -> Unit,
    modifier: Modifier = Modifier,
    subtitle: (@Composable () -> Unit)? = null,
) {
    val visible = items.filter { it.visible }
    val density = LocalDensity.current
    val pad = with(density) { 10.dp.roundToPx() }
    val gap = with(density) { 8.dp.roundToPx() }
    BoxWithConstraints(modifier) {
        val w = constraints.maxWidth.toFloat()
        val h = constraints.maxHeight.toFloat()
        Layout(
            content = {
                visible.forEach { item -> key(item.id) { DraggableOverlay(item, w, h, onMoved) } }
                subtitle?.invoke()
            },
            modifier = Modifier.fillMaxSize(),
        ) { measurables, c ->
            val loose = c.copy(minWidth = 0, minHeight = 0)
            val placeables = measurables.map { it.measure(loose) }
            layout(c.maxWidth, c.maxHeight) {
                fun cx(p: androidx.compose.ui.layout.Placeable) = (c.maxWidth - p.width) / 2
                var bottom = c.maxHeight - pad
                if (subtitle != null && placeables.size > visible.size) {
                    val sp = placeables.last()
                    bottom -= sp.height
                    sp.place(cx(sp), bottom)
                    bottom -= gap
                }
                var top = pad
                val centerIdx = visible.indices.filter { visible[it].x == null && visible[it].position == "center" }
                var centerY = (c.maxHeight - (centerIdx.sumOf { placeables[it].height } + gap * (centerIdx.size - 1).coerceAtLeast(0))) / 2
                visible.forEachIndexed { i, item ->
                    val p = placeables[i]
                    if (item.x != null && item.y != null) {
                        p.place((item.x * c.maxWidth).toInt(), (item.y * c.maxHeight).toInt())
                    } else when (item.position) {
                        "center" -> { p.place(cx(p), centerY); centerY += p.height + gap }
                        "bottom" -> Unit
                        else -> { p.place(cx(p), top); top += p.height + gap }
                    }
                }
                // Bottom stack grows upward, first item closest to the bottom edge.
                visible.forEachIndexed { i, item ->
                    if (item.x == null && item.position == "bottom") {
                        val p = placeables[i]
                        bottom -= p.height
                        p.place(cx(p), bottom)
                        bottom -= gap
                    }
                }
            }
        }
    }
}

@Composable
private fun DraggableOverlay(item: OverlayItem, w: Float, h: Float, onMoved: (Long, Float, Float) -> Unit) {
    var drag by remember(item.id) { mutableStateOf(Offset.Zero) }
    var base by remember(item.id) { mutableStateOf(Offset.Zero) }
    var size by remember(item.id) { mutableStateOf(IntSize.Zero) }
    val latestItem by rememberUpdatedState(item)
    OverlayText(
        item,
        Modifier
            .offset { IntOffset(drag.x.roundToInt(), drag.y.roundToInt()) }
            .onGloballyPositioned {
                if (drag == Offset.Zero) base = it.positionInParent()
                size = it.size
            }
            .pointerInput(item.id, w, h) {
                detectDragGestures(
                    onDrag = { change, amount ->
                        change.consume()
                        val maxX = (w - size.width).coerceAtLeast(0f)
                        val maxY = (h - size.height).coerceAtLeast(0f)
                        val next = base + drag + amount
                        drag = Offset(next.x.coerceIn(0f, maxX), next.y.coerceIn(0f, maxY)) - base
                    },
                    onDragEnd = {
                        val end = base + drag
                        if (w > 0 && h > 0) onMoved(latestItem.id, end.x / w, end.y / h)
                        base = end
                        drag = Offset.Zero
                    },
                    onDragCancel = { drag = Offset.Zero },
                )
            },
    )
}
