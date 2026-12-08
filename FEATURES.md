# ESP32-C3 Macro Controller & EC11 Rotary Dial — Complete Feature Catalog

> **Comprehensive feature documentation for the ESP32-C3 Bluetooth Low Energy (BLE) Macro Controller & Rotary Dial Companion.**

---

## 📑 Table of Contents
1. [Executive Summary & Architecture](#1-executive-summary--architecture)
2. [Hardware & Firmware Capabilities (ESP32-C3 Super Mini)](#2-hardware--firmware-capabilities-esp32-c3-super-mini)
3. [EC11 Rotary Dial System & Operating Modes](#3-ec11-rotary-dial-system--operating-modes)
4. [Hardware Shortcut Macro System (5-Button Pad)](#4-hardware-shortcut-macro-system-5-button-pad)
5. [Game Mode Controller (Virtual D-Pad)](#5-game-mode-controller-virtual-d-pad)
6. [ESP32 OLED User Interface & Navigation](#6-esp32-oled-user-interface--navigation)
7. [Desktop Transparent Glass HUD Overlay (pywebview)](#7-desktop-transparent-glass-hud-overlay-pywebview)
8. [Web Companion Management Control Center (`http://127.0.0.1:8750`)](#8-web-companion-management-control-center-http1270018750)
9. [BLE GATT Communication & Security Protocol](#9-ble-gatt-communication--security-protocol)
10. [Windows Automation & System Integrations](#10-windows-automation--system-integrations)
11. [Installation, Deployment & Tooling](#11-installation-deployment--tooling)
12. [Hardware Pinout & Specifications](#12-hardware-pinout--specifications)

---

## 1. Executive Summary & Architecture

The **PC Controller** is a dual-component hybrid hardware/software system designed to give users tactile physical controls over their Windows PC workflow:
1. **Physical Embedded Device:** ESP32-C3 Super Mini microcontroller featuring an EC11 incremental rotary encoder with push button, a 5-button macro matrix, a 0.96" SSD1306 128x64 OLED display, and an ADC battery voltage monitor.
2. **Windows Companion Service:** Python 3 daemon that communicates over Bluetooth Low Energy (BLE GATT), executes low-level Windows API commands (`user32`, `kernel32`, `dwmapi`, `pycaw`), renders an always-on-top transparent glass HUD, and serves a modern Apple-style web configuration dashboard.

```
+-------------------------------------------------------------+
|                     ESP32-C3 Hardware                       |
|  - EC11 Rotary Encoder (Quadrature Gray code decoding)      |
|  - 5-Button Tactile Keypad (Centre + 4 Directions)          |
|  - 128x64 I2C OLED Display (Realtime GUI & Feedback)        |
|  - Battery Voltage Divider (16x ADC oversampling)           |
+------------------------------+------------------------------+
                               |
                   BLE GATT (Encrypted / HMAC)
                               |
+------------------------------v------------------------------+
|               Windows Companion (Python 3)                  |
|  - BLE Service Link (Bleak WinRT COM MTA)                   |
|  - Dedicated Thread Worker Queue (Zero-lag event dispatch)  |
|  - Win32 API Engine (Volume, brightness, key injection)     |
|  - Local REST API + SSE Broadcaster (Port 8750)             |
+---------------+------------------------------+--------------+
                |                              |
+---------------v--------------+ +-------------v--------------+
|   Desktop Transparent HUD    | |  Web UI Management Center  |
|  - Always-on-top glass OSD   | |  - Real-time sliders       |
|  - Never steals window focus | |  - Dial mode customizer    |
|  - 8-point snap or drag-drop | |  - Macro sequence editor   |
+------------------------------+ +----------------------------+
```

---

## 2. Hardware & Firmware Capabilities (ESP32-C3 Super Mini)

* **Microcontroller Core:**
  * 32-bit RISC-V single-core processor running at up to 160 MHz.
  * Native USB CDC on boot enabled (`GPIO 20/21` dedicated to I2C/Button matrix without conflict).
  * Bluetooth 5.0 Low Energy (BLE) peripheral server advertising as `PC_Controller_C3`.
* **EC11 Incremental Rotary Encoder Handling:**
  * Hardware interrupt-driven (`attachInterrupt` on `PIN_ENC_A` and `PIN_ENC_B`).
  * 16-state Gray code state-transition table (`ENC_TABLE`) executed in RAM (`IRAM_ATTR`).
  * Thread-safe critical sections (`portENTER_CRITICAL_ISR` / `portEXIT_CRITICAL_ISR`).
  * Selectable encoder resolution: **Full-step** (4 transitions/click) or **Half-step** (2 transitions/click) saved in NVS/Preferences.
* **Integrated Push-Switch Debouncing:**
  * Software state-machine debouncer (35ms threshold).
  * Distinct dual-action detection:
    * **Short Click:** Pressed and released in under 500ms.
    * **Long Press:** Held for 500ms or longer.
* **5-Button Macro Matrix:**
  * Non-blocking button scanning with 25ms debounce filtering.
  * Centre button supports both short-click and long-press (>700ms) for navigation and home shortcuts.
  * 4 directional outer buttons provide instant response with zero cross-talk.
* **OLED Display Subsystem:**
  * Driven by high-performance hardware I2C bus (`Wire`) clocked at 400 kHz.
  * Powered by `U8g2` graphics library in full-buffer mode.
  * 6 custom 24x24 monochrome bitmap icons for the graphical carousel menu.
  * Hardware contrast adjustment with persistent NVS storage.
* **Battery Monitoring Subsystem:**
  * Built-in voltage divider monitoring on `GPIO 0`.
  * 16-sample ADC averaging to eliminate electrical switching noise.
  * Linear calibration mapping: 3.4V (0%) to 4.2V (100%).
  * Telemetry reporting: battery percentage and voltage broadcasted via BLE status packet (`st`) every 1000ms.

---

## 3. EC11 Rotary Dial System & Operating Modes

### 3-State Operating Logic
The knob features a seamless 3-state state machine designed to minimize unnecessary clicks while preserving full desktop navigation:

1. **`STATE_SCROLL` (Default / Idle Mode):**
   * Turning the knob acts as an ultra-smooth **mouse wheel scroll** (Up/Down).
   * Works globally across any active application, document, browser, or game.
2. **`STATE_SELECT` (Full Dial Selection Mode):**
   * **Clicking the knob once** opens the On-Screen Radial Dial HUD.
   * Turning the knob cycles through the configured tool slices (1 detent = 1 slice).
   * Visual and haptic feedback with real-time OLED sync.
3. **`STATE_ADJUST` (Active Tool Adjustment):**
   * Clicking a selected interactive tool locks it into adjustment mode.
   * Turning the knob increments or decrements the tool's parameter.
   * Clicking again triggers the tool's primary action (e.g. Mute, Like, Play/Pause, Paste, Reset).
   * **Direct Custom Launches:** Clicking an App, Folder, Website, or Shortcut instantly executes the target and auto-hides the HUD.
4. **Auto-Timeout & Long-Press Escape:**
   * An intelligent inactivity timer (1.4s to 3.5s) automatically returns the dial to `STATE_SCROLL` and hides the HUD.
   * A **Long-press (>500ms)** at any moment immediately cancels and resets to `STATE_SCROLL`.

---

### Built-in Interactive Tools

| Tool | Icon | Detent Turn (CW / CCW) | Knob Short Click | Features |
| :--- | :---: | :--- | :--- | :--- |
| **Volume Mixer** | 🔊 | Adjusts Windows master volume (±2% per detent) | Toggle Master Mute / Unmute | Synchronized with Windows Core Audio via `pycaw`/COM |
| **Display Brightness** | ☀️ | Adjusts monitor brightness (±5% per detent) | Reset to 50% | WMI Monitor Brightness integration |
| **Reels / Shorts Jog** | 📱 | Jump to Next / Previous video (`Down`/`Up` Arrow) | Like video (`L` key) | Optimized for Instagram Reels, YouTube Shorts, and TikTok |
| **Media Controls** | 🎵 | Next / Previous track (`VK_MEDIA_NEXT/PREV`) | Play / Pause toggle | Standard Windows Multimedia API |
| **Smart Clipboard** | 📋 | Cycle through 15 recent copied snippets | Paste selected snippet (`Ctrl + V`) | Real-time Win32 clipboard monitoring; snippet preview on HUD |
| **Undo / Redo & Save** | ↩️ | Turn CCW: Undo (`Ctrl+Z`), Turn CW: Redo (`Ctrl+Y`) | Quick Save (`Ctrl + S`) | Productivity accelerator for code and design software |
| **Zoom & Scrub** | 🔍 | Precision zoom in / out (10% steps) | Reset zoom to 100% (`Ctrl + 0`) | Dual-injection: `Ctrl + +/-` keys AND `Ctrl + MouseWheel` |
| **Browser Tab Switcher** | 📑 | Turn CW: Next Tab (`Ctrl+Tab`), CCW: Prev Tab | Close active tab (`Ctrl + W`) | Tab switching without removing hands from knob |

---

### Custom Dial Options Customizer
Users can customize their dial menu with between **4 and 12 options**:
* **Add Custom Applications:** Select any `.exe` or `.lnk`.
* **Automatic High-Resolution Icon Extraction:** Companion automatically extracts the official `.ico` from binaries using Win32 `ExtractIconExW` and converts it to a base64 PNG data URI.
* **Custom Icon Upload:** Upload custom PNG, JPG, SVG, ICO, or WEBP images, or pick an emoji.
* **Add Folders & Websites:** Instant folder explorer navigation or URL launching.
* **Hardware Shortcut Aliases:** Bind any of the 4 hardware macro slots to a dial slice.
* **Windows Control Actions:** Add dedicated slices for Minimize All or Close All.
* **Visual Palette Customization:** Choose from 8 accent theme colors per slice.

---

## 4. Hardware Shortcut Macro System (5-Button Pad)

The controller retains its dedicated 5-button tactile interface (Centre, Top, Right, Bottom, Left).

### Slot Types & Execution Capabilities
1. **Website Mode:** Launches specified URL in Windows default web browser (`http://` or `https://` validated).
2. **Application / File Mode:** Launches `.exe`, `.lnk`, `.bat`, or opens document files with custom command-line arguments and working directory context.
3. **Folder Mode:** Opens any absolute folder directory directly in Windows File Explorer.
4. **Launch Group Mode (Multi-App Sequencing):**
   * Executes a sequential list of websites, applications, and directories.
   * Individual delay timers (0 to 60 seconds) between launches to prevent CPU spikes.
   * Individual item enable/disable checkboxes.
   * Real-time launch progress reporting sent back to the ESP32 OLED (e.g., `1/4`, `2/4`).
5. **Windows Control Actions:**
   * **Minimize All Windows:** Cleanly minimizes all eligible windows (`ShowWindowAsync(SW_SHOWMINIMIZED)`).
   * **Restore All Windows:** Restores previously minimized windows to their original positions.
   * **Close All Applications:** Sends polite `WM_CLOSE` messages to all user-facing desktop windows without killing processes, ensuring unsaved work dialogs remain intact.
   * **Immediate Shut Down:** Triggers fast kernel shutdown (`shutdown /s /f /t 0`).
   * **Restart PC:** Triggers immediate system restart (`shutdown /r /f /t 0`).

### Critical Safety Confirmation
For high-risk actions (Shutdown, Restart, Close All):
* OLED screen shifts to `S_CONFIRM` display: *"Are you sure?"*.
* User has an 8-second window to confirm by pressing the Centre button.
* If confirmed, an on-device countdown screen (`S_CANCEL`) appears allowing abort before execution.

---

## 5. Game Mode Controller (Virtual D-Pad)

Selecting **Game Mode** on the ESP32 OLED converts the controller into an ergonomic gaming macro pad:
* **Simultaneous Key Injections:**
  * **Top Button:** Press/Release sends `VK_UP` + `VK_W`.
  * **Bottom Button:** Press/Release sends `VK_DOWN` + `VK_S`.
  * **Left Button:** Press/Release sends `VK_LEFT` + `VK_A`.
  * **Right Button:** Press/Release sends `VK_RIGHT` + `VK_D`.
  * **Centre Button:** Short press sends `VK_RETURN` + `VK_SPACE` (Action/Jump).
* **Firmware OLED Visualization:**
  * Real-time on-screen graphical D-pad drawing active button presses with inverted fill highlights.
* **Safe Exit:**
  * Holding the Centre button sends an "all keys up" release packet and cleanly returns to the main menu.

---

## 6. ESP32 OLED User Interface & Navigation

The 128x64 OLED display features a responsive menu driven by the centre button and directional pad:

| Screen | Description | User Controls |
| :--- | :--- | :--- |
| **`S_HOME`** | Displays digital clock (PC time + TZ synced), battery % + icon, connection status, active dial mode, and toast notifications. | **Centre Button:** Open Main Menu |
| **`S_MENU`** | 6-item carousel with 24x24 monochrome icons: Shortcuts, Game Mode, Dial Controller, Status, Settings, About. | **L/R or U/D:** Navigate carousel<br>**Centre Click:** Select option<br>**Centre Hold:** Return Home |
| **`S_SHORT`** | 4-quadrant screen displaying the 4 active macro slot labels (e.g. WORK, MIN ALL, CLOSE, SHUTDN). | **Outer Buttons:** Trigger slot<br>**Centre Click:** Menu<br>**Centre Hold:** Home |
| **`S_GAME`** | Graphical D-pad indicator with live tactile keypress feedback. | **Outer Buttons:** WASD/Arrows<br>**Centre Click:** OK / Space<br>**Centre Hold:** Exit to Menu |
| **`S_DIAL`** | Shows active dial tool, numeric percentage, and a dynamic horizontal gauge bar. | **Turn Knob:** Live adjust<br>**Centre or Left:** Return to Menu |
| **`S_STATUS`** | Connection diagnostic screen showing BLE link state, device MAC ID, and battery voltage/%. | **Centre:** Return to Menu |
| **`S_SET`** | Device settings list: Pair with PC, Forget PC, Brightness (Contrast), Reboot, Back. | **Up/Down:** Navigate<br>**Centre/Right:** Activate |
| **`S_PAIR`** | Displays the randomly generated 6-digit one-time pairing code. | **Centre or Left:** Exit pairing mode |
| **`S_CONFIRM`** | Safety confirmation dialog with target action name and 8-second timeout. | **Centre:** Confirm<br>**Any other:** Abort |
| **`S_CANCEL`** | Shutdown cancellation screen with live second-by-second countdown. | **Centre:** Cancel shutdown |
| **`S_ABOUT`** | System version info: Firmware revision, device MAC, hardware profile. | **Centre:** Return to Menu |

---

## 7. Desktop Transparent Glass HUD Overlay (pywebview)

A custom, hardware-accelerated floating HUD built using Microsoft Edge WebView2 (`pywebview`):

* **Aesthetic Design:**
  * Frosted glass card architecture (`backdrop-filter: blur(30px) saturate(220%)`).
  * Specular top and side shines mimicking macOS/iOS Control Center styling.
  * Active tool glow and smooth cubic-bezier spring scaling animations.
* **Windows Window Manager Integration:**
  * **Always-On-Top:** `WS_EX_TOPMOST` window flag with background watchdog thread ensuring the overlay stays above all desktop apps.
  * **No Taskbar Clutter:** `WS_EX_TOOLWINDOW` removes the application icon from the Windows taskbar and Alt+Tab switcher.
  * **Zero Focus Stealing:** `WS_EX_NOACTIVATE` allows the overlay to display and animate without stealing keyboard or mouse focus from games, IDEs, or video players.
* **Flexible Desktop Placement:**
  * **Interactive Drag-Handle Pill:** Click and drag the handle bar at the top of the HUD to position it anywhere across multiple monitors.
  * **8 Quick Snap Presets:** Screen Center, Top Center (default), Top Left, Top Right, Bottom Left, Bottom Center, Bottom Right, or Custom (X, Y).
* **Live SSE State Synchronization:**
  * Connected to companion's Server-Sent Events stream (`/api/dial_events`) for sub-millisecond updates without polling.

---

## 8. Web Companion Management Control Center (`http://127.0.0.1:8750`)

The web configuration UI provides complete control over every parameter of the hardware:

### Security & Privacy
* Strictly bound to `127.0.0.1` (localhost only) — completely invisible to the external local network.
* Protected by cryptographic token authentication (`X-Token`).
* Configuration modifications stored atomically with automatic `.bak` backups to prevent corruption.

### Dashboard Tabs & Modules
1. **Control Center & Dial Tab:**
   * **Real-time Live Sliders:** Visual volume and display brightness capsules that update bidirectionally when the knob is turned or when adjusted on screen.
   * **Media / Transport Card:** Play/pause and track skipping controls.
   * **Tactile Knob 3D Simulator:** Interactive on-screen dial with virtual notches and detent buttons to test the rotation and HUD without hardware attached.
   * **Encoder Sensitivity Switch:** Switch between Full-step (4 transitions) and Half-step (2 transitions) on the fly.
   * **Screen Placement Selector:** One-click snapping of the floating HUD and "Open & Drag" mode.
   * **Live Smart Clipboard Stack:** Visual stack of recently copied Windows clipboard snippets.
   * **Custom Dial Options Manager:** Add, edit, remove, reorder, and configure up to 12 dial tools with custom colors, paths, and icons.
2. **Shortcuts Pad Tab:**
   * Visual representation of the 4 outer buttons matching physical layout.
   * Full editors for Name, OLED Label (up to 8 characters), Type, URLs, Paths, and Arguments.
   * Native Windows File and Folder browser dialogs.
   * Multi-app Launch Group editor with delay controls.
   * Direct "Test" button to trigger actions from the browser.
3. **Pairing & Activity Tab:**
   * One-click PIN pairing interface.
   * Connection diagnostic card (BLE link status, battery telemetry).
   * Live scrolling Activity Log table capturing timestamps, sources (hardware/UI/dial), triggered actions, and execution results.

---

## 9. BLE GATT Communication & Security Protocol

### GATT Specifications
* **Primary Service UUID:** `4fafc201-1fb5-459e-8fcc-c5c9c331914b`
* **Control Characteristic UUID:** `beb5483e-36e1-4688-b7f5-ea07361b26a8`
  * Permissions: Read, Write, Write Without Response, Notify, Indicate.
* **Message Framing:** Newline-delimited JSON payloads (`\n`).

### Cryptographic Authentication & Anti-Replay Security
1. **Out-of-Band Pairing:**
   * Firmware generates a cryptographically random 6-digit PIN (`esp_random()`).
   * Key derivation: $K = \text{SHA-256}(\text{PIN} \parallel \text{nonce})$.
   * 32-byte master secret $S$ exchanged securely using XOR masking and HMAC verification.
   * Master secret is persisted in ESP32 Non-Volatile Storage (`Preferences`).
2. **Session Handshake:**
   * Two-way nonce exchange (`sessionN` from PC, `myCn` from ESP32).
   * PC and Device authenticate each other via HMAC-SHA256 challenges before any command execution is allowed.
3. **Command Authentication:**
   * Every command packet includes a strictly incrementing sequence counter (`seq`).
   * Verified by calculating $\text{HMAC-SHA-256}(\text{Secret}, \text{sessionN} : \text{seq} : \text{payload})$.
   * Replay attacks are cryptographically impossible.
   * Constant-time byte comparisons (`ctEq`) protect against side-channel timing attacks.

---

## 10. Windows Automation & System Integrations

* **Core Audio System:** Direct COM/WASAPI integration via `pycaw` for seamless volume control and mute detection without requiring third-party drivers.
* **Display Automation:** WMI Monitor Brightness interface called via non-blocking PowerShell child processes.
* **Process & Window Enumeration:**
  * Uses Windows `EnumWindows`, `GetWindowLongPtrW`, and `DwmGetWindowAttribute` to detect legitimate user windows.
  * Filters out cloaked windows, desktop wallpaper workers (`Progman`, `WorkerW`), system trays, and background processes (`searchhost.exe`, `shellexperiencehost.exe`).
* **Input Emulation:** Hardware-level scan codes mapped via `user32.MapVirtualKeyW` and injected using `user32.keybd_event` and `user32.mouse_event`.
* **Clipboard Automation:** Thread-safe Win32 clipboard opening (`OpenClipboard`), memory allocation (`GlobalAlloc`), and unicode text extraction (`CF_UNICODETEXT`).

---

## 11. Installation, Deployment & Tooling

* **`install.bat`:**
  * Checks for Administrator privileges.
  * Automatically detects `pythonw.exe` across standard Python installations.
  * Adds inbound Windows Firewall rules for companion ports.
  * Prompts for optional Windows startup configuration.
  * Launches `make_shortcuts.ps1` to place clean shortcuts on the desktop.
* **`start_silent.vbs`:** Launches the companion completely hidden in the background without opening a terminal window.
* **`run_with_console.bat`:** Launches the companion with full verbose debugging logs in a visible console.
* **`flash_com5.bat`:** 1-click compile and flash script utilizing `arduino-cli`:
  * Updates ESP32 core index.
  * Automatically installs missing libraries (`U8g2`, `ArduinoJson 7.x`).
  * Compiles with `CDCOnBoot=cdc` enabled.
  * Flashes to COM5 at high speed.
* **`test_ble.py`:** Standalone Python script utilizing `BleakScanner` to diagnose BLE radio advertisements and verify device discovery.

---

## 12. Hardware Pinout & Specifications

### ESP32-C3 Super Mini Pinout Mapping

| Component | Pin / Signal | ESP32-C3 GPIO | Mode | Description |
| :--- | :--- | :--- | :--- | :--- |
| **OLED (SSD1306 128x64)** | SDA | `GPIO 20` | I2C Data | Hardware I2C Data line |
| **OLED (SSD1306 128x64)** | SCL | `GPIO 5` | I2C Clock | Hardware I2C Clock line |
| **Centre Button** | Pin 0 | `GPIO 3` | `INPUT_PULLUP` | Menu / Select / Hold for Home |
| **Top Button** | Pin 1 | `GPIO 21` | `INPUT_PULLUP` | Slot 0: Work Mode / Game UP |
| **Right Button** | Pin 2 | `GPIO 1` | `INPUT_PULLUP` | Slot 1: Minimize All / Game RIGHT |
| **Bottom Button** | Pin 3 | `GPIO 2` | `INPUT_PULLUP` | Slot 2: Close All Apps / Game DOWN |
| **Left Button** | Pin 4 | `GPIO 10` | `INPUT_PULLUP` | Slot 3: Shutdown PC / Game LEFT |
| **EC11 Encoder Phase A** | Pin A (CLK) | `GPIO 4` | `INPUT_PULLUP` | Quadrature clock (interrupt-driven) |
| **EC11 Encoder Phase B** | Pin B (DT) | `GPIO 6` | `INPUT_PULLUP` | Quadrature direction signal |
| **EC11 Push Switch** | Pin SW | `GPIO 7` | `INPUT_PULLUP` | Integrated knob click / long press |
| **Battery Voltage Monitor** | Analog ADC | `GPIO 0` | `INPUT` (11dB) | Voltage divider analog measurement |
| **Power & Ground** | VCC / GND | `3.3V` / `GND` | Power | System power rails |

---
*Document generated for PC Controller project firmware v2.0.0-EC11 & Windows Companion.*
