<div align="center">

# PC Macro Controller

**Wireless BLE Macro Pad, EC11 Rotary Dial, OLED Display, Floating Glass HUD & Web Control Center for Windows**

[![License: MIT](https://img.shields.io/badge/License-MIT-007aff?style=for-the-badge)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=for-the-badge&logo=windows)](windows_companion/)
[![MCU: ESP32-C3](https://img.shields.io/badge/MCU-ESP32--C3%20Super%20Mini-E7352C?style=for-the-badge&logo=espressif)](firmware/esp32c3_controller/)
[![Protocol: BLE 5.0](https://img.shields.io/badge/BLE%205.0-GATT-0082FC?style=for-the-badge&logo=bluetooth)](firmware/esp32c3_controller/BLE_PLAN.md)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](windows_companion/controller.py)

<br/>

<img src="assets/pc-macro-controller-hero-4k.png" alt="PC Macro Controller Hardware Hero" width="100%" />

</div>

---

## Interface Previews

<table align="center" width="100%">
  <tr>
    <th align="center" width="66%">Web Control Center (<code>127.0.0.1:8750</code>)</th>
    <th align="center" width="34%">On-Screen Radial Dial HUD</th>
  </tr>
  <tr>
    <td align="center" valign="middle">
      <img src="assets/dashboard.png" alt="PC Controller Web Control Center" width="100%" />
    </td>
    <td align="center" valign="middle">
      <img src="assets/dial.png" alt="On-Screen Radial Dial HUD" width="100%" />
    </td>
  </tr>
</table>

---

## Overview

**PC Macro Controller** pairs a compact **ESP32-C3 Super Mini** hardware unit with a **Windows Python Companion** service over **Bluetooth Low Energy (BLE GATT)**:

- **EC11 Rotary Encoder + Push Switch** — Hardware interrupt-driven Gray-code decoding (`Full-step` / `Half-step`) with a 3-state workflow (`Scroll` → `Select` → `Adjust`).
- **5-Button Tactile Macro Pad** — 4 directional shortcut slots + Centre button (menu/home) with customizable app groups, URLs, folders, and Windows system actions.
- **0.96" SSD1306 OLED Display** — 128×64 I2C display with custom 24×24 bitmap icons, live dial gauge, and battery telemetry.
- **Always-On-Top Glass HUD** — Translucent `pywebview` radial dial overlay (`hud.html`) that never steals window focus and supports drag-to-reposition or 8-point screen snapping.
- **Local Web Control Center** — Apple-inspired glassmorphism dashboard (`ui.html`) with live sliders, smart clipboard stack, knob simulator, and drag-and-drop macro/dial editor.
- **Encrypted BLE GATT Link** — Automatic reconnection, HMAC-authenticated local API, and real-time Server-Sent Events (SSE) sync.

> For a full technical breakdown of every subsystem, see **[FEATURES.md](FEATURES.md)**.

---

## System Architecture

```text
+-------------------------------------------------------------------+
|                     ESP32-C3 Super Mini                           |
|  EC11 Rotary Encoder  |  5-Button Matrix  |  128x64 I2C OLED      |
+---------------------------------+---------------------------------+
                                  |
                         BLE 5.0 GATT Link
                                  |
+---------------------------------v---------------------------------+
|                 Windows Companion (controller.py)                 |
|  Bleak WinRT Link  |  Win32 / pycaw Engine  |  REST + SSE (8750)  |
+----------------+--------------------------------+-----------------+
                 |                                |
+----------------v----------------+ +-------------v-----------------+
|   Floating Radial Dial HUD      | |   Web Control Center          |
|   hud_app.py + hud.html         | |   ui.html (127.0.0.1:8750)    |
+---------------------------------+ +-------------------------------+
```

---

## Hardware Architecture & Pinout (ESP32-C3 Super Mini)

<p align="center">
  <img src="assets/pc-macro-controller-exploded-4k.png" alt="PC Macro Controller Exploded Hardware View" width="100%" />
</p>

| Component | Signal | ESP32-C3 GPIO | Mode | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **OLED (SSD1306 128×64)** | SDA | `GPIO 20` | I2C | Hardware I2C (400 kHz) |
| **OLED (SSD1306 128×64)** | SCL | `GPIO 5` | I2C | Hardware I2C (400 kHz) |
| **Centre Button** | Pin 0 | `GPIO 3` | `INPUT_PULLUP` | Menu / Select / Long-press (>700ms) Home |
| **Top Button** | Pin 1 | `GPIO 21` | `INPUT_PULLUP` | Shortcut Slot 0 (e.g. Work Mode) |
| **Right Button** | Pin 2 | `GPIO 1` | `INPUT_PULLUP` | Shortcut Slot 1 (e.g. Minimize All) |
| **Bottom Button** | Pin 3 | `GPIO 2` | `INPUT_PULLUP` | Shortcut Slot 2 (e.g. Close All Apps) |
| **Left Button** | Pin 4 | `GPIO 10` | `INPUT_PULLUP` | Shortcut Slot 3 (e.g. Lock / Shutdown) |
| **EC11 Encoder** | Phase A (CLK) | `GPIO 4` | `INPUT_PULLUP` | Hardware interrupt (Gray-code table) |
| **EC11 Encoder** | Phase B (DT) | `GPIO 6` | `INPUT_PULLUP` | Hardware interrupt (Gray-code table) |
| **EC11 Switch** | Push (SW) | `GPIO 7` | `INPUT_PULLUP` | Short click / Long-press (>500ms) |
| **Battery Monitor** | ADC | `GPIO 0` | Analog Input | Voltage divider (16× oversampling) |
| **Ground** | Common | `GND` | Ground | Common ground for buttons, OLED & EC11 |

---

## EC11 Rotary Dial Modes

| Mode | Turning Knob (CW / CCW) | Short Click |
| :--- | :--- | :--- |
| **Volume Mixer** | Adjust master Windows volume (±2%) | Mute / Unmute |
| **Brightness** | Adjust display brightness (±5%) | Reset to 50% |
| **Reels & Shorts** | Next / Previous video (`Down` / `Up`) | Like (`L`) or Play/Pause |
| **Smart Clipboard** | Cycle recent clipboard snippets | Paste selected snippet (`Ctrl + V`) |
| **Undo / Redo** | Undo (`Ctrl + Z`) / Redo (`Ctrl + Y`) | Quick Save (`Ctrl + S`) |
| **Zoom & Scrub** | Precision Zoom In / Out (`Ctrl + Wheel`) | Reset Zoom (`Ctrl + 0`) |

---

## Quick Start

### 1. Clone the Repository
```bash
git clone https://github.com/riCk97306/pc-macro-controller.git
cd pc-macro-controller
```

### 2. Flash the ESP32-C3 Firmware
1. Install **Arduino IDE** (or `arduino-cli`) with the **ESP32** board package (`esp32:esp32:esp32c3`) and the **U8g2** library.
2. Open [`firmware/esp32c3_controller/esp32c3_controller.ino`](firmware/esp32c3_controller/esp32c3_controller.ino) and upload to your ESP32-C3 Super Mini (or update the COM port in [`flash_com5.bat`](flash_com5.bat) and run it).
3. Power on the board — it advertises over BLE as `PC_Controller_C3`.

### 3. Set Up the Windows Companion
1. Ensure **Python 3.10+** and **Bluetooth** are enabled on Windows 10/11.
2. Run [`windows_companion/install.bat`](windows_companion/install.bat) to install dependencies, add local firewall rules, and create desktop shortcuts.
3. Launch using [`windows_companion/run_with_console.bat`](windows_companion/run_with_console.bat) (debug console) or [`windows_companion/start_silent.vbs`](windows_companion/start_silent.vbs) (silent background).
4. Open **`http://127.0.0.1:8750`** in your browser to pair and customize your buttons and dial.

---

## Repository Structure

```text
├── assets/
│   ├── pc-macro-controller-hero-4k.png            # 4K hardware hero render
│   ├── pc-macro-controller-exploded-4k.png        # 4K exploded hardware view
│   ├── dashboard.png                              # Web Control Center screenshot
│   └── dial.png                                   # Radial Dial HUD screenshot
├── firmware/
│   └── esp32c3_controller/
│       ├── BLE_PLAN.md                            # BLE GATT service & characteristic notes
│       └── esp32c3_controller.ino                 # ESP32-C3 firmware (OLED, EC11, 5 buttons, BLE)
├── windows_companion/
│   ├── controller.py                              # Core BLE service, Win32 API & REST/SSE server
│   ├── dial_overlay.py                            # Radial Dial & Mini OSD overlay engine
│   ├── hud_app.py                                 # pywebview transparent glass HUD host
│   ├── hud.html                                   # Radial Dial HUD frontend
│   ├── ui.html                                    # Web Control Center frontend
│   ├── install.bat                                # Dependency, firewall & shortcut setup
│   ├── install_shortcuts.bat                      # Desktop / Start Menu shortcut installer
│   ├── make_shortcuts.ps1                         # PowerShell shortcut helper
│   ├── run_with_console.bat                       # Launch companion with console output
│   └── start_silent.vbs                           # Silent background launcher
├── flash_com5.bat                                 # Compile & flash firmware via arduino-cli
├── FEATURES.md                                    # Full feature catalog
└── LICENSE                                        # MIT License
```

---

## License

This project is licensed under the **MIT License** — see [LICENSE](LICENSE) for details.
