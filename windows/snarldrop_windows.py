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
SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "SnarlDrop")
CONFIG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SnarlDrop")
CACHE_FILE = os.path.join(CONFIG_DIR, "last_target.json")
os.makedirs(SAVE_DIR, exist_ok=True)
os.makedirs(CONFIG_DIR, exist_ok=True)


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class DropHandler(http.server.BaseHTTPRequestHandler):
    log_callback = None

    def log_message(self, format, *args):
        pass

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

            if DropHandler.log_callback:
                DropHandler.log_callback(f"📥 Diterima dari {sender}: {display_name}")
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            if DropHandler.log_callback:
                DropHandler.log_callback(f"❌ Gagal menerima: {e}")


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


def allow_windows_firewall():
    if os.name != "nt":
        return False
    args = 'advfirewall firewall add rule name="SnarlDrop Wi-Fi" dir=in action=allow protocol=TCP localport=8766 profile=any'
    res = ctypes.windll.shell32.ShellExecuteW(None, "runas", "netsh", args, None, 0)
    return res > 32


def install_explorer_integration():
    if os.name != "nt":
        return False
    import winreg

    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}" "%1"'
        icon = f'"{sys.executable}",0'
    else:
        script = os.path.abspath(__file__)
        cmd = f'"{sys.executable}" "{script}" "%1"'
        icon = f'"{sys.executable}",0'

    # 1. Pasang langsung di menu klik kanan utama File (*) dan Folder (Directory)
    targets = [
        r"Software\Classes\*\shell\SnarlDrop",
        r"Software\Classes\Directory\shell\SnarlDrop",
    ]
    for base_key in targets:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "Kirim via SnarlDrop 🐾")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key + r"\command") as ck:
            winreg.SetValueEx(ck, "", 0, winreg.REG_SZ, cmd)

    # 2. Pasang juga di menu SendTo untuk multi-seleksi cepat
    sendto_dir = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "SendTo")
    if os.path.isdir(sendto_dir):
        bat_path = os.path.join(sendto_dir, "Kirim via SnarlDrop.bat")
        with open(bat_path, "w", encoding="utf-8") as f:
            if getattr(sys, "frozen", False):
                f.write(f'@echo off\n"{sys.executable}" %*\n')
            else:
                f.write(f'@echo off\n"{sys.executable}" "{os.path.abspath(__file__)}" %*\n')
    return True


def enable_native_explorer_drop(tk_root, on_drop_callback):
    if os.name != "nt":
        return None

    WM_DROPFILES = 0x0233
    GWLP_WNDPROC = -4
    GA_ROOT = 2

    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32

    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND

    shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    shell32.DragAcceptFiles.restype = None

    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell32.DragQueryFileW.restype = wintypes.UINT

    shell32.DragFinish.argtypes = [ctypes.c_void_p]
    shell32.DragFinish.restype = None

    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, WNDPROC]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t

    user32.CallWindowProcW.argtypes = [ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.CallWindowProcW.restype = ctypes.c_ssize_t

    tk_root.update_idletasks()
    hwnd = user32.GetAncestor(tk_root.winfo_id(), GA_ROOT)
    shell32.DragAcceptFiles(hwnd, True)

    old_proc = [0]

    def py_wndproc(h, msg, wparam, lparam):
        if msg == WM_DROPFILES:
            hdrop = ctypes.c_void_p(wparam)
            count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
            dropped = []
            for i in range(count):
                length = shell32.DragQueryFileW(hdrop, i, None, 0)
                buf = ctypes.create_unicode_buffer(length + 1)
                shell32.DragQueryFileW(hdrop, i, buf, length + 1)
                if buf.value and os.path.exists(buf.value):
                    dropped.append(buf.value)
            shell32.DragFinish(hdrop)
            if dropped:
                tk_root.after(0, lambda: on_drop_callback(dropped))
            return 0
        return user32.CallWindowProcW(old_proc[0], h, msg, wparam, lparam)

    wndproc_cb = WNDPROC(py_wndproc)
    old_proc[0] = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, wndproc_cb)
    return wndproc_cb


