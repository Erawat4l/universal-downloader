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
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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

private val SplashBlack = Color(0xFF050505)
private val SplashSkeletonBlock = Color(0xFF141414)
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

    // Single monotonic timeline clock (ms): started once on composition, never restarted.
    val timelineMs = remember { Animatable(0f) }
    val reduceMotionAlpha = remember { Animatable(1f) }
    var forceComplete by remember { mutableStateOf(false) }
    var lastFrameReady by remember { mutableStateOf(false) }
    var maxTrackFill by remember { mutableFloatStateOf(0f) }
    var firstStageObservedMs by remember { mutableFloatStateOf(-1f) }

    SideEffect {
        onFirstFrameDrawn()
    }

    val infiniteTransition = rememberInfiniteTransition(label = "splashTailShimmer")
    val tailShimmerPhase by infiniteTransition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1100, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "tailShimmer",
    )

    LaunchedEffect(Unit) {
        if (reduceMotion) {
            var waited = 0L
            while (!currentReady && waited < 6000L) {
                delay(32L)
                waited += 32L
            }
            reduceMotionAlpha.animateTo(
                targetValue = 0f,
                animationSpec = tween(durationMillis = 150, easing = FastOutSlowInEasing),
            )
            onFinished()
            return@LaunchedEffect
        }

        // Phase 1: fixed 0 -> 2050 ms choreography on one clock.
        timelineMs.animateTo(
            targetValue = 2050f,
            animationSpec = tween(durationMillis = 2050, easing = LinearEasing),
        )

        // Wait until real startup finishes (cannot exit before 2050 ms; capped at 6000 ms wait).
        var extraWait = 0L
        while (!currentReady && extraWait < 6000L) {
            delay(24L)
            extraWait += 24L
        }
        forceComplete = true

        // Phase 2: 2050-2250 icon+track fade out (200ms), 2250-2400 backdrop fade out into HomeSkeleton (150ms).
        timelineMs.animateTo(
            targetValue = 2400f,
            animationSpec = tween(durationMillis = 350, easing = LinearEasing),
        )
        onFinished()
    }

    if (reduceMotion) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .graphicsLayer { alpha = reduceMotionAlpha.value }
                .background(SplashBlack)
                .pointerInput(Unit) { detectTapGestures { } },
        )
        return
    }

    val t = timelineMs.value

    // Tile timeline:
    //   0-300ms  : scale 0.94 -> 1.0 (ease-out), alpha = 1.0 (no grey flash)
    //   300-450ms: hold at scale 1.0, alpha = 1.0
    //   450-700ms: scale 1.0 -> 0.7, alpha 1.0 -> 0.0 (ease-in-out); completely gone at 700ms
    val tileVisible = t < 700f
    val tileScale = when {
        t < 300f -> {
            val u = FastOutSlowInEasing.transform((t / 300f).coerceIn(0f, 1f))
            0.94f + 0.06f * u
        }
        t < 450f -> 1f
        t < 700f -> {
            val u = FastOutSlowInEasing.transform(((t - 450f) / 250f).coerceIn(0f, 1f))
            1f - 0.3f * u
        }
        else -> 0.7f
    }
    val tileAlpha = when {
        t < 450f -> 1f
        t < 700f -> {
            val u = FastOutSlowInEasing.transform(((t - 450f) / 250f).coerceIn(0f, 1f))
            1f - u
        }
        else -> 0f
    }

    // Loader icon (26dp tall white) timeline:
    //   700-1000ms: fades in (0 -> 1) at center and slides left to final spot (no overlap with tile)
    val iconVisible = t >= 700f
    val iconU = if (t < 700f) 0f else FastOutSlowInEasing.transform(((t - 700f) / 300f).coerceIn(0f, 1f))
    val iconAlpha = iconU

    // Track (2dp #2A2A2A, width 128dp) timeline:
    //   900-1150ms: grows right of the icon to 128dp
    val trackFraction = if (t < 900f) 0f else FastOutSlowInEasing.transform(((t - 900f) / 250f).coerceIn(0f, 1f))

    // White fill (1150-2050ms -> 0% to 90%, jumps to 100% only when ready and >= 2050ms):
    val timeProgress = if (t < 1150f) 0f else ((t - 1150f) / 900f).coerceIn(0f, 1f) * 0.90f
    if (firstStageObservedMs < 0f && t >= 1150f) {
        firstStageObservedMs = currentProgress
    }
    // Only count realProgress gains above whatever completed prior to track fill start (1150ms),
    // so cached/fast loads still sweep smoothly left-to-right across 1150-2050ms.
    val gatedRealProgress = when {
        t < 1150f -> 0f
        currentReady && (forceComplete || t >= 2050f) -> 1f
        else -> (currentProgress.coerceAtMost(0.90f) - (if (firstStageObservedMs >= 0f) firstStageObservedMs.coerceAtMost(0.90f) else 0f)).coerceIn(0f, 0.90f)
    }
    val rawFill = if (forceComplete || (t >= 2050f && currentReady)) {
        1f
    } else {
        maxOf(timeProgress, gatedRealProgress).coerceIn(0f, 0.90f)
    }
    if (rawFill > maxTrackFill) {
        maxTrackFill = rawFill
    }
    if (currentReady && t >= 2050f && !lastFrameReady) {
        lastFrameReady = true
    }

    // Exit fade-outs:
    //   2050-2250ms: icon + track fade out over 200ms
    //   2250-2400ms: #050505 backdrop fades out over 150ms into HomeSkeleton
    val contentFadeOut = if (t <= 2050f || !forceComplete) {
        1f
    } else {
        1f - FastOutSlowInEasing.transform(((t - 2050f) / 200f).coerceIn(0f, 1f))
    }
    val backdropAlpha = if (t <= 2250f || !forceComplete) {
        1f
    } else {
        1f - FastOutSlowInEasing.transform(((t - 2250f) / 150f).coerceIn(0f, 1f))
    }

    val awaitingCompletion = t >= 2050f && !currentReady && !forceComplete
    val comboCenterShiftPx = with(density) { 70.dp.toPx() } // 28dp icon starts centered in 168dp box

    Box(
        modifier = Modifier
            .fillMaxSize()
            .graphicsLayer { alpha = backdropAlpha }
            .background(SplashBlack)
            .pointerInput(Unit) { detectTapGestures { } },
        contentAlignment = Alignment.Center,
    ) {
        if (tileVisible) {
            Image(
                painter = painterResource(R.drawable.arc_logo_tile),
                contentDescription = "ARC",
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .size(120.dp)
                    .graphicsLayer {
                        scaleX = tileScale
                        scaleY = tileScale
                        alpha = tileAlpha
                        clip = false
                    },
            )
        }

        if (iconVisible && contentFadeOut > 0.005f) {
            // Container is exact width = 28dp icon + 12dp gap + 128dp track = 168dp, clip = false.
            Box(
                modifier = Modifier
                    .width(168.dp)
                    .height(40.dp)
                    .graphicsLayer {
                        alpha = contentFadeOut
                        clip = false
                    },
                contentAlignment = Alignment.CenterStart,
            ) {
                Image(
                    painter = painterResource(R.drawable.arc_loader_icon),
                    contentDescription = null,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier
                        .size(width = 28.dp, height = 26.dp)
                        .graphicsLayer {
                            translationX = comboCenterShiftPx * (1f - iconU)
                            alpha = iconAlpha
                            clip = false
                        },
                )

                if (trackFraction > 0.005f) {
                    val trackW = (128f * trackFraction).dp
                    Box(
                        modifier = Modifier
                            .padding(start = 40.dp)
                            .width(trackW)
                            .height(2.dp)
                            .clip(RoundedCornerShape(1.dp))
                            .background(SplashTrack),
                    ) {
                        if (maxTrackFill > 0.002f) {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth(maxTrackFill.coerceIn(0f, 1f))
                                    .height(2.dp)
                                    .clip(RoundedCornerShape(1.dp))
                                    .background(SplashWhite),
                            )
                        }
                        if (awaitingCompletion) {
                            val tailStart = 0.86f
                            val sweepCenter = tailStart + tailShimmerPhase * (1f - tailStart)
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .background(
                                        Brush.horizontalGradient(
                                            colorStops = arrayOf(
                                                (sweepCenter - 0.06f).coerceIn(0f, 1f) to Color.Transparent,
                                                sweepCenter.coerceIn(0f, 1f) to SplashWhite.copy(alpha = 0.75f),
                                                (sweepCenter + 0.06f).coerceIn(0f, 1f) to Color.Transparent,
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

@Composable
fun HomeSkeleton() {
    val transition = rememberInfiniteTransition(label = "homeSkeletonShimmer")
    val shimmerProgress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1100, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerX",
    )

    val shimmerBrush = Brush.linearGradient(
        colors = listOf(
            SplashSkeletonBlock,
            SplashTrack,
            SplashSkeletonBlock,
        ),
        start = Offset(x = -320f + shimmerProgress * 1240f, y = 0f),
        end = Offset(x = 120f + shimmerProgress * 1240f, y = 200f),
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
                        .background(shimmerBrush),
                )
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
                    .height(74.dp)
                    .clip(RoundedCornerShape(18.dp))
                    .background(shimmerBrush),
            )
        }
    }
}
