package com.wordaday.app

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.media.MediaPlayer
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.File
import java.io.FileOutputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.time.LocalDate
import java.util.zip.ZipInputStream

data class SentenceEntry(
    val text: String,
    val en: String
)

data class WordEntry(
    val rank: Int,
    val word: String,
    val translation: String,
    val pos: String,
    val cefr: String,
    val reading: String?,
    val audioPath: String?,
    val sentences: List<SentenceEntry>
)

data class LanguageManifest(
    val slug: String,
    val name: String,
    val flag: String,
    val localeCode: String,
    val wordCount: Int
)

data class RemotePackInfo(
    val slug: String,
    val name: String,
    val flag: String,
    val wordCount: Int,
    val sizeBytes: Long
)

object PackRepository {
    private const val PACKS_COMMIT = "800070e9"
    const val BASE_PACK_URL = "https://raw.githubusercontent.com/actuday6418/1000words/$PACKS_COMMIT/packs"
    private const val PREFS = "word_a_day_prefs"
    private const val KEY_ACTIVE_LANG = "active_lang"
    private const val KEY_WORD_OFFSET = "word_offset"
    private const val KEY_ORDER_MODE = "order_mode"

    const val ORDER_FREQUENCY = "frequency"
    const val ORDER_RANDOM = "random"

    private var mediaPlayer: MediaPlayer? = null

    private fun packsRoot(context: Context): File =
        File(context.filesDir, "packs").apply { mkdirs() }

    fun getBundledPackSlugs(context: Context): List<String> {
        return context.assets.list("packs")
            ?.filter { it.endsWith(".zip") }
            ?.map { it.removeSuffix(".zip") }
            ?.sorted()
            ?: emptyList()
    }

    fun getInstalledPacks(context: Context): List<LanguageManifest> {
        val root = packsRoot(context)
        return root.listFiles()
            ?.filter { it.isDirectory && File(it, "manifest.json").exists() }
            ?.mapNotNull { dir ->
                runCatching {
                    val obj = JSONObject(File(dir, "manifest.json").readText())
                    LanguageManifest(
                        slug = obj.getString("slug"),
                        name = obj.optString("name", dir.name),
                        flag = obj.optString("flag", ""),
                        localeCode = obj.optString("locale_code", ""),
                        wordCount = obj.optInt("word_count", 0)
                    )
                }.getOrNull()
            }
            ?.sortedBy { it.name }
            ?: emptyList()
    }

    fun getActiveLanguage(context: Context): String? {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return prefs.getString(KEY_ACTIVE_LANG, null)
    }

