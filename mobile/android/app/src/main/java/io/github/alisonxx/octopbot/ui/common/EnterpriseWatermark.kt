package io.github.alisonxx.octopbot.ui.common

import android.graphics.Paint
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.net.enterpriseWatermark
import io.github.alisonxx.octopbot.net.isEnterpriseSpace
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.sin

private const val REFRESH_MS = 5 * 60_000L
private const val CLOCK_MS = 60_000L
private const val ANGLE = -22f

/**
 * The company's watermark over the app (enterprise space only): the member's name and account with
 * the current time, when the company turned it on. A Canvas takes no touches. The switch is read
 * again every few minutes and whenever the app comes back, so an administrator's change reaches open
 * phones.
 */
@Composable
fun EnterpriseWatermark(server: ServerBackend) {
    // null until server-info has answered.
    var enterprise by remember(server) { mutableStateOf<Boolean?>(null) }
    var label by remember(server) { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    suspend fun read() {
        if (enterprise == null) enterprise = server.isEnterpriseSpace()
        if (enterprise != true) return
        // A failed read keeps what is shown: it must not take the watermark away.
        try {
            label = server.enterpriseWatermark()
        } catch (error: CancellationException) {
            throw error
        } catch (_: Exception) {
        }
    }
    LaunchedEffect(server) {
        while (true) {
            read()
            delay(REFRESH_MS)
        }
    }
    LifecycleResumeEffect(server) {
        val job = scope.launch { read() }
        onPauseOrDispose { job.cancel() }
    }
    val text = label ?: return
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(text) {
        while (true) {
            now = System.currentTimeMillis()
            delay(CLOCK_MS - now % CLOCK_MS)
        }
    }
    val time = remember(now) { SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.ROOT).format(Date(now)) }
    WatermarkTiles(listOf(text, time), dark = LocalPalette.current.background.luminance() < 0.5f)
}

/** The lines, centred and turned -22°, repeated across the view; a tile grows with the text. */
@Composable
fun WatermarkTiles(lines: List<String>, dark: Boolean, modifier: Modifier = Modifier) {
    val density = LocalDensity.current
    val paint = remember(dark, density) {
        Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = with(density) { 14f * fontScale * this.density }
            textAlign = Paint.Align.CENTER
            color = (if (dark) Color.White.copy(alpha = 0.07f) else Color.Black.copy(alpha = 0.06f)).toArgb()
        }
    }
    val lineHeight = with(density) { 20f * this.density }
    val gap = with(density) { 80f * this.density }
    Canvas(modifier.fillMaxSize().clearAndSetSemantics {}) {
        val textW = maxOf(lines.maxOf { paint.measureText(it) }, 1f)
        val textH = lines.size * lineHeight
        val rad = Math.toRadians(abs(ANGLE).toDouble())
        val tileW = ceil(textW * cos(rad) + textH * sin(rad) + gap).toFloat()
        val tileH = ceil(textW * sin(rad) + textH * cos(rad) + gap).toFloat()
        // Baseline offset that centres a line on its slot.
        val centre = -(paint.ascent() + paint.descent()) / 2
        var y = 0f
        while (y < size.height) {
            var x = 0f
            while (x < size.width) {
                translate(x + tileW / 2, y + tileH / 2) {
                    rotate(ANGLE, pivot = androidx.compose.ui.geometry.Offset.Zero) {
                        drawIntoCanvas { canvas ->
                            lines.forEachIndexed { i, line ->
                                val offset = (i - (lines.size - 1) / 2f) * lineHeight
                                canvas.nativeCanvas.drawText(line, 0f, offset + centre, paint)
                            }
                        }
                    }
                }
                x += tileW
            }
            y += tileH
        }
    }
}
