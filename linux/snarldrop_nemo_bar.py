import os
import subprocess
import urllib.parse
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Nemo", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Nemo

CSS = b"""
.snarldrop-bar {
    background: linear-gradient(90deg, #FFD6E7 0%, #FCE4EC 100%);
    border: 1px solid #F48FB1;
    border-radius: 8px;
    padding: 7px 12px;
    margin: 4px 8px;
}
.snarldrop-bar-hover {
    background: #F8BBD0;
    border: 2px dashed #D81B60;
}
.snarldrop-label {
    color: #880E4F;
    font-weight: bold;
    font-size: 12px;
}
.snarldrop-btn {
    background: #EC407A;
    color: #FFFFFF;
    border-radius: 6px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: bold;
}
"""

class SnarlDropBarProvider(GObject.GObject, Nemo.LocationWidgetProvider):
    def __init__(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def get_widget(self, uri, window):
        event_box = Gtk.EventBox()
        event_box.set_visible_window(True)
        event_box.set_above_child(False)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.get_style_context().add_class("snarldrop-bar")

        label = Gtk.Label(label="🐾 SnarlDrop Wi-Fi — Seret & lepaskan file/folder di sini")
        label.set_xalign(0.0)
        label.get_style_context().add_class("snarldrop-label")
        box.pack_start(label, True, True, 0)

        btn_folder = Gtk.Button(label="📂 Hasil Kiriman")
        btn_folder.get_style_context().add_class("snarldrop-btn")
        btn_folder.connect("clicked", lambda _: subprocess.Popen(["xdg-open", os.path.expanduser("~/Downloads/SnarlDrop")]))
        box.pack_end(btn_folder, False, False, 0)

        event_box.add(box)

        # TargetFlags = 0 agar menerima drag dari dalam jendela Nemo maupun luar jendela
        targets = [
            Gtk.TargetEntry.new("x-special/gnome-copied-files", 0, 0),
            Gtk.TargetEntry.new("text/uri-list", 0, 1),
            Gtk.TargetEntry.new("text/plain", 0, 2),
        ]
        event_box.drag_dest_set(Gtk.DestDefaults.DROP | Gtk.DestDefaults.HIGHLIGHT, targets, Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)
        event_box.connect("drag-motion", self._on_drag_motion, box)
        event_box.connect("drag-leave", self._on_drag_leave, box)
        event_box.connect("drag-data-received", self._on_drop, label)

        event_box.show_all()
        return event_box

    def _on_drag_motion(self, widget, context, x, y, time, box):
        box.get_style_context().add_class("snarldrop-bar-hover")
        Gdk.drag_status(context, Gdk.DragAction.COPY, time)
        return True

    def _on_drag_leave(self, widget, context, time, box):
        box.get_style_context().remove_class("snarldrop-bar-hover")

    def _extract_paths(self, selection_data):
        paths = []
        uris = selection_data.get_uris() or []
        raw = selection_data.get_data()
        if raw:
            for line in raw.decode("utf-8", errors="ignore").splitlines():
                line = line.strip()
                if line.startswith("file://"):
                    uris.append(line)
                elif line.startswith("/") and os.path.exists(line):
                    paths.append(line)
        for u in uris:
            if u.startswith("file://"):
                p = urllib.parse.unquote(urllib.parse.urlparse(u).path)
                if os.path.exists(p) and p not in paths:
                    paths.append(p)
        return paths

    def _on_drop(self, widget, drag_context, x, y, selection_data, info, time, label):
        paths = self._extract_paths(selection_data)
        drag_context.finish(bool(paths), False, time)
        if not paths:
            return

        label.set_text(f"⚡ Mengirim {len(paths)} item ke HP via Wi-Fi...")
        sender_bin = os.path.expanduser("~/.local/bin/snarldrop-send")
        subprocess.Popen([sender_bin, *paths])
        GLib.timeout_add(3000, lambda: (label.set_text("🐾 SnarlDrop Wi-Fi — Seret & lepaskan file/folder di sini"), False)[1])
