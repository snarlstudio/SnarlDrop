import concurrent.futures
import ctypes
from ctypes import wintypes
import http.server
import io
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import urllib.parse
import urllib.request
import zipfile

PORT_IN = 8766
PORT_OUT = 8765
IPC_PORT = 8767
DISCOVER_PORT = 8768
BEACON_PORT = 8769

SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "SnarlDrop")
CONFIG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SnarlDrop")
CACHE_FILE = os.path.join(CONFIG_DIR, "last_target.json")
os.makedirs(SAVE_DIR, exist_ok=True)
os.makedirs(CONFIG_DIR, exist_ok=True)


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_byte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class DropHandler(http.server.BaseHTTPRequestHandler):
    notify_callback = None

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        info = json.dumps({"name": socket.gethostname(), "port": PORT_IN, "os": "Windows"}).encode("utf-8")
        self.wfile.write(info)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            relpath = urllib.parse.unquote(self.headers.get("X-Relpath", "file_masuk"))
            sender = urllib.parse.unquote(self.headers.get("X-Sender", "HP"))
            is_zip = self.headers.get("X-Is-Folder-Zip", "0") == "1"

            safe_rel = relpath.lstrip("/\\").replace("..", "_")
            dest_path = os.path.join(SAVE_DIR, safe_rel)
            os.makedirs(os.path.dirname(dest_path) or SAVE_DIR, exist_ok=True)

            remaining = length
            with open(dest_path, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)

            if is_zip and dest_path.endswith(".zip"):
                with zipfile.ZipFile(dest_path, "r") as zf:
                    zf.extractall(SAVE_DIR)
                os.remove(dest_path)
                display_name = safe_rel[:-4]
            else:
                display_name = safe_rel

            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

            if DropHandler.notify_callback:
                DropHandler.notify_callback("SnarlDrop 🐾 File Masuk", f"Diterima dari {sender}: {display_name}")
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            if DropHandler.notify_callback:
                DropHandler.notify_callback("SnarlDrop 🐾 Gagal Menerima", str(e))


def get_local_ips():
    ips = set()
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    return list(ips)


def save_last_target(host, port):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({"host": host, "port": port}, f)
    except Exception:
        pass


def load_last_target():
    try:
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            host, port = data.get("host"), int(data.get("port", PORT_OUT))
            with socket.create_connection((host, port), timeout=0.25):
                return (host, port)
    except Exception:
        pass
    return None


def scan_android_devices():
    found = {}
    local_ips = get_local_ips()
    checked = set()

    def probe(ip):
        if ip in local_ips:
            return None
        try:
            with socket.create_connection((ip, PORT_OUT), timeout=0.35):
                return ip
        except Exception:
            return None

    candidates = []
    for lip in local_ips:
        prefix = ".".join(lip.split(".")[:3]) + "."
        for i in range(1, 255):
            cand = f"{prefix}{i}"
            if cand not in checked:
                checked.add(cand)
                candidates.append(cand)

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        for ip in ex.map(probe, candidates):
            if ip:
                found[f"HP-WiFi ({ip})"] = (ip, PORT_OUT)
    return found


def send_items(paths, host, port, log_fn=None):
    ok = 0
    sender_name = socket.gethostname()
    for p in paths:
        if not os.path.exists(p):
            continue
        base_name = os.path.basename(p.rstrip("/\\"))
        try:
            if os.path.isdir(p):
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for root, _, files in os.walk(p):
                        for fn in files:
                            full = os.path.join(root, fn)
                            arc = os.path.join(base_name, os.path.relpath(full, p)).replace("\\", "/")
                            zf.write(full, arc)
                payload = buf.getvalue()
                rel = f"{base_name}.zip"
                is_zip = True
            else:
                with open(p, "rb") as f:
                    payload = f.read()
                rel = base_name
                is_zip = False

            req = urllib.request.Request(f"http://{host}:{port}", data=payload, method="POST")
            req.add_header("X-Relpath", urllib.parse.quote(rel))
            req.add_header("X-Sender", urllib.parse.quote(sender_name))
            if is_zip:
                req.add_header("X-Is-Folder-Zip", "1")
            with urllib.request.urlopen(req, timeout=30) as resp:
                if 200 <= resp.status < 300:
                    ok += 1
                    save_last_target(host, port)
                    if log_fn:
                        log_fn(f"✅ Terkirim: {base_name}")
        except Exception as e:
            if log_fn:
                log_fn(f"❌ Gagal kirim {base_name}: {e}")
    return ok