def run_cli_send_with_toast(paths):
    toast = tk.Tk()
    toast.title("SnarlDrop 🐾")
    toast.geometry("360x105+40+40")
    toast.attributes("-topmost", True)
    toast.configure(bg="#FFD6E7")
    lbl = tk.Label(
        toast,
        text=f"⚡ SnarlDrop: Mengirim {len(paths)} item ke HP...",
        font=("Segoe UI", 10, "bold"),
        bg="#FFD6E7",
        fg="#880E4F",
        wraplength=330,
    )
    lbl.pack(expand=True, padx=14, pady=14)

    def worker():
        target = load_last_target()
        if not target:
            devs = scan_android_devices()
            if devs:
                target = next(iter(devs.values()))
        if not target:
            toast.after(0, lambda: lbl.config(text="⚠️ HP SnarlDrop tidak ditemukan di Wi-Fi.\nBuka aplikasi SnarlDrop terlebih dahulu."))
            time.sleep(2.8)
            toast.after(0, toast.destroy)
            return

        sent = send_items(paths, target[0], target[1])
        msg = f"✅ Selesai: {sent}/{len(paths)} item terkirim ke {target[0]}" if sent else "❌ Gagal mengirim ke HP."
        toast.after(0, lambda: lbl.config(text=msg))
        time.sleep(1.8)
        toast.after(0, toast.destroy)

    threading.Thread(target=worker, daemon=True).start()
    toast.mainloop()


