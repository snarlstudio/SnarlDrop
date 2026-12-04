import concurrent.futures
import http.server
import io
import os
import socket
import socketserver
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import urllib.parse
import urllib.request
import zipfile

PORT_IN = 8766
PORT_OUT = 8765
SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "SnarlDrop")
os.makedirs(SAVE_DIR, exist_ok=True)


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
                    if log_fn:
                        log_fn(f"✅ Terkirim: {base_name}")
        except Exception as e:
            if log_fn:
                log_fn(f"❌ Gagal kirim {base_name}: {e}")
    return ok


def install_windows_sendto():
    sendto_dir = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "SendTo")
    if not os.path.isdir(sendto_dir):
        return False
    exe_path = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
    bat_path = os.path.join(sendto_dir, "Kirim via SnarlDrop.bat")
    with open(bat_path, "w", encoding="utf-8") as f:
        if getattr(sys, "frozen", False):
            f.write(f'@echo off\n"{exe_path}" %*\n')
        else:
            f.write(f'@echo off\npython "{exe_path}" %*\n')
    return True


class SnarlDropWinApp:
    def __init__(self, root):
        self.root = root
        self.root.title("SnarlDrop Wi-Fi 🐾")
        self.root.geometry("470x460")
        self.root.configure(bg="#FFF0F5")
        self.devices = {}

        DropHandler.log_callback = lambda m: self.root.after(0, lambda: self.log(m))

        header = tk.Frame(root, bg="#FFD6E7", bd=1, relief="solid", padx=16, pady=12)
        header.pack(fill="x", padx=14, pady=(14, 8))
        tk.Label(header, text="SnarlDrop Wi-Fi 🐾", font=("Segoe UI", 15, "bold"), bg="#FFD6E7", fg="#880E4F").pack(anchor="w")
        tk.Label(header, text="Transfer File & Folder Instan PC ↔ HP via Wi-Fi Lokal", font=("Segoe UI", 9), bg="#FFD6E7", fg="#AD1457").pack(anchor="w")

        card = tk.Frame(root, bg="#FFFFFF", bd=1, relief="solid", padx=16, pady=14)
        card.pack(fill="x", padx=14, pady=6)

        tk.Label(card, text="Perangkat Tujuan di Wi-Fi:", font=("Segoe UI", 10, "bold"), bg="#FFFFFF", fg="#880E4F").pack(anchor="w")

        row = tk.Frame(card, bg="#FFFFFF")
        row.pack(fill="x", pady=(6, 4))
        self.target_var = tk.StringVar()
        self.combo = ttk.Combobox(row, textvariable=self.target_var, state="readonly", font=("Segoe UI", 10))
        self.combo.pack(side="left", fill="x", expand=True)
        tk.Button(row, text="🔄", command=self.refresh_devices, bg="#FCE4EC", fg="#880E4F", relief="flat", padx=10).pack(side="left", padx=(6, 0))

        self.status_lbl = tk.Label(card, text="🔍 Memindai perangkat di Wi-Fi...", font=("Segoe UI", 9), bg="#FFFFFF", fg="#AD1457")
        self.status_lbl.pack(anchor="w", pady=(2, 10))

        btn_row = tk.Frame(card, bg="#FFFFFF")
        btn_row.pack(fill="x")
        tk.Button(btn_row, text="📄 Kirim File", command=self.pick_files, bg="#D81B60", fg="white", font=("Segoe UI", 10, "bold"), relief="flat", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 5))
        tk.Button(btn_row, text="📁 Kirim Folder", command=self.pick_folder, bg="#F8BBD0", fg="#880E4F", font=("Segoe UI", 10, "bold"), relief="flat", pady=8).pack(side="left", fill="x", expand=True, padx=(5, 0))

        util_row = tk.Frame(card, bg="#FFFFFF")
        util_row.pack(fill="x", pady=(10, 0))
        tk.Button(util_row, text="📂 Hasil Kiriman", command=self.open_save_dir, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=(0, 4))
        tk.Button(util_row, text="➕ Pasang di Klik Kanan", command=self.setup_sendto, bg="#FFF5F8", fg="#880E4F", font=("Segoe UI", 9), relief="flat", pady=5).pack(side="left", fill="x", expand=True, padx=(4, 0))

        tk.Label(root, text="Catatan Aktivitas:", font=("Segoe UI", 9, "bold"), bg="#FFF0F5", fg="#880E4F").pack(anchor="w", padx=16, pady=(6, 2))
        self.log_box = tk.Text(root, height=6, bg="#FCE4EC", fg="#4A154B", font=("Segoe UI", 9), relief="flat", padx=10, pady=8)
        self.log_box.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.log(f"Penerima aktif di Wi-Fi. File masuk ke: {SAVE_DIR}")

        self.start_receiver()
        self.refresh_devices()

    def log(self, msg):
        self.log_box.insert("1.0", f"• {msg}\n")

    def open_save_dir(self):
        if os.name == "nt":
            os.startfile(SAVE_DIR)
        else:
            subprocess.Popen(["xdg-open", SAVE_DIR])

    def setup_sendto(self):
        if install_windows_sendto():
            messagebox.showinfo("SnarlDrop", "Berhasil! Sekarang kamu bisa Klik Kanan file/folder → Send to (Kirim ke) → Kirim via SnarlDrop.")
        else:
            messagebox.showwarning("SnarlDrop", "Fitur Send To hanya tersedia di Windows.")

    def start_receiver(self):
        def serve():
            try:
                srv = ThreadingHTTPServer(("0.0.0.0", PORT_IN), DropHandler)
                srv.serve_forever()
            except Exception as e:
                self.root.after(0, lambda: self.log(f"⚠️ Port {PORT_IN} sibuk: {e}"))
        threading.Thread(target=serve, daemon=True).start()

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
    # Mode CLI jika dipanggil dari klik kanan Windows "Send To"
    cli_paths = [p for p in sys.argv[1:] if os.path.exists(p)]
    if cli_paths:
        devs = scan_android_devices()
        if devs:
            host, port = next(iter(devs.values()))
            send_items(cli_paths, host, port)
        sys.exit(0)

    root = tk.Tk()
    app = SnarlDropWinApp(root)
    root.mainloop()