    fun setActiveLanguage(context: Context, slug: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_ACTIVE_LANG, slug)
            .putInt(KEY_WORD_OFFSET, 0)
            .apply()
    }

    fun shiftWordOffset(context: Context, delta: Int) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val current = prefs.getInt(KEY_WORD_OFFSET, 0)
        prefs.edit().putInt(KEY_WORD_OFFSET, current + delta).apply()
    }

    fun resetWordOffset(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putInt(KEY_WORD_OFFSET, 0)
            .apply()
    }

    fun getOrderMode(context: Context): String {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return prefs.getString(KEY_ORDER_MODE, ORDER_FREQUENCY) ?: ORDER_FREQUENCY
    }

    fun setOrderMode(context: Context, mode: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_ORDER_MODE, mode)
            .putInt(KEY_WORD_OFFSET, 0)
            .apply()
    }

    fun installBundledPack(context: Context, slug: String): LanguageManifest {
        context.assets.open("packs/$slug.zip").use { input ->
            return installZipStream(context, slug, input)
        }
    }

    fun downloadAndInstallPack(context: Context, urlString: String, slugHint: String): LanguageManifest {
        val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
            connectTimeout = 15_000
            readTimeout = 30_000
        }
        conn.inputStream.use { input ->
            return installZipStream(context, slugHint, input)
        }
    }

    fun fetchRemoteIndex(): List<RemotePackInfo> {
        val conn = (URL("$BASE_PACK_URL/index.json").openConnection() as HttpURLConnection).apply {
            connectTimeout = 10_000
            readTimeout = 15_000
        }
        val body = conn.inputStream.bufferedReader().use { it.readText() }
        val arr = JSONArray(body)
        return buildList {
            for (i in 0 until arr.length()) {
                val obj = arr.getJSONObject(i)
                add(
                    RemotePackInfo(
                        slug = obj.getString("slug"),
                        name = obj.optString("name", obj.getString("slug")),
                        flag = obj.optString("flag", ""),
                        wordCount = obj.optInt("word_count", 0),
                        sizeBytes = obj.optLong("size_bytes", 0L)
                    )
                )
            }
        }
    }

    private fun installZipStream(context: Context, slug: String, input: InputStream): LanguageManifest {
        val targetDir = File(packsRoot(context), slug)
        if (targetDir.exists()) targetDir.deleteRecursively()
        targetDir.mkdirs()

        ZipInputStream(BufferedInputStream(input)).use { zis ->
            var entry = zis.nextEntry
            val buffer = ByteArray(8192)
            while (entry != null) {
                if (!entry.isDirectory) {
                    val outFile = File(targetDir, entry.name)
                    // Prevent zip-slip
                    if (!outFile.canonicalPath.startsWith(targetDir.canonicalPath)) {
                        throw SecurityException("Invalid zip entry: ${entry.name}")
                    }
                    outFile.parentFile?.mkdirs()
                    FileOutputStream(outFile).use { fos ->
                        var read: Int
                        while (zis.read(buffer).also { read = it } != -1) {
                            fos.write(buffer, 0, read)
                        }
                    }
                }
                zis.closeEntry()
                entry = zis.nextEntry
            }
        }

        val manifestObj = JSONObject(File(targetDir, "manifest.json").readText())
        val manifest = LanguageManifest(
            slug = manifestObj.getString("slug"),
            name = manifestObj.optString("name", slug),
            flag = manifestObj.optString("flag", ""),
            localeCode = manifestObj.optString("locale_code", ""),
            wordCount = manifestObj.optInt("word_count", 0)
        )
        return manifest
    }

    fun getTodayWord(context: Context): Pair<LanguageManifest, WordEntry>? {
        val slug = getActiveLanguage(context)
            ?: getInstalledPacks(context).firstOrNull()?.slug
            ?: return null

        val dir = File(packsRoot(context), slug)
        val manifestFile = File(dir, "manifest.json")
        val dbFile = File(dir, "pack.db")
        if (!manifestFile.exists() || !dbFile.exists()) return null

        val manifestObj = JSONObject(manifestFile.readText())
        val manifest = LanguageManifest(
            slug = manifestObj.getString("slug"),
            name = manifestObj.optString("name", slug),
            flag = manifestObj.optString("flag", ""),
            localeCode = manifestObj.optString("locale_code", ""),
            wordCount = manifestObj.optInt("word_count", 0)
        )

        SQLiteDatabase.openDatabase(dbFile.path, null, SQLiteDatabase.OPEN_READONLY).use { db ->
            val total = db.rawQuery("SELECT COUNT(*) FROM words", null).use { c ->
                if (c.moveToFirst()) c.getInt(0) else 0
            }
            if (total == 0) return null

            val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            val offset = prefs.getInt(KEY_WORD_OFFSET, 0)
            val orderMode = prefs.getString(KEY_ORDER_MODE, ORDER_FREQUENCY) ?: ORDER_FREQUENCY
            val idx = if (orderMode == ORDER_RANDOM) {
                val seed = LocalDate.now().toEpochDay() + offset
                kotlin.random.Random(seed).nextInt(total)
            } else {
                Math.floorMod(offset, total)
            }

            db.rawQuery(
                "SELECT rank, word, translation, pos, cefr, reading, audio, sentences_json FROM words WHERE idx = ?",
                arrayOf(idx.toString())
            ).use { c ->
                if (!c.moveToFirst()) return null
                val rank = c.getInt(0)
                val wordText = c.getString(1)
                val translation = c.getString(2)
                val pos = c.getString(3)
                val cefr = c.getString(4)
                val reading = c.getString(5)?.takeIf { it.isNotBlank() }
                val audioRel = c.getString(6)?.takeIf { it.isNotBlank() }
                val audioPath = audioRel?.let { File(dir, it).takeIf { f -> f.exists() }?.absolutePath }

                val sentencesArr = JSONArray(c.getString(7))
                val sentences = buildList {
                    for (i in 0 until sentencesArr.length()) {
                        val s = sentencesArr.getJSONObject(i)
                        add(SentenceEntry(text = s.optString("text", ""), en = s.optString("en", "")))
                    }
                }

                val word = WordEntry(
                    rank = rank,
                    word = wordText,
                    translation = translation,
                    pos = pos,
                    cefr = cefr,
                    reading = reading,
                    audioPath = audioPath,
                    sentences = sentences
                )
                return manifest to word
            }
        }
    }

    fun playAudio(audioPath: String?) {
        if (audioPath.isNullOrBlank() || !File(audioPath).exists()) return
        runCatching {
            mediaPlayer?.release()
            mediaPlayer = MediaPlayer().apply {
                setDataSource(audioPath)
                setOnCompletionListener { it.release() }
                prepare()
                start()
            }
        }
    }
}
