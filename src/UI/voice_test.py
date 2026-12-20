"""
DeepNoise Voice Test Studio.
Provides in-RAM voice test recording, real-time noise cancellation preview,
and live A/B comparison during playback.
"""
import math
import threading
from typing import Optional

import numpy as np
import sounddevice as sd
import dearpygui.dearpygui as dpg

from src.devices import get_physical_output_device, is_laptop_microphone
from src.rnnoise import RNNoise, FRAME_SIZE, SAMPLE_RATE
from src.dsp import (
    HighPassFilter,
    AdaptiveNoiseGate,
    SpeechLeveler,
    TransientSuppressor,
    process_mono_frame,
)
from src.host_api_resolver import resolve_single


class VoiceTestMixin:
    """Mixin for the Voice Test (Hear Myself) studio, RAM recording, and A/B playback."""

    def _set_voice_test_button_state(self, enabled: bool):
        """Sets the voice test button enabled/disabled state, contextual label, and theme."""
        if not getattr(self, '_ui_built', False) or not dpg.does_item_exist("btn_voice_test"):
            return
        if enabled and not self.is_vbcable_installed:
            enabled = False
        if enabled:
            dpg.configure_item("btn_voice_test", enabled=True, label="Hear Myself (11s Voice Test)", width=-1)
            dpg.bind_item_theme("btn_voice_test", self.theme_voice_btn)
        else:
            dpg.configure_item("btn_voice_test", enabled=False, label="Voice Test Unavailable", width=-1)
            dpg.bind_item_theme("btn_voice_test", self.theme_voice_btn_disabled)

        self._voice_test_stage = "idle"
        if dpg.does_item_exist("btn_voice_test_replay"):
            dpg.configure_item("btn_voice_test_replay", show=False)
        if dpg.does_item_exist("btn_voice_test_stop"):
            dpg.configure_item("btn_voice_test_stop", show=False)
        if dpg.does_item_exist("chk_voice_test_ai_sw_row"):
            dpg.configure_item("chk_voice_test_ai_sw_row", show=False)
        if dpg.does_item_exist("voice_test_spacer_toggle"):
            dpg.configure_item("voice_test_spacer_toggle", show=False)
        if dpg.does_item_exist("actions_dock"):
            h = self.s(110) if hasattr(self, "s") else 110
            dpg.configure_item("actions_dock", height=h)

    def start_voice_test(self, sender=None, app_data=None):
        """Controls the voice test flow: Hear Myself -> Start Test -> Stop Test -> Hear Myself."""
        if self._is_testing_voice:
            print("[VOICE TEST] User clicked Stop Test.")
            self._cancel_voice_test = True
            return

        # Stage 1: If idle, clicking 'Hear Myself' prepares the test:
        # reveals the Noise Canceling toggle and changes button to 'Start Test'.
        if getattr(self, '_voice_test_stage', 'idle') == "idle":
            self._voice_test_stage = "prepared"
            if dpg.does_item_exist("actions_dock"):
                h = self.s(144) if hasattr(self, "s") else 144
                dpg.configure_item("actions_dock", height=h)
            if dpg.does_item_exist("chk_voice_test_ai_sw_row"):
                dpg.configure_item("chk_voice_test_ai_sw_row", show=True)
            if dpg.does_item_exist("voice_test_spacer_toggle"):
                dpg.configure_item("voice_test_spacer_toggle", show=True)
            if dpg.does_item_exist("btn_voice_test"):
                dpg.configure_item("btn_voice_test", label="Start Test", width=-1, enabled=True)
                dpg.bind_item_theme("btn_voice_test", self.theme_voice_btn)
            self.set_status_pill("◌ Voice Test Ready • Configure noise canceling above and click Start Test", [20, 110, 200])
            return

        # Stage 2: User clicked 'Start Test' -> Actually start recording!
        if not self.is_vbcable_installed:
            self.set_status_pill("▲ Virtual Cable required • Please install driver", [195, 115, 15])
            return
        if self.is_running:
            self.set_status_pill("▲ Stop noise cancellation first to run voice test.", [195, 115, 15])
            return
        if not self._state_lock.acquire(blocking=False):
            return

        self._is_testing_voice = True
        self._voice_test_stage = "running"
        self._voice_test_state = "recording"
        self._cancel_voice_test = False

        if dpg.does_item_exist("btn_toggle"):
            dpg.configure_item("btn_toggle", enabled=False)

        # Show the noise canceling toggle switch while test is active
        if dpg.does_item_exist("chk_voice_test_ai_sw_row"):
            dpg.configure_item("chk_voice_test_ai_sw_row", show=True)
        if dpg.does_item_exist("voice_test_spacer_toggle"):
            dpg.configure_item("voice_test_spacer_toggle", show=True)

        # Configure button as Stop Test
        if dpg.does_item_exist("btn_voice_test"):
            dpg.configure_item("btn_voice_test", label="Stop Test (Recording... 11s)", width=-1, enabled=True)
            dpg.bind_item_theme("btn_voice_test", self.theme_stop_btn)

        threading.Thread(target=self._run_voice_test_worker, daemon=True).start()

    def stop_voice_test(self, sender=None, app_data=None):
        """Cancels/stops the voice test immediately."""
        print("[VOICE TEST] User clicked Stop.")
        self._cancel_voice_test = True
        self._voice_test_stage = "idle"
        self._set_voice_test_button_state(True)

    def replay_voice_test(self, sender=None, app_data=None):
        """Replays the recorded voice test using current AI filter toggle."""
        if self.is_running or self._is_testing_voice:
            return
        self.start_voice_test()

    def _play_voice_test_audio(self, raw_audio: np.ndarray, clean_audio: np.ndarray):
        """Plays back recorded voice test audio with real-time noise canceling toggle switching."""
        self._voice_test_state = "playing"
        total_samples = min(len(raw_audio), len(clean_audio))
        if total_samples <= 0:
            return

        out_dev = get_physical_output_device(force_rescan=True)
        out_idx = out_dev['index'] if (out_dev and isinstance(out_dev, dict)) else (out_dev if isinstance(out_dev, int) else sd.default.device[1])
        try:
            raw_devs = sd.query_devices()
            raw_apis = sd.query_hostapis()
            safe_out_idx, _ = resolve_single(raw_devs, raw_apis, out_idx, is_input=False)
        except Exception:
            safe_out_idx = out_idx

        out_info = sd.query_devices(safe_out_idx)
        out_channels = min(2, max(1, out_info['max_output_channels']))

        out_extra_settings = None
        try:
            raw_apis = sd.query_hostapis()
            out_api_idx = out_info.get('hostapi')
            if out_api_idx is not None and isinstance(raw_apis, (list, tuple)) and out_api_idx < len(raw_apis):
                if 'WASAPI' in raw_apis[out_api_idx]['name'].upper():
                    out_extra_settings = sd.WasapiSettings(auto_convert=True)
        except Exception:
            out_extra_settings = None

        total_sec = max(1, int(math.ceil(total_samples / SAMPLE_RATE)))
        if dpg.does_item_exist("btn_voice_test"):
            dpg.configure_item("btn_voice_test", label=f"Stop Test (Playing... {total_sec}s)", width=-1, enabled=True)
            dpg.bind_item_theme("btn_voice_test", self.theme_stop_btn)
        if dpg.does_item_exist("chk_voice_test_ai_sw_row"):
            dpg.configure_item("chk_voice_test_ai_sw_row", show=True)
        if dpg.does_item_exist("voice_test_spacer_toggle"):
            dpg.configure_item("voice_test_spacer_toggle", show=True)

        chunk_size = FRAME_SIZE
        pos = 0

        with sd.OutputStream(
            samplerate=SAMPLE_RATE,
            blocksize=chunk_size,
            device=safe_out_idx,
            channels=out_channels,
            dtype='float32',
            extra_settings=out_extra_settings,
        ) as out_stream:
            last_sec_reported = -1
            while pos < total_samples:
                if not self._app_running or self._cancel_voice_test:
                    break

                chunk_len = min(chunk_size, total_samples - pos)
                source = clean_audio if getattr(self, 'voice_test_ai_enabled', True) else raw_audio
                frame = source[pos : pos + chunk_len]

                if out_channels == 2:
                    out_chunk = np.column_stack((frame, frame))
                else:
                    out_chunk = frame.reshape(-1, 1)

                out_stream.write(out_chunk)
                pos += chunk_len

                sec_left = max(0, int(math.ceil((total_samples - pos) / SAMPLE_RATE)))
                if sec_left != last_sec_reported:
                    last_sec_reported = sec_left
                    filter_status = "Noise Canceling ON" if getattr(self, 'voice_test_ai_enabled', True) else "Noise Canceling OFF (Raw)"
                    self.set_status_pill(f"◌ Voice Test: Playing ({filter_status})... ({sec_left}s left)", [20, 110, 200])
                    if dpg.does_item_exist("btn_voice_test"):
                        dpg.configure_item("btn_voice_test", label=f"Stop Test (Playing... {sec_left}s)")

    def _run_voice_test_worker(self):
        """
        Executes the Voice Test:
        Phase 1: Record up to 11s from physical microphone (speakers MUTED, zero acoustic feedback).
                 Records both raw input and clean DSP-processed audio in RAM.
        Phase 2: Play back audio through primary physical playback device with live A/B toggle.
        """
        rn = None
        try:
            if self.selected_input_idx is None or self.selected_input_idx < 0:
                self.set_status_pill("▲ No microphone selected for voice test.", [210, 45, 45])
                return

            try:
                raw_devs = sd.query_devices()
                raw_apis = sd.query_hostapis()
                safe_input_idx, notes = resolve_single(raw_devs, raw_apis, self.selected_input_idx, is_input=True)
                for note in notes:
                    print(f"[VOICE TEST] {note}")
            except Exception as e:
                print(f"[VOICE TEST] Input resolution fallback: {e}")
                safe_input_idx = self.selected_input_idx

            in_info = sd.query_devices(safe_input_idx)
            in_channels = min(2, max(1, in_info['max_input_channels']))

            boost_db = self.config.get("mic_boost_db", 0)
            boost_mult = 10.0 ** (boost_db / 20.0)
            dev_name = in_info.get('name', '')
            is_laptop = is_laptop_microphone(dev_name, safe_input_idx)
            base_gain = 1.2 if is_laptop else 1.0
            test_gain = base_gain * boost_mult
            out_gain = float(self.config.get("output_gain", 1.08))
            total_gain = out_gain * test_gain
            vad_th = float(self.config.get("vad_threshold", 0.70))

            music_mode = self.config.get("music_mode", False)
            rn = None if music_mode else RNNoise()
            hpf = HighPassFilter(cutoff_hz=80.0, sample_rate=float(SAMPLE_RATE))
            ts = TransientSuppressor()
            hangover_ms = 800.0 if music_mode else float(self.config.get("vad_hangover_ms", 320.0))
            decay_ms = 250.0 if music_mode else float(self.config.get("vad_decay_ms", 80.0))
            gate = AdaptiveNoiseGate(
                threshold=vad_th,
                close_threshold=float(self.config.get("vad_close_threshold", 0.52)),
                hangover_ms=hangover_ms,
                decay_ms=decay_ms,
                attack_ms=28.0,
                frame_ms=10.0,
                onset_threshold=float(self.config.get("vad_onset_threshold", 0.35)),
                onset_snr_db=float(self.config.get("vad_onset_snr_db", 10.0)),
                lookahead=True,
                floor_gain=float(self.config.get("vad_floor_gain", 0.06)),
                cooldown_ms=150.0,
            )
            gate.recalibrate()
            leveler = SpeechLeveler() if self.config.get("auto_level", False) else None

            total_chunks = 1100
            chunk_size = FRAME_SIZE
            raw_chunks = []
            clean_chunks = []

            in_extra_settings = None
            try:
                raw_apis = sd.query_hostapis()
                in_api_idx = in_info.get('hostapi')
                if in_api_idx is not None and isinstance(raw_apis, (list, tuple)) and in_api_idx < len(raw_apis):
                    if 'WASAPI' in raw_apis[in_api_idx]['name'].upper():
                        in_extra_settings = sd.WasapiSettings(auto_convert=True)
            except Exception:
                in_extra_settings = None

            print(f"[VOICE TEST] Phase 1: Recording from [{safe_input_idx}] {in_info['name']}...")
            self._voice_test_state = "recording"

            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                blocksize=chunk_size,
                device=safe_input_idx,
                channels=in_channels,
                dtype='float32',
                extra_settings=in_extra_settings,
            ) as stream:
                for chunk_idx in range(total_chunks):
                    if not self._app_running or self._cancel_voice_test:
                        break
                    indata, _ = stream.read(chunk_size)
                    if indata.ndim > 1 and indata.shape[1] >= 2:
                        mono = (indata[:, 0] + indata[:, 1]) * 0.5
                    elif indata.ndim > 1:
                        mono = indata[:, 0].copy()
                    else:
                        mono = indata.copy()

                    raw_frame = np.clip(mono * total_gain, -1.0, 1.0)
                    raw_chunks.append(raw_frame)

                    clean_frame, _, _, _ = process_mono_frame(
                        frame_mono=mono,
                        rnnoise=rn,
                        hpf=hpf,
                        gate=gate,
                        total_gain=total_gain,
                        denoise_enabled=bool(rn is not None),
                        leveler=leveler,
                        transient_suppressor=ts,
                        mic_boost_db=float(boost_db),
                    )
                    clean_chunks.append(clean_frame)

                    if chunk_idx % 100 == 0:
                        sec_left = 11 - (chunk_idx // 100)
                        self.set_status_pill(f"◌ Voice Test: Recording to RAM... ({sec_left}s left)", [20, 110, 200])
                        if dpg.does_item_exist("btn_voice_test"):
                            dpg.configure_item("btn_voice_test", label=f"Stop Test (Recording... {sec_left}s)")

            if not self._app_running or self._cancel_voice_test or len(clean_chunks) < 30:
                print("[VOICE TEST] Recording stopped or cancelled.")
                self.set_status_pill("● Voice test stopped", [100, 115, 130])
                return

            raw_audio = np.concatenate(raw_chunks, axis=0)
            clean_audio = np.concatenate(clean_chunks, axis=0)
            self._voice_test_raw_audio = raw_audio
            self._voice_test_clean_audio = clean_audio
            self._has_saved_voice_test = True

            # Phase 2: Playback
            self._play_voice_test_audio(raw_audio, clean_audio)

            if self._cancel_voice_test:
                self.set_status_pill("● Voice test stopped", [22, 138, 72])
            else:
                self.set_status_pill("● Voice test complete", [22, 138, 72])

        except Exception as e:
            print(f"[VOICE TEST] Error during voice preview: {e}")
            self.set_status_pill(f"▲ {self._format_audio_error(e)}", [210, 45, 45])
        finally:
            if rn is not None:
                try:
                    rn.close()
                except Exception:
                    pass
            self._is_testing_voice = False
            self._voice_test_state = "idle"
            self._voice_test_stage = "idle"
            self._set_voice_test_button_state(True)
            if dpg.does_item_exist("btn_toggle"):
                dpg.configure_item("btn_toggle", enabled=True)
            self._release_state_lock()
