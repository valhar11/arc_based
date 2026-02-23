#!/usr/bin/env python3
"""
Simple Aim Assist - Clean implementation based on proven algorithms
Uses kernel module for mouse injection
Reads settings from .esp_config.json
Keybind activation via evdev
"""
import socket
import json
import time
import math
import threading
import os
import glob
import struct

# Configuration
SERVER_HOST = '127.0.0.1'
SERVER_PORT = 5555
SCREEN_CENTER_X = 1920 // 2
SCREEN_CENTER_Y = 1080 // 2
SCREEN_W = SCREEN_CENTER_X * 2
SCREEN_H = SCREEN_CENTER_Y * 2
SCREEN_MARGIN = 40  # Allow slight off-screen tolerance for targets
MAX_BONE_WORLD_DIST = 250.0  # cm, filter bogus bone positions
KERNEL_PROC = '/proc/aim_inject'
# Config is in same directory as this script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, '.esp_config.json')
CONFIG_RELOAD_INTERVAL = 1.0  # seconds

# Default aim settings (overridden by config)
DEFAULT_FOV = 120
DEFAULT_MAX_DIST = 100.0
DEFAULT_SMOOTHNESS = 6  # Config value 1-50, maps to 0.01-0.10
DEFAULT_DEADZONE = 6.0
DEFAULT_BONE = 'head'  # head, chest, pelvis
DEFAULT_KEYBIND = 'mouse5'  # Default keybind

# Keybind mapping (evdev codes)
KEYBIND_MAP = {
    'mouse4': 275,      # BTN_SIDE (back button)
    'mouse5': 276,      # BTN_EXTRA (forward button)
    'mouse_left': 272,  # BTN_LEFT
    'mouse_right': 273, # BTN_RIGHT
    'mouse_middle': 274,# BTN_MIDDLE
    'shift': 42,        # KEY_LEFTSHIFT
    'ctrl': 29,         # KEY_LEFTCTRL
    'alt': 56,          # KEY_LEFTALT
    'capslock': 58,     # KEY_CAPSLOCK
}

# Bone mapping
BONE_MAP = {
    'head': 6,
    'chest': 4,
    'pelvis': 1
}
AIM_TARGET_FPS = 165  # Match monitor refresh rate
MAX_FLICK_SPEED = 60.0  # Max px/frame - realistic fast flick

# Debug logging
DEBUG_AIM = os.environ.get('DEBUG_AIM', '0') == '1'
DEBUG_INTERVAL = 0.5  # Log every 0.5s max
_last_debug = 0


def clamp(value, low, high):
    return max(low, min(high, value))


