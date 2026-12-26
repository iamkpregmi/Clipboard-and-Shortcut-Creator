#!/usr/bin/python3
"""Clipboard History - clipboard manager and text snippets for Ubuntu.

  /usr/bin/python3 clipboard_history.py --install     install, autostart, add shortcut
  /usr/bin/python3 clipboard_history.py --uninstall   remove (add --purge to delete history)
  /usr/bin/python3 clipboard_history.py               open the history window
  /usr/bin/python3 clipboard_history.py --daemon      start hidden in the background
"""
import ast
import hashlib
import glob
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

# ---- Settings you can change ------------------------------------------------
MAX_ITEMS = 100                # unpinned items to keep
MAX_TEXT_BYTES = 1_000_000     # ignore text copies larger than this
SHORTCUT = "<Control><Alt>v"
# -----------------------------------------------------------------------------

APP_ID = "io.github.clipboardhistory"
IS_WAYLAND = (os.environ.get("XDG_SESSION_TYPE") == "wayland"
              or bool(os.environ.get("WAYLAND_DISPLAY")))
# GNOME on Wayland does not let background apps watch the clipboard, but it
# mirrors the clipboard to X11 apps, so we always run through X11/XWayland.
os.environ["GDK_BACKEND"] = "x11"

HOME = Path.home()
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share") / "clipboard-history"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
INSTALLED = DATA / "clipboard_history.py"
LAUNCHER = DATA.parent / "applications" / f"{APP_ID}.desktop"
AUTOSTART = CONFIG / "autostart" / f"{APP_ID}.desktop"
HISTORY = DATA / "history.json"
IMAGES = DATA / "images"
SNIPPETS = DATA / "snippets.json"

TERMINALS = ("terminal", "ptyxis", "konsole", "kitty", "alacritty", "tilix",
             "terminator", "xterm", "wezterm", "ghostty", "kgx", "console")


# ---------------------------------------------------------------- install -----
KEY_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
KEY_BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
KEY_PATH = KEY_BASE + "clipboard-history/"
SNIPPET_PATH = KEY_BASE + "clipboard-history-snippet-"
# Lets the logged-in user read the keyboard, needed for abbreviations on Wayland.
UDEV_RULE = Path("/etc/udev/rules.d/70-clipboard-history.rules")
UDEV_TEXT = ('SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_KEYBOARD}=="1", '
             'TAG+="uaccess"')
UDEV_RELOAD = ("udevadm control --reload && "
               "udevadm trigger --subsystem-match=input --action=change && udevadm settle")


def gsettings(*args):
    return subprocess.run(["gsettings", *args], check=True, text=True,
                          capture_output=True).stdout.strip()


def shortcut_paths():
    raw = gsettings("get", KEY_SCHEMA, "custom-keybindings")
    return ast.literal_eval(raw.replace("@as ", ""))


def set_binding(path, name, command, binding):
    for key, value in (("name", name), ("command", command), ("binding", binding)):
        # Quoted explicitly so any text is read as a string.
        gsettings("set", f"{KEY_SCHEMA}.custom-keybinding:{path}", key,
                  json.dumps(value, ensure_ascii=False))


def sync_snippet_shortcuts(snippets):
    """Make GNOME's custom shortcuts match the snippets that have one."""
    old = shortcut_paths()
    wanted = {f"{SNIPPET_PATH}{s['id']}/": s for s in snippets if s["shortcut"]}
    for path, snippet in wanted.items():
        set_binding(path, f"Snippet: {snippet['abbr'] or snippet['text'][:30]}",
                    f'{sys.executable} "{INSTALLED}" --snippet {snippet["id"]}',
                    snippet["shortcut"])
    new = [p for p in old if not p.startswith(SNIPPET_PATH) or p in wanted]
    new += [p for p in wanted if p not in new]
    if new != old:
        gsettings("set", KEY_SCHEMA, "custom-keybindings", str(new))
    for path in set(old) - set(new):
        gsettings("reset-recursively", f"{KEY_SCHEMA}.custom-keybinding:{path}")


