# Inkline

Draw with the S Pen on a Galaxy S24 Ultra, and the ink appears on the PC: as a see-through overlay over whatever is on the monitor, or in a window of its own, the Board. The phone shows your ink and the outline of the monitor, and nothing of the PC's screen. Clicks and keys go through the overlay to the program below.

Everything stays between the phone and the PC, over your own Wi-Fi network or a USB cable. There is no cloud and no account.

## What you need

- Windows 11, and a Galaxy S24 Ultra or another phone with a pen and Android 14 or newer.
- The PC and the phone on the same network.
- Only for the USB cable, if you want to use one: Android's `adb.exe`. It is in Google's [Platform Tools](https://developer.android.com/tools/releases/platform-tools). Inkline finds it in `ANDROID_HOME`, in `%LOCALAPPDATA%\Android\Sdk\platform-tools` and in `PATH`, and you can choose it in Settings.

## Install Inkline

### On the PC

1. Download `Inkline-0.1.0-windows.zip` from the [latest release](https://github.com/horvathandras333-netizen/inkline/releases/latest). Right-click it, choose **Extract all**, and keep the whole folder `Inkline` where you want it. `Inkline.exe` needs the files beside it.
2. Start `Inkline.exe`. It isn't signed, so Windows may show a warning first. It has no window of its own. Look for its icon, a white line on blue, in the tray at the right end of the taskbar. It may be behind the small arrow there.
3. A right-click on the icon opens the menu. On the first start the window "Pair a phone" opens as well.
4. In the menu, choose your monitor under **Monitor**.

### On the phone

1. On the phone, download `Inkline-0.1.0-android.apk` from the [latest release](https://github.com/horvathandras333-netizen/inkline/releases/latest).
2. Open the file. Android asks once whether this browser or file app may install apps. Allow it, go back, and choose **Install**. The app isn't from the Play Store and is signed with a test key, so Android may show a warning.

A newer version installs over an old one, and the phone stays paired.

## Connect over Wi-Fi

This is the usual way: start Inkline on the PC, open it on the phone, pair the two once, and draw. Steps 2 and 3 are needed once as well.

1. The PC and the phone have to be on the same network, and not on a guest network or a VPN. The phone does best on a 5 GHz or 6 GHz Wi-Fi, and the PC on a network cable.
2. Windows has to treat that network as private. Open Settings, **Network & internet**, then the properties of your network, and choose **Private network**. Inkline doesn't listen on public networks.
3. Windows Firewall has to let the phone in. This is needed once. Right-click Start, choose **Terminal (Admin)**, and paste these two commands, one after the other:

```powershell
New-NetFirewallRule -DisplayName "Inkline (ink)" -Direction Inbound -Action Allow -Profile Private -Protocol TCP -LocalPort 47800 -RemoteAddress LocalSubnet
New-NetFirewallRule -DisplayName "Inkline (discovery)" -Direction Inbound -Action Allow -Profile Private -Protocol UDP -LocalPort 5353 -RemoteAddress LocalSubnet
```

   Both rules hold for private networks only, and only for devices on your own network. Inkline never changes the firewall itself. If a rule is missing, Inkline says so and shows the command.

4. On the PC, start Inkline and choose **Phone**, then **Pair a phone** in the tray menu, if that window isn't open already.
5. On the phone, open Inkline, tap **Not connected** and choose your PC in the list. If it isn't listed, choose **Type the PC's address**. The tray menu on the PC shows the address under **Phone**.
6. Type the code that the PC shows. When the phone says **Code matches**, choose **Allow** on the PC.
7. Draw with the pen. The ink appears on the monitor that is chosen in the tray menu.

From then on the phone finds the PC by itself whenever both run.

## Or connect over a USB cable

You don't need this if Wi-Fi works. The cable needs no network and no firewall rule. This way was tested through wireless debugging only, never with a real cable.

1. Install Inkline on both as above. On the phone, open Settings, **About phone**, then **Software information**, and tap **Build number** seven times. In **Developer options**, which is now in Settings, switch on **USB debugging**. Plug the phone into the PC, and when the phone asks, tick **Always allow from this computer** and choose **Allow**.
2. On the PC, start Inkline. It makes the way through the cable by itself. If "Pair a phone" isn't open, choose **Phone**, then **Pair a phone** in the tray menu.
3. On the phone, open Inkline, tap **Not connected** at the top right and choose **PC on the USB cable**.
4. The PC shows a code of six digits. Type it on the phone.
5. When the phone says **Code matches**, choose **Allow** on the PC.

From then on the phone connects by itself whenever both run and the cable is plugged in. As long as it is plugged in, the phone uses the cable and not Wi-Fi.

## Use it

**On the phone.** Draw with the pen. Hold the pen's button to erase. Tap with two fingers to undo and with three to redo. Fingers never draw. The toolbar opens at the left edge: colours, sizes, undo, redo, clear, saving a picture on the PC, Ghost ink, showing or hiding the overlay, Overlay or Board, and the latency figures. The connection stands at the right edge, with the usual delay from the pen to the PC in milliseconds. A tap on it opens the connection panel.

**On the PC.** The tray menu has the monitor, the phone, Overlay or Board, Ghost ink, showing or hiding the overlay, the latency HUD, clear, save PNG, Settings and Quit. These hotkeys work whatever program is in front:

| Hotkey | What it does |
|---|---|
| Ctrl+Alt+Shift+H | Show or hide the overlay |
| Ctrl+Alt+Shift+C | Clear |
| Ctrl+Alt+Shift+Z | Undo |
| Ctrl+Alt+Shift+Y | Redo |
| Ctrl+Alt+Shift+G | Ghost ink, which fades out by itself |
| Ctrl+Alt+Shift+B | Switch between Overlay and Board |
| Ctrl+Alt+Shift+M | Next monitor |
| Ctrl+Alt+Shift+S | Save a PNG, also to the clipboard |
| Ctrl+Alt+Shift+L | Latency HUD |

A program in exclusive full screen hides every overlay. Set the game to borderless window. For OBS, capture the window "Inkline Board", or the whole monitor for the overlay.

## Record a drawing and replay it

1. On the phone, tap the connection at the right edge and switch on **Record**. A dot beside the connection shows that it records. Switch it off again when you are done.
2. The recording is a file that ends in `.ink`, in **Documents/Inkline** on the phone. Copy it to the PC, for instance with the phone's USB setting **File transfer** and the Explorer.
3. Drop the file on `Inkline.exe`. The drawing appears stroke by stroke on the monitor that is chosen in the tray menu, as fast as it was drawn, and goes away by itself. To end it sooner, right-click its icon beside the clock and choose **Stop the replay**. The phone isn't needed for that, and the Inkline in the tray keeps running.

In a terminal the same is `& ".\Inkline.exe" "C:\path\to\recording.ink"`. From the source, `..\.venv\Scripts\python -m inkline.replay --help` in the folder `pc` lists more: another monitor, another speed, or only a picture.

## Settings

**Settings** in the tray menu has the connection, line widths, Ghost ink, the folder for pictures, the hotkeys, and **Start with Windows**, which is off until you tick it. Inkline uses new settings at once: it begins again for a moment, and the phone comes back with your drawing.

All the others are in a text file, `%APPDATA%\Inkline\config.toml`. It holds only what you have changed. Every setting with its default and a note is in `_internal\config.toml` beside `Inkline.exe`. Don't change that one: copy the lines you want, with their `[section]`, into your own file, and start Inkline again.

## If something doesn't work

Inkline opens a window that says what is wrong and what to do, and the tray icon says it too. As long as something doesn't work, the tray menu has the entry **Something needs your attention**, which opens that window again. **Phone not connecting?** under **Phone** in the tray menu checks this PC and shows the help for both ways.

| What you see | What to do |
|---|---|
| The phone says "The PC didn't answer" | Start Inkline on the PC. Check that both are on the same network. If you use a cable, check that it is in and that USB debugging is on. Then look at **Phone not connecting?** on the PC. |
| "That isn't the code the PC shows" | Type the six digits that the PC shows now. After three wrong tries the phone says "Not paired". Choose the PC on the phone again, and the PC shows a new code. If pairing has closed on the PC by then, choose **Pair a phone** in the tray menu first. |
| "Windows Firewall keeps phones on your network out" | Add the two rules above. |
| "Inkline can't start" | Another program has a file of Inkline open. Start Inkline again in a moment. |
| "Inkline can't use port 47800" | Close the program that uses it, or choose another port in Settings. The firewall rule then needs that port as well, and Inkline shows the command. |
| "adb.exe wasn't found" | Install the Platform Tools, or choose `adb.exe` in Settings. |
| "No phone can connect over a USB cable" | Install the Platform Tools again, or choose another `adb.exe` in Settings. |
| The phone says "The last drawing couldn’t be read" | Its file was damaged. There is nothing to do: you have a new, empty drawing. |
| "The phone on the USB cable can't connect" | Unplug the phone and plug it in again. If another program uses port 47800 of the phone, close it. Inkline keeps trying. |
| "Another program already uses …" | Close the program that has that hotkey, or choose another one in Settings. |
| The phone says "The phone can't save this drawing" | Free some space on the phone. It saves the drawing as soon as it can. Until then don't close the app on the phone: what the PC hasn't received yet would be lost. |
| "The phone can't be saved" | Free some space on the PC, open pairing again, and pair the phone once more. |
| "Your phone has to be paired again" | On the phone, tap the connection, choose **Forget this PC**, and pair it again. |
| "… isn't connected, so the overlay is on …" | The chosen monitor is off. Switch it on, or choose another one in the tray menu. |

`Inkline.exe` writes problems to `%APPDATA%\Inkline\inkline.log`.

## Remove it

Untick **Start with Windows** in Settings, quit Inkline, and delete its folder and `%APPDATA%\Inkline`. Uninstall the app on the phone. In a terminal run as administrator, `Remove-NetFirewallRule -DisplayName "Inkline (ink)", "Inkline (discovery)"` takes the two rules away.

## Build it yourself

You need Python 3.12, a JDK 21 and the Android SDK with platform 36.

- `py --list` shows which versions of Python you have. If 3.12 is missing, `winget install Python.Python.3.12` gets it.
- `android\gradle.properties` names the folder of the JDK in the line `org.gradle.java.home`. If yours is somewhere else, change that line.
- Gradle finds the Android SDK through `ANDROID_HOME`. The third line below sets it for this window only.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r pc\requirements-dev.txt
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
.venv\Scripts\python tools\build_exe.py
cd android
.\gradlew.bat --no-daemon :app:assembleDebug
```

`build_exe.py` builds `dist\Inkline`, and Gradle builds `android\app\build\outputs\apk\debug\app-debug.apk`. To run the PC side from the source, use `..\.venv\Scripts\python -m inkline` in the folder `pc`. `.venv\Scripts\python tools\verify.py` runs every check, and the same with `--track pc` those without the phone.

[PROTOCOL.md](PROTOCOL.md) describes what the phone and the PC say to each other.

## Licences

Inkline uses Qt, PySide6, zeroconf and other open source software. [licenses/THIRD-PARTY-NOTICES.md](licenses/THIRD-PARTY-NOTICES.md) lists it with its licences.
