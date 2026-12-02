package com.erawat.arc

import android.content.Context
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer

/**
 * Runs the repository's real Python downloader inside this APK.
 * No external terminal, shell, or companion app is required.
 */
object EmbeddedEngine {
    private val muxProgressByJob = java.util.concurrent.ConcurrentHashMap<String, Double>()

    fun execute(context: Context, request: JSONObject): JSONObject {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(context.applicationContext))
        }
        val nativeDir = context.applicationInfo.nativeLibraryDir
        val ariaFile = File(nativeDir, "libaria2c.so")
        if (ariaFile.exists() && !ariaFile.canExecute()) {
            try { ariaFile.setExecutable(true, false) } catch (_: Exception) {}
        }
        val module = Python.getInstance().getModule("dl")
        try {
            module.callAttr(
                "set_runtime_paths",
                context.filesDir.absolutePath,
                context.cacheDir.absolutePath
            )
        } catch (_: Exception) {}
        if (ariaFile.exists()) {
            try {
                module.callAttr("set_aria2c_path", ariaFile.absolutePath)
            } catch (_: Exception) {}
        }
        val rawResponse = module.callAttr("run_app_json_request_json", request.toString())
        return JSONObject(rawResponse.toString())
    }

    fun getProgress(jobId: String? = null): JSONObject {
        if (!Python.isStarted()) return JSONObject()
        return try {
            val module = Python.getInstance().getModule("dl")
            val raw = module.callAttr("get_download_progress_json", jobId ?: "")
            val obj = JSONObject(raw.toString())
            for ((jidKey, muxPct) in muxProgressByJob.entries) {
                if (muxPct < 0.0) continue
                if (!jobId.isNullOrBlank() && jidKey != jobId) continue
                if (!jobId.isNullOrBlank() || obj.has(jidKey)) {
                    val pctInt = muxPct.toInt()
                    val existing = obj.optJSONObject(jidKey) ?: JSONObject()
                    existing.put("percent", muxPct)
                    existing.put("status", "Muxing")
                    existing.put("speed", "Muxing")
                    existing.put("eta", "$pctInt%")
                    existing.put("downloaded_str", "Muxing $pctInt%")
                    existing.put("total_str", "Combining tracks")
                    obj.put(jidKey, existing)
                }
            }
            obj
        } catch (_: Exception) {
            JSONObject()
        }
    }

    fun cancel(jobId: String) {
        if (!Python.isStarted()) return
        try {
            val module = Python.getInstance().getModule("dl")
            module.callAttr("cancel_download", jobId)
        } catch (_: Exception) {}
    }

    fun pause(jobId: String) {
        if (!Python.isStarted()) return
        try {
            val module = Python.getInstance().getModule("dl")
            module.callAttr("pause_download", jobId)
        } catch (_: Exception) {}
    }

    fun resume(jobId: String) {
        if (!Python.isStarted()) return
        try {
            val module = Python.getInstance().getModule("dl")
            module.callAttr("resume_download", jobId)
        } catch (_: Exception) {}
    }

    @JvmOverloads
    @JvmStatic
    fun mux(videoPath: String, audioPath: String, outputPath: String, jobId: String = ""): Boolean {
        return muxMultiple(videoPath, listOf(audioPath), outputPath, jobId)
    }

    @JvmOverloads
    @JvmStatic
    fun muxMultiple(videoPath: String, audioPaths: Array<String>, outputPath: String, jobId: String = ""): Boolean {
        return muxMultiple(videoPath, audioPaths.toList(), outputPath, jobId)
    }

    @JvmOverloads
    @JvmStatic
    fun muxMultiple(videoPath: String, audioPaths: List<String>, outputPath: String, jobId: String = ""): Boolean {
        var videoExtractor: MediaExtractor? = null
        val audioExtractors = mutableListOf<MediaExtractor>()
        var muxer: MediaMuxer? = null
        return try {
            val vFile = File(videoPath)
            if (!vFile.exists() || vFile.length() == 0L) {
                android.util.Log.e("EmbeddedEngine", "Mux video file missing or empty: $videoPath")
                return false
            }

            val validAudioFiles = audioPaths.map { File(it) }.filter { it.exists() && it.length() > 0L }
            if (validAudioFiles.isEmpty()) {
                android.util.Log.e("EmbeddedEngine", "No valid audio files to mux: $audioPaths")
                return false
            }

            val outFile = File(outputPath)
            outFile.parentFile?.mkdirs()
            if (outFile.exists()) outFile.delete()

            videoExtractor = MediaExtractor()
            videoExtractor.setDataSource(vFile.absolutePath)

            var videoFormat: MediaFormat? = null
            var videoSourceTrack = -1
            var videoMime = ""
            for (i in 0 until videoExtractor.trackCount) {
                val format = videoExtractor.getTrackFormat(i)
                val mime = format.getString(MediaFormat.KEY_MIME) ?: ""
                if (mime.startsWith("video/")) {
                    videoFormat = format
                    videoSourceTrack = i
                    videoMime = mime.lowercase()
                    break
                }
            }
            if (videoFormat == null || videoSourceTrack == -1) {
                android.util.Log.e("EmbeddedEngine", "No video track found in: $videoPath")
                return false
            }

            val pendingAudioTracks = mutableListOf<Triple<MediaExtractor, Int, MediaFormat>>()
            for (aFile in validAudioFiles) {
                val aExt = MediaExtractor()
                try {
                    aExt.setDataSource(aFile.absolutePath)
                    var foundAudio = false
                    for (i in 0 until aExt.trackCount) {
                        val format = aExt.getTrackFormat(i)
                        val mime = format.getString(MediaFormat.KEY_MIME) ?: ""
                        if (mime.startsWith("audio/")) {
                            pendingAudioTracks.add(Triple(aExt, i, format))
                            audioExtractors.add(aExt)
                            foundAudio = true
                            break
                        }
                    }
                    if (!foundAudio) {
                        try { aExt.release() } catch (_: Exception) {}
                    }
                } catch (e: Exception) {
                    android.util.Log.w("EmbeddedEngine", "Failed to read audio track from: ${aFile.absolutePath}", e)
                    try { aExt.release() } catch (_: Exception) {}
                }
            }

            if (pendingAudioTracks.isEmpty()) {
                android.util.Log.e("EmbeddedEngine", "No audio tracks found in: $audioPaths")
                return false
            }

            val audioMimes = pendingAudioTracks.map { (it.third.getString(MediaFormat.KEY_MIME) ?: "").lowercase() }
            val hasMp4Audio = audioMimes.any { it.contains("mp4a") || it.contains("aac") || it.contains("ac3") || it.contains("ec3") }
            val hasWebmAudio = audioMimes.any { it.contains("opus") || it.contains("vorbis") }
            val isWebmVideo = videoMime.contains("vp8") || videoMime.contains("vp9")
            val useWebm = (!hasMp4Audio && hasWebmAudio && (isWebmVideo || outputPath.endsWith(".webm", ignoreCase = true))) ||
                (outputPath.endsWith(".webm", ignoreCase = true) && !hasMp4Audio && !videoMime.contains("avc") && !videoMime.contains("hevc"))

            val outFormat = if (useWebm) {
                MediaMuxer.OutputFormat.MUXER_OUTPUT_WEBM
            } else {
                MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4
            }
            muxer = MediaMuxer(outputPath, outFormat)

            val videoTrackIndex = try {
                videoExtractor.selectTrack(videoSourceTrack)
                muxer.addTrack(videoFormat)
            } catch (te: Exception) {
                android.util.Log.e("EmbeddedEngine", "Muxer rejected video track mime=$videoMime outWebm=$useWebm: $videoFormat", te)
                return false
            }

            val audioTrackIndices = mutableListOf<Int>()
            for ((aExt, aSourceIdx, aFormat) in pendingAudioTracks) {
                try {
                    val tIdx = muxer.addTrack(aFormat)
                    aExt.selectTrack(aSourceIdx)
                    audioTrackIndices.add(tIdx)
                } catch (te: Exception) {
                    android.util.Log.w("EmbeddedEngine", "Skip incompatible audio track format (outWebm=$useWebm): $aFormat", te)
                }
            }

            if (audioTrackIndices.isEmpty()) {
                android.util.Log.e("EmbeddedEngine", "No audio tracks could be added from: $audioPaths")
                return false
            }

            var totalDurationUs = 0L
            try {
                for (i in 0 until videoExtractor.trackCount) {
                    val format = videoExtractor.getTrackFormat(i)
                    if (format.containsKey(MediaFormat.KEY_DURATION)) {
                        totalDurationUs = maxOf(totalDurationUs, format.getLong(MediaFormat.KEY_DURATION))
                    }
                }
            } catch (_: Exception) {}
            if (jobId.isNotBlank()) {
                muxProgressByJob[jobId] = 0.0
            }

            muxer.start()
            val maxBufferSize = 1024 * 1024
            val buffer = ByteBuffer.allocateDirect(maxBufferSize)
            val bufferInfo = MediaCodec.BufferInfo()

            class TrackSource(val extractor: MediaExtractor, val muxerTrackIndex: Int) {
                var isDone = false
                var lastTimestampUs: Long = -1L
                var currentPts: Long = extractor.sampleTime

                init {
                    if (currentPts < 0) {
                        isDone = true
                        currentPts = Long.MAX_VALUE
                    }
                }

                fun advance() {
                    extractor.advance()
                    val t = extractor.sampleTime
                    if (t < 0) {
                        isDone = true
                        currentPts = Long.MAX_VALUE
                    } else {
                        currentPts = t
                    }
                }
            }

            val tracks = ArrayList<TrackSource>(1 + audioExtractors.size)
            tracks.add(TrackSource(videoExtractor, videoTrackIndex))
            for (i in audioExtractors.indices) {
                tracks.add(TrackSource(audioExtractors[i], audioTrackIndices[i]))
            }
            val trackCount = tracks.size

            while (true) {
                var minSource: TrackSource? = null
                var minPts = Long.MAX_VALUE

                for (i in 0 until trackCount) {
                    val src = tracks[i]
                    if (!src.isDone && src.currentPts < minPts) {
                        minPts = src.currentPts
                        minSource = src
                    }
                }

                if (minSource == null || minPts == Long.MAX_VALUE) break

                val sampleSize = minSource.extractor.readSampleData(buffer, 0)
                if (sampleSize < 0) {
                    minSource.isDone = true
                    minSource.currentPts = Long.MAX_VALUE
                    continue
                }

                var pts = minSource.currentPts
                if (pts <= minSource.lastTimestampUs) {
                    pts = minSource.lastTimestampUs + 1000L
                }
                minSource.lastTimestampUs = pts

                bufferInfo.offset = 0
                bufferInfo.size = sampleSize
                bufferInfo.presentationTimeUs = pts
                bufferInfo.flags = minSource.extractor.sampleFlags
                try {
                    muxer.writeSampleData(minSource.muxerTrackIndex, buffer, bufferInfo)
                } catch (we: Exception) {
                    android.util.Log.w("EmbeddedEngine", "writeSampleData warning: ${we.message}")
                }
                if (totalDurationUs > 0 && jobId.isNotBlank()) {
                    val pct = ((pts.toDouble() / totalDurationUs.toDouble()) * 100.0).coerceIn(0.0, 99.0)
                    muxProgressByJob[jobId] = pct
                }
                minSource.advance()
            }

            if (jobId.isNotBlank()) {
                muxProgressByJob[jobId] = 100.0
            }
            muxer.stop()
            val success = outFile.exists() && outFile.length() > 0
            if (!success) {
                android.util.Log.e("EmbeddedEngine", "Muxer finished but destination file missing or empty: $outputPath")
            }
            success
        } catch (e: Exception) {
            android.util.Log.e("EmbeddedEngine", "Native muxMultiple failed with exception", e)
            false
        } finally {
            if (jobId.isNotBlank()) {
                muxProgressByJob.remove(jobId)
            }
            try { muxer?.release() } catch (_: Exception) {}
            try { videoExtractor?.release() } catch (_: Exception) {}
            for (a in audioExtractors) {
                try { a.release() } catch (_: Exception) {}
            }
        }
    }

    fun getStreamProxyUrl(context: Context, url: String, headers: Map<String, String> = emptyMap()): String {
        return try {
            val req = JSONObject().apply {
                put("action", "stream_proxy")
                put("url", url)
                if (headers.isNotEmpty()) {
                    val hObj = JSONObject()
                    headers.forEach { (k, v) -> hObj.put(k, v) }
                    put("headers", hObj)
                }
            }
            val res = execute(context, req)
            if (res.optBoolean("ok", false)) {
                val pUrl = res.optJSONObject("result")?.optString("proxy_url")
                    ?: res.optString("proxy_url")
                if (!pUrl.isNullOrBlank()) pUrl else url
            } else {
                url
            }
        } catch (_: Exception) {
            url
        }
    }
}
