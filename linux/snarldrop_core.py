import json
import os
import socket
import subprocess
import tempfile
import urllib.parse
import zipfile

CONFIG_PATH = os.path.expanduser("~/.config/snarldrop_desktop.json")
SAVE_DIR = os.path.expanduser("~/Downloads/SnarlDrop")
os.makedirs(SAVE_DIR, exist_ok=True)

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "logged_in": True,
        "display_name": "Snarl Laptop",
        "snarl_id": "snarl-pc",
        "active_target_id": "reval03",
        "contacts": [{"name": "Reval", "id": "reval03"}]
    }

def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

def discover_local_devices():
    import concurrent.futures
    found = {}
    # 1. Cek mDNS avahi
    try:
        out = subprocess.check_output(
            ["avahi-browse", "-rpt", "_androiddrop._tcp"],
            timeout=1.0, stderr=subprocess.DEVNULL
        ).decode()
        for line in out.splitlines():
            if line.startswith("=") and "IPv4" in line:
                parts = line.split(";")
                if len(parts) >= 9 and parts[3].startswith("SnarlDrop_"):
                    peer_id = parts[3].replace("SnarlDrop_", "", 1)
                    host, port = parts[7], int(parts[8])
                    if port == 8765:
                        try:
                            with socket.create_connection((host, port), timeout=0.4):
                                found[peer_id] = (host, port)
                        except Exception:
                            pass
    except Exception:
        pass

    if found:
        return found

    # 2. Fallback pemindaian cepat port 8765 di subnet Wi-Fi lokal (anti-blokir mDNS)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        prefix = ".".join(local_ip.split(".")[:3]) + "."

        def probe(ip):
            if ip == local_ip:
                return None
            try:
                with socket.create_connection((ip, 8765), timeout=0.45):
                    return ip
            except Exception:
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
            for ip in ex.map(probe, [f"{prefix}{i}" for i in range(1, 255)]):
                if ip:
                    found[f"HP-WiFi ({ip})"] = (ip, 8765)
                    break
    except Exception:
        pass

    return found

def send_paths_to_target(paths, target_id, log_cb=None):
    cfg = load_config()
    sender = cfg.get("display_name", "Snarl Laptop")
    lan_devices = discover_local_devices()
    lan_info = lan_devices.get(target_id)

    if not lan_info:
        msg = f"Perangkat @{target_id} tidak ditemukan di Wi-Fi yang sama."
        os.system(f'notify-send "SnarlDrop 🐾" "{msg}"')
        if log_cb:
            log_cb(msg)
        return 0, "Offline"

    local_url = f"http://{lan_info[0]}:{lan_info[1]}"
    if log_cb:
        log_cb(f"Mengirim {len(paths)} item ke @{target_id} ({lan_info[0]}) via Wi-Fi...")

    ok = 0
    for p in paths:
        if os.path.isfile(p):
            name = os.path.basename(p)
            enc = urllib.parse.quote(name)
            r = subprocess.run([
                "curl", "-s", "-f", "--retry", "2",
                "-H", f"X-Relpath: {enc}",
                "-H", f"X-Sender: {urllib.parse.quote(sender)}",
                "--data-binary", f"@{p}",
                local_url
            ])
            if r.returncode == 0:
                ok += 1
        elif os.path.isdir(p):
            folder_name = os.path.basename(p)
            tmp_fd, tmp_zip = tempfile.mkstemp(suffix=".zip")
            os.close(tmp_fd)
            try:
                with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_STORED) as zf:
                    for root, _, files in os.walk(p):
                        for f in files:
                            full_p = os.path.join(root, f)
                            arcname = os.path.join(folder_name, os.path.relpath(full_p, p))
                            zf.write(full_p, arcname)
                enc = urllib.parse.quote(folder_name + ".zip")
                r = subprocess.run([
                    "curl", "-s", "-f", "--retry", "2",
                    "-H", f"X-Relpath: {enc}",
                    "-H", f"X-Sender: {urllib.parse.quote(sender)}",
                    "-H", "X-Is-Folder-Zip: 1",
                    "--data-binary", f"@{tmp_zip}",
                    local_url
                ])
                if r.returncode == 0:
                    ok += 1
            finally:
                if os.path.exists(tmp_zip):
                    os.remove(tmp_zip)

    msg = f"Selesai: {ok}/{len(paths)} item terkirim ke @{target_id} (Wi-Fi ⚡)"
    os.system(f'notify-send "SnarlDrop 🐾" "{msg}"')
    if log_cb:
        log_cb(msg)
    return ok, "Wi-Fi Lokal ⚡"
