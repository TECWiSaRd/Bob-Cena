package com.tecwisard.bob_app

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.view.WindowManager
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        // While "Hold to let him drive" is held: a thumb that lies still doesn't count as using the phone, and Bob stops when its screen goes off.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "bob/screen")
            .setMethodCallHandler { call, result ->
                val keepOn = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                if (call.arguments == true) window.addFlags(keepOn) else window.clearFlags(keepOn)
                result.success(null)
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "bob/installer")
            .setMethodCallHandler { call, result ->
                if (call.method != "installApk") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                try {
                    val path = call.argument<String>("path") ?: throw IllegalArgumentException("no path")
                    // Android 8 and newer: the first time, you have to allow this app to install apps, in Android's own settings page.
                    // Older Android has one switch for every app ("Unknown sources"), and its installer says so itself when that is off.
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
                        startActivity(
                            Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName"))
                        )
                        result.success(false)
                        return@setMethodCallHandler
                    }
                    val uri = FileProvider.getUriForFile(this, "$packageName.updates", shared(File(path)))
                    val intent = Intent(Intent.ACTION_VIEW).apply {
                        setDataAndType(uri, "application/vnd.android.package-archive")
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    startActivity(intent)
                    result.success(true)
                } catch (e: Exception) {
                    result.error("install", e.message ?: "could not start the installer", null)
                }
            }
    }

    /**
     * Moves the download into the one folder Android's installer may read from (res/xml/update_paths.xml), and clears out the update before it.
     * Dart's temporary folder is not that folder: on Android it is the app's code cache, which can't be shared.
     */
    private fun shared(download: File): File {
        val folder = File(cacheDir, "updates")
        folder.deleteRecursively()
        folder.mkdirs()
        val apk = File(folder, "Bob.apk")
        if (!download.renameTo(apk)) {
            download.copyTo(apk, overwrite = true)
            download.delete()
        }
        return apk
    }
}
