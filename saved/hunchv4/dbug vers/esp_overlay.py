#!/usr/bin/env python3
"""
ESP Overlay v2.0 - Ultra Premium Edition
Hyprland/Wayland with gtk-layer-shell
TCP mode (no shared memory).
Si rien ne s'affiche (Layer Shell échoue sous Wayland), lance avec:
  ESP_USE_X11=1 python3 esp_overlay.py
"""
import sys
import json
import cairo
import socket
import math
import time
import os
import warnings

# Suppress deprecation for override_background_color (GTK 3.22+)
warnings.filterwarnings("ignore", category=DeprecationWarning, message=".*override_background_color.*")

# Option: forcer X11 pour que la fenêtre reste au-dessus (utile si Layer Shell échoue)
# Sous X11, un compositeur (picom, compton) est requis pour la transparence ; sinon fenêtre noire.
if os.environ.get("ESP_USE_X11") == "1":
    os.environ.setdefault("GDK_BACKEND", "x11")

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GtkLayerShell', '0.1')
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell

SCREEN_W = 1920
SCREEN_H = 1080
TARGET_FPS = 60  # Balanced for smoothness
REDRAW_INTERVAL_MS = max(1, int(1000 / TARGET_FPS))

# Visual tuning
FONT_FAMILY = "Sans"

# Config file path - hardcoded absolute path to work in all modes
CONFIG_FILE = '/home/hunch/cs16-cheat/src/scanner/ArcDump/.esp_config.json'

# Default config
DEFAULT_CONFIG = {
    'bots': {'enabled': True, 'color': [255, 64, 51], 'shape': 'triangle', 'size': 13, 'max_dist': 0},
    'players': {'enabled': True, 'color': [255, 26, 255], 'shape': 'circle', 'size': 13, 'max_dist': 0},
    'loot': {'enabled': True, 'color': [51, 255, 77], 'shape': 'diamond', 'size': 7, 'max_dist': 0},
    'containers': {'enabled': True, 'color': [0, 255, 255], 'shape': 'square', 'size': 9, 'max_dist': 0},
    'effects': {'bloom': True, 'pulse': True, 'trails': True, 'minimap': False},
    'container_types': {}  # Map of fname_id (hex) -> custom name
}

def merge_config(base, override):
    if not isinstance(base, dict):
        return override if override is not None else base
    out = {}
    ov = override if isinstance(override, dict) else {}
    for key, val in base.items():
        out[key] = merge_config(val, ov.get(key))
    for key, val in ov.items():
        if key not in out:
            out[key] = val
    return out

# Load config
def load_config():
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE) as f:
                return merge_config(DEFAULT_CONFIG, json.load(f))
    except:
        pass
    return merge_config(DEFAULT_CONFIG, {})

CONFIG = load_config()

ENABLE_BLOOM = CONFIG['effects']['bloom']
ENABLE_PULSE = CONFIG['effects']['pulse']
ENABLE_TRAILS = CONFIG['effects']['trails']
ENABLE_MINIMAP = CONFIG['effects']['minimap']
MINIMAP_SIZE = 200
MINIMAP_ZOOM = 0.5

# Distance thresholds
THREAT_CLOSE = 20.0
THREAT_MEDIUM = 50.0
LOOT_DETAIL_DIST = 30.0
CONTAINER_DETAIL_DIST = 80.0

# LOD settings
LOD_HIGH_DIST = 30.0
LOD_MED_DIST = 80.0

# Proximity clustering
PROXIMITY_MERGE_DIST = 15  # pixels - merge items this close
LOOT_CLUSTER_MAX = 3
CONTAINER_CLUSTER_SCREEN_MIN = 8
CONTAINER_CLUSTER_MIN = 3
CONTAINER_CLUSTER_RADIUS = 140
CONTAINER_CLUSTER_CELL = 120
CONTAINER_CLUSTER_MIN_DIST = 50.0  # meters - never cluster containers closer than this

def clamp(value, low, high):
    return max(low, min(high, value))

def lerp(a, b, t):
    return a + (b - a) * t

def distance_2d(x1, y1, x2, y2):
    return math.sqrt((x2 - x1)**2 + (y2 - y1)**2)

def clean_class_name(name):
    if not name:
        return ""
    if name.startswith("Default__"):
        name = name[len("Default__"):]
    if name.startswith("BP_"):
        name = name[len("BP_"):]
    if name.startswith("BPP_"):
        name = name[len("BPP_"):]
    if name.endswith("_C"):
        name = name[:-2]
    return name.replace("_", " ")

def shorten_text(text, max_len):
    if len(text) <= max_len:
        return text
    return text[:max_len - 2] + ".."

