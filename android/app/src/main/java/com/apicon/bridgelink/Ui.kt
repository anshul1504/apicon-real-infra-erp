@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
package com.apicon.bridgelink

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject
import kotlin.math.max

// ---- Brand (apicon.in): primary #465AA3, ink #0E121D, dark #080E1C, body #4D5765, accent #FFB539 ----
object Brand {
    val Primary = Color(0xFF465AA3); val PrimarySoft = Color(0xFFEEF1FA); val Ink = Color(0xFF0E121D); val Dark = Color(0xFF080E1C)
    val Body = Color(0xFF4D5765); val Muted = Color(0xFF9AA5C9); val Accent = Color(0xFFFFB539); val Success = Color(0xFF367A3F)
    val Danger = Color(0xFFDC3545); val Surface = Color(0xFFF3F4F6); val Border = Color(0xFFE9EDF5); val Amber = Color(0xFFE08E0B)
    val Series = listOf(Primary, Accent, Success, Danger, Color(0xFF7C8BC4), Ink, Amber, Muted)
    val HeaderGradient = Brush.linearGradient(listOf(Color(0xFF080E1C), Color(0xFF1B2550), Color(0xFF465AA3)))
}
val Poppins = FontFamily(Font(R.font.poppins_regular), Font(R.font.poppins_semibold, FontWeight.SemiBold))
val CardShape = RoundedCornerShape(22.dp)
val TileShape = RoundedCornerShape(18.dp)

@Composable fun BridgeTheme(content: @Composable () -> Unit) {
    val d = Typography()
    fun f(s: androidx.compose.ui.text.TextStyle, w: FontWeight? = null) = s.copy(fontFamily = Poppins, fontWeight = w ?: s.fontWeight)
    MaterialTheme(
        colorScheme = lightColorScheme(primary = Brand.Primary, onPrimary = Color.White, primaryContainer = Brand.PrimarySoft, onPrimaryContainer = Brand.Primary,
            secondary = Brand.Success, tertiary = Brand.Accent, background = Brand.Surface, surface = Color.White, onSurface = Brand.Ink,
            onSurfaceVariant = Brand.Body, error = Brand.Danger, outline = Brand.Border, surfaceVariant = Color(0xFFF7F8FC)),
        shapes = Shapes(small = RoundedCornerShape(12.dp), medium = RoundedCornerShape(16.dp), large = RoundedCornerShape(24.dp), extraLarge = RoundedCornerShape(30.dp)),
        typography = Typography(
            headlineLarge = f(d.headlineLarge, FontWeight.SemiBold), headlineMedium = f(d.headlineMedium, FontWeight.SemiBold), headlineSmall = f(d.headlineSmall, FontWeight.SemiBold),
            titleLarge = f(d.titleLarge, FontWeight.SemiBold), titleMedium = f(d.titleMedium, FontWeight.SemiBold), titleSmall = f(d.titleSmall, FontWeight.SemiBold),
            bodyLarge = f(d.bodyLarge), bodyMedium = f(d.bodyMedium), bodySmall = f(d.bodySmall),
            labelLarge = f(d.labelLarge, FontWeight.SemiBold), labelMedium = f(d.labelMedium), labelSmall = f(d.labelSmall))
    ) { content() }
}