def is_firewall_allowed():
    if os.name != "nt":
        return True
    try:
        res = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=SnarlDrop App TCP"],
            capture_output=True,
            text=True,
            creationflags=0x08000000,
        )
        return "SnarlDrop App TCP" in (res.stdout or "")
    except Exception:
        return False


def ensure_windows_firewall(force=False):
    if os.name != "nt":
        return False
    if not force and is_firewall_allowed():
        return True
    try:
        prog_part = f' program="{sys.executable}"' if getattr(sys, "frozen", False) else ""
        cmd_args = (
            '/c netsh advfirewall firewall delete rule name="SnarlDrop Wi-Fi" >nul 2>&1'
            ' & netsh advfirewall firewall delete rule name="SnarlDrop Wi-Fi v2" >nul 2>&1'
            ' & netsh advfirewall firewall delete rule name="SnarlDrop Discovery" >nul 2>&1'
            ' & netsh advfirewall firewall delete rule name="SnarlDrop App" >nul 2>&1'
            ' & netsh advfirewall firewall delete rule name="SnarlDrop App TCP" >nul 2>&1'
            ' & netsh advfirewall firewall delete rule name="SnarlDrop App UDP" >nul 2>&1'
            f' & netsh advfirewall firewall add rule name="SnarlDrop App TCP" dir=in action=allow{prog_part} protocol=TCP localport=8766 profile=any'
            f' & netsh advfirewall firewall add rule name="SnarlDrop App UDP" dir=in action=allow{prog_part} protocol=UDP localport=8768 profile=any'
        )
        res = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd_args, None, 0)
        return res > 32
    except Exception:
        return False


def install_windows_integration():
    if os.name != "nt":
        return False
    import winreg

    if getattr(sys, "frozen", False):
        exe = sys.executable
        send_cmd = f'"{exe}" --send "%1"'
        bg_cmd = f'"{exe}" --background'
        icon = f'"{exe}",0'
    else:
        script = os.path.abspath(__file__)
        send_cmd = f'"{sys.executable}" "{script}" --send "%1"'
        bg_cmd = f'"{sys.executable}" "{script}" --background'
        icon = f'"{sys.executable}",0'

    for base_key in (r"Software\Classes\*\shell\SnarlDrop", r"Software\Classes\Directory\shell\SnarlDrop"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "Kirim via SnarlDrop 🐾")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key + r"\command") as ck:
            winreg.SetValueEx(ck, "", 0, winreg.REG_SZ, send_cmd)

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as rk:
        winreg.SetValueEx(rk, "SnarlDrop", 0, winreg.REG_SZ, bg_cmd)

    sendto_dir = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "SendTo")
    if os.path.isdir(sendto_dir):
        bat_path = os.path.join(sendto_dir, "Kirim via SnarlDrop.bat")
        with open(bat_path, "w", encoding="utf-8") as f:
            if getattr(sys, "frozen", False):
                f.write(f'@echo off\n"{sys.executable}" --send %*\n')
            else:
                f.write(f'@echo off\n"{sys.executable}" "{os.path.abspath(__file__)}" --send %*\n')
    return True


def send_ipc_command(payload):
    try:
        with socket.create_connection(("127.0.0.1", IPC_PORT), timeout=0.4) as s:
            s.sendall(json.dumps(payload).encode("utf-8"))
            return True
    except Exception:
        return False


