#!/usr/bin/env python3
import http.server
import os
import subprocess
import sys
import urllib.parse
import zipfile

sys.path.insert(0, os.path.expanduser("~/.local/bin"))
from snarldrop_core import load_config, SAVE_DIR

class PCReceiverHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = b"SnarlDrop PC Ready"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_chunked_stream(self, out_file):
        while True:
            line = self.rfile.readline().strip()
            if not line:
                continue
            chunk_size = int(line.split(b";")[0], 16)
            if chunk_size == 0:
                self.rfile.readline()
                break
            remaining = chunk_size
            while remaining > 0:
                data = self.rfile.read(min(65536, remaining))
                if not data:
                    break
                out_file.write(data)
                remaining -= len(data)
            self.rfile.readline()

    def do_POST(self):
        is_zip_folder = self.headers.get("X-Is-Folder-Zip", "0") == "1"
        sender = urllib.parse.unquote(self.headers.get("X-Sender", "HP"))
        raw_rel = self.headers.get("X-Relpath") or self.headers.get("X-Filename") or "file_masuk"
        rel_path = urllib.parse.unquote(raw_rel).lstrip("/")
        safe_rel = os.path.normpath(rel_path)
        if safe_rel.startswith(".."):
            safe_rel = os.path.basename(safe_rel)

        dest_path = os.path.join(SAVE_DIR, safe_rel)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)

        transfer_enc = self.headers.get("Transfer-Encoding", "").lower()
        with open(dest_path, "wb") as f:
            if "chunked" in transfer_enc:
                self.read_chunked_stream(f)
            else:
                remaining = int(self.headers.get("Content-Length", 0))
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)

        if is_zip_folder and zipfile.is_zipfile(dest_path):
            with zipfile.ZipFile(dest_path, "r") as zf:
                zf.extractall(SAVE_DIR)
            os.remove(dest_path)
            folder_display = safe_rel.replace(".zip", "")
            os.system(f'notify-send "SnarlDrop 🐾 (Wi-Fi)" "Folder dari {sender}: {folder_display}"')
        else:
            os.system(f'notify-send "SnarlDrop 🐾 (Wi-Fi)" "File dari {sender}: {safe_rel}"')

        resp = b"OK"
        self.send_response(200)
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, format, *args):
        pass

if __name__ == "__main__":
    cfg = load_config()
    my_id = cfg.get("snarl_id", "snarl-pc")
    avahi_pc = subprocess.Popen(["avahi-publish", "-s", "AndroidDropPC", "_androiddrop-pc._tcp", "8766"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    avahi_id = subprocess.Popen(["avahi-publish", "-s", f"SnarlDrop_{my_id}", "_androiddrop._tcp", "8766"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", 8766), PCReceiverHandler)
        server.serve_forever()
    finally:
        avahi_pc.terminate()
        avahi_id.terminate()