class SnarlDropWinApp:
    def __init__(self, root):
        self.root = root
        self.root.title("SnarlDrop Wi-Fi 🐾")
        self.root.geometry("480x500")
        self.root.configure(bg="#FFF0F5")
        self.devices = {}
        self.is_mini = False

        DropHandler.log_callback = lambda m: self.root.after(0, lambda: self.log(m))

        self.header = tk.Frame(root, bg="#FFD6E7", bd=1, relief="solid", padx=14, pady=10)
        self.header.pack(fill="x", padx=12, pady=(12, 6))

        top_bar = tk.Frame(self.header, bg="#FFD6E7")
        top_bar.pack(fill="x")
        tk.Label(top_bar, text="SnarlDrop Wi-Fi 🐾", font=("Segoe UI", 14, "bold"), bg="#FFD6E7", fg="#880E4F").pack(side="left")
        self.mini_btn = tk.Button(
            top_bar,
            text="📌 Bilah Mini",
            command=self.toggle_mini_mode,
            bg="#EC407A",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=8,
            pady=2,
        )
        self.mini_btn.pack(side="right")

        ip_text = ", ".join(get_local_ips()) or "Tidak terdeteksi"
        self.sub_lbl = tk.Label(
            self.header,
            text=f"IP Laptop: {ip_text} • Seret file/folder dari Explorer ke sini",
            font=("Segoe UI", 9, "bold"),
            bg="#FFD6E7",
            fg="#AD1457",
        )
        self.sub_lbl.pack(anchor="w", pady=(2, 0))

        self.body_frame = tk.Frame(root, bg="#FFF0F5")
        self.body_frame.pack(fill="both", expand=True)

        card = tk.Frame(self.body_frame, bg="#FFFFFF", bd=1, relief="solid", padx=16, pady=14)
        card.pack(fill="x", padx=12, pady=6)

        tk.Label(card, text="Perangkat Tujuan di Wi-Fi:", font=("Segoe UI", 10, "bold"), bg="#FFFFFF", fg="#880E4F").pack(anchor="w")

        row = tk.Frame(card, bg="#FFFFFF")
        row.pack(fill="x", pady=(6, 4))
        self.target_var = tk.StringVar()
        self.combo = ttk.Combobox(row, textvariable=self.target_var, state="readonly", font=("Segoe UI", 10))
        self.combo.pack(side="left", fill="x", expand=True)
        self.combo.bind("<<ComboboxSelected>>", self.on_target_selected)
        tk.Button(row, text="🔄", command=self.refresh_devices, bg="#FCE4EC", fg="#880E4F", relief="flat", padx=10).pack(side="left", padx=(6, 0))

        self.status_lbl = tk.Label(card, text="🔍 Memindai perangkat di Wi-Fi...", font=("Segoe UI", 9), bg="#FFFFFF", fg="#AD1457")
        self.status_lbl.pack(anchor="w", pady=(2, 10))

        drop_zone = tk.Label(
            card,
            text="🐾 Tarik & Lepaskan File / Folder dari File Explorer ke Jendela Ini",
            bg="#FFF5F8",
            fg="#880E4F",
            font=("Segoe UI", 9, "bold"),
            bd=1,
            relief="ridge",
            pady=12,
        )
        drop_zone.pack(fill="x", pady=(0, 10))

        btn_row = tk.Frame(card, bg="#FFFFFF")
        btn_row.pack(fill="x")
        tk.Button(btn_row, text="📄 Kirim File", command=self.pick_files, bg="#D81B60", fg="white", font=("Segoe UI", 10, "bold"), relief="flat", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 5))
        tk.Button(btn_row, text="📁 Kirim Folder", command=self.pick_folder, bg="#F8BBD0", fg="#880E4F", font=("Segoe UI", 10, "bold"), relief="flat", pady=8).pack(side="left", fill="x", expand=True, padx=(5, 0))

        util_row = tk.Frame(card, bg="#FFFFFF")
        util_row.pack(fill="x", pady=(10, 0))
        tk.Button(util_row, text="📂 Hasil Kiriman", command=self.open_save_dir, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=(0, 4))
        tk.Button(util_row, text="🖱️ Menu Explorer", command=self.setup_explorer_menu, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=4)
        tk.Button(util_row, text="🛡️ Buka Firewall", command=self.fix_firewall, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=(4, 0))

        tk.Label(self.body_frame, text="Catatan Aktivitas:", font=("Segoe UI", 9, "bold"), bg="#FFF0F5", fg="#880E4F").pack(anchor="w", padx=14, pady=(6, 2))
        self.log_box = tk.Text(self.body_frame, height=6, bg="#FCE4EC", fg="#4A154B", font=("Segoe UI", 9), relief="flat", padx=10, pady=8)
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.log(f"Penerima aktif di Wi-Fi. File masuk ke: {SAVE_DIR}")

        # Pasang menu klik kanan Explorer otomatis pada jalankan pertama
        try:
            install_explorer_integration()
        except Exception:
            pass

        self._wndproc_ref = enable_native_explorer_drop(self.root, self.handle_explorer_drop)
        self.start_receiver()
        self.refresh_devices()

    def toggle_mini_mode(self):
        self.is_mini = not self.is_mini
        if self.is_mini:
            self.body_frame.pack_forget()
            self.root.geometry("460x78")
            self.root.attributes("-topmost", True)
            self.mini_btn.config(text="🔼 Perbesar")
            self.sub_lbl.config(text="🐾 Seret & lepaskan file/folder dari File Explorer ke bilah ini")
        else:
            self.root.attributes("-topmost", False)
            self.root.geometry("480x500")
            self.body_frame.pack(fill="both", expand=True)
            self.mini_btn.config(text="📌 Bilah Mini")
            ip_text = ", ".join(get_local_ips()) or "Tidak terdeteksi"
            self.sub_lbl.config(text=f"IP Laptop: {ip_text} • Seret file/folder dari Explorer ke sini")

    def handle_explorer_drop(self, paths):
        t = self.get_target()
        if not t:
            self.log("⚠️ Belum ada HP terdeteksi. Klik 🔄 terlebih dahulu.")
            if self.is_mini:
                self.sub_lbl.config(text="⚠️ HP belum terdeteksi — perbesar untuk memilih tujuan")
            return
        self.log(f"⚡ Mengirim {len(paths)} item hasil drag & drop...")
        if self.is_mini:
            self.sub_lbl.config(text=f"⚡ Mengirim {len(paths)} item ke {t[0]}...")

        def done_log(msg):
            def ui_update():
                self.log(msg)
                if self.is_mini:
                    self.sub_lbl.config(text=msg)
            self.root.after(0, ui_update)

        threading.Thread(target=send_items, args=(paths, t[0], t[1], done_log), daemon=True).start()

    def log(self, msg):
        self.log_box.insert("1.0", f"• {msg}\n")

    def open_save_dir(self):
        if os.name == "nt":
            os.startfile(SAVE_DIR)
        else:
            subprocess.Popen(["xdg-open", SAVE_DIR])

    def fix_firewall(self):
        if allow_windows_firewall():
            self.log("🛡️ Aturan Windows Firewall (port 8766) berhasil ditambahkan.")
        else:
            messagebox.showwarning("SnarlDrop", "Gagal membuka prompt administrator Firewall.")

    def setup_explorer_menu(self):
        if install_explorer_integration():
            self.log("🖱️ Menu klik kanan 'Kirim via SnarlDrop 🐾' dipasang di File Explorer.")
            messagebox.showinfo(
                "SnarlDrop File Explorer",
                "Berhasil dipasang!\n\n"
                "• Klik kanan file atau folder di File Explorer → pilih 'Kirim via SnarlDrop 🐾'\n"
                "  (Pada Windows 11, klik 'Show more options' / Shift+F10 jika tidak langsung terlihat).\n"
                "• Kamu juga bisa menyeret file/folder langsung ke jendela SnarlDrop atau Mode Bilah Mini.",
            )
        else:
            messagebox.showwarning("SnarlDrop", "Integrasi Explorer hanya tersedia di Windows.")

    def start_receiver(self):
        def serve():
            try:
                srv = ThreadingHTTPServer(("0.0.0.0", PORT_IN), DropHandler)
                srv.serve_forever()
            except Exception as e:
                self.root.after(0, lambda: self.log(f"⚠️ Port {PORT_IN} sibuk: {e}"))
        threading.Thread(target=serve, daemon=True).start()

    def on_target_selected(self, _event=None):
        t = self.get_target()
        if t:
            save_last_target(t[0], t[1])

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
            self.status_lbl.config(text=f"✅ {len(labels)} perangkat ditemukan di Wi-Fi")
        else:
            self.target_var.set("")
            self.status_lbl.config(text="⚠️ Belum ada HP SnarlDrop aktif di Wi-Fi")

    def get_target(self):
        return self.devices.get(self.target_var.get())

    def pick_files(self):
        t = self.get_target()
        if not t:
            self.log("⚠️ Pilih perangkat tujuan dulu (klik 🔄).")
            return
        files = filedialog.askopenfilenames(title="Pilih File")
        if files:
            threading.Thread(target=send_items, args=(list(files), t[0], t[1], lambda m: self.root.after(0, lambda: self.log(m))), daemon=True).start()

    def pick_folder(self):
        t = self.get_target()
        if not t:
            self.log("⚠️ Pilih perangkat tujuan dulu (klik 🔄).")
            return
        folder = filedialog.askdirectory(title="Pilih Folder")
        if folder:
            threading.Thread(target=send_items, args=([folder], t[0], t[1], lambda m: self.root.after(0, lambda: self.log(m))), daemon=True).start()


if __name__ == "__main__":
    cli_paths = [p for p in sys.argv[1:] if os.path.exists(p)]
    if cli_paths:
        run_cli_send_with_toast(cli_paths)
        sys.exit(0)

    root = tk.Tk()
    app = SnarlDropWinApp(root)
    root.mainloop()
