# ESP32-C3 Macro Controller & EC11 Rotary Dial

> **Wireless Bluetooth Low Energy (BLE) tactile macro pad, EC11 rotary dial, OLED status display, translucent Windows HUD overlay, and Apple-inspired Web Control Center.**

![License](https://img.shields.io/badge/License-MIT-blue.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)
![MCU](https://img.shields.io/badge/MCU-ESP32--C3%20Super%20Mini-E7352C.svg)
![Protocol](https://img.shields.io/badge/Protocol-BLE%205.0%20GATT-0082FC.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)

---

## Previews

### Web Companion Control Center (`http://127.0.0.1:8750`)
![Control Center Dashboard](assets/dashboard.png)

### On-Screen Radial Dial HUD & Mini OSD
![Radial Dial HUD](assets/dial.png)

---

## Overview

This project pairs a custom **ESP32-C3 Super Mini** hardware controller with a lightweight **Windows Python Companion** service over **BLE GATT**:

- **Tactile Hardware:** 5-button directional macro pad, an interrupt-driven **EC11 rotary encoder** with push switch, a **0.96" SSD1306 128x64 OLED** display, and battery voltage telemetry.
- **On-Screen Radial Dial & Mini OSD:** Always-on-top frosted-glass overlay (`pywebview` + `dial_overlay.py`) that never steals window focus.
- **Web Control Center:** Local Apple-style glassmorphism dashboard (`ui.html`) for configuring macro slots, dial slices, app/URL launchers, and live system sliders.
- **Zero-Lag BLE Link:** Encrypted / HMAC-authenticated BLE GATT service (`PC_Controller_C3`) with automatic reconnection and real-time OLED sync.

For the complete technical breakdown, see [FEATURES.md](FEATURES.md).

---

## Repository Structure

```text
├── assets/
│   ├── dashboard.png                              # Web Control Center preview
│   └── dial.png                                   # Radial Dial HUD preview
├── firmware/
│   └── esp32c3_controller/
│       ├── BLE_PLAN.md                            # BLE GATT service & characteristic notes
│       └── esp32c3_controller.ino                 # ESP32-C3 firmware (OLED, EC11, 5 buttons, BLE)
├── windows_companion/
│   ├── controller.py                              # Core Windows BLE service, Win32 API & REST/SSE server
│   ├── dial_overlay.py                            # On-screen Radial Dial & Mini OSD overlay engine
│   ├── hud_app.py                                 # pywebview transparent glass HUD host
│   ├── hud.html                                   # Radial Dial HUD frontend
│   ├── ui.html                                    # Web Control Center frontend (127.0.0.1:8750)
│   ├── install.bat                                # Dependency, firewall, and shortcut setup
│   ├── install_shortcuts.bat                      # Desktop / Start Menu shortcut installer
│   ├── make_shortcuts.ps1                         # PowerShell shortcut helper
│   ├── run_with_console.bat                       # Launch companion with debug console
│   └── start_silent.vbs                           # Background silent launcher
├── flash_com5.bat                                 # Compile & flash firmware via arduino-cli
├── FEATURES.md                                    # Full feature catalog
└── LICENSE                                        # MIT License
```

---

## Hardware Pinout (ESP32-C3 Super Mini)

| Component | Signal | ESP32-C3 GPIO | Mode | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **OLED (SSD1306 128x64)** | SDA | `GPIO 20` | I2C | Hardware I2C (400 kHz) |
| **OLED (SSD1306 128x64)** | SCL | `GPIO 5` | I2C | Hardware I2C (400 kHz) |
| **Centre Button** | Pin 0 | `GPIO 3` | `INPUT_PULLUP` | Menu / Select / Hold (>700ms) for Home |
| **Top Button** | Pin 1 | `GPIO 21` | `INPUT_PULLUP` | Shortcut Slot 0 (e.g. Work Mode) |
| **Right Button** | Pin 2 | `GPIO 1` | `INPUT_PULLUP` | Shortcut Slot 1 (e.g. Minimize All) |
| **Bottom Button** | Pin 3 | `GPIO 2` | `INPUT_PULLUP` | Shortcut Slot 2 (e.g. Close All Apps) |
| **Left Button** | Pin 4 | `GPIO 10` | `INPUT_PULLUP` | Shortcut Slot 3 (e.g. Lock / Shutdown) |
| **EC11 Encoder** | Phase A (CLK) | `GPIO 4` | `INPUT_PULLUP` | Hardware interrupt (Gray-code table) |
| **EC11 Encoder** | Phase B (DT) | `GPIO 6` | `INPUT_PULLUP` | Hardware interrupt (Gray-code table) |
| **EC11 Switch** | Push (SW) | `GPIO 7` | `INPUT_PULLUP` | Short click / Long press (>500ms) |
| **Battery Monitor** | ADC | `GPIO 0` | Analog Input | Voltage divider (16x oversampling) |
| **Ground** | Common | `GND` | Ground | Common ground for buttons, OLED & EC11 |

---

## EC11 Rotary Dial Modes

The rotary knob uses a 3-state workflow (`STATE_SCROLL` → `STATE_SELECT` → `STATE_ADJUST`) with auto-timeout and long-press cancel:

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
2. Open [`firmware/esp32c3_controller/esp32c3_controller.ino`](firmware/esp32c3_controller/esp32c3_controller.ino) and upload to your ESP32-C3 Super Mini (or edit the COM port in [`flash_com5.bat`](flash_com5.bat) and run it).
3. Power the board; it will advertise over BLE as `PC_Controller_C3`.

### 3. Set Up the Windows Companion
1. Make sure **Python 3.10+** and Bluetooth are enabled on your Windows 10/11 PC.
2. Run [`windows_companion/install.bat`](windows_companion/install.bat) to install required Python packages (`bleak`, `pycaw`, `pywebview`, etc.), configure local firewall rules, and create shortcuts.
3. Launch via [`windows_companion/run_with_console.bat`](windows_companion/run_with_console.bat) (for logs) or [`windows_companion/start_silent.vbs`](windows_companion/start_silent.vbs) (background).
4. Open **`http://127.0.0.1:8750`** in your browser to customize buttons, dial slices, and macros.

---

## License

This project is licensed under the **MIT License** — see [LICENSE](LICENSE) for details.