class AimAssist:
    def __init__(self):
        if not os.path.exists(KERNEL_PROC):
            print(f"[AIM] ERROR: Kernel module not loaded!")
            print(f"[AIM] Load with: sudo insmod mouse_hook.ko")
            raise RuntimeError("Kernel module not loaded")

        print("[AIM] Kernel module detected")

        self.lock = threading.Lock()
        self.locked_target_addr = None
        self.locked_bone_id = None  # Currently locked bone

        # Config settings (loaded from file)
        self.cfg_enabled = False
        self.cfg_fov = DEFAULT_FOV
        self.cfg_max_dist = DEFAULT_MAX_DIST
        self.cfg_smoothness = DEFAULT_SMOOTHNESS  # Raw config value (0-50)
        self.cfg_deadzone = DEFAULT_DEADZONE
        self.cfg_bone = BONE_MAP.get(DEFAULT_BONE, 7)
        self.cfg_keybind = KEYBIND_MAP.get(DEFAULT_KEYBIND, 276)
        self.last_config_load = 0

        # Keybind state
        self.keybind_pressed = False
        self.input_devices = []

        # mem_server connection
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.connect((SERVER_HOST, SERVER_PORT))
        self.sock.setblocking(False)
        self.buffer = ""
        self.actors = []

        # Accumulator for sub-pixel movements
        self.acc_x = 0.0
        self.acc_y = 0.0

        # Target tracking state
        self.last_target = None
        self.last_target_seen = 0.0

        # Velocity tracking für smooth interpolation
        self.last_target_pos = None
        self.last_target_time = None
        self.target_vel = (0.0, 0.0)
        self.smoothed_target = None

        # Load initial config
        self.load_config()

        print("[AIM] Ready")

    def load_config(self):
        """Load settings from .esp_config.json"""
        try:
            if os.path.exists(CONFIG_PATH):
                with open(CONFIG_PATH, 'r') as f:
                    cfg = json.load(f)
                aim = cfg.get('aimassist', {})
                old_enabled = self.cfg_enabled
                self.cfg_enabled = aim.get('enabled', False)
                self.cfg_fov = aim.get('fov', DEFAULT_FOV)
                self.cfg_max_dist = aim.get('max_dist', DEFAULT_MAX_DIST)
                # Smoothness: keep raw config value (0-50) like Rust aim_assist
                raw_smooth = aim.get('smoothness', DEFAULT_SMOOTHNESS)
                try:
                    raw_smooth = int(raw_smooth)
                except (TypeError, ValueError):
                    raw_smooth = DEFAULT_SMOOTHNESS
                self.cfg_smoothness = max(0, min(50, raw_smooth))
                try:
                    self.cfg_deadzone = float(aim.get('deadzone', DEFAULT_DEADZONE))
                except (TypeError, ValueError):
                    self.cfg_deadzone = DEFAULT_DEADZONE
                bone_name = aim.get('bone', DEFAULT_BONE)
                self.cfg_bone = BONE_MAP.get(bone_name, 7)
                keybind_name = aim.get('keybind', DEFAULT_KEYBIND)
                self.cfg_keybind = KEYBIND_MAP.get(keybind_name, 276)
                # Log state change
                if old_enabled != self.cfg_enabled:
                    print(f"[AIM] Config: enabled={self.cfg_enabled} fov={self.cfg_fov} smooth={self.cfg_smoothness} bone={bone_name}({self.cfg_bone}) keybind={keybind_name}")
        except Exception as e:
            print(f"[AIM] Config load error: {e}")

    def move_mouse(self, dx, dy):
        """Move mouse by delta pixels via kernel module"""
        # Accumulate sub-pixel movements
        self.acc_x += dx
        self.acc_y += dy

        # Only send integer movements
        send_x = int(self.acc_x)
        send_y = int(self.acc_y)

        if send_x == 0 and send_y == 0:
            return

        self.acc_x -= send_x
        self.acc_y -= send_y

        try:
            with open(KERNEL_PROC, 'w') as f:
                f.write(f"{send_x} {send_y}\n")
        except:
            pass

    def reset_tracking(self):
        self.locked_target_addr = None
        self.locked_bone_id = None
        self.last_target = None
        self.last_target_seen = 0.0
        self.target_vel = (0.0, 0.0)
        self.smoothed_target = None

    def bone_is_valid(self, actor, bone):
        sx = bone.get('sx')
        sy = bone.get('sy')
        if sx is None or sy is None:
            return False
        if not (math.isfinite(sx) and math.isfinite(sy)):
            return False
        if sx < -SCREEN_MARGIN or sx > SCREEN_W + SCREEN_MARGIN:
            return False
        if sy < -SCREEN_MARGIN or sy > SCREEN_H + SCREEN_MARGIN:
            return False

        wx = bone.get('wx')
        wy = bone.get('wy')
        wz = bone.get('wz')
        ax = actor.get('x')
        ay = actor.get('y')
        az = actor.get('z')
        if None not in (wx, wy, wz, ax, ay, az):
            dx = wx - ax
            dy = wy - ay
            dz = wz - az
            if (dx * dx + dy * dy + dz * dz) > (MAX_BONE_WORLD_DIST * MAX_BONE_WORLD_DIST):
                return False

        return True

    def get_actor_candidate(self, actor, target_bone, max_fov_radius):
        if actor.get('type') not in ('player', 'bot'):
            return None

        world_dist = actor.get('dist', 999999) / 100.0
        if self.cfg_max_dist > 0 and world_dist > self.cfg_max_dist:
            return None

        bones = actor.get('bones') or {}
        bone = bones.get(str(target_bone))
        if not bone:
            return None

        if not self.bone_is_valid(actor, bone):
            return None

        tx, ty = bone['sx'], bone['sy']
        dx = tx - SCREEN_CENTER_X
        dy = ty - SCREEN_CENTER_Y
        dist = math.sqrt(dx * dx + dy * dy)
        if dist > max_fov_radius:
            return None

        return {
            'x': tx,
            'y': ty,
            'addr': actor.get('addr'),
            'bone': target_bone,
            'world_dist': world_dist,
            'screen_dist': dist,
        }

    def get_target(self):
        """Find best target bone within FOV"""
        global _last_debug

        if not self.cfg_enabled:
            self.reset_tracking()
            return None

        best = None
        best_dist = float('inf')
        best_world_dist = float('inf')
        max_fov_radius = min(SCREEN_CENTER_X, SCREEN_CENTER_Y) * (self.cfg_fov / 90.0)

        # Target bone from config (only aim at this bone)
        target_bone = self.cfg_bone

        # Debug: count candidates
        candidates_in_fov = []

        # STICKY: Wenn wir ein locked target haben, bevorzuge es
        if self.locked_target_addr:
            for actor in self.actors:
                if actor.get('addr') == self.locked_target_addr:
                    candidate = self.get_actor_candidate(actor, target_bone, max_fov_radius)
                    if candidate:
                        # Locked target noch valide - behalte es
                        if DEBUG_AIM:
                            now = time.time()
                            if now - _last_debug > DEBUG_INTERVAL:
                                _last_debug = now
                                print(f"[AIM DEBUG] STICKY target {candidate['addr']} bone={target_bone} sx={candidate['x']:.1f} sy={candidate['y']:.1f} dist={candidate['screen_dist']:.1f}px")
                        return candidate
            # Locked target nicht mehr sichtbar - reset und suche neues
            if DEBUG_AIM:
                print(f"[AIM DEBUG] STICKY target {self.locked_target_addr} LOST - searching new")
            self.reset_tracking()

        # Find closest target (nur wenn kein locked target)
        for actor in self.actors:
            candidate = self.get_actor_candidate(actor, target_bone, max_fov_radius)
            if not candidate:
                continue

            candidates_in_fov.append(candidate)

            dist = candidate['screen_dist']
            if dist < best_dist:
                best_dist = dist
                best_world_dist = candidate['world_dist']
                best = candidate
            elif dist == best_dist and candidate['world_dist'] < best_world_dist:
                best_dist = dist
                best_world_dist = candidate['world_dist']
                best = candidate

        if best:
            self.locked_target_addr = best['addr']
            self.locked_bone_id = best['bone']

        # Debug logging
        if DEBUG_AIM:
            now = time.time()
            if now - _last_debug > DEBUG_INTERVAL:
                _last_debug = now
                players = [a for a in self.actors if a.get('type') in ('player', 'bot')]
                print(f"[AIM DEBUG] actors={len(self.actors)} players={len(players)} in_fov={len(candidates_in_fov)} fov_radius={max_fov_radius:.0f}px bone={target_bone}")
                for c in candidates_in_fov[:5]:
                    marker = " <-- BEST" if best and c['addr'] == best['addr'] else ""
                    print(f"  - {c['addr']} sx={c['x']:.1f} sy={c['y']:.1f} screen_dist={c['screen_dist']:.1f}px world={c['world_dist']:.1f}m{marker}")

        return best

    def aim_at(self, target):
        """Move crosshair towards target - Exponential Smoothing"""
        global _last_debug
        tx, ty = target['x'], target['y']

        # Smooth target position nur bei smooth > 0 (Lock braucht direkte Response)
        if self.cfg_smoothness > 0:
            if self.smoothed_target is None:
                self.smoothed_target = (tx, ty)
            else:
                smooth_alpha = 0.7
                self.smoothed_target = (
                    self.smoothed_target[0] * (1 - smooth_alpha) + tx * smooth_alpha,
                    self.smoothed_target[1] * (1 - smooth_alpha) + ty * smooth_alpha
                )
            tx, ty = self.smoothed_target

        # Offset vom Crosshair zum Ziel
        dx = tx - SCREEN_CENTER_X
        dy = ty - SCREEN_CENTER_Y
        distance = math.sqrt(dx * dx + dy * dy)

        # Deadzone verhindert Wobble am Ziel
        base_deadzone = self.cfg_deadzone if self.cfg_deadzone else 5.0
        deadzone = max(base_deadzone, 2.0)
        if distance < deadzone:
            return

        dt = 1.0 / AIM_TARGET_FPS

        if self.cfg_smoothness == 0:
            # Lock: direkt zum Ziel, aber mit sanfter Annäherung
            # Bewege genau die Distanz die nötig ist (kein Overshoot möglich)
            move_x = dx
            move_y = dy
        else:
            # Smooth 1-50: exponential decay
            speed = 40.0 - (self.cfg_smoothness - 1) * (35.0 / 49.0)
            factor = 1.0 - math.exp(-speed * dt)
            if distance < 50:
                factor *= (distance / 50.0) * 0.5 + 0.5
            move_x = dx * factor
            move_y = dy * factor

        # Clamp auf Maus-Geschwindigkeit
        move_dist = math.sqrt(move_x * move_x + move_y * move_y)
        max_speed = MAX_FLICK_SPEED
        if distance < 100:
            max_speed = max(8.0, MAX_FLICK_SPEED * (distance / 100.0))

        clamped = False
        if move_dist > max_speed:
            scale = max_speed / move_dist
            move_x *= scale
            move_y *= scale
            clamped = True

        if DEBUG_AIM:
            now = time.time()
            if now - _last_debug > DEBUG_INTERVAL:
                _last_debug = now
                print(f"[AIM DEBUG] aim_at: target=({tx:.1f},{ty:.1f}) offset=({dx:.1f},{dy:.1f}) dist={distance:.1f}px")
                print(f"            smooth={self.cfg_smoothness} move=({move_x:.2f},{move_y:.2f}) max_spd={max_speed:.0f} clamped={clamped}")

        self.move_mouse(move_x, move_y)

    def update_actors(self):
        """Read from mem_server"""
        new_data = False
        try:
            data = self.sock.recv(65536).decode('utf-8')
            if data:
                self.buffer += data
                lines = self.buffer.split('\n')
                self.buffer = lines[-1]
                for line in lines[:-1]:
                    if line.strip():
                        try:
                            msg = json.loads(line)
                            if 'actors' in msg:
                                self.actors = msg['actors']
                                new_data = True
                        except:
                            pass
        except BlockingIOError:
            pass
        except:
            pass
        return new_data

    def find_input_devices(self):
        """Find all input devices (mice and keyboards)"""
        devices = []
        for path in glob.glob('/dev/input/event*'):
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                devices.append(fd)
            except (PermissionError, OSError):
                pass
        return devices

    def listen_input(self):
        """Listen for keybind presses on all input devices"""
        self.input_devices = self.find_input_devices()
        if not self.input_devices:
            print("[AIM] WARNING: No input devices found. Run as root or add user to input group.")
            return

        print(f"[AIM] Listening on {len(self.input_devices)} input devices")

        # evdev event struct: time (16 bytes), type (2), code (2), value (4)
        EVENT_SIZE = 24
        EVENT_FORMAT = 'llHHI'

        while True:
            for fd in self.input_devices[:]:
                try:
                    data = os.read(fd, EVENT_SIZE)
                    if len(data) == EVENT_SIZE:
                        _, _, ev_type, code, value = struct.unpack(EVENT_FORMAT, data)
                        # EV_KEY = 1
                        if ev_type == 1 and code == self.cfg_keybind:
                            with self.lock:
                                self.keybind_pressed = (value == 1)  # 1=press, 0=release
                                if not self.keybind_pressed:
                                    self.locked_target_addr = None
                except BlockingIOError:
                    pass
                except OSError:
                    # Device disconnected
                    try:
                        os.close(fd)
                    except:
                        pass
                    self.input_devices.remove(fd)
            time.sleep(0.001)

    def run(self):
        threading.Thread(target=self.listen_input, daemon=True).start()

        print("[AIM] Running... Ctrl+C to stop")
        print(f"[AIM] Config: {CONFIG_PATH}")
        print(f"[AIM] Hold keybind to aim")

        try:
            while True:
                # Reload config periodically
                now = time.time()
                if now - self.last_config_load > CONFIG_RELOAD_INTERVAL:
                    self.load_config()
                    self.last_config_load = now

                new_data = self.update_actors()
                now = time.time()

                with self.lock:
                    active = self.keybind_pressed

                if not active or not self.cfg_enabled:
                    if self.last_target is not None:
                        self.reset_tracking()
                    time.sleep(1.0 / AIM_TARGET_FPS)
                    continue

                if new_data:
                    target = self.get_target()
                    if target:
                        # Velocity berechnen für Interpolation
                        if self.last_target and self.last_target.get('addr') == target.get('addr'):
                            dt = now - self.last_target_seen
                            if 0.001 < dt < 0.5:  # Sinnvoller Zeitbereich
                                vx = (target['x'] - self.last_target['x']) / dt
                                vy = (target['y'] - self.last_target['y']) / dt
                                # Smooth velocity update (verhindert Sprünge)
                                alpha = 0.3
                                self.target_vel = (
                                    self.target_vel[0] * (1 - alpha) + vx * alpha,
                                    self.target_vel[1] * (1 - alpha) + vy * alpha
                                )
                        else:
                            # Neues Target - reset velocity
                            self.target_vel = (0.0, 0.0)

                        self.last_target = target
                        self.last_target_seen = now
                    else:
                        self.reset_tracking()

                # Aim mit Velocity-Interpolation (nur wenn Target sich wirklich bewegt)
                if self.last_target and (now - self.last_target_seen) <= 0.15:
                    dt = now - self.last_target_seen
                    vx, vy = self.target_vel
                    vel_magnitude = math.sqrt(vx * vx + vy * vy)

                    # Nur interpolieren wenn Velocity > 50 px/s (Target bewegt sich wirklich)
                    if vel_magnitude > 50:
                        interpolated = {
                            'x': self.last_target['x'] + vx * dt,
                            'y': self.last_target['y'] + vy * dt,
                            'addr': self.last_target.get('addr'),
                        }
                        self.aim_at(interpolated)
                    else:
                        # Statisches Target - keine Interpolation (verhindert Wobble)
                        self.aim_at(self.last_target)

                time.sleep(1.0 / AIM_TARGET_FPS)

        except KeyboardInterrupt:
            print("\n[AIM] Stopped")
        finally:
            self.sock.close()
            for fd in self.input_devices:
                try:
                    os.close(fd)
                except:
                    pass


if __name__ == '__main__':
    AimAssist().run()