def spawn_detached_daemon():
    if os.name != "nt":
        return
    try:
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--background"]
        else:
            cmd = [sys.executable, os.path.abspath(__file__), "--background"]
        subprocess.Popen(cmd, creationflags=0x08000008, close_fds=True)
    except Exception:
        pass


class SnarlDropBackgroundApp:
    def __init__(self, root, start_hidden=False):
        self.root = root
        self.root.title("SnarlDrop Wi-Fi 🐾")
        self.root.geometry("480x490")
        self.root.configure(bg="#FFF0F5")
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        self.devices = {}
        self.pending_paths = []
        self.batch_timer = None
        self.batch_lock = threading.Lock()

        DropHandler.notify_callback = lambda title, msg: self.root.after(0, lambda: self.on_incoming(title, msg))

        header = tk.Frame(root, bg="#FFD6E7", bd=1, relief="solid", padx=14, pady=10)
        header.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(header, text=f"SnarlDrop Wi-Fi 🐾 ({socket.gethostname()})", font=("Segoe UI", 13, "bold"), bg="#FFD6E7", fg="#880E4F").pack(anchor="w")
        ip_text = ", ".join(get_local_ips()) or "Tidak terdeteksi"
        fw_status = "Terbuka ✅" if is_firewall_allowed() else "Belum Diizinkan ⚠️"
        self.ip_lbl = tk.Label(header, text=f"IP Laptop: {ip_text} • Firewall: {fw_status}", font=("Segoe UI", 9, "bold"), bg="#FFD6E7", fg="#AD1457")
        self.ip_lbl.pack(anchor="w")

        card = tk.Frame(root, bg="#FFFFFF", bd=1, relief="solid", padx=16, pady=14)
        card.pack(fill="x", padx=12, pady=6)

        tk.Label(card, text="Perangkat Tujuan di Wi-Fi:", font=("Segoe UI", 10, "bold"), bg="#FFFFFF", fg="#880E4F").pack(anchor="w")
        row = tk.Frame(card, bg="#FFFFFF")
        row.pack(fill="x", pady=(6, 4))
        self.target_var = tk.StringVar()
        self.combo = ttk.Combobox(row, textvariable=self.target_var, state="readonly", font=("Segoe UI", 10))
        self.combo.pack(side="left", fill="x", expand=True)
        self.combo.bind("<<ComboboxSelected>>", self.on_target_selected)
        tk.Button(row, text="🔄", command=self.refresh_devices, bg="#FCE4EC", fg="#880E4F", relief="flat", padx=10).pack(side="left", padx=(6, 0))

        self.status_lbl = tk.Label(card, text="📡 Menyiarkan laptop ini ke HP di Wi-Fi...", font=("Segoe UI", 9), bg="#FFFFFF", fg="#AD1457")
        self.status_lbl.pack(anchor="w", pady=(2, 10))

        send_row = tk.Frame(card, bg="#FFFFFF")
        send_row.pack(fill="x", pady=(0, 8))
        tk.Button(send_row, text="📄 Kirim File", command=self.pick_files, bg="#D81B60", fg="white", font=("Segoe UI", 9, "bold"), relief="flat", pady=6).pack(side="left", fill="x", expand=True, padx=(0, 4))
        tk.Button(send_row, text="📁 Kirim Folder", command=self.pick_folder, bg="#F8BBD0", fg="#880E4F", font=("Segoe UI", 9, "bold"), relief="flat", pady=6).pack(side="left", fill="x", expand=True, padx=(4, 0))

        util_row = tk.Frame(card, bg="#FFFFFF")
        util_row.pack(fill="x")
        tk.Button(util_row, text="📂 Hasil Kiriman", command=self.open_save_dir, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=(0, 4))
        tk.Button(util_row, text="🛡️ Izinkan Firewall", command=self.click_firewall, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=4)
        tk.Button(util_row, text="🔽 Sembunyikan ke Tray", command=self.hide_window, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=(4, 0))

        tk.Label(root, text="Catatan Aktivitas:", font=("Segoe UI", 9, "bold"), bg="#FFF0F5", fg="#880E4F").pack(anchor="w", padx=14, pady=(6, 2))
        self.log_box = tk.Text(root, height=6, bg="#FCE4EC", fg="#4A154B", font=("Segoe UI", 9), relief="flat", padx=10, pady=8)
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.log(f"Siaran aktif untuk HP. File masuk disimpan ke: {SAVE_DIR}")

        self.setup_tray_icon()
        self.start_receiver()
        self.start_udp_responder()
        self.start_udp_beacon()
        self.start_ipc_server()
        self.start_background_scanner()

        if start_hidden:
            self.root.withdraw()
            self.show_balloon(
                "SnarlDrop Wi-Fi Aktif 🐾",
                "Berjalan di latar belakang. Klik kanan file/folder di File Explorer → 'Kirim via SnarlDrop 🐾'.",
            )
        else:
            self.show_window()

    def click_firewall(self):
        if ensure_windows_firewall(force=True):
            self.log("🛡️ Permintaan izin Windows Firewall khusus SnarlDrop dibuka. Klik 'Yes' pada jendela Administrator.")
            self.root.after(2500, self.update_ip_header)

    def update_ip_header(self):
        ip_text = ", ".join(get_local_ips()) or "Tidak terdeteksi"
        fw_status = "Terbuka ✅" if is_firewall_allowed() else "Belum Diizinkan ⚠️"
        self.ip_lbl.config(text=f"IP Laptop: {ip_text} • Firewall: {fw_status}")

    def start_udp_beacon(self):
        def beacon_loop():
            msg = f"SNARLDROP_PC|{socket.gethostname()}|{PORT_IN}".encode("utf-8")
            while True:
                for lip in get_local_ips():
                    parts = lip.split(".")
                    if len(parts) != 4:
                        continue
                    bcast = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
                    try:
                        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        sock.bind((lip, 0))
                        sock.sendto(msg, (bcast, BEACON_PORT))
                        sock.sendto(msg, ("255.255.255.255", BEACON_PORT))
                        sock.close()
                    except Exception:
                        pass
                time.sleep(2.5)
        threading.Thread(target=beacon_loop, daemon=True).start()

    def _add_discovered_hp(self, ip):
        label = f"HP-WiFi ({ip})"
        if label not in self.devices:
            merged = dict(self.devices)
            merged[label] = (ip, PORT_OUT)
            self.update_combo(merged)

    def start_udp_responder(self):
        def udp_loop():
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", DISCOVER_PORT))
                while True:
                    data, addr = sock.recvfrom(1024)
                    if b"SNARLDROP_DISCOVER" in data:
                        reply = f"SNARLDROP_HERE|{socket.gethostname()}|{PORT_IN}".encode("utf-8")
                        sock.sendto(reply, addr)
                        hp_ip = addr[0]
                        if hp_ip not in get_local_ips():
                            self.root.after(0, lambda ip=hp_ip: self._add_discovered_hp(ip))
            except Exception:
                pass
        threading.Thread(target=udp_loop, daemon=True).start()

    def setup_tray_icon(self):
        if os.name != "nt":
            return
        self.WM_TRAYICON = 0x8001
        self.tray_id = 1
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32

        self.root.update_idletasks()
        self.hwnd = user32.GetAncestor(self.root.winfo_id(), 2)
        self.hicon = user32.LoadIconW(None, 32512)

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = self.tray_id
        nid.uFlags = 0x01 | 0x02 | 0x04
        nid.uCallbackMessage = self.WM_TRAYICON
        nid.hIcon = self.hicon
        nid.szTip = "SnarlDrop Wi-Fi 🐾 (Klik 2x untuk buka)"
        shell32.Shell_NotifyIconW(0x00, ctypes.byref(nid))

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, WNDPROC]
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.CallWindowProcW.argtypes = [ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        user32.CallWindowProcW.restype = ctypes.c_ssize_t

        old_proc = [0]

        def py_wndproc(h, msg, wparam, lparam):
            if msg == self.WM_TRAYICON:
                if lparam == 0x0203:
                    self.root.after(0, self.show_window)
                elif lparam == 0x0205:
                    self.root.after(0, self.show_tray_menu)
                return 0
            return user32.CallWindowProcW(old_proc[0], h, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(py_wndproc)
        old_proc[0] = user32.SetWindowLongPtrW(self.hwnd, -4, self._wndproc_ref)

    def show_balloon(self, title, message):
        if os.name != "nt" or not hasattr(self, "hwnd"):
            return
        try:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.hwnd
            nid.uID = self.tray_id
            nid.uFlags = 0x10
            nid.szInfoTitle = title[:63]
            nid.szInfo = message[:255]
            nid.dwInfoFlags = 0x01
            ctypes.windll.shell32.Shell_NotifyIconW(0x01, ctypes.byref(nid))
        except Exception:
            pass

    def show_tray_menu(self):
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="🪟 Buka Jendela SnarlDrop", command=self.show_window)
        menu.add_command(label="📂 Buka Folder Hasil Kiriman", command=self.open_save_dir)
        menu.add_separator()
        menu.add_command(label="❌ Matikan SnarlDrop", command=self.quit_app)
        try:
            x, y = self.root.winfo_pointerxy()
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.update_ip_header()
        self.refresh_devices()

    def hide_window(self):
        self.root.withdraw()

    def quit_app(self):
        if os.name == "nt" and hasattr(self, "hwnd"):
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.hwnd
            nid.uID = self.tray_id
            ctypes.windll.shell32.Shell_NotifyIconW(0x02, ctypes.byref(nid))
        self.root.destroy()
        os._exit(0)

    def on_incoming(self, title, msg):
        self.log(f"📥 {msg}")
        self.show_balloon(title, msg)

    def log(self, msg):
        self.log_box.insert("1.0", f"• {msg}\n")

    def open_save_dir(self):
        if os.name == "nt":
            os.startfile(SAVE_DIR)
        else:
            subprocess.Popen(["xdg-open", SAVE_DIR])

    def start_receiver(self):
        def serve():
            try:
                srv = ThreadingHTTPServer(("0.0.0.0", PORT_IN), DropHandler)
                srv.serve_forever()
            except Exception as e:
                self.root.after(0, lambda: self.log(f"⚠️ Port {PORT_IN} sibuk: {e}"))
        threading.Thread(target=serve, daemon=True).start()

    def start_ipc_server(self):
        def ipc_loop():
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", IPC_PORT))
            srv.listen(16)
            while True:
                conn, _ = srv.accept()
                try:
                    data = conn.recv(65536).decode("utf-8")
                    msg = json.loads(data)
                    if msg.get("action") == "show_gui":
                        self.root.after(0, self.show_window)
                    elif msg.get("action") == "send":
                        paths = [p for p in msg.get("paths", []) if os.path.exists(p)]
                        if paths:
                            self.enqueue_explorer_send(paths)
                except Exception:
                    pass
                finally:
                    conn.close()
        threading.Thread(target=ipc_loop, daemon=True).start()

    def enqueue_explorer_send(self, paths):
        with self.batch_lock:
            self.pending_paths.extend(paths)
            if self.batch_timer:
                self.batch_timer.cancel()
            self.batch_timer = threading.Timer(0.25, self.flush_explorer_send)
            self.batch_timer.start()

    def flush_explorer_send(self):
        with self.batch_lock:
            batch = list(dict.fromkeys(self.pending_paths))
            self.pending_paths.clear()
        if not batch:
            return

        target = self.get_target() or load_last_target()
        if not target:
            found = scan_android_devices()
            if found:
                self.root.after(0, lambda: self.update_combo(found))
                target = next(iter(found.values()))

        if not target:
            self.root.after(0, lambda: self.show_balloon("SnarlDrop 🐾 HP Tidak Ditemukan", "Pastikan aplikasi SnarlDrop di HP aktif di Wi-Fi yang sama."))
            return

        sent = send_items(batch, target[0], target[1], lambda m: self.root.after(0, lambda: self.log(m)))
        if sent:
            self.root.after(0, lambda: self.show_balloon("SnarlDrop 🐾 Terkirim", f"{sent} item berhasil dikirim ke {target[0]}"))
        else:
            self.root.after(0, lambda: self.show_balloon("SnarlDrop 🐾 Gagal", "Gagal mengirim file ke HP."))

    def start_background_scanner(self):
        def loop():
            while True:
                found = scan_android_devices()
                self.root.after(0, lambda f=found: self.update_combo(f))
                time.sleep(12)
        threading.Thread(target=loop, daemon=True).start()

    def refresh_devices(self):
        def worker():
            found = scan_android_devices()
            self.root.after(0, lambda: self.update_combo(found))
        threading.Thread(target=worker, daemon=True).start()

    def update_combo(self, found):
        self.devices = found
        labels = list(found.keys())
        self.combo["values"] = labels
        if labels:
            if self.target_var.get() not in labels:
                self.combo.current(0)
            t = self.get_target()
            if t:
                save_last_target(t[0], t[1])
            self.status_lbl.config(text=f"✅ {len(labels)} HP terdeteksi & siap dikirimi file")
        else:
            self.target_var.set("")
            self.status_lbl.config(text="📡 Menyiarkan laptop ini ke HP di Wi-Fi...")

    def on_target_selected(self, _event=None):
        t = self.get_target()
        if t:
            save_last_target(t[0], t[1])

    def get_target(self):
        return self.devices.get(self.target_var.get())

    def pick_files(self):
        t = self.get_target()
        if not t:
            self.log("⚠️ Pilih HP tujuan dulu (klik 🔄).")
            return
        files = filedialog.askopenfilenames(title="Pilih File")
        if files:
            threading.Thread(target=send_items, args=(list(files), t[0], t[1], lambda m: self.root.after(0, lambda: self.log(m))), daemon=True).start()

    def pick_folder(self):
        t = self.get_target()
        if not t:
            self.log("⚠️ Pilih HP tujuan dulu (klik 🔄).")
            return
        folder = filedialog.askdirectory(title="Pilih Folder")
        if folder:
            threading.Thread(target=send_items, args=([folder], t[0], t[1], lambda m: self.root.after(0, lambda: self.log(m))), daemon=True).start()


if __name__ == "__main__":
    args = sys.argv[1:]

    if "--send" in args:
        idx = args.index("--send")
        paths = [p for p in args[idx + 1 :] if os.path.exists(p)]
        if paths:
            if not send_ipc_command({"action": "send", "paths": paths}):
                target = load_last_target()
                if not target:
                    devs = scan_android_devices()
                    if devs:
                        target = next(iter(devs.values()))
                if target:
                    send_items(paths, target[0], target[1])
                spawn_detached_daemon()
        sys.exit(0)

    if "--background" in args:
        if send_ipc_command({"action": "ping"}):
            sys.exit(0)
        try:
            install_windows_integration()
            ensure_windows_firewall()
        except Exception:
            pass
        root = tk.Tk()
        app = SnarlDropBackgroundApp(root, start_hidden=True)
        root.mainloop()
        sys.exit(0)

    if send_ipc_command({"action": "show_gui"}):
        sys.exit(0)

    try:
        install_windows_integration()
        ensure_windows_firewall()
    except Exception:
        pass

    root = tk.Tk()
    app = SnarlDropBackgroundApp(root, start_hidden=False)
    root.mainloop()