def convex_hull(points):
    points = sorted(set(points))
    if len(points) <= 2:
        return points

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)

    upper = []
    for p in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)

    return lower[:-1] + upper[:-1]

class ESPOverlay(Gtk.Window):
    def __init__(self):
        super().__init__()

        self.start_time = time.time()

        # Transparent window (évite fenêtre noire si pas de compositor / visual RGBA)
        self.set_decorated(False)
        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
            try:
                self.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0, 0, 0, 0))
            except Exception:
                pass
        else:
            print("[!] Overlay: pas de visual RGBA (compositor manquant?). Fenêtre peut être noire. Lance avec un compositeur (picom/compton) ou sous Wayland.", file=sys.stderr)
            try:
                self.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0, 0, 0, 0))
            except Exception:
                pass

        self.monitor_desc = "unknown"
        self.monitor_refresh_hz = 0.0
        self._layer_shell_ok = False

        # Layer Shell uniquement sous Wayland (évite CRITICAL/assertions sous X11 ou display mixte)
        on_wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or (os.environ.get("XDG_SESSION_TYPE") == "wayland")
        if on_wayland:
            try:
                GtkLayerShell.init_for_window(self)
                GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
                GtkLayerShell.set_exclusive_zone(self, -1)
                GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
                display = Gdk.Display.get_default()
                target_mon = None
                for i in range(display.get_n_monitors()):
                    mon = display.get_monitor(i)
                    geo = mon.get_geometry()
                    if geo.width >= 1920:
                        target_mon = mon
                        break
                if target_mon is None and display.get_n_monitors() > 0:
                    target_mon = display.get_monitor(0)
                if target_mon:
                    GtkLayerShell.set_monitor(self, target_mon)
                    mfg = target_mon.get_manufacturer() or ""
                    model = target_mon.get_model() or ""
                    self.monitor_desc = f"{mfg} {model}".strip() or "unknown"
                    rate = target_mon.get_refresh_rate()
                    self.monitor_refresh_hz = rate / 1000.0 if rate else 0.0
                    gw, gh = target_mon.get_geometry().width, target_mon.get_geometry().height
                    print(f"[*] Overlay: Layer Shell OK — {self.monitor_desc} {gw}x{gh}@{self.monitor_refresh_hz:.1f}Hz", file=sys.stderr)
                self._layer_shell_ok = True
            except Exception as e:
                print(f"[!] Overlay: Layer Shell non dispo ({e}), fallback fenêtre normale.", file=sys.stderr)
        else:
            print("[*] Overlay: pas sous Wayland, fenêtre normale (keep_above).", file=sys.stderr)

        # Toujours définir taille par défaut et garder au-dessus (sauve quand Layer Shell échoue)
        self.set_default_size(SCREEN_W, SCREEN_H)
        self.set_keep_above(True)
        if not self._layer_shell_ok:
            self.set_type_hint(Gdk.WindowTypeHint.NORMAL)
            self.move(0, 0)
            print("[*] Overlay: fenêtre fallback (keep_above, 1920x1080). Passe-la au premier plan si besoin.", file=sys.stderr)

        # Drawing area (fond transparent pour ne pas masquer le jeu)
        self.drawing_area = Gtk.DrawingArea()
        try:
            self.drawing_area.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0, 0, 0, 0))
        except Exception:
            pass
        self.drawing_area.connect('draw', self.on_draw)
        self.add(self.drawing_area)

        self.actors = []
        self.last_error = None  # erreur mem_server (UWorld invalid, etc.)
        self.buffer = ""
        self.last_draw_time = time.time()
        self.frame_count = 0

        # Config reload
        self.config = load_config()
        self.last_config_check = 0

        # Gradient cache for performance
        self.gradient_cache = {}

        # Connect to mem_server via TCP (retry if server not ready)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # Low latency
        for attempt in range(10):
            try:
                self.sock.connect(('127.0.0.1', 5555))
                break
            except (ConnectionRefusedError, OSError):
                if attempt < 9:
                    time.sleep(0.5)
                else:
                    print("[!] ESP: mem_server non joignable (127.0.0.1:5555). Lance start.sh d'abord.", file=sys.stderr)
                    raise
        self.sock.setblocking(False)
        GLib.io_add_watch(self.sock, GLib.IO_IN, self.on_data)

        GLib.timeout_add(REDRAW_INTERVAL_MS, self.on_tick)

    def on_tick(self):
        # Drive redraws at a fixed rate for smooth animation.
        self.drawing_area.queue_draw()
        return True

    def on_data(self, source, condition):
        try:
            data = source.recv(65536).decode('utf-8')
            if data:
                self.buffer += data
                lines = self.buffer.split('\n')
                self.buffer = lines[-1]

                latest = None
                for line in lines[:-1]:
                    if line.strip():
                        latest = line
                if latest:
                    try:
                        msg = json.loads(latest)
                        if 'actors' in msg:
                            self.actors = msg['actors']
                        self.last_error = msg.get('error')
                    except Exception:
                        pass
        except BlockingIOError:
            pass
        except Exception as e:
            print(f"Socket error: {e}")
            return False
        return True

    def get_time(self):
        return time.time() - self.start_time

    def get_lod_level(self, dist_m):
        """Get Level of Detail: 0=high, 1=med, 2=low"""
        if dist_m < LOD_HIGH_DIST:
            return 0
        elif dist_m < LOD_MED_DIST:
            return 1
        else:
            return 2

    def get_importance_score(self, actor):
        """Calculate importance score for rendering priority"""
        atype = actor.get('type', 'loot')
        dist_m = actor.get('_dist_m', 999)

        if atype == 'bot':
            base = 1000
            if dist_m < THREAT_CLOSE:
                base += 500  # Critical threat
        elif atype == 'player':
            base = 900
        elif atype == 'container':
            base = 500
        else:
            base = 100

        # Distance penalty
        dist_penalty = min(dist_m * 2, 800)
        return base - dist_penalty

    def get_actor_color(self, atype):
        """Get color from config for actor type"""
        type_map = {'bot': 'bots', 'player': 'players', 'container': 'containers', 'loot': 'loot'}
        cfg_type = type_map.get(atype, 'loot')
        color = self.config[cfg_type]['color']
        return (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0)

    def get_actor_size(self, atype):
        """Get size from config for actor type"""
        type_map = {'bot': 'bots', 'player': 'players', 'container': 'containers', 'loot': 'loot'}
        cfg_type = type_map.get(atype, 'loot')
        return self.config[cfg_type]['size']

    def get_actor_max_dist(self, atype):
        """Get max distance (meters) from config for actor type"""
        type_map = {'bot': 'bots', 'player': 'players', 'container': 'containers', 'loot': 'loot'}
        cfg_type = type_map.get(atype, 'loot')
        raw = self.config[cfg_type].get('max_dist', 0)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return 0.0

    def draw_actor_shape(self, ctx, x, y, size, atype, alpha):
        """Draw shape based on config"""
        type_map = {'bot': 'bots', 'player': 'players', 'container': 'containers', 'loot': 'loot'}
        cfg_type = type_map.get(atype, 'loot')
        shape = self.config[cfg_type]['shape']

        r, g, b = self.get_actor_color(atype)

        # Shadow
        ctx.set_source_rgba(0, 0, 0, alpha * 0.9)
        if shape == 'circle':
            ctx.arc(x, y, size + 2, 0, 6.28)
            ctx.fill()
        elif shape == 'triangle':
            self.draw_triangle(ctx, x, y, size + 2, 0)
            ctx.fill()
        elif shape == 'square':
            ctx.rectangle(x - size - 2, y - size - 2, (size + 2) * 2, (size + 2) * 2)
            ctx.fill()
        elif shape == 'diamond':
            self.draw_diamond(ctx, x, y, size + 2)
            ctx.fill()

        # Main shape
        ctx.set_source_rgba(r, g, b, alpha)
        if shape == 'circle':
            ctx.arc(x, y, size, 0, 6.28)
            ctx.fill()
        elif shape == 'triangle':
            self.draw_triangle(ctx, x, y, size, 0)
            ctx.fill()
        elif shape == 'square':
            ctx.rectangle(x - size, y - size, size * 2, size * 2)
            ctx.fill()
        elif shape == 'diamond':
            self.draw_diamond(ctx, x, y, size)
            ctx.fill()

    def draw_gradient_aura(self, ctx, x, y, size, color, alpha, inner_alpha=0.4):
        """Draw gradient glow effect - optimized"""
        ctx.save()
        pattern = cairo.RadialGradient(x, y, 0, x, y, size)
        pattern.add_color_stop_rgba(0, color[0], color[1], color[2], alpha * inner_alpha)
        pattern.add_color_stop_rgba(0.7, color[0], color[1], color[2], alpha * 0.1)
        pattern.add_color_stop_rgba(1.0, color[0], color[1], color[2], 0)
        ctx.set_source(pattern)
        ctx.arc(x, y, size, 0, 6.28)
        ctx.fill()
        ctx.restore()

    def draw_bloom(self, ctx, x, y, size, color, alpha):
        """Bloom effect for important items"""
        if not ENABLE_BLOOM:
            return
        self.draw_gradient_aura(ctx, x, y, size * 2.5, color, alpha * 0.3, inner_alpha=0.2)

    def draw_pulse_ring(self, ctx, x, y, base_size, color, alpha, time_offset=0):
        """Pulsing ring animation"""
        if not ENABLE_PULSE:
            return
        t = self.get_time() + time_offset
        pulse = (math.sin(t * 3) + 1) / 2  # 0 to 1
        ring_size = base_size + pulse * 12
        ring_alpha = alpha * (0.6 - pulse * 0.4)

        ctx.set_source_rgba(color[0], color[1], color[2], ring_alpha)
        ctx.set_line_width(2)
        ctx.arc(x, y, ring_size, 0, 6.28)
        ctx.stroke()

    def draw_trail_line(self, ctx, start_x, start_y, end_x, end_y, color, alpha):
        """Draw gradient trail line"""
        if not ENABLE_TRAILS:
            return

        gradient = cairo.LinearGradient(start_x, start_y, end_x, end_y)
        gradient.add_color_stop_rgba(0, color[0], color[1], color[2], 0)
        gradient.add_color_stop_rgba(0.3, color[0], color[1], color[2], alpha * 0.4)
        gradient.add_color_stop_rgba(1.0, color[0], color[1], color[2], alpha * 0.8)

        ctx.set_source(gradient)
        ctx.set_line_width(1.5)
        ctx.move_to(start_x, start_y)
        ctx.line_to(end_x, end_y)
        ctx.stroke()

    def draw_triangle(self, ctx, x, y, size, rotation=0):
        """Draw triangle (for bots/enemies)"""
        ctx.save()
        ctx.translate(x, y)
        ctx.rotate(rotation)
        ctx.move_to(0, -size)
        ctx.line_to(-size * 0.866, size * 0.5)
        ctx.line_to(size * 0.866, size * 0.5)
        ctx.close_path()
        ctx.restore()

    def draw_diamond(self, ctx, x, y, size):
        """Draw diamond (for loot)"""
        ctx.move_to(x, y - size)
        ctx.line_to(x + size, y)
        ctx.line_to(x, y + size)
        ctx.line_to(x - size, y)
        ctx.close_path()

    def draw_square(self, ctx, x, y, size):
        """Draw square (for containers)"""
        ctx.rectangle(x - size, y - size, size * 2, size * 2)

    def draw_skeleton(self, ctx, bones, connections, color, alpha):
        """Draw skeleton with bones and connections"""
        r, g, b = color

        # Draw bone connections (lines)
        ctx.set_source_rgba(r, g, b, alpha * 0.9)
        ctx.set_line_width(2)

        for bone_a, bone_b in connections:
            a_key = str(bone_a)
            b_key = str(bone_b)
            if a_key in bones and b_key in bones:
                ax, ay = bones[a_key]['sx'], bones[a_key]['sy']
                bx, by = bones[b_key]['sx'], bones[b_key]['sy']

                # Skip if off screen
                if not (0 <= ax <= SCREEN_W and 0 <= ay <= SCREEN_H):
                    continue
                if not (0 <= bx <= SCREEN_W and 0 <= by <= SCREEN_H):
                    continue

                ctx.move_to(ax, ay)
                ctx.line_to(bx, by)
                ctx.stroke()

        # Draw bone joints (small dots)
        ctx.set_source_rgba(r, g, b, alpha)
        for bone_id, bone_data in bones.items():
            sx, sy = bone_data['sx'], bone_data['sy']
            if 0 <= sx <= SCREEN_W and 0 <= sy <= SCREEN_H:
                ctx.arc(sx, sy, 3, 0, 6.28)
                ctx.fill()

        # Draw head slightly larger
        if '6' in bones:
            hx, hy = bones['6']['sx'], bones['6']['sy']
            if 0 <= hx <= SCREEN_W and 0 <= hy <= SCREEN_H:
                ctx.set_source_rgba(r, g, b, alpha * 0.5)
                ctx.arc(hx, hy, 8, 0, 6.28)
                ctx.fill()
                ctx.set_source_rgba(r, g, b, alpha)
                ctx.arc(hx, hy, 5, 0, 6.28)
                ctx.fill()

 
    def draw_text_with_shadow(self, ctx, x, y, text, size, color, alpha=1.0, center=True, shadow_offset=1.5):
        """Draw text with adaptive shadow"""
        ctx.select_font_face(FONT_FAMILY, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(size)

        if center:
            ext = ctx.text_extents(text)
            tx = x - (ext.width / 2 + ext.x_bearing)
            ty = y - (ext.height / 2 + ext.y_bearing)
        else:
            tx, ty = x, y

        # Shadow
        ctx.set_source_rgba(0, 0, 0, alpha * 0.9)
        ctx.move_to(tx + shadow_offset, ty + shadow_offset)
        ctx.show_text(text)

        # Text
        ctx.set_source_rgba(color[0], color[1], color[2], alpha)
        ctx.move_to(tx, ty)
        ctx.show_text(text)

    def draw_health_bar(self, ctx, x, y, width, height, health, max_health, armor, max_armor, alpha):
        """Enhanced health bar with gradient and armor overlay"""
        ratio = clamp(health / max_health if max_health > 0 else 0.0, 0.0, 1.0)
        filled = width * ratio

        # Background
        ctx.set_source_rgba(0, 0, 0, alpha * 0.8)
        ctx.rectangle(x - width / 2, y, width, height)
        ctx.fill()

        # Health gradient
        if filled > 0:
            gradient = cairo.LinearGradient(x - width / 2, y, x - width / 2 + filled, y)
            r = lerp(1.0, 0.1, ratio)
            g = lerp(0.1, 1.0, ratio)
            gradient.add_color_stop_rgba(0, r * 0.8, g * 0.8, 0.2, alpha)
            gradient.add_color_stop_rgba(1, r, g, 0.3, alpha)
            ctx.set_source(gradient)
            ctx.rectangle(x - width / 2, y, filled, height)
            ctx.fill()

        # Armor bar (cyan overlay, uses max_armor for ratio)
        if armor and armor > 0.5 and max_armor > 0:
            armor_ratio = clamp(armor / max_armor, 0.0, 1.0)
            armor_w = width * armor_ratio
            ctx.set_source_rgba(0.3, 0.9, 1.0, alpha * 0.9)
            ctx.rectangle(x - width / 2, y, armor_w, max(1.0, height * 0.4))
            ctx.fill()

        # Border
        ctx.set_source_rgba(0.2, 0.2, 0.2, alpha * 0.9)
        ctx.set_line_width(1)
        ctx.rectangle(x - width / 2, y, width, height)
        ctx.stroke()

    def draw_proximity_cluster(self, ctx, items, color, shape='diamond'):
        """Draw micro-cluster for nearby items"""
        if len(items) < 2:
            return

        # Calculate center
        cx = sum(item['sx'] for item in items) / len(items)
        cy = sum(item['sy'] for item in items) / len(items)
        count = len(items)
        avg_dist = sum(item['_dist_m'] for item in items) / count

        size = clamp(6 + count * 1.5, 8, 16)
        alpha = clamp(1.0 - (avg_dist / 100.0), 0.4, 0.9)

        # Glow
        self.draw_gradient_aura(ctx, cx, cy, size * 2, color, alpha * 0.3)

        # Shape
        shape = shape if shape in ('circle', 'triangle', 'square', 'diamond') else 'diamond'
        ctx.set_source_rgba(0, 0, 0, alpha * 0.7)
        if shape == 'circle':
            ctx.arc(cx, cy, size + 2, 0, 6.28)
        elif shape == 'triangle':
            self.draw_triangle(ctx, cx, cy, size + 2, 0)
        elif shape == 'square':
            self.draw_square(ctx, cx, cy, size + 2)
        else:
            self.draw_diamond(ctx, cx, cy, size + 2)
        ctx.fill()

        ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.85)
        if shape == 'circle':
            ctx.arc(cx, cy, size, 0, 6.28)
        elif shape == 'triangle':
            self.draw_triangle(ctx, cx, cy, size, 0)
        elif shape == 'square':
            self.draw_square(ctx, cx, cy, size)
        else:
            self.draw_diamond(ctx, cx, cy, size)
        ctx.fill()

        # Count label
        if count >= 2:
            self.draw_text_with_shadow(ctx, cx, cy - size - 8, f"x{count}", 10, (1, 1, 1), alpha)

    def on_draw(self, widget, ctx):
        # FPS tracking
        now = time.time()
        self.frame_count += 1
        if now - self.last_draw_time >= 1.0:
            fps = self.frame_count / (now - self.last_draw_time)
            refresh = f"{self.monitor_refresh_hz:.1f}Hz" if self.monitor_refresh_hz else "n/a"
            print(
                f"[FPS] draw={fps:.1f} target={TARGET_FPS} monitor={self.monitor_desc} refresh={refresh}",
                file=sys.stderr,
            )
            self.frame_count = 0
            self.last_draw_time = now

        # Clear
        ctx.set_operator(cairo.OPERATOR_SOURCE)
        ctx.set_source_rgba(0, 0, 0, 0)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)

        # Debug compact en coin (ESP_DEBUG_VISIBLE=1) — petit badge, pas tout l'écran
        if os.environ.get("ESP_DEBUG_VISIBLE") == "1":
            n_actors = len(self.actors)
            n_with_xy = sum(1 for a in self.actors if a.get('sx') is not None and a.get('sy') is not None)
            ctx.select_font_face(FONT_FAMILY, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            ctx.set_font_size(14)
            line1 = "ESP ACTIF"
            line2 = f"Acteurs: {n_actors}  |  A l'ecran: {n_with_xy}"
            if n_actors == 0 and n_with_xy == 0:
                line3 = self.last_error if self.last_error else "Jeu en partie? mem_server + offsets (Chain B) ok?"
            else:
                line3 = ""
            ext1 = ctx.text_extents(line1)
            ext2 = ctx.text_extents(line2)
            ext3 = ctx.text_extents(line3) if line3 else (0, 0, 0, 0, 0)
            pad = 12
            w = max(ext1[2], ext2[2], (ext3[2] if line3 else 0)) + pad * 2
            h = (ext1[3] + 4 + ext2[3] + (4 + ext3[3] if line3 else 0)) + pad * 2
            x0, y0 = 16, 16
            ctx.set_source_rgba(0, 0, 0, 0.8)
            ctx.rectangle(x0, y0, w, h)
            ctx.fill()
            ctx.set_source_rgba(0, 1, 0, 0.9)
            ctx.rectangle(x0, y0, w, h)
            ctx.set_line_width(2)
            ctx.stroke()
            self.draw_text_with_shadow(ctx, x0 + pad, y0 + pad - ext1[1], line1, 14, (0, 1, 0), 1.0, center=False)
            self.draw_text_with_shadow(ctx, x0 + pad, y0 + pad - ext1[1] + ext1[3] + 4, line2, 14, (1, 1, 1), 0.95, center=False)
            if line3:
                self.draw_text_with_shadow(ctx, x0 + pad, y0 + pad - ext1[1] + ext1[3] + 4 + ext2[3] + 4, line3, 11, (1, 0.8, 0.5), 0.9, center=False)

        # Separate onscreen/offscreen
        screen_actors = []

        player_x = 0
        player_y = 0

        for actor in self.actors:
            # Store player position for minimap
            if 'x' in actor and 'y' in actor:
                player_x = actor.get('x', 0)
                player_y = actor.get('y', 0)

            if 'sx' not in actor or 'sy' not in actor:
                continue

            sx, sy = actor['sx'], actor['sy']

            # Precompute common values
            dist_m = (actor.get('dist') or 0) / 100.0
            atype = actor.get('type', 'loot')
            max_dist = self.get_actor_max_dist(atype)
            if max_dist > 0 and dist_m > max_dist:
                continue
            actor['_dist_m'] = dist_m
            actor['_class_clean'] = clean_class_name(actor.get('class_name', ''))
            actor['_importance'] = self.get_importance_score(actor)
            actor['_lod'] = self.get_lod_level(dist_m)

            if 0 <= sx <= SCREEN_W and 0 <= sy <= SCREEN_H:
                screen_actors.append(actor)

        # Config reload (alle 0.5s checken)
        now = time.time()
        if now - self.last_config_check > 0.5:
            self.config = load_config()
            self.last_config_check = now

        # Sort by importance (render low importance first)
        screen_actors.sort(key=lambda a: a['_importance'])

        # Indicateur discret si aucun acteur (pour confirmer que l'overlay tourne)
        if len(screen_actors) == 0:
            self.draw_text_with_shadow(ctx, 12, SCREEN_H - 16, "ESP", 11, (0.4, 0.4, 0.5), 0.4)

        # Group by type and filter by config
        players = [a for a in screen_actors if a.get('type') == 'player' and self.config['players']['enabled']]
        bots = [a for a in screen_actors if a.get('type') == 'bot' and self.config['bots']['enabled']]
        containers = [a for a in screen_actors if a.get('type') == 'container' and self.config['containers']['enabled']]
        loot = [a for a in screen_actors if a.get('type') == 'loot' and self.config['loot']['enabled']]

        # Proximity clustering for loot
        loot_processed = set()
        loot_clusters = []
        loot_individual = []

        for i, item in enumerate(loot):
            if i in loot_processed:
                continue

            # Find nearby items
            cluster = [item]
            loot_processed.add(i)

            for j, other in enumerate(loot[i+1:], i+1):
                if j in loot_processed:
                    continue
                dist = distance_2d(item['sx'], item['sy'], other['sx'], other['sy'])
                if dist < PROXIMITY_MERGE_DIST and len(cluster) < LOOT_CLUSTER_MAX:
                    cluster.append(other)
                    loot_processed.add(j)

            if len(cluster) >= 2:
                loot_clusters.append(cluster)
            else:
                loot_individual.append(item)

        # Draw proximity clusters
        loot_color = self.get_actor_color('loot')
        loot_shape = self.config['loot'].get('shape', 'diamond')
        for cluster in loot_clusters:
            self.draw_proximity_cluster(ctx, cluster, loot_color, shape=loot_shape)

        # Draw individual loot
        for actor in loot_individual:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.get_actor_size('loot')
            if lod == 0:  # High detail
                alpha = 0.9
                show_label = dist_m < LOOT_DETAIL_DIST
            elif lod == 1:  # Medium detail
                alpha = 0.7
                show_label = False
            else:  # Low detail
                alpha = 0.5
                show_label = False

            r, g, b = self.get_actor_color('loot')

            # Bloom for close items
            if dist_m < 15:
                self.draw_bloom(ctx, sx, sy, base_size * 3, (r, g, b), alpha * 0.5)

            # Shape from config
            self.draw_actor_shape(ctx, sx, sy, base_size, 'loot', alpha)

            # Label
            if show_label:
                label = actor['_class_clean']
                if label:
                    label = shorten_text(label, 16)
                    self.draw_text_with_shadow(ctx, sx, sy - base_size - 10, label, 9, (0.9, 1, 0.9), alpha * 0.9)

        # Draw containers (cluster when many are close on screen AND far away)
        containers_near = containers
        container_color = self.get_actor_color('container')

        # Separate close and far containers
        close_containers = [c for c in containers if c['_dist_m'] < CONTAINER_CLUSTER_MIN_DIST]
        far_containers = [c for c in containers if c['_dist_m'] >= CONTAINER_CLUSTER_MIN_DIST]

        # Only cluster far containers
        if len(far_containers) >= CONTAINER_CLUSTER_SCREEN_MIN:
            buckets = {}
            for idx, item in enumerate(far_containers):
                bx = int(item['sx'] // CONTAINER_CLUSTER_CELL)
                by = int(item['sy'] // CONTAINER_CLUSTER_CELL)
                buckets.setdefault((bx, by), []).append(idx)

            visited = set()
            clusters = []
            singles = []
            for idx, item in enumerate(far_containers):
                if idx in visited:
                    continue
                cluster = []
                stack = [idx]
                visited.add(idx)
                while stack:
                    cur = stack.pop()
                    cur_item = far_containers[cur]
                    cluster.append(cur_item)
                    bx = int(cur_item['sx'] // CONTAINER_CLUSTER_CELL)
                    by = int(cur_item['sy'] // CONTAINER_CLUSTER_CELL)
                    for nx in (bx - 1, bx, bx + 1):
                        for ny in (by - 1, by, by + 1):
                            for j in buckets.get((nx, ny), []):
                                if j in visited:
                                    continue
                                other = far_containers[j]
                                if distance_2d(cur_item['sx'], cur_item['sy'], other['sx'], other['sy']) <= CONTAINER_CLUSTER_RADIUS:
                                    visited.add(j)
                                    stack.append(j)

                if len(cluster) >= CONTAINER_CLUSTER_MIN:
                    clusters.append(cluster)
                else:
                    singles.extend(cluster)

            container_shape = self.config['containers'].get('shape', 'square')
            for cluster in clusters:
                self.draw_proximity_cluster(ctx, cluster, container_color, shape=container_shape)
            containers_near = close_containers + singles
        else:
            containers_near = containers

        # Draw individual containers
        for actor in containers_near:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.get_actor_size('container')
            if lod == 0:
                alpha = 0.95
                show_label = True
            elif lod == 1:
                alpha = 0.8
                show_label = dist_m < CONTAINER_DETAIL_DIST
            else:
                alpha = 0.6
                show_label = False

            r, g, b = container_color

            # Glow
            self.draw_gradient_aura(ctx, sx, sy, base_size * 2.5, (r, g, b), alpha * 0.4)

            # Shape from config
            self.draw_actor_shape(ctx, sx, sy, base_size, 'container', alpha)

            if show_label:
                # Use custom name from container_types config, or show fname_id
                fname_id = actor.get('fname_id', '')
                container_types = self.config.get('container_types', {})
                if fname_id and fname_id in container_types:
                    label = container_types[fname_id]
                elif fname_id:
                    # Show short hex ID for unknown types
                    label = fname_id[-8:] if len(fname_id) > 10 else fname_id
                else:
                    label = actor['_class_clean'] or "Container"
                label = shorten_text(label, 18)
                self.draw_text_with_shadow(ctx, sx, sy - base_size - 12, label, 11, (0.9, 1, 1), alpha)
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 10, f"{int(dist_m)}m", 10, (1, 1, 1), alpha * 0.9)

        # Draw bots
        for actor in bots:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.get_actor_size('bot')
            alpha = 0.95 if lod == 0 else (0.85 if lod == 1 else 0.7)
            r, g, b = self.get_actor_color('bot')

            # Draw skeleton if available (bots don't have bones)
            if 'bones' in actor and 'bone_connections' in actor:
                self.draw_skeleton(ctx, actor['bones'], actor['bone_connections'], (r, g, b), alpha)

            # Draw bot parts (from SkeletalReplicationService) - each in different color
            if 'bot_parts' in actor:
                for part_id, part_data in actor['bot_parts'].items():
                    px, py = part_data.get('sx'), part_data.get('sy')
                    if px is None or py is None:
                        continue
                    # Parse hex color to RGB
                    color_hex = part_data.get('color', '#FF0000')
                    pr = int(color_hex[1:3], 16) / 255.0
                    pg = int(color_hex[3:5], 16) / 255.0
                    pb = int(color_hex[5:7], 16) / 255.0
                    # Draw colored dot with glow
                    ctx.set_source_rgba(pr, pg, pb, 0.3)
                    ctx.arc(px, py, 8, 0, 2 * 3.14159)
                    ctx.fill()
                    ctx.set_source_rgba(pr, pg, pb, 0.9)
                    ctx.arc(px, py, 4, 0, 2 * 3.14159)
                    ctx.fill()
                    # Part ID label
                    ctx.set_source_rgba(1, 1, 1, 0.8)
                    ctx.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                    ctx.set_font_size(10)
                    ctx.move_to(px + 6, py - 6)
                    ctx.show_text(f"P{part_id}")

            # If no bones or weakpoints, draw fallback shape
            if 'bones' not in actor and 'bot_parts' not in actor:
                # Critical threat effects
                if dist_m < THREAT_CLOSE:
                    self.draw_bloom(ctx, sx, sy, base_size * 4, (r, g, b), alpha * 0.6)
                    self.draw_pulse_ring(ctx, sx, sy, base_size + 5, (r, g, b), alpha)

                # Gradient background
                self.draw_gradient_aura(ctx, sx, sy, base_size + 10, (r, g, b), alpha * 0.25)

                # Shape from config
                self.draw_actor_shape(ctx, sx, sy, base_size, 'bot', alpha)

            # Label
            self.draw_text_with_shadow(ctx, sx, sy - base_size - 14, "BOT", 12, (r, g, b), alpha)

            # Health bar
            if 'health' in actor and 'max_health' in actor:
                self.draw_health_bar(ctx, sx, sy + base_size + 6, 40, 5, actor['health'], actor['max_health'], actor.get('armor', 0), actor.get('max_armor', 100), alpha)
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 18, f"{int(dist_m)}m", 10, (1, 1, 1), alpha * 0.9)
            else:
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 10, f"{int(dist_m)}m", 10, (1, 1, 1), alpha * 0.9)

        # Draw players
        for actor in players:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.get_actor_size('player')
            alpha = 0.95 if lod == 0 else (0.85 if lod == 1 else 0.7)
            r, g, b = self.get_actor_color('player')

            # Draw skeleton if available, otherwise fallback to shape
            if 'bones' in actor and 'bone_connections' in actor and len(actor['bones']) > 0:
                self.draw_skeleton(ctx, actor['bones'], actor['bone_connections'], (r, g, b), alpha)
            else:
                # Fallback: only draw shape for far players or when bones unavailable
                if dist_m > 50:
                    # Gradient aura
                    self.draw_gradient_aura(ctx, sx, sy, base_size + 10, (r, g, b), alpha * 0.25)
                    # Shape from config
                    self.draw_actor_shape(ctx, sx, sy, base_size, 'player', alpha)

            # Name
            pname = actor.get('player_name') or "Player"
            pname = shorten_text(pname, 16)
            self.draw_text_with_shadow(ctx, sx, sy - base_size - 14, pname, 12, (r, g, b), alpha)

            # Health bar
            if 'health' in actor and 'max_health' in actor:
                self.draw_health_bar(ctx, sx, sy + base_size + 6, 42, 5, actor['health'], actor['max_health'], actor.get('armor', 0), actor.get('max_armor', 100), alpha)
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 18, f"{int(dist_m)}m", 10, (1, 1, 1), alpha * 0.9)
            else:
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 10, f"{int(dist_m)}m", 10, (1, 1, 1), alpha * 0.9)

        return False

def main():
    win = ESPOverlay()
    win.connect('destroy', Gtk.main_quit)
    win.show_all()

    # Apply input passthrough
    gdk_win = win.get_window()
    if gdk_win:
        region = cairo.Region(cairo.RectangleInt(0, 0, 0, 0))
        gdk_win.input_shape_combine_region(region, 0, 0)

    try:
        Gtk.main()
    except KeyboardInterrupt:
        pass
    finally:
        win.sock.close()

if __name__ == '__main__':
    main()
