# DeepNoise — Real-Time AI Noise Cancellation

<p align="center">
  <img src="assets/deepnoise-ui.png" alt="DeepNoise Interface" width="460" />
</p>

<p align="center">
  <strong>High-performance, ultra-low-latency real-time AI noise cancellation for Windows.</strong><br>
  Silences fan roar, mechanical keyboard clicks, desk vibrations, and background voices directly on your CPU — free, private, and 100% offline.<br>
  <em>Compatible with Discord, Zoom, Steam, OBS Studio, and all PC games.</em>
</p>

<p align="center">
  <a href="https://github.com/loredounipass/deepnoise/releases/latest"><img src="https://img.shields.io/badge/Release-v1.4.0-28a745?style=for-the-badge&logo=windows" alt="Latest Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows_10%2F11-0078D6?style=for-the-badge&logo=windows" alt="Platform" />
  <a href="https://t.me/deepnoisesupport"><img src="https://img.shields.io/badge/Telegram-Support-2CA5E0?style=for-the-badge&logo=telegram" alt="Telegram Support" /></a>
  <img src="https://img.shields.io/badge/Privacy-100%25%20Offline-brightgreen?style=for-the-badge" alt="Privacy" />
</p>

---

## ⚡ Comparison

| Feature | **DeepNoise** | **Krisp** | **NVIDIA Broadcast** |
|:---|:---:|:---:|:---:|
| **Pricing** | **100% Free Forever** | $96 / year (or 60 min daily limit) | Free (Requires RTX GPU) |
| **Hardware** | **Any standard PC / Laptop** | Any PC | Expensive RTX Graphics Card |
| **Privacy** | **100% Offline (No accounts, zero telemetry)** | Cloud accounts & telemetry required | Bundled telemetry |
| **Download Size** | **~35 MB** | >150 MB | >1,000 MB (1 GB+) |
| **In-Game FPS** | **Zero impact (0% GPU usage, <1.5% CPU)** | Moderate memory footprint | Heavy GPU VRAM consumption |

---

## ✨ Features

- 🧠 **RNNoise Neural Engine**: Deep recurrent neural network (RNN) trained to isolate speech and suppress non-stationary noise.
- ⌨️ **Transient & Click Suppression**: Dual-stage adaptive noise gate with a 10ms pre-roll lookahead buffer to eliminate mechanical keyboard switches and mouse clicks without clipping syllables.
- 🌊 **80Hz Butterworth Filter**: Strips out desk rumble, air conditioning hum, and sub-audible physical vibrations before neural processing.
- 🎯 **Smart Audio Routing**: Automatically configures and routes clean microphone audio to all your voice apps while active, and cleanly restores your default hardware mic when stopped.
- 🎧 **11-Second Voice Test Studio**: Test how you sound with instantaneous A/B live comparison before jumping into games or meetings.
- 🎚️ **Digital Pre-Amplification Boost**: Clean digital mic boost options (0 dB, +5 dB, +10 dB, +15 dB) optimized for quiet laptop mics or distant headsets.
- 🔌 **Dynamic Hotplug Recovery**: Seamlessly recovers and switches to fallback devices if your USB headset is unplugged mid-call.
- 🪟 **Liquid Glass Desktop Interface**: Native Windows 10/11 translucent frosted glass UI with high-DPI font sharpness and system tray minimization.

---

## 🛠️ Step-by-Step Developer Guide

Follow these commands step-by-step to clone the repository, install dependencies, run the application from source, and build a standalone Windows binary.

### Step 1: Clone the Repository

```bash
git clone https://github.com/loredounipass/deepnoise.git
```

### Step 2: Navigate into the Project Directory

```bash
cd deepnoise
```

### Step 3: Install Required Dependencies

```bash
pip install -r requirements.txt
```

### Step 4: Run the Application

Navigate to the `src` folder:

```bash
cd src
```

Launch the GUI application:

```bash
python main.py
```

*(Alternatively, you can launch directly from the root directory with `python -m src.main`)*.

---

### Step 5: Build Standalone Executable (.exe)

To compile DeepNoise into a self-contained, standalone Windows executable using PyInstaller:

Run the compilation command from the project root:

```bash
python -m PyInstaller --clean --noconfirm build/deepnoise.spec
```

The compiled binary and packaged assets will be located in the `dist/deepnoise/` directory:
- `dist/deepnoise/DeepNoise.exe` — Desktop GUI application.
- `dist/deepnoise/deepnoise-cli.exe` — Headless batch cleaner CLI.

---

## 💻 Headless Batch Audio Cleaner (`deepnoise-cli`)

DeepNoise includes a dedicated CLI binary, `deepnoise-cli`, for batch cleaning, podcast post-production, and automated CI pipelines.

### 1. Clean a Single Audio File
```bash
deepnoise-cli --clean recording.wav
```
*(Automatically creates `recording_cleaned.wav`)*.

Or specify a custom output destination:
```bash
deepnoise-cli --clean recording.wav D:\audio\cleaned.wav
```

### 2. Clean an Entire Directory
```bash
deepnoise-cli --clean D:\recordings\podcast\
```

### 3. Linked-Stereo Gating (Podcasts & Multi-Channel)
```bash
deepnoise-cli --clean interview_stereo.wav --stereo
```

### 4. Music & Singing Mode
```bash
deepnoise-cli --clean vocal_take.wav --music-mode
```

### 5. Makeup Gain & Dynamic Leveling
```bash
deepnoise-cli --clean quiet_mic.wav --gain 4.0 --auto-level
```

---

## 🎧 Audio App Setup (Discord, Steam, Games)

DeepNoise routes clean audio through **VB-Audio Virtual Cable**. Make sure your chat applications use the virtual microphone:

- **Discord**: Go to **User Settings** (⚙️) ➔ **Voice & Video** ➔ Set **Input Device** to **`Default`** (or **`CABLE Output`**). Turn off Discord's built-in noise suppression to prevent double-filtering.
- **Steam**: Go to **Settings** ➔ **Voice** ➔ Set **Voice Input Device** to **`Default`** (or **`CABLE Output`**).
- **In-Game (CS2, Valorant, Apex, CoD)**: Ensure audio settings are set to **`Default System Device`** or **`CABLE Output (VB-Audio Virtual Cable)`**.

---

## 🌐 Community & Social Links

- **GitHub Repository**: [github.com/loredounipass/deepnoise](https://github.com/loredounipass/deepnoise)
- **Telegram Support**: [t.me/deepnoisesupport](https://t.me/deepnoisesupport)
- **TikTok**: [@erickcedeno00](https://www.tiktok.com/@erickcedeno00)
- **Instagram**: [@crypto_society00](https://www.instagram.com/crypto_society00/?hl=en)

---

## 📜 Credits & Acknowledgments

- **[RNNoise](https://github.com/xiph/rnnoise)**: Recurrent neural network for audio noise reduction by Jean-Marc Valin (Xiph.Org / Mozilla).
- **[VB-Audio Virtual Cable](https://vb-audio.com/Cable/)**: High-fidelity virtual audio device driver.
- **[DearPyGui](https://github.com/hoffstadt/DearPyGui)**: High-performance GPU-accelerated Python GUI framework.

---

## 📄 License

This project is licensed under the **[MIT License](LICENSE)**. Free for personal, commercial, and educational use.
