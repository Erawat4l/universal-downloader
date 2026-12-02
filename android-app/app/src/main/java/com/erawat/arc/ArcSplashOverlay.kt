package com.erawat.arc

import android.provider.Settings
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val SplashBlack = Color(0xFF050505)
private val SplashSurface = Color(0xFF111111)
private val SplashRaised = Color(0xFF191919)
private val SplashTrack = Color(0xFF2A2A2A)
private val SplashWhite = Color(0xFFF7F7F7)

@Composable
fun ArcSplashOverlay(
    progress: Float,
    isReady: Boolean,
    onFirstFrameDrawn: () -> Unit,
    onFinished: () -> Unit,
) {
    val context = LocalContext.current
    val density = LocalDensity.current
    val currentProgress by rememberUpdatedState(progress.coerceIn(0f, 1f))
    val currentReady by rememberUpdatedState(isReady)

    val reduceMotion = remember(context) {
        runCatching {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f,
            ) == 0f
        }.getOrDefault(false)
    }

    val tileScale = remember { Animatable(if (reduceMotion) 1f else 0.94f) }
    val tileAlpha = remember { Animatable(1f) }
    val iconAlpha = remember { Animatable(0f) }
    val iconShiftX = remember { Animatable(0f) }
    val trackFraction = remember { Animatable(0f) }
    val lineFill = remember { Animatable(0f) }
    val contentFadeOut = remember { Animatable(1f) }
    val backgroundAlpha = remember { Animatable(1f) }
    val lastStageAtMs = remember { mutableLongStateOf(System.currentTimeMillis()) }

    SideEffect {
        onFirstFrameDrawn()
    }

    LaunchedEffect(currentProgress) {
        lastStageAtMs.longValue = System.currentTimeMillis()
        if (!reduceMotion) {
            lineFill.animateTo(
                targetValue = currentProgress,
                animationSpec = tween(durationMillis = 220, easing = FastOutSlowInEasing),
            )
        }
    }

    val infiniteTransition = rememberInfiniteTransition(label = "splashIndeterminate")
    val indeterminateSweep by infiniteTransition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1000, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "indeterminateSweep",
    )

    LaunchedEffect(reduceMotion) {
        val startedAt = System.currentTimeMillis()
        if (reduceMotion) {
            while (!currentReady && (System.currentTimeMillis() - startedAt) < 3000L) {
                delay(40L)
            }
            backgroundAlpha.animateTo(0f, tween(durationMillis = 150, easing = FastOutSlowInEasing))
            onFinished()
            return@LaunchedEffect
        }

        // 0-350ms: centered logo tile eases from 0.94 -> 1.0
        tileScale.animateTo(1f, tween(durationMillis = 350, easing = FastOutSlowInEasing))

        // 350-750ms: tile shrinks to 0.6 and fades out while loader icon fades in & slides left ~64dp,
        // overlapping with 700ms track growth over 250ms.
        val shrinkJob = launch {
            tileScale.animateTo(0.6f, tween(durationMillis = 400, easing = FastOutSlowInEasing))
        }
        val tileFadeJob = launch {
            tileAlpha.animateTo(0f, tween(durationMillis = 360, easing = FastOutSlowInEasing))
        }
        val iconFadeJob = launch {
            delay(80L)
            iconAlpha.animateTo(1f, tween(durationMillis = 240, easing = FastOutSlowInEasing))
        }
        val iconSlideJob = launch {
            delay(80L)
            iconShiftX.animateTo(-64f, tween(durationMillis = 320, easing = FastOutSlowInEasing))
        }
        val trackJob = launch {
            delay(350L) // starts at ~700ms total elapsed
            trackFraction.animateTo(1f, tween(durationMillis = 250, easing = FastOutSlowInEasing))
        }

        shrinkJob.join()
        tileFadeJob.join()
        iconFadeJob.join()
        iconSlideJob.join()
        trackJob.join()

        // Wait for real startup completion within [900ms, 3000ms] total window.
        while (true) {
            val elapsed = System.currentTimeMillis() - startedAt
            if ((currentReady && elapsed >= 900L) || elapsed >= 3000L) break
            delay(32L)
        }

        lineFill.animateTo(1f, tween(durationMillis = 140, easing = FastOutSlowInEasing))
        contentFadeOut.animateTo(0f, tween(durationMillis = 150, easing = FastOutSlowInEasing))
        backgroundAlpha.animateTo(0f, tween(durationMillis = 200, easing = FastOutSlowInEasing))
        onFinished()
    }

    val slidePx = with(density) { iconShiftX.value.dp.toPx() }
    val showIndeterminate = trackFraction.value > 0.35f &&
        !isReady &&
        currentProgress < 0.99f &&
        (System.currentTimeMillis() - lastStageAtMs.longValue) > 650L

    Box(
        modifier = Modifier
            .fillMaxSize()
            .alpha(backgroundAlpha.value)
            .background(SplashBlack)
            .pointerInput(Unit) { detectTapGestures { } },
        contentAlignment = Alignment.Center,
    ) {
        // White square tile matching the Android system splash icon
        if (tileAlpha.value > 0.01f) {
            Image(
                painter = painterResource(R.drawable.arc_logo_tile),
                contentDescription = "ARC",
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .size(120.dp)
                    .graphicsLayer {
                        scaleX = tileScale.value
                        scaleY = tileScale.value
                        alpha = tileAlpha.value * contentFadeOut.value
                    },
            )
        }

        // Small loader arrow+tray icon + right-growing 2dp loading track
        if (iconAlpha.value > 0.01f && !reduceMotion) {
            Box(
                modifier = Modifier
                    .graphicsLayer { alpha = iconAlpha.value * contentFadeOut.value },
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painter = painterResource(R.drawable.arc_loader_icon),
                    contentDescription = null,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier
                        .height(26.dp)
                        .graphicsLayer { translationX = slidePx },
                )

                val trackWidth = (128f * trackFraction.value).dp
                if (trackFraction.value > 0.01f) {
                    // Fixed 128dp slot to the right of the shifted loader icon so the track grows left-to-right.
                    Box(
                        modifier = Modifier
                            .graphicsLayer {
                                translationX = with(density) { 22.dp.toPx() }
                            }
                            .width(128.dp)
                            .height(2.dp),
                        contentAlignment = Alignment.CenterStart,
                    ) {
                        Box(
                            modifier = Modifier
                                .width(trackWidth)
                                .height(2.dp)
                                .clip(RoundedCornerShape(1.dp))
                                .background(SplashTrack),
                        ) {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth(lineFill.value.coerceIn(0f, 1f))
                                    .height(2.dp)
                                    .clip(RoundedCornerShape(1.dp))
                                    .background(SplashWhite),
                            )
                            if (showIndeterminate) {
                                val bandOffset = indeterminateSweep * 1.4f - 0.2f
                                Box(
                                    modifier = Modifier
                                        .fillMaxSize()
                                        .background(
                                            Brush.horizontalGradient(
                                                colorStops = arrayOf(
                                                    (bandOffset - 0.18f).coerceIn(0f, 1f) to Color.Transparent,
                                                    bandOffset.coerceIn(0f, 1f) to SplashWhite.copy(alpha = 0.7f),
                                                    (bandOffset + 0.18f).coerceIn(0f, 1f) to Color.Transparent,
                                                ),
                                            ),
                                        ),
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun HomeSkeleton() {
    val transition = rememberInfiniteTransition(label = "homeSkeletonShimmer")
    val shimmerProgress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1200, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerX",
    )

    val shimmerBrush = Brush.linearGradient(
        colors = listOf(
            SplashRaised,
            Color(0xFF282828),
            SplashRaised,
        ),
        start = Offset(x = -300f + shimmerProgress * 1200f, y = 0f),
        end = Offset(x = 120f + shimmerProgress * 1200f, y = 180f),
    )

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(SplashBlack),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 22.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp),
        userScrollEnabled = false,
    ) {
        // Header row: logo tile + two text bars + status pill
        item {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(42.dp)
                        .clip(RoundedCornerShape(14.dp))
                        .background(shimmerBrush),
                )
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Box(
                        modifier = Modifier
                            .size(width = 56.dp, height = 16.dp)
                            .clip(RoundedCornerShape(6.dp))
                            .background(shimmerBrush),
                    )
                    Box(
                        modifier = Modifier
                            .size(width = 112.dp, height = 10.dp)
                            .clip(RoundedCornerShape(5.dp))
                            .background(shimmerBrush),
                    )
                }
                Spacer(Modifier.weight(1f))
                Box(
                    modifier = Modifier
                        .size(width = 64.dp, height = 26.dp)
                        .clip(CircleShape)
                        .background(SplashSurface)
                        .clip(CircleShape)
                        .background(shimmerBrush),
                )
            }
        }

        // Hero title + subtitle
        item {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Spacer(Modifier.height(4.dp))
                Box(
                    modifier = Modifier
                        .size(width = 230.dp, height = 26.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(shimmerBrush),
                )
                Box(
                    modifier = Modifier
                        .size(width = 168.dp, height = 14.dp)
                        .clip(RoundedCornerShape(6.dp))
                        .background(shimmerBrush),
                )
            }
        }

        // Outlined input + Analyze button
        item {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(56.dp)
                        .clip(RoundedCornerShape(18.dp))
                        .background(SplashSurface)
                        .padding(horizontal = 14.dp, vertical = 18.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth(0.55f)
                            .height(14.dp)
                            .clip(RoundedCornerShape(6.dp))
                            .background(shimmerBrush),
                    )
                }
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(50.dp)
                        .clip(RoundedCornerShape(15.dp))
                        .background(shimmerBrush),
                )
            }
        }

        // SectionHeader ("Recent Downloads" / "See Library")
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(width = 140.dp, height = 16.dp)
                        .clip(RoundedCornerShape(6.dp))
                        .background(shimmerBrush),
                )
                Box(
                    modifier = Modifier
                        .size(width = 72.dp, height = 14.dp)
                        .clip(RoundedCornerShape(6.dp))
                        .background(shimmerBrush),
                )
            }
        }

        // Recent Downloads skeleton cards
        items(3) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(18.dp))
                    .background(SplashSurface)
                    .padding(14.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(36.dp, 48.dp)
                            .clip(RoundedCornerShape(8.dp))
                            .background(shimmerBrush),
                    )
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(0.68f)
                                .height(14.dp)
                                .clip(RoundedCornerShape(6.dp))
                                .background(shimmerBrush),
                        )
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(0.42f)
                                .height(11.dp)
                                .clip(RoundedCornerShape(5.dp))
                                .background(shimmerBrush),
                        )
                    }
                    Box(
                        modifier = Modifier
                            .size(width = 56.dp, height = 14.dp)
                            .clip(RoundedCornerShape(6.dp))
                            .background(shimmerBrush),
                    )
                }
            }
        }
    }
}
