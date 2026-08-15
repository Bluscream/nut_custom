# Network UPS Tools (NUT) Custom Integration for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/default)

A extended Home Assistant custom integration for Network UPS Tools (NUT) that **automatically generates Button Entities for ALL instant commands** reported by your UPS driver, and exposes the **`nut_custom.run_command`** service action!

## ✨ Features
- **Auto-Generated Button Entities**: Automatically creates clickable `button.*` entities for every command reported by your UPS driver (`beeper.toggle`, `beeper.enable`, `beeper.disable`, `test.battery.start.quick`, `shutdown.return`, `load.off`, `load.on`, `shutdown.stop`, etc.).
- **Custom `nut_custom.run_command` Action**: Call any NUT instant command from Home Assistant automations or Developer Tools.
- **HACS Ready**: Fully compatible with HACS custom repositories.

## 📦 HACS Installation
1. Open **HACS** in Home Assistant.
2. Click **Integrations** ➔ 3 dots top right ➔ **Custom Repositories**.
3. Add repository URL: `https://github.com/Bluscream/nut_custom` with Category **Integration**.
4. Click **Download** and restart Home Assistant!
