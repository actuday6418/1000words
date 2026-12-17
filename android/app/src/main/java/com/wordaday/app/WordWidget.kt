package com.wordaday.app

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.ColorFilter
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.action.ActionParameters
import androidx.glance.action.actionStartActivity
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetManager
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.state.updateAppWidgetState
import androidx.glance.background
import androidx.glance.currentState
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.state.PreferencesGlanceStateDefinition
import androidx.glance.text.FontFamily
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.intPreferencesKey

private val KEY_WIDGET_REV = intPreferencesKey("widget_rev")

class WordWidget : GlanceAppWidget() {
    override val stateDefinition = PreferencesGlanceStateDefinition

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        provideContent {
            val prefs = currentState<Preferences>()
            @Suppress("UNUSED_VARIABLE")
            val rev = prefs[KEY_WIDGET_REV] ?: 0
            val data = PackRepository.getTodayWord(context)
            GlanceTheme {
                WidgetContent(data)
            }
        }
    }

    companion object {
        suspend fun forceUpdateAll(context: Context) {
            val manager = GlanceAppWidgetManager(context)
            val ids = manager.getGlanceIds(WordWidget::class.java)
            ids.forEach { glanceId ->
                updateAppWidgetState(context, glanceId) { prefs ->
                    prefs[KEY_WIDGET_REV] = (prefs[KEY_WIDGET_REV] ?: 0) + 1
                }
                WordWidget().update(context, glanceId)
            }
        }
    }
}

