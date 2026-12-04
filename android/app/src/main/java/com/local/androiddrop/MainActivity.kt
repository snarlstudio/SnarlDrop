package com.local.androiddrop

import android.net.wifi.WifiManager

import java.util.concurrent.Executors

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.os.Bundle
import java.net.InetAddress
import java.net.DatagramSocket
import java.net.DatagramPacket
import java.util.Locale
import java.util.Date
import java.text.SimpleDateFormat
import androidx.core.content.FileProvider
import android.widget.Toast
import android.webkit.MimeTypeMap
import android.os.Environment
import android.app.AlertDialog
import java.io.FileOutputStream
import java.io.File
import android.provider.OpenableColumns
import android.view.View
import android.widget.*
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.documentfile.provider.DocumentFile
import java.io.*
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.ConcurrentHashMap
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {

    private lateinit var statusText: TextView
    private lateinit var logText: TextView
    private lateinit var targetSpinner: Spinner
    private lateinit var deviceBadge: TextView

    private var nsdManager: NsdManager? = null
    private var discoveryListener: NsdManager.DiscoveryListener? = null
    private val discoveredDevices = ConcurrentHashMap<String, Pair<String, Int>>()
    private val targetLabels = mutableListOf<String>()
    private val targetKeys = mutableListOf<String>()
    private lateinit var spinnerAdapter: ArrayAdapter<String>

    private val pickFilesLauncher = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (!uris.isNullOrEmpty()) sendSelectedFiles(uris)
    }

    private val pickFolderLauncher = registerForActivityResult(ActivityResultContracts.OpenDocumentTree()) { treeUri ->
        if (treeUri != null) sendSelectedFolder(treeUri)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestRuntimePermissions()

        val rootScroll = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#FFF0F5"))
            isFillViewport = true
        }

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(44, 52, 44, 52)
        }

        val headerCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(40, 36, 40, 36)
            background = createGlassDrawable("#FFD6E7", "#FF85B3", 48f)
        }

        val title = TextView(this).apply {
            text = "SnarlDrop Wi-Fi 🐾"
            textSize = 24f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#880E4F"))
        }

        val subtitle = TextView(this).apply {
            text = "Transfer File & Folder Instan via Wi-Fi Lokal"
            textSize = 13f
            setTextColor(Color.parseColor("#AD1457"))
            setPadding(0, 6, 0, 14)
        }

        statusText = TextView(this).apply {
            text = if (DropReceiverService.isServiceRunning) "💖 Penerima Aktif" else "⚪ Penerima Nonaktif"
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#C2185B"))
        }

        headerCard.addView(title)
        headerCard.addView(subtitle)
        headerCard.addView(statusText)
        container.addView(headerCard)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, 28, 0, 20)
        }

        val btnStart = Button(this).apply {
            text = "✨ Aktifkan"
            setTextColor(Color.WHITE)
            background = createGlassDrawable("#EC407A", "#F48FB1", 36f)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = 14 }
            setOnClickListener { startDropService() }
        }

        val btnStop = Button(this).apply {
            text = "Matikan"
            setTextColor(Color.parseColor("#880E4F"))
            background = createGlassDrawable("#FCE4EC", "#F8BBD0", 36f)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { marginStart = 14 }
            setOnClickListener { stopDropService() }
        }

        btnRow.addView(btnStart)
        btnRow.addView(btnStop)
        container.addView(btnRow)

        val sendCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(36, 32, 36, 32)
            background = createGlassDrawable("#FFFFFF", "#F8BBD0", 44f)
        }

        val targetLabel = TextView(this).apply {
            text = "Pilih Perangkat Tujuan di Wi-Fi:"
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#880E4F"))
            setPadding(0, 0, 0, 12)
        }

        targetSpinner = Spinner(this).apply {
            background = createGlassDrawable("#FFF5F8", "#F48FB1", 28f)
            setPadding(24, 18, 24, 18)
        }

        spinnerAdapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, targetLabels)
        targetSpinner.adapter = spinnerAdapter

        deviceBadge = TextView(this).apply {
            text = "🔍 Mencari perangkat SnarlDrop di Wi-Fi..."
            textSize = 12f
            setTextColor(Color.parseColor("#AD1457"))
            setPadding(0, 12, 0, 24)
        }

        val btnSendFiles = Button(this).apply {
            text = "📄 Kirim File"
            setTextColor(Color.WHITE)
            textSize = 15f
            background = createGlassDrawable("#D81B60", "#F06292", 36f)
            setOnClickListener { pickFilesLauncher.launch(arrayOf("*/*")) }
        }

        val spacer = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 18)
        }

        val btnSendFolder = Button(this).apply {
            text = "📁 Kirim Satu Folder"
            setTextColor(Color.parseColor("#880E4F"))
            textSize = 15f
            background = createGlassDrawable("#F8BBD0", "#F48FB1", 36f)
            setOnClickListener { pickFolderLauncher.launch(null) }
        }

        sendCard.addView(targetLabel)
        sendCard.addView(targetSpinner)
        sendCard.addView(deviceBadge)
        sendCard.addView(btnSendFiles)
        sendCard.addView(spacer)
        sendCard.addView(btnSendFolder)
        val btnReceived = Button(this).apply {
            text = "📂 File Masuk (SnarlDrop)"
            setOnClickListener { showReceivedFilesDialog() }
        }
        sendCard.addView(btnReceived)
        val btnRescan = Button(this).apply {
            text = "🔄 PINDAI ULANG LAPTOP"
            setOnClickListener {
                Toast.makeText(this@MainActivity, "🔍 Memindai laptop di Wi-Fi...", Toast.LENGTH_SHORT).show()
                scanSubnetForLaptop()
            }
        }
        sendCard.addView(btnRescan)
        container.addView(sendCard)

        val logHeader = TextView(this).apply {
            text = "Catatan Aktivitas:"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#880E4F"))
            setPadding(8, 28, 8, 10)
        }

        logText = TextView(this).apply {
            text = "Siap digunakan. Pastikan HP & Laptop di Wi-Fi yang sama."
            textSize = 12f
            setTextColor(Color.parseColor("#4A154B"))
            setPadding(32, 28, 32, 28)
            background = createGlassDrawable("#FCE4EC", "#F8BBD0", 36f)
        }

        container.addView(logHeader)
        container.addView(logText)
        rootScroll.addView(container)
        setContentView(rootScroll)

        DropReceiverService.onLogReceived = { msg -> runOnUiThread { appendLog(msg) } }

        refreshTargetList()
        startDropService()
        startDiscovery()
    }

    private fun startDropService() {
        val svc = Intent(this, DropReceiverService::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) startForegroundService(svc)
        else startService(svc)
        statusText.text = "💖 Penerima Aktif (Siap Terima di Wi-Fi)"
    }

    private fun stopDropService() {
        stopService(Intent(this, DropReceiverService::class.java))
        statusText.text = "⚪ Penerima Nonaktif"
        appendLog("Penerima dimatikan.")
    }

    private fun refreshTargetList() {
        val prevKey = targetKeys.getOrNull(targetSpinner.selectedItemPosition)
        targetLabels.clear()
        targetKeys.clear()

        for ((name, info) in discoveredDevices) {
            val cleanName = name.removePrefix("SnarlDrop_")
            targetLabels.add("⚡ $cleanName (${info.first})")
            targetKeys.add(name)
        }

        if (targetLabels.isEmpty()) {
            targetLabels.add("Belum ada perangkat terdeteksi di Wi-Fi")
            targetKeys.add("")
            deviceBadge.text = "🔍 Mencari perangkat di Wi-Fi yang sama..."
        } else {
            deviceBadge.text = "✅ ${targetLabels.size} perangkat siap menerima via Wi-Fi"
        }

        spinnerAdapter.notifyDataSetChanged()
        if (prevKey != null) {
            val idx = targetKeys.indexOf(prevKey)
            if (idx >= 0) targetSpinner.setSelection(idx)
        }
    }

    private fun startDiscovery() {
        nsdManager = getSystemService(Context.NSD_SERVICE) as NsdManager
        discoveryListener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) {}
            override fun onServiceFound(service: NsdServiceInfo) {
                if (service.serviceType.contains("_androiddrop")) {
                    nsdManager?.resolveService(service, object : NsdManager.ResolveListener {
                        override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {}
                        override fun onServiceResolved(info: NsdServiceInfo) {
                val resolvedHost = info?.host?.hostAddress?.substringBefore("%") ?: return
                val resolvedName = info?.serviceName ?: ""
                if (resolvedName.isNotEmpty() && resolvedName == DropReceiverService.ownServiceName) return
                if (info?.port == 8765 || isSelfHost(resolvedHost)) return
                            val host = info.host?.hostAddress ?: return
                            discoveredDevices[info.serviceName] = Pair(host, info.port)
                            runOnUiThread { refreshTargetList() }
                        }
                    })
                }
            }
            override fun onServiceLost(service: NsdServiceInfo) {
                discoveredDevices.remove(service.serviceName)
                runOnUiThread { refreshTargetList() }
            }
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        try {
            nsdManager?.discoverServices("_androiddrop._tcp", NsdManager.PROTOCOL_DNS_SD, discoveryListener)
        } catch (_: Exception) {}
        scanSubnetForLaptop()
    }

    @Volatile private var beaconSocket: DatagramSocket? = null
    @Volatile private var multicastLock: WifiManager.MulticastLock? = null
    @Volatile private var autoScanStarted: Boolean = false

    private fun acquireMulticastLock() {
        try {
            if (multicastLock == null) {
                val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
                multicastLock = wm?.createMulticastLock("SnarlDropLock")?.apply {
                    setReferenceCounted(false)
                }
            }
            if (multicastLock?.isHeld == false) {
                multicastLock?.acquire()
            }
        } catch (_: Exception) {}
    }

    private fun startPcBeaconListener() {
        acquireMulticastLock()
        if (beaconSocket != null && beaconSocket?.isClosed == false) return
        thread(isDaemon = true) {
            try {
                val sock = DatagramSocket(null).apply {
                    reuseAddress = true
                    broadcast = true
                    bind(InetSocketAddress(8769))
                }
                beaconSocket = sock
                val buf = ByteArray(512)
                while (!sock.isClosed) {
                    val pkt = DatagramPacket(buf, buf.size)
                    sock.receive(pkt)
                    val msg = String(pkt.data, 0, pkt.length, Charsets.UTF_8).trim()
                    val senderIp = pkt.address?.hostAddress?.substringBefore("%") ?: continue
                    if (msg.startsWith("SNARLDROP_PC|") && !isSelfHost(senderIp)) {
                        val parts = msg.split("|")
                        val pcName = parts.getOrNull(1)?.ifBlank { "Laptop-WiFi" } ?: "Laptop-WiFi"
                        val pcPort = parts.getOrNull(2)?.toIntOrNull() ?: 8766
                        registerDiscoveredLaptop(pcName, senderIp, pcPort)
                    }
                }
            } catch (_: Exception) {
                beaconSocket = null
            }
        }
    }

    private fun probeLaptopHttp(ip: String, port: Int = 8766): String? {
        return try {
            Socket().use { s ->
                s.connect(InetSocketAddress(ip, port), 900)
            }
            try {
                val conn = (URL("http://$ip:$port/info").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 900
                    readTimeout = 900
                }
                if (conn.responseCode == 200) {
                    val body = conn.inputStream.bufferedReader().readText()
                    val name = org.json.JSONObject(body).optString("name", "").trim()
                    if (name.isNotEmpty()) name else "Laptop-WiFi"
                } else {
                    "Laptop-WiFi"
                }
            } catch (_: Exception) {
                "Laptop-WiFi"
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun registerDiscoveredLaptop(name: String, ip: String, port: Int = 8766) {
        if (isSelfHost(ip) || port == 8765) return
        val label = "💻 $name ($ip)"
        discoveredDevices.keys.filter { it.endsWith("($ip)") && it != label }.forEach { discoveredDevices.remove(it) }
        discoveredDevices[label] = Pair(ip, port)
        runOnUiThread { refreshTargetList() }
    }

    private fun runSingleDiscoveryPass() {
        acquireMulticastLock()
        startPcBeaconListener()

        thread(isDaemon = true) {
            try {
                DatagramSocket().use { sock ->
                    sock.broadcast = true
                    sock.soTimeout = 1500
                    val msg = "SNARLDROP_DISCOVER".toByteArray(Charsets.UTF_8)
                    val targets = mutableSetOf<InetAddress>()
                    targets.add(InetAddress.getByName("255.255.255.255"))
                    val ifaces = NetworkInterface.getNetworkInterfaces()
                    if (ifaces != null) {
                        for (iface in ifaces) {
                            for (ia in iface.interfaceAddresses) {
                                ia.broadcast?.let { targets.add(it) }
                            }
                        }
                    }
                    repeat(2) {
                        for (bcast in targets) {
                            try {
                                sock.send(DatagramPacket(msg, msg.size, bcast, 8768))
                            } catch (_: Exception) {}
                        }
                        Thread.sleep(150)
                    }
                    val buf = ByteArray(512)
                    val deadline = System.currentTimeMillis() + 1800
                    while (System.currentTimeMillis() < deadline) {
                        try {
                            val pkt = DatagramPacket(buf, buf.size)
                            sock.receive(pkt)
                            val text = String(pkt.data, 0, pkt.length, Charsets.UTF_8).trim()
                            val senderIp = pkt.address?.hostAddress?.substringBefore("%") ?: continue
                            if (text.startsWith("SNARLDROP_HERE|") && !isSelfHost(senderIp)) {
                                val parts = text.split("|")
                                val pcName = parts.getOrNull(1)?.ifBlank { "Laptop-WiFi" } ?: "Laptop-WiFi"
                                val pcPort = parts.getOrNull(2)?.toIntOrNull() ?: 8766
                                registerDiscoveredLaptop(pcName, senderIp, pcPort)
                            }
                        } catch (_: Exception) {
                            break
                        }
                    }
                }
            } catch (_: Exception) {}
        }

        thread(isDaemon = true) {
            try {
                val myAddrs = getAllLocalAddresses()
                val prefixes = myAddrs.filter { it.count { c -> c == '.' } == 3 && !it.startsWith("127.") }
                    .map { it.substringBeforeLast(".") + "." }
                    .distinct()
                val pool = Executors.newFixedThreadPool(64)
                for (prefix in prefixes) {
                    for (i in 1..254) {
                        val candidate = "$prefix$i"
                        if (isSelfHost(candidate)) continue
                        pool.execute {
                            val laptopName = probeLaptopHttp(candidate, 8766)
                            if (laptopName != null) {
                                registerDiscoveredLaptop(laptopName, candidate, 8766)
                            }
                        }
                    }
                }
                pool.shutdown()
            } catch (_: Exception) {}
        }
    }

    private fun scanSubnetForLaptop() {
        runSingleDiscoveryPass()
        if (!autoScanStarted) {
            autoScanStarted = true
            thread(isDaemon = true) {
                while (!isFinishing && !isDestroyed) {
                    try {
                        Thread.sleep(5000)
                        if (!isFinishing && !isDestroyed) {
                            runSingleDiscoveryPass()
                        }
                    } catch (_: Exception) {
                        break
                    }
                }
            }
        }
    }

    private fun getSelectedEndpoint(): Pair<String, Int>? {
        val key = targetKeys.getOrNull(targetSpinner.selectedItemPosition) ?: return null
        return discoveredDevices[key]
    }

    private fun sendSelectedFiles(uris: List<Uri>) {
        val endpoint = getSelectedEndpoint()
        if (endpoint == null) {
            appendLog("⚠️ Pilih perangkat tujuan yang aktif di Wi-Fi terlebih dahulu.")
            return
        }
        appendLog("Mengirim ${uris.size} file ke ${endpoint.first}...")
        thread(isDaemon = true) {
            var ok = 0
            for (uri in uris) {
                val fileName = getDisplayName(uri) ?: "file_${System.currentTimeMillis()}"
                val temp = File(cacheDir, "up_${System.currentTimeMillis()}")
                try {
                    contentResolver.openInputStream(uri)?.use { inp ->
                        FileOutputStream(temp).use { out -> inp.copyTo(out) }
                    }
                    if (postFileToPeer(endpoint.first, endpoint.second, temp, fileName, false)) ok++
                } catch (e: Exception) {
                    runOnUiThread { appendLog("Gagal kirim $fileName: ${e.message}") }
                } finally {
                    temp.delete()
                }
            }
            runOnUiThread { appendLog("✅ Selesai: $ok/${uris.size} file terkirim via Wi-Fi!") }
        }
    }

    private fun sendSelectedFolder(treeUri: Uri) {
        val endpoint = getSelectedEndpoint()
        if (endpoint == null) {
            appendLog("⚠️ Pilih perangkat tujuan yang aktif di Wi-Fi terlebih dahulu.")
            return
        }
        val docDir = DocumentFile.fromTreeUri(this, treeUri) ?: return
        val folderName = docDir.name ?: "Folder_SnarlDrop"
        appendLog("Mengemas & mengirim folder '$folderName' ke ${endpoint.first}...")

        thread(isDaemon = true) {
            val zipFile = File(cacheDir, "folder_${System.currentTimeMillis()}.zip")
            try {
                ZipOutputStream(BufferedOutputStream(FileOutputStream(zipFile))).use { zos ->
                    zipDocumentTree(docDir, folderName, zos)
                }
                val sent = postFileToPeer(endpoint.first, endpoint.second, zipFile, "$folderName.zip", true)
                runOnUiThread {
                    if (sent) appendLog("✅ Folder '$folderName' terkirim via Wi-Fi!")
                    else appendLog("❌ Gagal mengirim folder '$folderName'.")
                }
            } catch (e: Exception) {
                runOnUiThread { appendLog("Error folder: ${e.message}") }
            } finally {
                zipFile.delete()
            }
        }
    }

    private fun zipDocumentTree(dir: DocumentFile, basePath: String, zos: ZipOutputStream) {
        for (child in dir.listFiles()) {
            val name = child.name ?: continue
            val entryPath = "$basePath/$name"
            if (child.isDirectory) zipDocumentTree(child, entryPath, zos)
            else if (child.isFile) {
                zos.putNextEntry(ZipEntry(entryPath))
                contentResolver.openInputStream(child.uri)?.use { it.copyTo(zos) }
                zos.closeEntry()
            }
        }
    }

    private fun postFileToPeer(host: String, port: Int, file: File, relPath: String, isFolderZip: Boolean): Boolean {
        val conn = (URL("http://$host:$port").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = 5000
            readTimeout = 60000
            setFixedLengthStreamingMode(file.length())
            setRequestProperty("X-Relpath", URLEncoder.encode(relPath, "UTF-8"))
            setRequestProperty("X-Sender", URLEncoder.encode(Build.MODEL, "UTF-8"))
            if (isFolderZip) setRequestProperty("X-Is-Folder-Zip", "1")
        }
        FileInputStream(file).use { inp -> conn.outputStream.use { out -> inp.copyTo(out); out.flush() } }
        return conn.responseCode in 200..299
    }

    private fun getDisplayName(uri: Uri): String? {
        contentResolver.query(uri, null, null, null, null)?.use { cursor ->
            val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (idx >= 0 && cursor.moveToFirst()) return cursor.getString(idx)
        }
        return uri.lastPathSegment
    }

    private fun appendLog(msg: String) {
        logText.text = "• $msg\n${logText.text}".take(1200)
    }

    private fun createGlassDrawable(fillHex: String, strokeHex: String, radius: Float): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = radius
            setColor(Color.parseColor(fillHex))
            setStroke(3, Color.parseColor(strokeHex))
        }
    }

    private fun requestRuntimePermissions() {
        val perms = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) perms.add(Manifest.permission.POST_NOTIFICATIONS)
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.P) perms.add(Manifest.permission.WRITE_EXTERNAL_STORAGE)
        val missing = perms.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) ActivityCompat.requestPermissions(this, missing.toTypedArray(), 100)
    }


    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent != null) handleIncomingNotificationIntent(intent)
    }

    private fun handleIncomingNotificationIntent(intent: Intent?) {
        val path = intent?.getStringExtra("received_file_path")
        if (!path.isNullOrEmpty()) {
            val f = File(path)
            if (f.exists()) {
                openReceivedFile(f)
                return
            }
        }
        if (intent?.getBooleanExtra("open_received", false) == true) {
            showReceivedFilesDialog()
        }
    }

    private fun getSnarlDropDir(): File {
        val dl = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
        val dir = File(dl, "SnarlDrop")
        if (!dir.exists()) dir.mkdirs()
        return dir
    }

    private fun formatFileSize(bytes: Long): String {
        return when {
            bytes < 1024 -> "$bytes B"
            bytes < 1024 * 1024 -> String.format(Locale.getDefault(), "%.1f KB", bytes / 1024.0)
            bytes < 1024 * 1024 * 1024 -> String.format(Locale.getDefault(), "%.1f MB", bytes / (1024.0 * 1024.0))
            else -> String.format(Locale.getDefault(), "%.2f GB", bytes / (1024.0 * 1024.0 * 1024.0))
        }
    }

    private fun showReceivedFilesDialog(dir: File = getSnarlDropDir()) {
        val files = dir.listFiles()?.sortedByDescending { it.lastModified() } ?: emptyList()
        if (files.isEmpty()) {
            AlertDialog.Builder(this)
                .setTitle("📂 File Masuk (${dir.name})")
                .setMessage("Belum ada file di ${dir.absolutePath}")
                .setPositiveButton("Buka File Manager") { _, _ -> openInSystemFileManager() }
                .setNegativeButton("Tutup", null)
                .show()
            return
        }

        val fmt = SimpleDateFormat("dd/MM HH:mm", Locale.getDefault())
        val labels = files.map { f ->
            val timeStr = fmt.format(Date(f.lastModified()))
            if (f.isDirectory) {
                "📁 ${f.name}  •  $timeStr"
            } else {
                "📄 ${f.name} (${formatFileSize(f.length())})  •  $timeStr"
            }
        }.toTypedArray()

        AlertDialog.Builder(this)
            .setTitle("📂 File Masuk (${files.size} item)")
            .setItems(labels) { _, which ->
                openReceivedFile(files[which])
            }
            .setPositiveButton("Buka File Manager") { _, _ -> openInSystemFileManager() }
            .setNeutralButton("🔄 Muat Ulang") { _, _ -> showReceivedFilesDialog(dir) }
            .setNegativeButton("Tutup", null)
            .show()
    }

    private fun openReceivedFile(file: File) {
        if (file.isDirectory) {
            showReceivedFilesDialog(file)
            return
        }
        try {
            val uri = FileProvider.getUriForFile(this, "com.local.androiddrop.fileprovider", file)
            val ext = file.extension.lowercase(Locale.getDefault())
            val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "*/*"
            val viewIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(Intent.createChooser(viewIntent, "Buka ${file.name}"))
        } catch (e: Exception) {
            Toast.makeText(this, "Tidak ada aplikasi pembuka untuk ${file.name}", Toast.LENGTH_LONG).show()
        }
    }

    private fun openInSystemFileManager() {
        try {
            val intent = Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(intent)
        } catch (_: Exception) {
            Toast.makeText(this, "Lokasi: Download/SnarlDrop", Toast.LENGTH_LONG).show()
        }
    }

    private fun getAllLocalAddresses(): Set<String> {
        val addrs = mutableSetOf("127.0.0.1", "::1", "0.0.0.0", "localhost")
        try {
            val ifaces = NetworkInterface.getNetworkInterfaces() ?: return addrs
            for (iface in ifaces) {
                for (addr in iface.inetAddresses) {
                    addr.hostAddress?.substringBefore("%")?.lowercase()?.let { addrs.add(it) }
                }
            }
        } catch (_: Exception) {}
        return addrs
    }

    private fun isSelfHost(host: String): Boolean {
        val clean = host.substringBefore("%").trim().lowercase()
        return clean.isEmpty() || clean in getAllLocalAddresses()
    }

    override fun onDestroy() {
        discoveryListener?.let { try { nsdManager?.stopServiceDiscovery(it) } catch (_: Exception) {} }
        super.onDestroy()
    }
}
