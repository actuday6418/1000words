package com.wordaday.app

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.glance.appwidget.updateAll
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val context = LocalContext.current
            val darkTheme = isSystemInDarkTheme()
            val colorScheme = when {
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
                    if (darkTheme) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
                }
                darkTheme -> darkColorScheme()
                else -> lightColorScheme()
            }
            MaterialTheme(colorScheme = colorScheme) {
                WordADayScreen()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun WordADayScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var installedPacks by remember { mutableStateOf(PackRepository.getInstalledPacks(context)) }
    var remotePacks by remember { mutableStateOf<List<RemotePackInfo>>(emptyList()) }
    var activeSlug by remember { mutableStateOf(PackRepository.getActiveLanguage(context)) }
    var orderMode by remember { mutableStateOf(PackRepository.getOrderMode(context)) }
    var todayData by remember { mutableStateOf(PackRepository.getTodayWord(context)) }
    var customUrl by remember { mutableStateOf("") }
    var showSettings by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        remotePacks = runCatching {
            withContext(Dispatchers.IO) { PackRepository.fetchRemoteIndex() }
        }.getOrElse { emptyList() }
    }

    fun refreshState() {
        installedPacks = PackRepository.getInstalledPacks(context)
        activeSlug = PackRepository.getActiveLanguage(context)
        orderMode = PackRepository.getOrderMode(context)
        todayData = PackRepository.getTodayWord(context)
        scope.launch {
            WordWidget.forceUpdateAll(context)
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (showSettings) "Settings" else "Word a Day") },
                navigationIcon = {
                    if (showSettings) {
                        IconButton(onClick = { showSettings = false }) {
                            Icon(
                                painter = painterResource(R.drawable.ic_arrow_back),
                                contentDescription = "Back"
                            )
                        }
                    }
                },
                actions = {
                    if (!showSettings) {
                        IconButton(onClick = { showSettings = true }) {
                            Icon(
                                painter = painterResource(R.drawable.ic_settings),
                                contentDescription = "Settings"
                            )
                        }
                    }
                }
            )
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            if (!showSettings) {
            // Today's Word Preview Card
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .animateContentSize(
                        animationSpec = spring(
                            dampingRatio = Spring.DampingRatioMediumBouncy,
                            stiffness = Spring.StiffnessMediumLow
                        )
                    ),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.primaryContainer
                )
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    val current = todayData
                    if (current == null) {
                        Text(
                            text = "No language pack active",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold
                        )
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = "Install a language pack below to start learning.",
                            style = MaterialTheme.typography.bodyMedium
                        )
                    } else {
                        val (manifest, word) = current
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            val meta = listOfNotNull(
                                word.cefr.takeIf { it.isNotBlank() },
                                word.pos.takeIf { it.isNotBlank() }
                            ).joinToString(" · ")
                            Text(
                                text = "${manifest.flag} ${manifest.name}" +
                                    if (meta.isNotBlank()) " · $meta" else "",
                                style = MaterialTheme.typography.labelLarge,
                                color = MaterialTheme.colorScheme.onPrimaryContainer
                            )
                            Text(
                                text = "#${word.rank}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.6f)
                            )
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        Text(
                            text = word.word,
                            style = MaterialTheme.typography.displaySmall,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Serif
                        )
                        if (!word.reading.isNullOrBlank()) {
                            Text(
                                text = word.reading,
                                style = MaterialTheme.typography.titleMedium
                            )
                        }
                        Text(
                            text = word.translation,
                            style = MaterialTheme.typography.titleLarge
                        )

                        if (word.sentences.isNotEmpty()) {
                            Spacer(modifier = Modifier.height(12.dp))
                            word.sentences.take(2).forEach { s ->
                                Text(
                                    text = s.text,
                                    style = MaterialTheme.typography.bodyMedium,
                                    fontWeight = FontWeight.Medium
                                )
                                if (s.en.isNotBlank()) {
                                    Text(
                                        text = s.en,
                                        style = MaterialTheme.typography.bodySmall
                                    )
                                }
                                Spacer(modifier = Modifier.height(6.dp))
                            }
                        }

                        if (word.audioPath != null) {
                            Spacer(modifier = Modifier.height(8.dp))
                            FilledIconButton(
                                onClick = { PackRepository.playAudio(word.audioPath) },
                                modifier = Modifier.size(48.dp),
                                shape = RoundedCornerShape(16.dp)
                            ) {
                                Icon(
                                    painter = painterResource(R.drawable.ic_volume_up),
                                    contentDescription = "Play pronunciation"
                                )
                            }
                        }
                    }
                }
            }

            } else {
            // Word Order Toggle (M3 Segmented Button Row)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "Order:",
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold
                )
                SingleChoiceSegmentedButtonRow(modifier = Modifier.weight(1f)) {
                    SegmentedButton(
                        selected = orderMode == PackRepository.ORDER_FREQUENCY,
                        onClick = {
                            PackRepository.setOrderMode(context, PackRepository.ORDER_FREQUENCY)
                            refreshState()
                        },
                        shape = SegmentedButtonDefaults.itemShape(index = 0, count = 2)
                    ) {
                        Text("Frequency (#1…)")
                    }
                    SegmentedButton(
                        selected = orderMode == PackRepository.ORDER_RANDOM,
                        onClick = {
                            PackRepository.setOrderMode(context, PackRepository.ORDER_RANDOM)
                            refreshState()
                        },
                        shape = SegmentedButtonDefaults.itemShape(index = 1, count = 2)
                    ) {
                        Text("Random")
                    }
                }
            }

            // Pin Widget Button
            OutlinedButton(
                onClick = {
                    val mgr = context.getSystemService(AppWidgetManager::class.java)
                    val provider = ComponentName(context, WordWidgetReceiver::class.java)
                    if (mgr.isRequestPinAppWidgetSupported) {
                        mgr.requestPinAppWidget(provider, null, null)
                    } else {
                        Toast.makeText(context, "Launcher does not support pinning widgets directly.", Toast.LENGTH_SHORT).show()
                    }
                },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Pin Home-Screen Widget")
            }

            // Bundled / Installed Language Packs
            Text(
                text = "Language Packs",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold
            )

            val installedMap = installedPacks.associateBy { it.slug }
            val remoteMap = remotePacks.associateBy { it.slug }
            val allSlugs = (installedMap.keys + remoteMap.keys).distinct().sorted()

            allSlugs.forEach { slug ->
                val installed = installedMap[slug]
                val remote = remoteMap[slug]
                val isActive = slug == activeSlug
                Card(modifier = Modifier.fillMaxWidth()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            val title = installed?.let { "${it.flag} ${it.name}" }
                                ?: remote?.let { "${it.flag} ${it.name}" }
                                ?: slug.replaceFirstChar { it.uppercase() }
                            Text(
                                text = title,
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.SemiBold
                            )
                            val sizeMb = remote?.let { String.format("%.1f MB", it.sizeBytes / (1024.0 * 1024.0)) }
                            Text(
                                text = when {
                                    isActive -> "Active · ${installed?.wordCount ?: 0} words"
                                    installed != null -> "Installed · ${installed.wordCount} words"
                                    sizeMb != null -> "${remote.wordCount} words · $sizeMb"
                                    else -> "Available to download"
                                },
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                        Button(
                            onClick = {
                                scope.launch {
                                    if (installed == null) {
                                        Toast.makeText(context, "Downloading $slug...", Toast.LENGTH_SHORT).show()
                                    }
                                    val result = runCatching {
                                        withContext(Dispatchers.IO) {
                                            if (installed == null) {
                                                PackRepository.downloadAndInstallPack(
                                                    context,
                                                    "${PackRepository.BASE_PACK_URL}/$slug.zip",
                                                    slug
                                                )
                                            } else {
                                                PackRepository.setActiveLanguage(context, slug)
                                            }
                                        }
                                    }
                                    val msg = result.fold(
                                        onSuccess = { if (installed == null) "Installed $slug" else "Selected $slug" },
                                        onFailure = { "Failed: ${it.message}" }
                                    )
                                    Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                                    refreshState()
                                }
                            },
                            enabled = !isActive
                        ) {
                            Text(
                                when {
                                    isActive -> "Selected"
                                    installed != null -> "Select"
                                    else -> "Install"
                                }
                            )
                        }
                    }
                }
            }

            // Download from URL
            Text(
                text = "Download Pack from URL",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold
            )
            OutlinedTextField(
                value = customUrl,
                onValueChange = { customUrl = it },
                label = { Text("Pack .zip URL") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            Button(
                onClick = {
                    val url = customUrl.trim()
                    if (url.isNotBlank()) {
                        val slugHint = url.substringAfterLast('/').removeSuffix(".zip").ifBlank { "custom" }
                        scope.launch {
                            Toast.makeText(context, "Downloading $slugHint...", Toast.LENGTH_SHORT).show()
                            val result = runCatching {
                                withContext(Dispatchers.IO) {
                                    PackRepository.downloadAndInstallPack(context, url, slugHint)
                                }
                            }
                            val msg = result.fold(
                                onSuccess = { "Installed ${it.name}" },
                                onFailure = { "Download failed: ${it.message}" }
                            )
                            Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                            refreshState()
                        }
                    }
                },
                enabled = customUrl.isNotBlank(),
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Download & Install")
            }

            Spacer(modifier = Modifier.height(24.dp))
            }
        }
    }
}