/** Curved gradient header used on every signed-in screen; soft light rings give it depth. */
@Composable fun CurvedHeader(title: String, subtitle: String? = null, onBack: (() -> Unit)? = null, trailing: @Composable RowScope.() -> Unit = {}, bottom: @Composable ColumnScope.() -> Unit = {}) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(bottomStart = 34.dp, bottomEnd = 34.dp)).background(Brand.HeaderGradient)
        .drawBehind {
            drawCircle(Color.White.copy(alpha = .06f), radius = size.width * .42f, center = Offset(size.width * .98f, size.height * .05f))
            drawCircle(Color.White.copy(alpha = .05f), radius = size.width * .22f, center = Offset(size.width * .78f, size.height * 1.02f))
            drawCircle(Brand.Accent.copy(alpha = .10f), radius = size.width * .12f, center = Offset(size.width * .06f, size.height * .95f))
        }
        .statusBarsPadding().padding(start = if (onBack != null) 6.dp else 20.dp, end = 12.dp, top = 12.dp, bottom = 22.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back", tint = Color.White) }
            Column(Modifier.weight(1f)) {
                Text(title, color = Color.White, style = if (title.length > 20) MaterialTheme.typography.titleLarge else MaterialTheme.typography.headlineSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (subtitle != null) Text(subtitle, color = Color.White.copy(alpha = .72f), style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
            trailing()
        }
        Column(Modifier.padding(start = if (onBack != null) 14.dp else 0.dp)) { bottom() }
    }
}

/** Round frosted icon button for gradient headers. */
@Composable fun GlassIcon(icon: androidx.compose.ui.graphics.painter.Painter, label: String, onClick: () -> Unit) {
    Box(Modifier.padding(start = 6.dp).size(40.dp).clip(CircleShape).background(Color.White.copy(alpha = .14f)).border(1.dp, Color.White.copy(alpha = .18f), CircleShape).clickable(onClick = onClick),
        contentAlignment = Alignment.Center) { Icon(icon, label, tint = Color.White, modifier = Modifier.size(20.dp)) }
}

/** Ask Span mark: gradient orb with a spark. */
@Composable fun SpanAvatar(size: androidx.compose.ui.unit.Dp = 34.dp) {
    Box(Modifier.size(size).shadow(6.dp, CircleShape, spotColor = Brand.Primary).clip(CircleShape)
        .background(Brush.linearGradient(listOf(Brand.Primary, Color(0xFF7C8BC4), Brand.Accent))), contentAlignment = Alignment.Center) {
        Icon(painterResource(R.drawable.ic_spark), "Span", tint = Color.White, modifier = Modifier.size(size * .55f))
    }
}

/** Pulsing placeholder while a screen's first data arrives. */
@Composable fun Skeleton(modifier: Modifier) {
    val a by rememberInfiniteTransition(label = "sk").animateFloat(.45f, 1f, infiniteRepeatable(tween(850), RepeatMode.Reverse), label = "a")
    Box(modifier.clip(TileShape).background(Color(0xFFE6EAF4).copy(alpha = a)))
}

@Composable fun SectionCard(title: String? = null, action: String? = null, onAction: (() -> Unit)? = null, modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(modifier.fillMaxWidth().shadow(6.dp, CardShape, ambientColor = Brand.Primary.copy(alpha = .08f), spotColor = Brand.Primary.copy(alpha = .10f))
        .clip(CardShape).background(Color.White).padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (title != null) Row(verticalAlignment = Alignment.CenterVertically) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = Brand.Ink, modifier = Modifier.weight(1f))
            if (action != null && onAction != null) Text(action, color = Brand.Primary, style = MaterialTheme.typography.labelLarge, modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onAction).padding(6.dp))
        }
        content()
    }
}

fun toneColor(tone: String?) = when (tone) { "red" -> Brand.Danger; "amber" -> Brand.Amber; "green" -> Brand.Success; else -> Brand.Primary }

@Composable fun KpiTile(label: String, value: String, tone: String? = null, hint: String? = null, modifier: Modifier = Modifier, onClick: (() -> Unit)? = null) {
    val c = toneColor(tone)
    Column(modifier.shadow(3.dp, TileShape, ambientColor = c.copy(alpha = .10f), spotColor = c.copy(alpha = .14f)).clip(TileShape)
        .background(Color.White).background(Brush.verticalGradient(listOf(c.copy(alpha = .07f), Color.White))).border(1.dp, c.copy(alpha = .12f), TileShape)
        .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier).padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Box(Modifier.size(width = 26.dp, height = 4.dp).clip(CircleShape).background(c))
        Text(label, style = MaterialTheme.typography.bodySmall, color = Brand.Body, maxLines = 2, overflow = TextOverflow.Ellipsis, minLines = 2)
        Text(value, style = MaterialTheme.typography.titleLarge, color = if (tone == "red" && value != "0" && value != "₹0") Brand.Danger else Brand.Ink, maxLines = 1)
        if (hint != null) Text(hint, style = MaterialTheme.typography.labelSmall, color = Brand.Muted, maxLines = 1)
    }
}