@Composable
private fun WidgetContent(data: Pair<LanguageManifest, WordEntry>?) {
    Column(
        modifier = GlanceModifier
            .fillMaxSize()
            .background(GlanceTheme.colors.surface)
            .cornerRadius(24.dp)
            .padding(16.dp)
            .clickable(actionStartActivity<MainActivity>()),
        verticalAlignment = Alignment.Top
    ) {
        if (data == null) {
            Text(
                text = "Word a Day",
                style = TextStyle(
                    color = GlanceTheme.colors.onSurface,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold
                )
            )
            Spacer(GlanceModifier.height(6.dp))
            Text(
                text = "Tap to pick a language pack",
                style = TextStyle(
                    color = GlanceTheme.colors.onSurfaceVariant,
                    fontSize = 14.sp
                )
            )
            return@Column
        }

        val (manifest, word) = data

        // Header: Language + Rank/CEFR pill
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = "${manifest.flag} ${manifest.name}",
                style = TextStyle(
                    color = GlanceTheme.colors.primary,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold
                ),
                modifier = GlanceModifier.defaultWeight(),
                maxLines = 1
            )
            val metaParts = listOfNotNull(
                word.cefr.takeIf { it.isNotBlank() },
                word.pos.takeIf { it.isNotBlank() }
            ).joinToString(" · ")
            Text(
                text = "#${word.rank}",
                style = TextStyle(
                    color = GlanceTheme.colors.onSurfaceVariant,
                    fontSize = 11.sp
                ),
                maxLines = 1
            )
            if (metaParts.isNotBlank()) {
                Spacer(GlanceModifier.width(6.dp))
                Box(
                    modifier = GlanceModifier
                        .background(GlanceTheme.colors.secondaryContainer)
                        .cornerRadius(12.dp)
                        .padding(horizontal = 8.dp, vertical = 3.dp)
                ) {
                    Text(
                        text = metaParts,
                        style = TextStyle(
                            color = GlanceTheme.colors.onSecondaryContainer,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium
                        ),
                        maxLines = 1
                    )
                }
            }
        }

        Spacer(GlanceModifier.height(8.dp))

        Column(modifier = GlanceModifier.defaultWeight().fillMaxWidth()) {
        // Word + Reading
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.Bottom
        ) {
            Text(
                text = word.word,
                style = TextStyle(
                    color = GlanceTheme.colors.onSurface,
                    fontSize = 28.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Serif
                ),
                maxLines = 1
            )
            if (!word.reading.isNullOrBlank()) {
                Spacer(GlanceModifier.width(8.dp))
                Text(
                    text = word.reading,
                    style = TextStyle(
                        color = GlanceTheme.colors.primary,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Medium
                    ),
                    maxLines = 1
                )
            }
        }

        Spacer(GlanceModifier.height(2.dp))

        // Translation
        Text(
            text = word.translation,
            style = TextStyle(
                color = GlanceTheme.colors.onSurfaceVariant,
                fontSize = 16.sp,
                fontWeight = FontWeight.Medium
            ),
            maxLines = 1
        )

        // Example Sentence
        val sentence = word.sentences.firstOrNull()
        if (sentence != null) {
            Spacer(GlanceModifier.height(10.dp))
            Column(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(GlanceTheme.colors.surfaceVariant)
                    .cornerRadius(12.dp)
                    .padding(horizontal = 10.dp, vertical = 8.dp)
            ) {
                Text(
                    text = sentence.text,
                    style = TextStyle(
                        color = GlanceTheme.colors.onSurface,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Medium
                    ),
                    maxLines = 2
                )
                if (sentence.en.isNotBlank()) {
                    Spacer(GlanceModifier.height(2.dp))
                    Text(
                        text = sentence.en,
                        style = TextStyle(
                            color = GlanceTheme.colors.onSurfaceVariant,
                            fontSize = 11.sp
                        ),
                        maxLines = 1
                    )
                }
            }
        }

        }

        Spacer(GlanceModifier.height(8.dp))

        // Action Pills
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (word.audioPath != null) {
                Box(
                    modifier = GlanceModifier
                        .size(44.dp)
                        .background(GlanceTheme.colors.primary)
                        .cornerRadius(14.dp)
                        .clickable(actionRunCallback<PlayAudioAction>()),
                    contentAlignment = Alignment.Center
                ) {
                    Image(
                        provider = ImageProvider(R.drawable.ic_volume_up),
                        contentDescription = "Play pronunciation",
                        colorFilter = ColorFilter.tint(GlanceTheme.colors.onPrimary),
                        modifier = GlanceModifier.size(20.dp)
                    )
                }
            }
            Spacer(GlanceModifier.defaultWeight())
            Box(
                modifier = GlanceModifier
                    .background(GlanceTheme.colors.secondaryContainer)
                    .cornerRadius(20.dp)
                    .clickable(actionRunCallback<PrevWordAction>())
                    .padding(10.dp),
                contentAlignment = Alignment.Center
            ) {
                Image(
                    provider = ImageProvider(R.drawable.ic_arrow_back),
                    contentDescription = "Previous word",
                    colorFilter = ColorFilter.tint(GlanceTheme.colors.onSecondaryContainer),
                    modifier = GlanceModifier.size(18.dp)
                )
            }
            Spacer(GlanceModifier.width(8.dp))
            Box(
                modifier = GlanceModifier
                    .background(GlanceTheme.colors.secondaryContainer)
                    .cornerRadius(20.dp)
                    .clickable(actionRunCallback<NextWordAction>())
                    .padding(10.dp),
                contentAlignment = Alignment.Center
            ) {
                Image(
                    provider = ImageProvider(R.drawable.ic_arrow_forward),
                    contentDescription = "Next word",
                    colorFilter = ColorFilter.tint(GlanceTheme.colors.onSecondaryContainer),
                    modifier = GlanceModifier.size(18.dp)
                )
            }
        }
    }
}

class PlayAudioAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters
    ) {
        val data = PackRepository.getTodayWord(context)
        PackRepository.playAudio(data?.second?.audioPath)
    }
}

private suspend fun shiftAndUpdateWidget(context: Context, glanceId: GlanceId, delta: Int) {
    PackRepository.shiftWordOffset(context, delta)
    updateAppWidgetState(context, glanceId) { prefs ->
        prefs[KEY_WIDGET_REV] = (prefs[KEY_WIDGET_REV] ?: 0) + 1
    }
    WordWidget().update(context, glanceId)
}

class PrevWordAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters
    ) = shiftAndUpdateWidget(context, glanceId, -1)
}

class NextWordAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters
    ) = shiftAndUpdateWidget(context, glanceId, 1)
}

class WordWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = WordWidget()
}
