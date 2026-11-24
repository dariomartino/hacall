package com.dario.hacall.data.persona

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

const val PERSONA_IMAGE_SIZE = 512

data class SquareRect(val left: Int, val top: Int, val size: Int)

/** Largest centered square inside w x h. */
fun computeCenterCropRect(w: Int, h: Int): SquareRect {
    val size = minOf(w, h)
    return SquareRect((w - size) / 2, (h - size) / 2, size)
}

/** Power-of-two sample size that keeps the short side >= target. */
fun computeSampleSize(w: Int, h: Int, target: Int = PERSONA_IMAGE_SIZE): Int {
    var s = 1
    while (minOf(w, h) / (s * 2) >= target) s *= 2
    return s
}

/** Decodes [uri], center-crops, scales to 512x512 and writes JPEG q90 to [out]. Runs on IO. */
suspend fun savePersonaImage(context: Context, uri: Uri, out: File) = withContext(Dispatchers.IO) {
    val src = decode(context, uri)
    val r = computeCenterCropRect(src.width, src.height)
    val square = Bitmap.createBitmap(src, r.left, r.top, r.size, r.size)
    val scaled = Bitmap.createScaledBitmap(square, PERSONA_IMAGE_SIZE, PERSONA_IMAGE_SIZE, true)
    try {
        out.parentFile?.mkdirs()
        out.outputStream().use { scaled.compress(Bitmap.CompressFormat.JPEG, 90, it) }
    } finally {
        // createBitmap/createScaledBitmap may return the same instance: recycle each once.
        listOf(src, square, scaled).distinct().forEach { it.recycle() }
    }
}

private fun decode(context: Context, uri: Uri): Bitmap {
    val cr = context.contentResolver
    if (Build.VERSION.SDK_INT >= 28) {
        return ImageDecoder.decodeBitmap(ImageDecoder.createSource(cr, uri)) { d, info, _ ->
            d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            d.setTargetSampleSize(computeSampleSize(info.size.width, info.size.height))
        }
    }
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    cr.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
    val opts = BitmapFactory.Options().apply { inSampleSize = computeSampleSize(bounds.outWidth, bounds.outHeight) }
    // shortcut: no EXIF rotation on API 26-27, upgrade if photos come out sideways there.
    return cr.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, opts) }
        ?: throw java.io.IOException("Immagine non leggibile")
}
