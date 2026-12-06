# Glider Console

A standalone GUI for talking to Slocum gliders over the Freewave serial link
(COM port, 115200-8N1, no flow control) during lab testing and field
operations. No internet connection is required at any point — everything
runs locally.

This replaces the ZOC terminal macros (`SlocumGliderG3_LAB_ONLY.zoc`) that
were previously used for this, with the same set of commands reorganized
into a GUI that's easier to grow over time (file transfer and glider-data
visualization are planned next).

## Running

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run.sh
```

On Linux, your user usually needs to be in the `dialout` group to access
serial ports without sudo:

```bash
sudo usermod -aG dialout $USER   # then log out/in
```

### Desktop launcher (Ubuntu/GNOME)

To get a one-click icon you can pin to the dock:

```bash
./desktop/install.sh
```

Then open Activities, search "Glider Console", right-click its icon and
choose **Add to Favorites** to pin it to the sidebar.

## Using it

1. Pick the serial port the Freewave radio shows up as (`Refresh` if it's
   not listed yet) and click **Connect**. Baud defaults to 115200. A
   USB-to-serial adapter, if one is plugged in, is auto-detected and
   pre-selected.
2. The red **Ctrl-C (Break)** button next to Connect sends a raw Ctrl-C
   (0x03) the instant you click it — this is what breaks a booting glider
   into the Pico boot shell before GliderDOS auto-starts, a narrow timing
   window right after power-up. Typing Ctrl+C into the command box does
   **not** do this — your OS treats that as Copy, same as in any text
   field — so this is a dedicated button rather than a keystroke.
3. The blue **Take Control** button automates the handshake used right
   after power-up or surfacing. Click it any time (even before the glider
   finishes booting) and it:
   1. Watches the incoming stream for the glider's own prompt (`...to type
      a control-C to terminate the sequence`) — it does **not** send
      anything until it sees that line, so it's safe to press early and
      just leave it watching.
   2. Only then sends Ctrl-C, resending every 3s in case the first one is
      mistimed, until it sees the glider's `Heard a Control-C`
      confirmation.
   3. Automatically sends `callback 30`.

   If it doesn't see the boot prompt within 90s, or doesn't hear the
   Control-C confirmation within 20s of sending it, it gives up and tells
   you rather than guessing.
4. Command buttons are grouped into tabs on the right (Status, Ballasting,
   Reporting, etc.) mirroring the old ZOC macro groups.
   - A plain button sends its command immediately.
   - A button whose tooltip ends in "(fills input, not sent)" only fills
     the command box — finish/check the command, then press Enter. This
     matches buttons in the original ZOC file that didn't auto-send either
     (e.g. templates like `zs ...`, `put c_de_oil_vol ...`).
   - Buttons in red ask for confirmation first (`exit reset`,
     `boot app`, arming the weight drop, etc.) — anything hard to undo.
3. The command line at the bottom supports Up/Down for command history.
4. Check **Log session to file** to record the full session (sent and
   received) with timestamps under `logs/`, for lab-test records.

## Customizing the buttons

Edit `glider_console/config/buttons.json` — no code changes needed. Each
group is `{"name": ..., "buttons": [...]}`; each button is:

```json
{ "label": "put de_oil_vol 0", "command": "put c_de_oil_vol 0", "cr": true }
```

- `cr: true` sends the command immediately with a trailing carriage return
  (what GliderDOS expects).
- `cr: false` just fills the input box, for commands you want to
  review/complete before sending.
- `confirm: true` (optional) adds a yes/no prompt before sending.
- `raw: true` (optional) sends `command` exactly as-is, with no carriage
  return added — for control characters rather than text, e.g.
  `{ "label": "Ctrl-C", "command": "\u0003", "raw": true }`. `cr` is
  ignored when `raw` is set.

Reorder buttons/groups freely, or use the **Reload Buttons** toolbar button
to pick up config changes without restarting the app.

To temporarily hide a whole group (e.g. a sensor you don't currently carry)
without deleting it, add `"enabled": false` to that group instead of
removing it — see the `MicroRider` group for an example.

## Roadmap

- File transfer (ZMODEM `zs`/`zr`, XMODEM) with progress UI.
- Live glider-data visualization (dive profiles, sensor plots).
- Windows build (same codebase; packaged with PyInstaller).
