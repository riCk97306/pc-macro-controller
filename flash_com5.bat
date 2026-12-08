@echo off
REM Flashes the ESP32-C3 on COM5. Requires arduino-cli (https://arduino.github.io/arduino-cli/) on PATH.
set FQBN=esp32:esp32:esp32c3:CDCOnBoot=cdc
arduino-cli core update-index && arduino-cli core install esp32:esp32
arduino-cli lib install "U8g2" "ArduinoJson"
arduino-cli compile --fqbn %FQBN% firmware\esp32c3_controller || goto :err
arduino-cli upload -p COM5 --fqbn %FQBN% firmware\esp32c3_controller || goto :err
echo Flashed. Open a serial monitor on COM5 at 115200 and type:  ssid YourWifi   then   pass YourPassword
pause & exit /b 0
:err
echo FAILED. If upload cannot connect: hold BOOT, tap RESET, release BOOT, then run again.
pause
