# Clipboard History

A clipboard manager and text snippet tool for Linux, built for Ubuntu with GNOME. It saves what you copy so you can paste it again later, and inserts text you use often from a short abbreviation or a keyboard shortcut.

## Why use it

The normal clipboard holds only one item: copy something new and the previous one is gone. Clipboard History keeps your recent copies and saves you from retyping the same addresses, replies and commands.

## Features

**Clipboard history**

- Keeps your last 100 copied texts and images
- Press `Ctrl+Alt+V` to open it, pick an item, and it is pasted into the app you were using
- Search through copied text
- Pin items to keep them at the top. Pinned items do not count towards the 100
- Delete single items, or clear everything except pinned ones

**Snippets**

- Save any text, including several lines
- Type an abbreviation such as `;addr` and it is replaced with the full text
- Or give a snippet its own keyboard shortcut. The app warns you if the keys are already taken
- After inserting a snippet, the app puts your previous clipboard content back

## Install

### From the Debian package (recommended)

In the project folder, run:

```bash
sudo apt install ./clipboard-history_1.0.0_all.deb
```

Then open **Clipboard History** from the applications menu once, or log out and back in. It then starts automatically at each login.

### From the Python script

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 libglib2.0-bin xdotool x11-utils xinput
/usr/bin/python3 clipboard_history.py --install
```

This installs for your user only, starts the app and adds the `Ctrl+Alt+V` shortcut.

## How to use

| To do this | Do this |
| --- | --- |
| Open the history | Press `Ctrl+Alt+V` |
| Move through the list | `Up` / `Down` arrows |
| Paste the selected item | `Enter`, or click it |
| Close the window | `Esc`, or click outside it |
| Create a snippet | Open the **Snippets** tab and click **New** |

A snippet needs an abbreviation, a shortcut, or both. An abbreviation needs at least 2 characters and no spaces, and one abbreviation cannot be the start of another.

## Shortcut creator

Give any snippet its own keyboard shortcut. Pressing it pastes that text into the app you are using.

1. Press `Ctrl+Alt+V` and open the **Snippets** tab.
2. Click **New** and enter the text.
3. Next to **Shortcut**, click **Click to set** and press your keys, for example `Ctrl+Alt+E`. Press `Esc` to cancel.
4. Click **Save**.

To change or delete a shortcut, click the edit button beside the snippet. **Remove** clears the shortcut, and **Delete snippet** deletes the whole snippet. Click **Save** after removing a shortcut.

- Use `Ctrl`, `Alt` or `Super` with another key, or a function key such as `F9`
- Keys already used by GNOME or another snippet are rejected
- The app must be installed, and shortcuts work only with GNOME
- Shortcuts insert text only. To open apps or run commands, use GNOME's **Settings → Keyboard** custom shortcuts

## Abbreviations on Wayland

On Wayland, the app needs permission to read the keyboard before it can spot abbreviations. Click **Allow** on the Snippets tab.

**Note:** this permission lets every program you run read your key presses, not only this one. Snippet keyboard shortcuts work without it.

## Privacy

- Everything stays on your computer in `~/.local/share/clipboard-history/`
- The history is **not encrypted**. Its folder is readable only by your user account
- Copies that password managers mark as secret are skipped. Other passwords you copy are saved, so delete them from the history
- To spot abbreviations, the app keeps only the last few typed characters in memory and never saves them

## Settings

Edit these values near the top of `clipboard_history.py`, then run `--install` again. This applies to the Python script install.

| Setting | Default | Meaning |
| --- | --- | --- |
| `MAX_ITEMS` | `100` | Number of unpinned items to keep |
| `MAX_TEXT_BYTES` | `1_000_000` | Larger text copies are ignored |
| `SHORTCUT` | `<Control><Alt>v` | Keys that open the history |

## Uninstall

If you installed the Debian package:

```bash
clipboard-history --uninstall        # removes your shortcuts
sudo apt remove clipboard-history
```

If you installed from the script:

```bash
/usr/bin/python3 clipboard_history.py --uninstall
```

Your history and snippets are kept. Add `--purge` to the `--uninstall` command to delete them too.

## Requirements and limits

- Ubuntu or a similar system with GNOME and Python 3.8 or newer
- Keyboard shortcuts are set up through GNOME settings. On other desktops, add them yourself
- Works on X11 and Wayland