def install():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    if Path(__file__).resolve() != INSTALLED.resolve():
        shutil.copyfile(__file__, INSTALLED)
    command = f'{sys.executable} "{INSTALLED}"'
    for path, flag, extra in ((LAUNCHER, "", ""),
                              (AUTOSTART, " --daemon", "X-GNOME-Autostart-enabled=true\n")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[Desktop Entry]\nType=Application\nName=Clipboard History\n"
                        "Comment=Paste from your copy history\nIcon=edit-paste\n"
                        f"Exec={command}{flag}\nCategories=Utility;\n{extra}")
    try:
        paths = shortcut_paths()
        if KEY_PATH not in paths:
            gsettings("set", KEY_SCHEMA, "custom-keybindings", str(paths + [KEY_PATH]))
        set_binding(KEY_PATH, "Clipboard History", command, SHORTCUT)
        print("Shortcut: Ctrl+Alt+V opens the history.")
    except (OSError, subprocess.CalledProcessError):
        print("Could not add the shortcut automatically. Add one in Settings > "
              f"Keyboard with this command:\n  {command}")
    subprocess.run([sys.executable, str(INSTALLED), "--quit"], check=False)
    subprocess.Popen([sys.executable, str(INSTALLED), "--daemon"],
                     start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("Installed and running. It will start automatically when you log in.")
    if not IS_WAYLAND and not shutil.which("xdotool"):
        print("For automatic pasting, run: sudo apt install xdotool")


def uninstall(purge):
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--quit"], check=False)
    try:
        sync_snippet_shortcuts([])
        paths = shortcut_paths()
        if KEY_PATH in paths:
            paths.remove(KEY_PATH)
            gsettings("set", KEY_SCHEMA, "custom-keybindings", str(paths))
            gsettings("reset-recursively", f"{KEY_SCHEMA}.custom-keybinding:{KEY_PATH}")
    except (OSError, subprocess.CalledProcessError):
        pass
    for path in (LAUNCHER, AUTOSTART, INSTALLED):
        path.unlink(missing_ok=True)
    if UDEV_RULE.exists():
        print("Removing the keyboard permission (needs your password):")
        subprocess.run(["sudo", "sh", "-c", f"rm -f {UDEV_RULE} && {UDEV_RELOAD}"], check=False)
    if purge:
        shutil.rmtree(DATA, ignore_errors=True)
    print("Uninstalled." if purge else f"Uninstalled. History and snippets are still in {DATA}")


if "--install" in sys.argv or "--uninstall" in sys.argv:
    # Check the GUI libraries first so a missing package is reported here.
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkX11", "3.0")
    except (ImportError, ValueError):
        if "--install" in sys.argv:
            sys.exit("Missing packages. Run:\n"
                     "  sudo apt install python3-gi gir1.2-gtk-3.0 xdotool")
    if "--install" in sys.argv:
        install()
    else:
        uninstall("--purge" in sys.argv)
    sys.exit(0)

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango  # noqa: E402


# ---------------------------------------------------------------- storage -----
def read_list(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return []
    except ValueError:
        path.replace(path.with_suffix(".broken"))
        return []


def write_private(path, data):
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    tmp.replace(path)


class History:
    """Newest-first list of {id, kind, text, pinned, time}; images are PNG files."""

    def __init__(self):
        for folder in (DATA, IMAGES):
            folder.mkdir(parents=True, exist_ok=True)
            folder.chmod(0o700)
        self.items = [i for i in read_list(HISTORY)
                      if i["kind"] == "text" or self.image_path(i).exists()]

    @staticmethod
    def image_path(item):
        return IMAGES / f"{item['id']}.png"

    def save(self):
        write_private(HISTORY, self.items)

    def add(self, kind, text, digest_source, png=None):
        item_id = hashlib.sha256(kind.encode() + digest_source).hexdigest()[:32]
        old = next((i for i in self.items if i["id"] == item_id), None)
        if old:                      # copied again: move to the top
            self.items.remove(old)
        item = old or {"id": item_id, "kind": kind, "text": text, "pinned": False}
        item["time"] = time.time()
        if png and not old:
            self.image_path(item).write_bytes(png)
        self.items.insert(0, item)
        for extra in [i for i in self.items if not i["pinned"]][MAX_ITEMS:]:
            self._drop(extra)
        self.save()

    def _drop(self, item):
        self.items.remove(item)
        if item["kind"] == "image":
            self.image_path(item).unlink(missing_ok=True)

    def delete(self, item):
        if item in self.items:
            self._drop(item)
            self.save()

    def clear(self):
        for item in [i for i in self.items if not i["pinned"]]:
            self._drop(item)
        self.save()

    def ordered(self):
        return sorted(self.items, key=lambda i: not i["pinned"])


# --------------------------------------------------------------- keyboard -----
def readable_keyboards():
    """Paths of the /dev/input keyboards this user may read."""
    found = []
    for path in glob.glob("/dev/input/event*"):
        caps = Path(f"/sys/class/input/{Path(path).name}/device/capabilities/key")
        try:
            low_keys = int(caps.read_text().split()[-1], 16)
        except (OSError, ValueError, IndexError):
            continue
        if low_keys >> 30 & 1 and os.access(path, os.R_OK):    # 30 = the A key
            found.append(path)
    return found


class KeyWatcher:
    """Follows typing so abbreviations can be spotted.

    Only the last few characters are kept, in memory. Nothing is ever saved.
    X11 uses the xinput tool; Wayland reads /dev/input, which needs permission.
    """
    EVENT = struct.Struct("llHHi")
    MODIFIERS = {"Shift_L": "shift", "Shift_R": "shift", "ISO_Level3_Shift": "altgr",
                 "Control_L": "cmd", "Control_R": "cmd", "Alt_L": "cmd", "Alt_R": "cmd",
                 "Meta_L": "cmd", "Meta_R": "cmd", "Super_L": "cmd", "Super_R": "cmd"}

    def __init__(self, on_key, on_all_released):
        self.on_key, self.on_all_released = on_key, on_all_released
        self.keymap = Gdk.Keymap.get_for_display(Gdk.Display.get_default())
        self.held, self.last = {}, 0
        self.devices, self.xinput, self.pressed = {}, None, None
        self.tail = b""
        if not IS_WAYLAND and shutil.which("xinput"):
            self.xinput = subprocess.Popen(
                ["stdbuf", "-oL", "xinput", "test-xi2", "--root"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            GLib.io_add_watch(self.xinput.stdout.fileno(), GLib.PRIORITY_DEFAULT,
                              GLib.IOCondition.IN | GLib.IOCondition.HUP, self.read_xinput)
        else:
            self.scan()
            GLib.timeout_add_seconds(5, self.scan)     # keyboards plugged in later

    @property
    def working(self):
        return bool(self.xinput or self.devices)

    def stop(self):
        if self.xinput:
            self.xinput.terminate()

    def scan(self):
        for path in readable_keyboards():
            if path not in self.devices:
                try:
                    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    continue
                self.devices[path] = fd
                GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT,
                                  GLib.IOCondition.IN | GLib.IOCondition.HUP,
                                  self.read_device, path)
        return True

    def read_device(self, fd, _condition, path):
        try:
            data = os.read(fd, self.EVENT.size * 64)
        except BlockingIOError:
            return True
        except OSError:
            data = b""
        if not data:                                   # unplugged
            os.close(fd)
            del self.devices[path]
            self.held.clear()
            return False
        for _s, _us, kind, code, value in self.EVENT.iter_unpack(data):
            if kind == 1:                              # EV_KEY; X codes are +8
                self.handle(code + 8, value != 0)
        return True

    def read_xinput(self, fd, _condition):
        data = os.read(fd, 65536)
        if not data:
            self.xinput = None
            return False
        *lines, self.tail = (self.tail + data).split(b"\n")
        for line in lines:
            if b"EVENT type" in line:
                self.pressed = (True if b"(RawKeyPress)" in line else
                                False if b"(RawKeyRelease)" in line else None)
            elif self.pressed is not None and line.strip().startswith(b"detail:"):
                self.handle(int(line.split()[1]), self.pressed)
                self.pressed = None
        return True

    def handle(self, keycode, pressed):
        now = time.monotonic()
        if now - self.last > 5:                        # forget any missed releases
            self.held.clear()
        self.last = now
        if not pressed:
            self.held.pop(keycode, None)
            if not self.held:
                self.on_all_released()
            return
        plain = self.keymap.translate_keyboard_state(keycode, 0, 0)
        kind = self.MODIFIERS.get(Gdk.keyval_name(plain[1]) if plain[0] else None)
        self.held[keycode] = kind
        if kind:
            return
        active = set(self.held.values())
        if "cmd" in active:
            self.on_key(None)
            return
        state = Gdk.ModifierType(0)
        if "shift" in active:
            state |= Gdk.ModifierType.SHIFT_MASK
        if "altgr" in active:
            state |= Gdk.ModifierType.MOD5_MASK
        ok, keyval, *_ = self.keymap.translate_keyboard_state(keycode, state, 0)
        if ok and keyval == Gdk.KEY_BackSpace:
            self.on_key("\b")
            return
        char = chr(Gdk.keyval_to_unicode(keyval)) if ok else "\0"
        self.on_key(char if char.isprintable() else None)


# --------------------------------------------------------- snippet editor -----
def used_shortcuts():
    """{(key, modifiers): description} of every shortcut GNOME knows about."""
    used = {}
    for schema in ("org.gnome.desktop.wm.keybindings", "org.gnome.shell.keybindings",
                   "org.gnome.mutter.keybindings", "org.gnome.mutter.wayland.keybindings",
                   KEY_SCHEMA):
        try:
            for line in gsettings("list-recursively", schema).splitlines():
                _schema, key, value = line.split(" ", 2)
                for accel in re.findall(r"'([^']+)'", value):
                    parsed = Gtk.accelerator_parse(accel)
                    if parsed[0]:
                        used[tuple(parsed)[:2]] = key.replace("-", " ")
        except (OSError, subprocess.CalledProcessError):
            continue
    try:
        for path in shortcut_paths():
            if not path.startswith(SNIPPET_PATH):
                where = f"{KEY_SCHEMA}.custom-keybinding:{path}"
                accel = ast.literal_eval(gsettings("get", where, "binding"))
                name = ast.literal_eval(gsettings("get", where, "name"))
                used[tuple(Gtk.accelerator_parse(accel))[:2]] = name
    except (OSError, subprocess.CalledProcessError, ValueError):
        pass
    return used


def accel_label(accel):
    return Gtk.accelerator_get_label(*tuple(Gtk.accelerator_parse(accel))[:2])


class SnippetEditor(Gtk.Dialog):
    DELETE = 1

    def __init__(self, parent, snippet, others):
        super().__init__(title="Edit snippet" if snippet else "New snippet",
                         transient_for=parent, modal=True, use_header_bar=True)
        self.others = others
        self.shortcut = snippet["shortcut"] if snippet else ""
        self.recording = False
        self.set_default_size(420, 360)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        save = self.add_button("Save", Gtk.ResponseType.OK)
        save.get_style_context().add_class("suggested-action")

        grid = Gtk.Grid(row_spacing=10, column_spacing=10, margin=12)
        self.abbr = Gtk.Entry(hexpand=True, placeholder_text="for example ;addr",
                              text=snippet["abbr"] if snippet else "")
        self.key_button = Gtk.Button(hexpand=True)
        self.key_button.connect("clicked", self.start_recording)
        clear = Gtk.Button(label="Remove")
        clear.connect("clicked", lambda *_: self.set_shortcut(""))
        keys = Gtk.Box(spacing=6)
        keys.add(self.key_button)
        keys.add(clear)
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, monospace=False,
                                 left_margin=6, right_margin=6, top_margin=6,
                                 accepts_tab=True)
        self.text.get_buffer().set_text(snippet["text"] if snippet else "")
        scroll = Gtk.ScrolledWindow(expand=True, shadow_type=Gtk.ShadowType.IN)
        scroll.add(self.text)
        for row, (label, widget) in enumerate((("Abbreviation", self.abbr),
                                               ("Shortcut", keys), ("Text", scroll))):
            grid.attach(Gtk.Label(label=label, xalign=0, valign=Gtk.Align.START,
                                  margin_top=6), 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
        self.error = Gtk.Label(xalign=0, wrap=True)
        self.error.get_style_context().add_class("error")
        grid.attach(self.error, 0, 3, 2, 1)
        if snippet:
            delete = Gtk.Button(label="Delete snippet", halign=Gtk.Align.START)
            delete.get_style_context().add_class("destructive-action")
            delete.connect("clicked", lambda *_: self.response(self.DELETE))
            grid.attach(delete, 0, 4, 2, 1)
        self.get_content_area().add(grid)
        self.connect("key-press-event", self.on_key)
        self.set_shortcut(self.shortcut)
        self.show_all()

    def set_shortcut(self, accel):
        self.shortcut, self.recording = accel, False
        self.key_button.set_label(accel_label(accel) if accel else "Click to set")

    def start_recording(self, *_):
        self.recording = True
        self.key_button.set_label("Press the keys…  (Esc to cancel)")

    def on_key(self, _dialog, event):
        if not self.recording:
            return False
        if event.keyval == Gdk.KEY_Escape:
            self.set_shortcut(self.shortcut)
            return True
        if Gdk.keyval_name(event.keyval) in (*KeyWatcher.MODIFIERS, "Caps_Lock", "Num_Lock"):
            return True
        # Use the unshifted key, so Shift+1 is stored as Shift+1 and not "!".
        keymap = Gdk.Keymap.get_for_display(self.get_display())
        ok, keyval, *_ = keymap.translate_keyboard_state(event.hardware_keycode, 0, event.group)
        mods = event.state & Gtk.accelerator_get_default_mod_mask()
        strong = mods & ~Gdk.ModifierType.SHIFT_MASK
        function_key = Gdk.KEY_F1 <= event.keyval <= Gdk.KEY_F35
        if not ok or not (strong or function_key):
            self.error.set_text("Use Ctrl, Alt or Super together with another key.")
            return True
        keyval = Gdk.keyval_to_lower(keyval)
        taken = used_shortcuts().get((keyval, mods))
        accel = Gtk.accelerator_name(keyval, mods).replace("<Primary>", "<Control>")
        if not taken and any(o["shortcut"] == accel for o in self.others):
            taken = "another snippet"
        if taken:
            self.error.set_text(f"{accel_label(accel)} is already used by: {taken}")
            self.set_shortcut(self.shortcut)
        else:
            self.error.set_text("")
            self.set_shortcut(accel)
        return True

    def values(self):
        buf = self.text.get_buffer()
        return {"abbr": self.abbr.get_text().strip(), "shortcut": self.shortcut,
                "text": buf.get_text(*buf.get_bounds(), True)}

    def problem(self):
        new = self.values()
        abbr = new["abbr"].casefold()
        if not new["text"]:
            return "Enter the text to insert."
        if not abbr and not new["shortcut"]:
            return "Set an abbreviation, a shortcut, or both."
        if abbr and (len(abbr) < 2 or " " in abbr):
            return "The abbreviation needs at least 2 characters and no spaces."
        for other in self.others:
            old = other["abbr"].casefold()
            if abbr and old and (abbr.startswith(old) or old.startswith(abbr)):
                return (f"“{new['abbr']}” clashes with “{other['abbr']}”: one starts with "
                        "the other, so the longer one could never be typed.")
        return None


# -------------------------------------------------------------------- app -----
class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None
        self.target = None
        self.editor = None
        self.inserting = False      # a snippet is on the clipboard for a moment
        self.typed = ""             # last few characters typed
        self.pending = None         # (snippet, length of buffer when it matched)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        self.history = History()
        self.snippets = read_list(SNIPPETS)
        self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.clipboard.connect("owner-change", lambda *_: self.capture())
        self.watcher = KeyWatcher(self.on_typed, self.on_all_released)
        self.build_window()
        self.capture()
        self.sync_shortcuts()

    def do_shutdown(self):
        if self.window:             # only set in the background instance
            self.watcher.stop()
        Gtk.Application.do_shutdown(self)

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        if "--quit" in args:
            self.quit()
        elif "--snippet" in args:
            wanted = args[args.index("--snippet") + 1:][:1]
            for snippet in self.snippets:
                if [snippet["id"]] == wanted:
                    self.run_shortcut(snippet)
        elif "--daemon" not in args:
            self.show_popup()
        return 0

    # ---- watching the clipboard
    def capture(self):
        if self.inserting:
            return
        self.clipboard.request_contents(Gdk.Atom.intern("TARGETS", False), self.on_targets)

    def on_targets(self, clipboard, selection):
        ok, atoms = selection.get_targets()
        if not ok:
            return
        names = {a.name() for a in atoms}
        if "x-kde-passwordManagerHint" in names:   # set by password managers
            return
        if selection.targets_include_text():
            clipboard.request_text(self.on_text)
        elif selection.targets_include_image(False):
            clipboard.request_image(self.on_image)

    def on_text(self, _clipboard, text):
        if not text or not text.strip():
            return
        raw = text.encode("utf-8", "surrogatepass")
        if len(raw) <= MAX_TEXT_BYTES:
            self.history.add("text", text, raw)
            self.refresh_if_visible()

    def on_image(self, _clipboard, pixbuf):
        if pixbuf is None:
            return
        ok, png = pixbuf.save_to_bufferv("png", ["compression"], ["3"])
        if ok:
            label = f"Image {pixbuf.get_width()} × {pixbuf.get_height()}"
            self.history.add("image", label, bytes(png), bytes(png))
            self.refresh_if_visible()

    # ---- window
    def build_window(self):
        win = self.window = Gtk.ApplicationWindow(application=self, title="Clipboard History")
        win.set_default_size(440, 520)
        win.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
        win.set_keep_above(True)
        win.set_skip_taskbar_hint(True)
        win.set_icon_name("edit-paste")
        win.connect("delete-event", lambda *_: win.hide() or True)
        win.connect("focus-out-event", lambda *_: None if self.editor else win.hide())
        win.connect("key-press-event", self.on_key)

        self.stack = Gtk.Stack()
        header = Gtk.HeaderBar(show_close_button=True)
        header.set_custom_title(Gtk.StackSwitcher(stack=self.stack))
        clear = self.clear_button = Gtk.Button(label="Clear")
        clear.set_tooltip_text("Delete everything except pinned items")
        clear.connect("clicked", lambda *_: (self.history.clear(), self.refresh()))
        header.pack_start(clear)
        add = self.add_button = Gtk.Button(label="New")
        add.set_tooltip_text("Create a snippet")
        add.connect("clicked", lambda *_: self.edit_snippet(None))
        header.pack_start(add)
        win.set_titlebar(header)

        self.search = Gtk.SearchEntry(placeholder_text="Search")
        self.search.connect("changed", lambda *_: self.refresh())
        self.lists = {}
        for page, title, empty in (("history", "History", "Nothing here yet"),
                                   ("snippets", "Snippets",
                                    "No snippets yet. Click New to create one.")):
            listbox = self.lists[page] = Gtk.ListBox()
            label = Gtk.Label(label=empty, margin=24)
            label.show()
            listbox.set_placeholder(label)
            scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
            scroll.add(listbox)
            self.stack.add_titled(scroll, page, title)
        self.lists["history"].connect("row-activated", lambda _b, row: self.choose(row.item))
        self.lists["snippets"].connect("row-activated",
                                       lambda _b, row: self.choose_snippet(row.item))

        self.notice = Gtk.Box(spacing=8, no_show_all=True)
        self.notice_label = Gtk.Label(xalign=0, wrap=True, hexpand=True)
        self.notice_button = Gtk.Button(label="Allow", valign=Gtk.Align.CENTER)
        self.notice_button.connect("clicked", self.allow_typing)
        self.notice.add(self.notice_label)
        self.notice.add(self.notice_button)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        for widget in (self.search, self.notice, self.stack):
            box.add(widget)
        box.show_all()
        win.add(box)
        header.show_all()
        self.stack.connect("notify::visible-child", lambda *_: self.on_page())
        self.on_page()

    @property
    def listbox(self):
        return self.lists[self.stack.get_visible_child_name()]

    def on_page(self):
        snippets = self.stack.get_visible_child_name() == "snippets"
        self.clear_button.set_visible(not snippets)
        self.add_button.set_visible(snippets)
        self.notice.hide()
        if snippets and not self.watcher.working:
            if IS_WAYLAND:
                self.notice_label.set_text(
                    "To expand abbreviations as you type, this app must read your keyboard. "
                    "Allowing it lets every app you run read your keys too. "
                    "Keyboard shortcuts work without it.")
            else:
                self.notice_label.set_text(
                    "Abbreviations need one more package: sudo apt install xinput")
            self.notice_label.show()
            self.notice_button.set_visible(IS_WAYLAND)
            self.notice.show()
        self.refresh()
        self.search.grab_focus()

    def show_popup(self):
        if not self.window.get_visible():
            self.target = self.active_window()
        self.search.set_text("")
        self.on_page()
        self.search.grab_focus()
        self.window.show()
        # A fresh timestamp stops GNOME from opening the window unfocused.
        gdk_window = self.window.get_window()
        self.window.present_with_time(GdkX11.x11_get_server_time(gdk_window))
        self.stack.get_visible_child().get_vadjustment().set_value(0)

    def refresh_if_visible(self):
        if self.window.get_visible():
            self.refresh()

    def refresh(self):
        for row in self.listbox.get_children():
            row.destroy()
        query = self.search.get_text().lower()
        if self.stack.get_visible_child_name() == "history":
            for item in self.history.ordered():
                if query in item["text"].lower():
                    self.listbox.add(self.make_row(item))
        else:
            for snippet in sorted(self.snippets, key=lambda s: s["abbr"].casefold()):
                if query in f"{snippet['abbr']}\n{snippet['text']}".lower():
                    self.listbox.add(self.make_snippet_row(snippet))
        self.listbox.show_all()
        self.listbox.select_row(self.listbox.get_row_at_index(0))

    def make_row(self, item):
        row = Gtk.ListBoxRow()
        row.item = item
        box = Gtk.Box(spacing=6, margin=6)
        if item["kind"] == "image":
            try:
                thumb = GdkPixbuf.Pixbuf.new_from_file_at_size(
                    str(self.history.image_path(item)), 160, 72)
                box.add(Gtk.Image.new_from_pixbuf(thumb))
            except GLib.Error:
                pass
        preview = "\n".join(item["text"].strip()[:400].splitlines()[:3])
        label = Gtk.Label(label=preview, xalign=0, hexpand=True, lines=3, wrap=True,
                          wrap_mode=Pango.WrapMode.WORD_CHAR,
                          ellipsize=Pango.EllipsizeMode.END)
        box.add(label)
        pin = Gtk.ToggleButton(active=item["pinned"], valign=Gtk.Align.CENTER,
                               relief=Gtk.ReliefStyle.NONE)
        pin.add(Gtk.Image.new_from_icon_name("view-pin-symbolic", Gtk.IconSize.BUTTON))
        pin.set_tooltip_text("Unpin" if item["pinned"] else "Pin to top")
        pin.connect("toggled", self.on_pin, item)
        delete = Gtk.Button(valign=Gtk.Align.CENTER, relief=Gtk.ReliefStyle.NONE)
        delete.add(Gtk.Image.new_from_icon_name("edit-delete-symbolic", Gtk.IconSize.BUTTON))
        delete.set_tooltip_text("Delete")
        delete.connect("clicked", lambda *_: (self.history.delete(item), self.refresh()))
        box.add(pin)
        box.add(delete)
        row.add(box)
        return row

    def on_pin(self, button, item):
        item["pinned"] = button.get_active()
        self.history.save()
        GLib.idle_add(self.refresh)

    def on_key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.window.hide()
            return True
        row = self.listbox.get_selected_row()
        if event.keyval in (Gdk.KEY_Up, Gdk.KEY_Down) and row:
            step = 1 if event.keyval == Gdk.KEY_Down else -1
            index = row.get_index() + step
            new = self.listbox.get_row_at_index(index) if index >= 0 else None
            if new:
                self.listbox.select_row(new)
                area = new.get_allocation()
                self.stack.get_visible_child().get_vadjustment().clamp_page(area.y, area.y + area.height)
            return True
        if (event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and row
                and self.search.has_focus()):
            row.activate()
            return True
        return False

    # ---- snippets
    def make_snippet_row(self, snippet):
        row = Gtk.ListBoxRow()
        row.item = snippet
        box = Gtk.Box(spacing=6, margin=6)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        parts = [snippet["abbr"]]
        if snippet["shortcut"]:
            parts.append(accel_label(snippet["shortcut"]))
        title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        title.set_markup(f"<b>{GLib.markup_escape_text('   '.join(filter(None, parts)))}</b>")
        preview = " ".join(snippet["text"][:300].split())
        labels.add(title)
        labels.add(Gtk.Label(label=preview, xalign=0, ellipsize=Pango.EllipsizeMode.END))
        edit = Gtk.Button(valign=Gtk.Align.CENTER, relief=Gtk.ReliefStyle.NONE)
        edit.add(Gtk.Image.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON))
        edit.set_tooltip_text("Edit")
        edit.connect("clicked", lambda *_: self.edit_snippet(snippet))
        box.add(labels)
        box.add(edit)
        row.add(box)
        return row

    def edit_snippet(self, snippet):
        others = [s for s in self.snippets if s is not snippet]
        self.editor = SnippetEditor(self.window, snippet, others)
        while True:
            answer = self.editor.run()
            if answer != Gtk.ResponseType.OK:
                break
            problem = self.editor.problem()
            if not problem:
                break
            self.editor.error.set_text(problem)
        if answer == Gtk.ResponseType.OK:
            new = {"id": snippet["id"] if snippet else uuid.uuid4().hex[:12],
                   **self.editor.values()}
            self.snippets = others + [new]
        elif answer == SnippetEditor.DELETE:
            self.snippets = others
        self.editor.destroy()
        self.editor = None
        if answer in (Gtk.ResponseType.OK, SnippetEditor.DELETE):
            write_private(SNIPPETS, self.snippets)
            self.sync_shortcuts()
        self.refresh()
        self.window.present()

    def sync_shortcuts(self):
        if not INSTALLED.exists():
            return
        try:
            sync_snippet_shortcuts(self.snippets)
        except (OSError, subprocess.CalledProcessError) as error:
            print("Could not update keyboard shortcuts:", error, file=sys.stderr)

    def allow_typing(self, *_):
        script = f"printf '%s\\n' '{UDEV_TEXT}' > {UDEV_RULE} && {UDEV_RELOAD}"
        try:
            process = Gio.Subprocess.new(["pkexec", "sh", "-c", script], Gio.SubprocessFlags.NONE)
        except GLib.Error as error:
            self.notice_label.set_text(f"Could not ask for permission: {error.message}")
            return

        def finished(proc, result):
            try:
                proc.wait_check_finish(result)
            except GLib.Error:
                return                       # cancelled
            self.watcher.scan()
            self.show_popup()

        process.wait_check_async(None, finished)

    def on_typed(self, char):
        """Called for each typed character; None means 'something else happened'."""
        own_window = self.window.is_active() or (self.editor and self.editor.is_active())
        if self.inserting or own_window or char is None:
            self.typed, self.pending = "", None
            return
        self.typed = self.typed[:-1] if char == "\b" else (self.typed + char)[-200:]
        if self.pending:
            if len(self.typed) < self.pending[1]:
                self.pending = None
            return
        typed = self.typed.casefold()
        for snippet in self.snippets:
            abbr = snippet["abbr"].casefold()
            if not abbr or not typed.endswith(abbr):
                continue
            before = typed[:-len(abbr)][-1:]
            if abbr[0].isalnum() and before.isalnum():
                continue                     # in the middle of a word
            self.pending = (snippet, len(self.typed))
            break

    def on_all_released(self):
        # Wait for a short pause with no key down, so typing can't mix with the paste.
        if self.pending:
            GLib.timeout_add(120, self.expand, self.watcher.last)

    def expand(self, last_event):
        if not self.pending or self.watcher.held or self.watcher.last != last_event:
            return
        snippet, length = self.pending
        extra = self.typed[length:]          # typed quickly after the abbreviation
        self.typed, self.pending = "", None
        if not self.screen_locked():
            self.insert(snippet["text"] + extra, len(snippet["abbr"]) + len(extra),
                        self.active_window())

    @staticmethod
    def screen_locked():
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            return bus.call_sync("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
                                 "org.gnome.ScreenSaver", "GetActive", None, None,
                                 Gio.DBusCallFlags.NO_AUTO_START, 500, None).unpack()[0]
        except GLib.Error:
            return False

    def run_shortcut(self, snippet):
        """Insert once the shortcut's own keys have been let go."""
        tries = [0]

        def attempt():
            tries[0] += 1
            if self.watcher.held and tries[0] < 20:
                return True
            self.insert(snippet["text"], 0, self.active_window())
            return False

        GLib.timeout_add(100 if self.watcher.working else 400, attempt)

    def choose_snippet(self, snippet):
        self.window.hide()
        GLib.timeout_add(200, lambda: self.insert(snippet["text"], 0, self.target))

    def insert(self, text, backspaces, target):
        """Paste text, then put back whatever was on the clipboard before."""
        if self.inserting:
            return False
        self.inserting = True

        def got_text(clipboard, old):
            if old is None:
                clipboard.request_image(lambda _c, image: start(None, image))
            else:
                start(old, None)

        def start(old_text, old_image):
            self.put_text(text, target)
            GLib.timeout_add(60, paste, old_text, old_image)

        def paste(old_text, old_image):
            self.paste(target, False, backspaces,
                       lambda ok: finished(ok, old_text, old_image))
            return False

        def finished(ok, old_text, old_image):
            if ok and (old_text is not None or old_image is not None):
                GLib.timeout_add(800, restore, old_text, old_image)
            else:                            # leave it there for a manual Ctrl+V
                GLib.timeout_add(300, done)

        def restore(old_text, old_image):
            if old_text is not None:
                self.clipboard.set_text(old_text, -1)
            else:
                self.clipboard.set_image(old_image)
            GLib.timeout_add(300, done)
            return False

        def done():
            self.inserting = False
            return False

        self.clipboard.request_text(got_text)
        return False

    # ---- pasting
    def put_text(self, text, target):
        self.clipboard.set_text(text, -1)
        if not target:
            # Shift+Insert pastes this selection in terminals.
            Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY).set_text(text, -1)

    def choose(self, item):
        if item["kind"] == "image":
            try:
                self.clipboard.set_image(
                    GdkPixbuf.Pixbuf.new_from_file(str(self.history.image_path(item))))
            except GLib.Error:
                return
        else:
            self.put_text(item["text"], self.target)
        self.window.hide()
        GLib.timeout_add(120 if self.target else 250, self.paste, self.target,
                         item["kind"] == "image")

    def paste(self, target, is_image=False, backspaces=0, done=lambda ok: None):
        """Delete `backspaces` characters, then press the paste keys."""
        if target:
            wid, is_terminal = target
            # Not waited on: the app must stay free to hand over the clipboard data.
            subprocess.Popen(["xdotool", "windowactivate", "--sync", wid, "key",
                              "--clearmodifiers", *["BackSpace"] * backspaces,
                              "ctrl+shift+v" if is_terminal else "ctrl+v"])
            GLib.timeout_add(200 + 30 * backspaces, lambda: done(True))
        else:
            self.paste_gnome(is_image, backspaces, done)
        return False

    def paste_gnome(self, is_image, backspaces, done):
        """Press the paste keys through GNOME itself; this works on Wayland."""
        # Linux key codes: Ctrl+V for images, Shift+Insert for text because it
        # works in both terminals and normal apps.
        keys = (29, 47) if is_image else (42, 110)
        name = "org.gnome.Mutter.RemoteDesktop"
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

            def call(path, interface, method, args=None):
                return bus.call_sync(name, path, interface, method, args, None,
                                     Gio.DBusCallFlags.NONE, 2000, None)

            session = call("/org/gnome/Mutter/RemoteDesktop", name, "CreateSession").unpack()[0]
            call(session, name + ".Session", "Start")
        except GLib.Error as error:
            self.paste_failed(error)
            done(False)
            return

        steps = [(14, True), (14, False)] * backspaces      # 14 = Backspace
        steps += [(keys[0], True), (keys[1], True), (keys[1], False), (keys[0], False)]

        def step():
            try:
                if steps:
                    code, pressed = steps.pop(0)
                    call(session, name + ".Session", "NotifyKeyboardKeycode",
                         GLib.Variant("(ub)", (code, pressed)))
                    return True
                call(session, name + ".Session", "Stop")
                done(True)
            except GLib.Error as error:
                self.paste_failed(error)
                done(False)
            return False

        GLib.timeout_add(15, step)

    def paste_failed(self, error):
        print("Automatic paste failed:", error.message, file=sys.stderr)
        note = Gio.Notification.new("Copied to clipboard")
        note.set_body("Press Ctrl+V to paste (Ctrl+Shift+V in a terminal).")
        self.send_notification("paste", note)

    @staticmethod
    def active_window():
        """(window id, is_terminal) of the focused X11 window, or None."""
        if IS_WAYLAND or not shutil.which("xdotool"):
            return None
        try:
            wid = subprocess.run(["xdotool", "getactivewindow"], capture_output=True,
                                 text=True, timeout=1, check=True).stdout.strip()
            name = subprocess.run(["xprop", "-id", wid, "WM_CLASS"], capture_output=True,
                                  text=True, timeout=1).stdout.lower()
        except FileNotFoundError:
            name = ""
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return None
        return wid, any(t in name for t in TERMINALS)


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
