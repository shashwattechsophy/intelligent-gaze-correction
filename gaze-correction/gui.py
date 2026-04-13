"""dearpygui debug overlay — Phase 3.

Live stats, tuning sliders, config save/load, and a test video source picker.
"""

import json
import os
from dataclasses import asdict, fields
from typing import Callable

import dearpygui.dearpygui as dpg

from config import GazeConfig

# Accepted video file extensions for the file browser
_VIDEO_EXTS = ['.mp4', '.avi', '.mov', '.mkv', '.webm']


class GazeGUI:
    def __init__(
        self,
        cfg: GazeConfig,
        config_path: str = 'gaze_config.json',
        on_source_change: Callable[[str], None] | None = None,
    ):
        self.cfg              = cfg
        self._config_path     = config_path
        self._on_source_change = on_source_change
        self._ready           = False

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def setup(self) -> None:
        dpg.create_context()
        dpg.create_viewport(title='Gaze Correction', width=460, height=580, resizable=False)

        with dpg.file_dialog(
            directory_selector=False,
            show=False,
            callback=self._on_file_selected,
            tag='video_file_dialog',
            width=720,
            height=440,
        ):
            for ext in _VIDEO_EXTS:
                dpg.add_file_extension(ext, color=(100, 255, 100, 255))
            dpg.add_file_extension('.*', color=(200, 200, 200, 255))

        with dpg.window(label='Gaze Correction', tag='main_win', no_close=True):

            # ── Test video source ──────────────────────────────────────
            dpg.add_text('Raw Feed Source', color=(255, 215, 0))
            dpg.add_text(self._source_label(), tag='lbl_source')

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label='Browse video…',
                    callback=lambda: dpg.show_item('video_file_dialog'),
                )
                dpg.add_button(label='Use webcam', callback=self._clear_video)
                dpg.add_button(label='Apply', callback=self._apply_source)
            dpg.add_spacer(height=2)
            dpg.add_text(
                '(Apply restarts the capture source; pipeline keeps running)',
                color=(160, 160, 160),
            )
            dpg.add_separator()

            # ── Live stats ─────────────────────────────────────────────
            dpg.add_text('Live Stats', color=(255, 215, 0))
            dpg.add_text('FPS: --',             tag='lbl_fps')
            dpg.add_text('State: --',           tag='lbl_state')
            dpg.add_text('Alpha: --',           tag='lbl_alpha')
            dpg.add_text('EAR  L: --   R: --',  tag='lbl_ear')
            dpg.add_separator()

            dpg.add_text('Decision Mode', color=(255, 215, 0))
            dpg.add_checkbox(
                label='Only raw on one-eye-closed',
                tag='chk_one_eye_only',
                default_value=self.cfg.one_eye_closed_only_mode,
                callback=self._on_toggle_one_eye_mode,
            )
            dpg.add_text(
                'When enabled: one-eye-closed -> raw, everything else -> Broadcast.',
                color=(160, 160, 160),
            )
            dpg.add_separator()

            # ── Transition smoothing ───────────────────────────────────
            dpg.add_text('Transition Smoothing', color=(255, 215, 0))
            dpg.add_slider_float(
                label='transition_speed', tag='sl_transition',
                default_value=self.cfg.transition_speed,
                min_value=0.02, max_value=0.5, width=300,
                callback=lambda s, v: setattr(self.cfg, 'transition_speed', v),
            )
            dpg.add_slider_float(
                label='one_eye_closed_transition_speed', tag='sl_one_eye_transition',
                default_value=self.cfg.one_eye_closed_transition_speed,
                min_value=0.05, max_value=0.8, width=300,
                callback=lambda s, v: setattr(self.cfg, 'one_eye_closed_transition_speed', v),
            )
            dpg.add_slider_float(
                label='frame_smooth_factor', tag='sl_fsm',
                default_value=self.cfg.frame_smooth_factor,
                min_value=0.5, max_value=1.0, width=300,
                callback=lambda s, v: setattr(self.cfg, 'frame_smooth_factor', v),
            )
            dpg.add_separator()

            # ── Blink detection ────────────────────────────────────────
            dpg.add_text('Blink Detection', color=(255, 215, 0), tag='txt_blink_section')
            dpg.add_slider_float(
                label='ear_blink_threshold', tag='sl_ear_blink',
                default_value=self.cfg.ear_blink_threshold,
                min_value=0.08, max_value=0.35, width=300,
                callback=lambda s, v: setattr(self.cfg, 'ear_blink_threshold', v),
            )
            dpg.add_slider_float(
                label='ear_closed_threshold', tag='sl_ear_closed',
                default_value=self.cfg.ear_closed_threshold,
                min_value=0.06, max_value=0.25, width=300,
                callback=lambda s, v: setattr(self.cfg, 'ear_closed_threshold', v),
            )
            dpg.add_separator()

            # ── Asymmetry guard ───────────────────────────────────────
            dpg.add_text('Asymmetry Guard', color=(255, 215, 0), tag='txt_asym_section')
            dpg.add_text(
                'Fades to raw when lid asymmetry breaks Broadcast correction.',
                color=(160, 160, 160),
                tag='txt_asym_help',
            )
            dpg.add_slider_float(
                label='ear_asym_threshold', tag='sl_asym_thr',
                default_value=self.cfg.ear_asym_threshold,
                min_value=0.05, max_value=0.25, width=300,
                callback=lambda s, v: setattr(self.cfg, 'ear_asym_threshold', v),
            )
            dpg.add_slider_float(
                label='ear_asym_max', tag='sl_asym_max',
                default_value=self.cfg.ear_asym_max,
                min_value=0.10, max_value=0.50, width=300,
                callback=lambda s, v: setattr(self.cfg, 'ear_asym_max', v),
            )
            dpg.add_slider_float(
                label='ear_asym_gaze_min', tag='sl_asym_gaze',
                default_value=self.cfg.ear_asym_gaze_min,
                min_value=0.02, max_value=0.20, width=300,
                callback=lambda s, v: setattr(self.cfg, 'ear_asym_gaze_min', v),
            )
            dpg.add_separator()

            # ── Profiling ──────────────────────────────────────────────
            dpg.add_text('Comparison / Profiling', color=(255, 215, 0))
            dpg.add_text(
                'Comparison viewer requires restart to take effect.',
                color=(160, 160, 160),
            )
            with dpg.group(horizontal=True):
                dpg.add_checkbox(
                    label='Show RAW|BC|OUTPUT window',
                    tag='chk_comparison',
                    default_value=self.cfg.show_comparison,
                    callback=lambda s, v: setattr(self.cfg, 'show_comparison', v),
                )
                dpg.add_checkbox(
                    label='Record to comparison.mp4',
                    tag='chk_record',
                    default_value=self.cfg.record_comparison,
                    callback=lambda s, v: setattr(self.cfg, 'record_comparison', v),
                )
            dpg.add_checkbox(
                label='Record gaze data to CSV',
                tag='chk_profile',
                default_value=self.cfg.profile_gaze,
                callback=lambda s, v: setattr(self.cfg, 'profile_gaze', v),
            )
            dpg.add_text('(profiler writes gaze_profile.csv)',
                         color=(160, 160, 160))
            dpg.add_separator()

            # ── Config persistence ─────────────────────────────────────
            dpg.add_text('Config', color=(255, 215, 0))
            with dpg.group(horizontal=True):
                dpg.add_button(label='Save Config', callback=self._save)
                dpg.add_button(label='Load Config', callback=self._load)

        dpg.set_primary_window('main_win', True)
        dpg.setup_dearpygui()
        dpg.show_viewport()
        self._ready = True
        self._refresh_mode_visibility()

    # ------------------------------------------------------------------
    # Per-frame calls from main loop
    # ------------------------------------------------------------------

    def update_stats(
        self,
        fps: float,
        state: str,
        alpha: float,
        ear_l: float,
        ear_r: float,
    ) -> None:
        if not self._ready:
            return
        dpg.set_value('lbl_fps',   f'FPS: {fps:.1f}')
        dpg.set_value('lbl_state', f'State: {state}')
        dpg.set_value('lbl_alpha', f'Alpha: {alpha:.3f}')
        dpg.set_value('lbl_ear',   f'EAR  L: {ear_l:.3f}   R: {ear_r:.3f}')

    def render_frame(self) -> bool:
        if not self._ready:
            return True
        dpg.render_dearpygui_frame()
        return dpg.is_dearpygui_running()

    def destroy(self) -> None:
        if self._ready:
            dpg.destroy_context()

    def _on_toggle_one_eye_mode(self, sender, value) -> None:
        self.cfg.one_eye_closed_only_mode = value
        self._refresh_mode_visibility()

    def _refresh_mode_visibility(self) -> None:
        if not self._ready:
            return
        wink_only = self.cfg.one_eye_closed_only_mode
        for tag in ('txt_blink_section', 'sl_ear_blink'):
            dpg.configure_item(tag, show=not wink_only)
        for tag in ('txt_asym_section', 'txt_asym_help', 'sl_asym_thr', 'sl_asym_max', 'sl_asym_gaze'):
            dpg.configure_item(tag, show=not wink_only)
        dpg.configure_item('sl_one_eye_transition', show=wink_only)

    # ------------------------------------------------------------------
    # Source switching callbacks
    # ------------------------------------------------------------------

    def _on_file_selected(self, sender, app_data) -> None:
        path = ''
        if app_data.get('selections'):
            path = next(iter(app_data['selections'].values()))
        if not path:
            path = app_data.get('file_path_name', '')

        path = path.strip()
        if not path or not os.path.isfile(path):
            print(f'[GUI] No valid file selected (got: {path!r})')
            return

        self.cfg.test_video_path = path
        dpg.set_value('lbl_source', self._source_label())
        print(f'[GUI] Video source → {path}')

    def _clear_video(self) -> None:
        self.cfg.test_video_path = ''
        dpg.set_value('lbl_source', self._source_label())

    def _apply_source(self) -> None:
        if self._on_source_change:
            self._on_source_change(self.cfg.test_video_path)
            dpg.set_value('lbl_source', self._source_label())

    def _source_label(self) -> str:
        p = self.cfg.test_video_path
        if not p:
            return 'Source: Physical webcam'
        name = os.path.basename(p)
        return f'Source: {name}  (looping)'

    # ------------------------------------------------------------------
    # Config persistence
    # ------------------------------------------------------------------

    def _save(self) -> None:
        data = asdict(self.cfg)
        with open(self._config_path, 'w') as f:
            json.dump(data, f, indent=2)

    def _load(self) -> None:
        try:
            with open(self._config_path) as f:
                data = json.load(f)
        except FileNotFoundError:
            print(f'[GUI] No config file at {self._config_path}')
            return
        except Exception as e:
            print(f'[GUI] Load failed: {e}')
            return

        for field in fields(self.cfg):
            if field.name in data:
                try:
                    setattr(self.cfg, field.name,
                            type(getattr(self.cfg, field.name))(data[field.name]))
                except (ValueError, TypeError):
                    pass

        _sync = {
            'sl_transition': 'transition_speed',
            'sl_one_eye_transition': 'one_eye_closed_transition_speed',
            'sl_fsm':        'frame_smooth_factor',
            'sl_ear_blink':  'ear_blink_threshold',
            'sl_ear_closed': 'ear_closed_threshold',
            'sl_asym_thr':   'ear_asym_threshold',
            'sl_asym_max':   'ear_asym_max',
            'sl_asym_gaze':  'ear_asym_gaze_min',
        }
        for tag, attr in _sync.items():
            dpg.set_value(tag, getattr(self.cfg, attr))

        dpg.set_value('chk_profile', self.cfg.profile_gaze)
        dpg.set_value('chk_one_eye_only', self.cfg.one_eye_closed_only_mode)
        dpg.set_value('lbl_source', self._source_label())
        self._refresh_mode_visibility()