@Composable fun Pill(text: String, color: Color = Brand.Primary, filled: Boolean = false) {
    Text(text, color = if (filled) Color.White else color, style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
        modifier = Modifier.clip(CircleShape).background(if (filled) color else color.copy(alpha = .12f)).padding(horizontal = 10.dp, vertical = 4.dp))
}

fun statusColor(s: String) = when {
    s.contains("approv") || s in listOf("posted", "released", "closed", "completed", "active", "passed", "available") -> Brand.Success
    s.contains("review") || s in listOf("submitted", "pending", "open") -> Brand.Amber
    s.contains("reject") || s.contains("overdue") || s in listOf("failed", "breakdown") -> Brand.Danger
    s in listOf("draft", "cancelled") -> Brand.Muted
    else -> Brand.Primary
}
fun human(s: String) = s.replace('_', ' ').replaceFirstChar { it.uppercase() }

@Composable fun EmptyState(title: String, sub: String? = null) {
    Column(Modifier.fillMaxWidth().padding(vertical = 26.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(Modifier.size(54.dp).clip(CircleShape).background(Brand.PrimarySoft), contentAlignment = Alignment.Center) {
            Text("✓", color = Brand.Primary, fontSize = 24.sp)
        }
        Text(title, style = MaterialTheme.typography.titleSmall, color = Brand.Ink)
        if (sub != null) Text(sub, style = MaterialTheme.typography.bodySmall, color = Brand.Body)
    }
}

@Composable fun Banner(text: String, error: Boolean) {
    Text(text, color = if (error) Brand.Danger else Brand.Success, style = MaterialTheme.typography.bodySmall,
        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background((if (error) Brand.Danger else Brand.Success).copy(alpha = .10f)).padding(12.dp))
}

// ---- money / numbers in Indian units ----
fun money(v: Double): String { val a = kotlin.math.abs(v); val s = if (v < 0) "−" else ""
    return when { a >= 1e7 -> "$s₹${"%.1f".format(a / 1e7)} Cr"; a >= 1e5 -> "$s₹${"%.1f".format(a / 1e5)} L"; a >= 1e3 -> "$s₹${"%.0f".format(a / 1e3)}k"; else -> "$s₹${"%.0f".format(a)}" } }
fun num(v: Double, isMoney: Boolean = false) = if (isMoney) money(v) else if (v % 1.0 == 0.0) "%,d".format(v.toLong()) else "%.1f".format(v)
fun kpiValue(k: JSONObject): String { val v = k.opt("value"); return if (v is Number) num(v.toDouble(), k.optBoolean("money")) else v?.toString() ?: "—" }

// ---- charts (Canvas) ----
@Composable fun Legend(items: List<Pair<String, Color>>) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        items.forEach { (l, c) -> Row(verticalAlignment = Alignment.CenterVertically) { Box(Modifier.size(9.dp).clip(RoundedCornerShape(3.dp)).background(c)); Spacer(Modifier.width(6.dp)); Text(l, style = MaterialTheme.typography.labelSmall, color = Brand.Body) } }
    }
}

@Composable fun ColumnChart(labels: List<String>, series: List<Pair<String, List<Double>>>, isMoney: Boolean) {
    val maxV = max(1.0, series.flatMap { it.second }.maxOrNull() ?: 1.0)
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(num(maxV, isMoney), style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
        Canvas(Modifier.fillMaxWidth().height(130.dp)) {
            val n = labels.size.coerceAtLeast(1); val slot = size.width / n; val bw = (slot * .7f / series.size.coerceAtLeast(1)).coerceAtMost(26f * density)
            for (g in 0..3) { val y = size.height * g / 3f; drawLine(Brand.Border, Offset(0f, y), Offset(size.width, y), 1f) }
            labels.indices.forEach { i -> series.forEachIndexed { j, s ->
                val v = s.second.getOrElse(i) { 0.0 }; val h = (v / maxV * size.height).toFloat()
                val x = i * slot + (slot - bw * series.size) / 2 + j * bw
                if (h > 0) drawRoundRect(Brand.Series[j % Brand.Series.size], Offset(x + 2, size.height - h), Size(bw - 4, h), CornerRadius(6f * density / 2))
            } }
        }
        Row(Modifier.fillMaxWidth()) { labels.forEach { Text(it, Modifier.weight(1f), style = MaterialTheme.typography.labelSmall, color = Brand.Muted, maxLines = 1, textAlign = androidx.compose.ui.text.style.TextAlign.Center) } }
        if (series.size > 1) Legend(series.mapIndexed { j, s -> s.first to Brand.Series[j % Brand.Series.size] })
    }
}

