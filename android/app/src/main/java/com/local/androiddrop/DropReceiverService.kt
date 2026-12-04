package com.local.androiddrop

import android.app.*
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.os.Environment
import android.os.IBinder
import android.os.SystemClock
import android.provider.MediaStore
import androidx.core.app.NotificationCompat
import androidx.core.content.FileProvider
import java.io.*
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.util.zip.ZipInputStream
import kotlin.concurrent.thread

class DropReceiverService : Service() {
companion object {
        @Volatile var ownServiceName: String = ""
        var onLogReceived: ((String) -> Unit)? = null
        var isServiceRunning = false
    }

    private var serverSocket: ServerSocket? = null
    private var nsdManager: NsdManager? = null
    private var registrationListener: NsdManager.RegistrationListener? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val myId = Build.MODEL.replace(" ", "_")

        startForeground(1, createNotification("Siap terima via Wi-Fi (@$myId)"))
        if (!isServiceRunning) {
            isServiceRunning = true
            startHttpServer()
            registerNsdService(8765, myId)
        }
        return START_STICKY
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        scheduleRestart()
        super.onTaskRemoved(rootIntent)
    }

    private fun scheduleRestart() {
        val restartIntent = Intent(this, RestartReceiver::class.java).apply {
            action = "com.local.androiddrop.RESTART"
        }
        val pendingIntent = PendingIntent.getBroadcast(
            this, 1, restartIntent,
            PendingIntent.FLAG_ONE_SHOT or PendingIntent.FLAG_IMMUTABLE
        )
        val alarmManager = getSystemService(Context.ALARM_SERVICE) as AlarmManager
        alarmManager.set(
            AlarmManager.ELAPSED_REALTIME_WAKEUP,
            SystemClock.elapsedRealtime() + 1000,
            pendingIntent
        )
    }

    private fun startHttpServer() {
        thread(isDaemon = true) {
            try {
                serverSocket = ServerSocket(8765)
                while (isServiceRunning) {
                    val client = serverSocket?.accept() ?: break
                    thread(isDaemon = true) { handleClient(client) }
                }
            } catch (_: Exception) { }
        }
    }

    private fun handleClient(socket: Socket) {
        socket.use { s ->
            val input = BufferedInputStream(s.getInputStream())
            val output = BufferedOutputStream(s.getOutputStream())

            val requestLine = readLine(input) ?: return
            val headers = mutableMapOf<String, String>()
            while (true) {
                val line = readLine(input) ?: break
                if (line.isEmpty()) break
                val idx = line.indexOf(':')
                if (idx > 0) {
                    headers[line.substring(0, idx).trim().lowercase()] =
                        line.substring(idx + 1).trim()
                }
            }

            if (requestLine.startsWith("GET")) {
                val resp = "HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\nSnarlDrop Ready"
                output.write(resp.toByteArray())
                output.flush()
                return
            }

            if (requestLine.startsWith("POST")) {
                val contentLength = headers["content-length"]?.toLongOrNull() ?: 0L
                val isAppUpdate = headers["x-app-update"] == "1"
                val isFolderZip = headers["x-is-folder-zip"] == "1"
                val senderName = headers["x-sender"]?.let { URLDecoder.decode(it, "UTF-8") } ?: "Wi-Fi Lokal"
                val rawPath = headers["x-relpath"] ?: headers["x-filename"] ?: "file_${System.currentTimeMillis()}"
                val decodedPath = URLDecoder.decode(rawPath, "UTF-8").trimStart('/')

                if (isAppUpdate) {
                    val updateApk = File(cacheDir, "SnarlDrop_update.apk")
                    FileOutputStream(updateApk).use { out ->
                        copyExactBytes(input, out, contentLength)
                    }
                    showUpdateNotification(updateApk)
                    onLogReceived?.invoke("Pembaruan SnarlDrop siap diinstal! ✨")
                } else if (isFolderZip) {
                    val tempZip = File(cacheDir, "drop_${System.currentTimeMillis()}.zip")
                    try {
                        FileOutputStream(tempZip).use { out ->
                            copyExactBytes(input, out, contentLength)
                        }
                        val count = extractZipToDownloads(tempZip)
                        val folderLabel = decodedPath.removeSuffix(".zip")
                        updateNotification("Folder dari $senderName: $folderLabel ($count file)")
                        onLogReceived?.invoke("[Wi-Fi] Folder '$folderLabel' ($count file) dari $senderName")
                    } finally {
                        tempZip.delete()
                    }
                } else {
                    saveStreamToDownloads(decodedPath, input, contentLength)
                    updateNotification("Diterima dari $senderName: $decodedPath")
                    onLogReceived?.invoke("[Wi-Fi] File '$decodedPath' dari $senderName")
                }

                val resp = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK"
                output.write(resp.toByteArray())
                output.flush()
            }
        }
    }

    private fun extractZipToDownloads(zipFile: File): Int {
        var extractedCount = 0
        ZipInputStream(BufferedInputStream(FileInputStream(zipFile))).use { zis ->
            var entry = zis.nextEntry
            while (entry != null) {
                if (!entry.isDirectory) {
                    saveStreamToDownloads(entry.name, zis, -1L)
                    extractedCount++
                }
                zis.closeEntry()
                entry = zis.nextEntry
            }
        }
        return extractedCount
    }

    private fun showUpdateNotification(apkFile: File) {
        val updateChannelId = "android_drop_updates"
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(updateChannelId, "Pembaruan SnarlDrop ✨", NotificationManager.IMPORTANCE_HIGH)
            nm.createNotificationChannel(channel)
        }
        val apkUri = FileProvider.getUriForFile(this, "com.local.androiddrop.fileprovider", apkFile)
        val installIntent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(apkUri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        val pendingIntent = PendingIntent.getActivity(this, 2, installIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notif = NotificationCompat.Builder(this, updateChannelId)
            .setContentTitle("Pembaruan SnarlDrop ✨ Tersedia")
            .setContentText("Ketuk di sini untuk menginstal versi Wi-Fi Only.")
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .build()
        nm.notify(2, notif)
    }

    private fun saveStreamToDownloads(relPath: String, input: InputStream, length: Long) {
        val cleanPath = relPath.replace("\\", "/")
        val lastSlash = cleanPath.lastIndexOf('/')
        val subFolder = if (lastSlash > 0) cleanPath.substring(0, lastSlash) else ""
        val fileName = if (lastSlash >= 0) cleanPath.substring(lastSlash + 1) else cleanPath

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val targetDir = if (subFolder.isNotEmpty()) {
                "${Environment.DIRECTORY_DOWNLOADS}/SnarlDrop/$subFolder"
            } else {
                "${Environment.DIRECTORY_DOWNLOADS}/SnarlDrop"
            }
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                put(MediaStore.Downloads.RELATIVE_PATH, targetDir)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return
            contentResolver.openOutputStream(uri)?.use { out ->
                if (length >= 0) copyExactBytes(input, out, length)
                else copyUntilEof(input, out)
            }
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            contentResolver.update(uri, values, null, null)
        } else {
            val baseDir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "SnarlDrop")
            val destFile = File(baseDir, cleanPath)
            destFile.parentFile?.mkdirs()
            FileOutputStream(destFile).use { out ->
                if (length >= 0) copyExactBytes(input, out, length)
                else copyUntilEof(input, out)
            }
        }
    }

    private fun copyExactBytes(input: InputStream, output: OutputStream, totalBytes: Long) {
        val buffer = ByteArray(65536)
        var remaining = totalBytes
        while (remaining > 0) {
            val toRead = minOf(buffer.size.toLong(), remaining).toInt()
            val read = input.read(buffer, 0, toRead)
            if (read == -1) break
            output.write(buffer, 0, read)
            remaining -= read
        }
        output.flush()
    }

    private fun copyUntilEof(input: InputStream, output: OutputStream) {
        val buffer = ByteArray(65536)
        while (true) {
            val read = input.read(buffer)
            if (read == -1) break
            output.write(buffer, 0, read)
        }
        output.flush()
    }

    private fun readLine(input: InputStream): String? {
        val sb = StringBuilder()
        while (true) {
            val b = input.read()
            if (b == -1) return if (sb.isEmpty()) null else sb.toString()
            if (b == '\n'.code) break
            if (b != '\r'.code) sb.append(b.toChar())
        }
        return sb.toString()
    }

    private fun registerNsdService(port: Int, myId: String) {
        val serviceInfo = NsdServiceInfo().apply {
            serviceName = "SnarlDrop_$myId"
            serviceType = "_androiddrop._tcp"
            setPort(port)
        }
        nsdManager = getSystemService(Context.NSD_SERVICE) as NsdManager
        registrationListener = object : NsdManager.RegistrationListener {
            override fun onServiceRegistered(info: NsdServiceInfo) {
                ownServiceName = info.serviceName}
            override fun onRegistrationFailed(info: NsdServiceInfo, errorCode: Int) {}
            override fun onServiceUnregistered(info: NsdServiceInfo) {}
            override fun onUnregistrationFailed(info: NsdServiceInfo, errorCode: Int) {}
        }
        nsdManager?.registerService(serviceInfo, NsdManager.PROTOCOL_DNS_SD, registrationListener)
    }

    private fun createNotification(text: String): Notification {
        val channelId = "android_drop_channel"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(channelId, "SnarlDrop Service", NotificationManager.IMPORTANCE_LOW)
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
        return NotificationCompat.Builder(this, channelId)
            .setContentTitle("SnarlDrop Wi-Fi 🐾")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setOngoing(true)
            .build()
    }

    private fun updateNotification(text: String) {
        getSystemService(NotificationManager::class.java).notify(1, createNotification(text))
    }

    override fun onDestroy() {
        isServiceRunning = false
        try { serverSocket?.close() } catch (_: Exception) {}
        registrationListener?.let { try { nsdManager?.unregisterService(it) } catch (_: Exception) {} }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