@Composable fun TrendChart(labels: List<String>, series: List<Pair<String, List<Double>>>) {
    val maxV = max(1.0, series.flatMap { it.second }.maxOrNull() ?: 1.0)
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Canvas(Modifier.fillMaxWidth().height(120.dp)) {
            val step = size.width / (labels.size - 1).coerceAtLeast(1)
            for (g in 0..2) { val y = size.height * g / 2f; drawLine(Brand.Border, Offset(0f, y), Offset(size.width, y), 1f) }
            series.forEachIndexed { j, s ->
                val c = Brand.Series[j % Brand.Series.size]; val path = Path()
                s.second.forEachIndexed { i, v -> val p = Offset(i * step, (size.height - v / maxV * size.height).toFloat()); if (i == 0) path.moveTo(p.x, p.y) else path.lineTo(p.x, p.y) }
                if (j == 0) { val area = Path().apply { addPath(path); lineTo(size.width, size.height); lineTo(0f, size.height); close() }; drawPath(area, Brush.verticalGradient(listOf(c.copy(alpha = .25f), Color.Transparent))) }
                drawPath(path, c, style = Stroke(width = 2.5f * density))
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) { Text(labels.firstOrNull() ?: "", style = MaterialTheme.typography.labelSmall, color = Brand.Muted); Text(labels.lastOrNull() ?: "", style = MaterialTheme.typography.labelSmall, color = Brand.Muted) }
        Legend(series.mapIndexed { j, s -> "${s.first} · ${num(s.second.sum())}" to Brand.Series[j % Brand.Series.size] })
    }
}

@Composable fun DonutChart(data: List<Pair<String, Double>>, isMoney: Boolean = false) {
    val rows = data.filter { it.second > 0 }; val total = rows.sumOf { it.second }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
        Box(Modifier.size(110.dp), contentAlignment = Alignment.Center) {
            Canvas(Modifier.fillMaxSize()) {
                var a = -90f; val sw = 18f * density
                rows.forEachIndexed { i, (l, v) -> val sweep = (v / total * 360).toFloat()
                    drawArc(statusColorOr(l, i), a, sweep - 1.5f, false, topLeft = Offset(sw / 2, sw / 2), size = Size(size.width - sw, size.height - sw), style = Stroke(sw)); a += sweep }
            }
            Column(horizontalAlignment = Alignment.CenterHorizontally) { Text(num(total, isMoney), style = MaterialTheme.typography.titleMedium, color = Brand.Ink); Text("total", style = MaterialTheme.typography.labelSmall, color = Brand.Muted) }
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            rows.take(6).forEachIndexed { i, (l, v) -> Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(9.dp).clip(RoundedCornerShape(3.dp)).background(statusColorOr(l, i))); Spacer(Modifier.width(6.dp))
                Text(human(l), Modifier.weight(1f), style = MaterialTheme.typography.labelMedium, color = Brand.Body, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text("${num(v, isMoney)} · ${(v * 100 / total).toInt()}%", style = MaterialTheme.typography.labelMedium, color = Brand.Ink)
            } }
        }
    }
}
private fun statusColorOr(label: String, i: Int): Color { val c = statusColor(label.lowercase()); return if (c == Brand.Primary) Brand.Series[i % Brand.Series.size] else c }

@Composable fun BarList(data: List<Pair<String, Double>>, isMoney: Boolean = false) {
    val maxV = max(1.0, data.maxOfOrNull { it.second } ?: 1.0)
    Column(verticalArrangement = Arrangement.spacedBy(9.dp)) {
        data.forEachIndexed { i, (l, v) -> Column {
            Row { Text(human(l), Modifier.weight(1f), style = MaterialTheme.typography.labelMedium, color = Brand.Body, maxLines = 1, overflow = TextOverflow.Ellipsis); Text(num(v, isMoney), style = MaterialTheme.typography.labelMedium, color = Brand.Ink) }
            Spacer(Modifier.height(4.dp))
            Box(Modifier.fillMaxWidth().height(8.dp).clip(CircleShape).background(Brand.Surface)) {
                if (v > 0) Box(Modifier.fillMaxWidth((v / maxV).toFloat().coerceAtLeast(.02f)).fillMaxHeight().clip(CircleShape).background(statusColorOr(l, i)))
            }
        } }
    }
}

/** Renders one chart spec from GET /dashboard/role (same contract as the web). */
@Composable fun ChartSpec(spec: JSONObject) {
    fun arr(k: String) = spec.optJSONArray(k)?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
    val series = spec.rows("series").map { s -> s.optString("label") to (s.optJSONArray("values")?.let { a -> (0 until a.length()).map { a.optDouble(it, 0.0) } } ?: emptyList()) }
    val data = spec.rows("data").map { it.optString("label") to it.optDouble("value", 0.0) }
    val isMoney = spec.optBoolean("money") || spec.rows("series").any { it.optBoolean("money") }
    val empty = if (series.isNotEmpty()) series.all { s -> s.second.all { it == 0.0 } } else data.all { it.second == 0.0 }
    if (empty) { Text("No data in this period", style = MaterialTheme.typography.bodySmall, color = Brand.Muted, modifier = Modifier.padding(vertical = 14.dp)); return }
    when {
        spec.optString("type") == "donut" -> DonutChart(data, isMoney)
        spec.optString("type") == "line" -> TrendChart(arr("days").ifEmpty { arr("months") }, series)
        series.isNotEmpty() -> ColumnChart(arr("months").ifEmpty { arr("days") }, series, isMoney)
        else -> BarList(data, isMoney)
    }
}

// ---- tiny markdown for assistant replies: paragraphs, bullets, headings, **bold**, *italic*, `code`, [links](/path) ----
private val INLINE = Regex("""\[([^\]]+)]\(([^)\s]+)\)|\*\*(.+?)\*\*|`([^`]+)`|(?<![*\w])\*([^*\n]+)\*(?![*\w])""")
fun inlineMd(src: String, linkColor: Color, onLink: (String) -> Unit): AnnotatedString = buildAnnotatedString {
    var i = 0
    INLINE.findAll(src).forEach { m ->
        append(src.substring(i, m.range.first))
        val g = m.groupValues
        when {
            g[1].isNotEmpty() -> withLink(LinkAnnotation.Clickable(g[2], TextLinkStyles(SpanStyle(color = linkColor, fontWeight = FontWeight.SemiBold))) { onLink(g[2]) }) { append(g[1]) }
            g[3].isNotEmpty() -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(g[3]) }
            g[4].isNotEmpty() -> withStyle(SpanStyle(background = Brand.PrimarySoft, color = Brand.Primary)) { append(g[4]) }
            else -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(g[5]) }
        }
        i = m.range.last + 1
    }
    append(src.substring(i))
}

@Composable fun Markdown(text: String, color: Color, linkColor: Color, onLink: (String) -> Unit) {
    val style = MaterialTheme.typography.bodyMedium.copy(color = color, lineHeight = 21.sp)
    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
        text.trim().lines().forEach { raw ->
            val line = raw.trimEnd()
            val bullet = Regex("""^\s*([-*•]|\d+[.)])\s+(.*)""").find(line)
            when {
                line.isBlank() -> Spacer(Modifier.height(2.dp))
                line.trimStart().startsWith("#") -> Text(inlineMd(line.trimStart('#', ' '), linkColor, onLink), style = MaterialTheme.typography.titleSmall.copy(color = color))
                line.trimStart().startsWith("|") -> if (!line.contains("---")) Text(line.trim('|', ' ').split("|").joinToString("  ·  ") { it.trim() }, style = MaterialTheme.typography.bodySmall.copy(color = color))
                bullet != null -> Row {
                    val mark = bullet.groupValues[1].let { if (it.first().isDigit()) it else "•" }
                    Text(mark, style = style.copy(color = linkColor, fontWeight = FontWeight.SemiBold), modifier = Modifier.width(if (mark == "•") 14.dp else 22.dp))
                    Text(inlineMd(bullet.groupValues[2], linkColor, onLink), style = style)
                }
                else -> Text(inlineMd(line, linkColor, onLink), style = style)
            }
        }
    }
}
