#!/usr/bin/env python3

import sys
import json
import cairo
import socket
import math
import time
import os

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GtkLayerShell', '0.1')
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell

# Screen size — must match your monitor (and match arc_esp SCREEN_W/SCREEN_H)
SCREEN_W = 1920
SCREEN_H = 1080

# Visual tuning
FONT_FAMILY = "Sans"

# Config file path - use absolute path to work in all modes
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.esp_config.json')

# Default config - comprehensive settings for all visual features
DEFAULT_CONFIG = {
    'overlay': {
        'monitor_width': 1920,     # Match your monitor (same as SCREEN_W)
        'monitor_height': 1080,    # Match your monitor (same as SCREEN_H)
        'monitor_index': -1         # -1 = use resolution match, 0+ = specific monitor index
    },
    'bots': {
        'enabled': True,
        'color': [255, 64, 51],
        'shape': 'triangle',
        'size': 13,
        'snapline': True,
        'snapline_min': 30,
        'snapline_max': 300,
        'glow': True,
        'pulse': True,
        'label': True,
        'distance': True,
        'health_bar': True
    },
    'players': {
        'enabled': True,
        'color': [255, 26, 255],
        'shape': 'circle',
        'size': 13,
        'opacity': 100,
        'reticle_opacity': 10,
        'reticle_hide': ['icon', 'snapline', 'name', 'distance', 'glow'],  # Elements to hide in reticle box
        'reticle_box_x': 60,
        'reticle_box_y': 60,
        'reticle_unhide_delay': 5,  # Tenths of a second (5 = 0.5s)
        'snapline': True,
        'snapline_min': 30,
        'snapline_max': 300,
        'glow': True,
        'name': True,
        'distance': True,
        'health_bar': True
    },
    'loot': {
        'enabled': True,
        'color': [51, 255, 77],
        'shape': 'diamond',
        'size': 7,
        'glow': True,
        'label': True,
        'label_dist': 30,
        'clustering': True
    },
    'containers': {
        'enabled': True,
        'color': [0, 255, 255],
        'shape': 'square',
        'size': 9,
        'glow': True,
        'label': True,
        'distance': True
    },
    'indicators': {
        'elevation': True,
        'elevation_threshold': 2,
        'facing': True
    },
    'effects': {
        'bloom': True,
        'reticle_fade': True,
        'reticle_radius': 80,
        'offscreen': True,
        'minimap': False
    }
}

# Load config with deep merge to handle partial configs
def deep_merge(base, override):
    """Deep merge override into base, returning new dict"""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result

def load_config():
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE) as f:
                loaded = json.load(f)
                # Deep merge with defaults to handle missing keys
                return deep_merge(DEFAULT_CONFIG, loaded)
    except:
        pass
    return DEFAULT_CONFIG.copy()

def get_config(cfg, *keys, default=None):
    """Safely get nested config value with fallback"""
    val = cfg
    for key in keys:
        if isinstance(val, dict) and key in val:
            val = val[key]
        else:
            return default
    return val

CONFIG = load_config()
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
MICRO_CLUSTER_MAX = 3

# Skeleton bone indices (actual UE skeletal mesh bone IDs from arc_esp)
# These are dictionary keys in the bones data sent by arc_esp
BONE_PELVIS = 1
BONE_CHEST = 4       # spine_02
BONE_NECK = 6
BONE_HEAD = 7
BONE_L_UPPERARM = 8
BONE_L_LOWERARM = 9
BONE_L_HAND = 10
BONE_R_UPPERARM = 42
BONE_R_LOWERARM = 43
BONE_R_HAND = 44
BONE_L_THIGH = 65
BONE_L_CALF = 66
BONE_L_FOOT = 67
BONE_R_THIGH = 69
BONE_R_CALF = 70
BONE_R_FOOT = 71

# Skeleton connections using actual bone IDs
SKELETON_CONNECTIONS = [
    # Spine (head -> neck -> chest -> pelvis)
    (BONE_HEAD, BONE_NECK),
    (BONE_NECK, BONE_CHEST),
    (BONE_CHEST, BONE_PELVIS),
    # Left arm (neck -> upper -> lower -> hand)
    (BONE_NECK, BONE_L_UPPERARM),
    (BONE_L_UPPERARM, BONE_L_LOWERARM),
    (BONE_L_LOWERARM, BONE_L_HAND),
    # Right arm (neck -> upper -> lower -> hand)
    (BONE_NECK, BONE_R_UPPERARM),
    (BONE_R_UPPERARM, BONE_R_LOWERARM),
    (BONE_R_LOWERARM, BONE_R_HAND),
    # Left leg (pelvis -> thigh -> calf -> foot)
    (BONE_PELVIS, BONE_L_THIGH),
    (BONE_L_THIGH, BONE_L_CALF),
    (BONE_L_CALF, BONE_L_FOOT),
    # Right leg (pelvis -> thigh -> calf -> foot)
    (BONE_PELVIS, BONE_R_THIGH),
    (BONE_R_THIGH, BONE_R_CALF),
    (BONE_R_CALF, BONE_R_FOOT),
]

# 3D Box edge connections (8 corners -> 12 edges)
BOX_EDGES = [
    (0, 1), (1, 2), (2, 3), (3, 0),  # Bottom face
    (4, 5), (5, 6), (6, 7), (7, 4),  # Top face
    (0, 4), (1, 5), (2, 6), (3, 7),  # Vertical edges
]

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
        # Track when actors were last in reticle hide box: {actor_key: last_in_box_time}
        self.reticle_hide_times = {}

        # Transparent window
        self.set_decorated(False)
        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)

        # Layer shell setup
        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)

        # Force full screen size
        self.set_default_size(SCREEN_W, SCREEN_H)
        self.set_size_request(SCREEN_W, SCREEN_H)

        # Set all margins to 0
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 0)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 0)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, 0)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, 0)

        # Set monitor - configurable by resolution or index
        display = Gdk.Display.get_default()
        target_mon = None

        # Config options: monitor_width/monitor_height to match, or monitor_index
        # Use global CONFIG since self.config isn't set yet
        target_width = get_config(CONFIG, 'overlay', 'monitor_width', default=3840)
        target_height = get_config(CONFIG, 'overlay', 'monitor_height', default=2160)
        target_index = get_config(CONFIG, 'overlay', 'monitor_index', default=-1)

        for i in range(display.get_n_monitors()):
            mon = display.get_monitor(i)
            geo = mon.get_geometry()
            print(f"[OVERLAY] Monitor {i}: {geo.width}x{geo.height} at ({geo.x},{geo.y})")

            # Match by index if specified
            if target_index >= 0 and i == target_index:
                target_mon = mon
                print(f"[OVERLAY] Selected monitor {i} by index")
                break
            # Match by resolution
            elif target_index < 0 and geo.width == target_width and geo.height == target_height:
                target_mon = mon
                print(f"[OVERLAY] Selected monitor {i} by resolution {target_width}x{target_height}")
                break

        # Fallback to monitor at (0,0) if no match
        if not target_mon:
            for i in range(display.get_n_monitors()):
                mon = display.get_monitor(i)
                geo = mon.get_geometry()
                if geo.x == 0 and geo.y == 0:
                    target_mon = mon
                    print(f"[OVERLAY] Fallback to monitor at (0,0)")
                    break

        if target_mon:
            GtkLayerShell.set_monitor(self, target_mon)
            geo = target_mon.get_geometry()
            print(f"[OVERLAY] Using monitor: {geo.width}x{geo.height}")
            # Store actual monitor size for drawing
            self.monitor_w = geo.width
            self.monitor_h = geo.height
        else:
            self.monitor_w = SCREEN_W
            self.monitor_h = SCREEN_H

        # Drawing area - ensure it expands to fill
        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_hexpand(True)
        self.drawing_area.set_vexpand(True)
        self.drawing_area.set_size_request(SCREEN_W, SCREEN_H)
        self.drawing_area.connect('draw', self.on_draw)
        self.add(self.drawing_area)

        self.actors = []
        self.buffer = ""
        self.last_draw_time = 0
        self.frame_count = 0

        # Config reload
        self.config = load_config()
        self.last_config_check = 0
        self.last_minimap_state = False
        self.radar_process = None

        # Gradient cache for performance
        self.gradient_cache = {}

        # Connect to mem_server
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.connect(('127.0.0.1', 5555))
        self.sock.setblocking(False)

        GLib.io_add_watch(self.sock, GLib.IO_IN, self.on_data)
        # No fixed timer - redraw triggered by data updates (synced to game FPS)

    def on_data(self, source, condition):
        try:
            # Read raw bytes and decode with error handling
            raw_data = source.recv(65536)
            if not raw_data:
                return True

            # Decode with replacement for invalid UTF-8 bytes
            try:
                data = raw_data.decode('utf-8')
            except UnicodeDecodeError:
                data = raw_data.decode('utf-8', errors='replace')
                print(f"[OVERLAY] Warning: received invalid UTF-8 bytes", file=sys.stderr)

            self.buffer += data

            # Find complete messages (newline-delimited)
            # Process messages as we find them to avoid buffering issues
            while '\n' in self.buffer:
                newline_pos = self.buffer.index('\n')
                line = self.buffer[:newline_pos]
                self.buffer = self.buffer[newline_pos + 1:]

                if not line.strip():
                    continue

                try:
                    msg = json.loads(line)
                    if 'actors' in msg:
                        self.actors = msg['actors']
                        # Debug: periodically print actor count
                        if not hasattr(self, '_debug_count'):
                            self._debug_count = 0
                        self._debug_count += 1
                        if self._debug_count % 60 == 0:
                            with_screen = sum(1 for a in self.actors if 'sx' in a and 'sy' in a)
                            print(f"[OVERLAY] Received {len(self.actors)} actors, {with_screen} with screen coords", file=sys.stderr)
                        # Trigger redraw immediately after data update (game FPS synced)
                        self.drawing_area.queue_draw()
                except json.JSONDecodeError as e:
                    # Log parse error with context
                    print(f"[OVERLAY] JSON parse error at col {e.colno}: {e.msg}", file=sys.stderr)
                    # Show the problematic area for debugging
                    if e.colno > 0 and len(line) > 0:
                        start = max(0, e.colno - 50)
                        end = min(len(line), e.colno + 50)
                        snippet = line[start:end]
                        print(f"[OVERLAY] Near position {e.colno}: ...{repr(snippet)}...", file=sys.stderr)
                except Exception as e:
                    print(f"[OVERLAY] Parse error: {e}", file=sys.stderr)

            # Safety: if buffer grows too large without newlines, it's corrupted - reset
            if len(self.buffer) > 200000:
                print(f"[OVERLAY] Warning: buffer overflow ({len(self.buffer)} bytes), resetting", file=sys.stderr)
                self.buffer = ""

        except BlockingIOError:
            pass
        except Exception as e:
            print(f"[OVERLAY] Socket error: {e}", file=sys.stderr)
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

    def scale_by_distance(self, base_size, dist_m, min_scale=0.4, max_scale=1.0, near_dist=10, far_dist=200):
        """Scale size based on distance - closer = larger, farther = smaller"""
        if dist_m <= near_dist:
            return base_size * max_scale
        if dist_m >= far_dist:
            return base_size * min_scale
        # Linear interpolation between near and far
        t = (dist_m - near_dist) / (far_dist - near_dist)
        scale = max_scale - t * (max_scale - min_scale)
        return base_size * scale

    def alpha_by_distance(self, base_alpha, dist_m, min_alpha=0.3, near_dist=10, far_dist=200):
        """Scale alpha based on distance - closer = more opaque, farther = more transparent"""
        if dist_m <= near_dist:
            return base_alpha
        if dist_m >= far_dist:
            return base_alpha * min_alpha
        # Linear interpolation
        t = (dist_m - near_dist) / (far_dist - near_dist)
        return base_alpha * (1.0 - t * (1.0 - min_alpha))

    def format_distance_with_elevation(self, dist_m, elev, facing=False):
        """Format distance string with elevation and facing indicators based on config."""
        dist_str = f"{int(dist_m)}m"

        # Build indicator prefix (no brackets) based on config
        indicators = []

        # Facing indicator
        if facing and get_config(self.config, 'indicators', 'facing', default=True):
            indicators.append("!")  # Actor is facing player (potential LOS)

        # Elevation indicator
        if get_config(self.config, 'indicators', 'elevation', default=True):
            threshold = get_config(self.config, 'indicators', 'elevation_threshold', default=2)
            if elev > threshold:
                indicators.append("^")  # Actor is above player
            elif elev < -threshold:
                indicators.append("v")  # Actor is below player

        if indicators:
            return " ".join(indicators) + " " + dist_str
        return dist_str

    def get_reticle_fade(self, sx, sy, min_opacity_pct=10):
        """Calculate alpha multiplier based on distance from screen center (reticle).
        Returns 1.0 when far from center or disabled, min_opacity_pct/100 when at center.
        min_opacity_pct: 0 = invisible at center, 100 = no fade effect"""
        if not get_config(self.config, 'effects', 'reticle_fade', default=True):
            return 1.0

        fade_radius = get_config(self.config, 'effects', 'reticle_radius', default=80)
        min_alpha_mult = min_opacity_pct / 100.0

        cx, cy = SCREEN_W / 2, SCREEN_H / 2
        dist_from_center = math.sqrt((sx - cx) ** 2 + (sy - cy) ** 2)
        if dist_from_center >= fade_radius:
            return 1.0
        # Smooth fade: closer to center = more transparent
        t = dist_from_center / fade_radius
        return min_alpha_mult + t * (1.0 - min_alpha_mult)

    def is_in_reticle_box(self, sx, sy, box_x, box_y):
        """Check if screen position is within the reticle hide box."""
        cx, cy = SCREEN_W / 2, SCREEN_H / 2
        return abs(sx - cx) <= box_x and abs(sy - cy) <= box_y

    def get_reticle_hidden_elements(self, sx, sy, actor_key):
        """Check if actor is in reticle box and return set of elements to hide.
        Returns empty set if nothing should be hidden, otherwise returns set of element names."""
        hide_elements = get_config(self.config, 'players', 'reticle_hide', default=[])

        # If no elements configured to hide, return empty set
        if not hide_elements:
            return set()

        box_x = get_config(self.config, 'players', 'reticle_box_x', default=60)
        box_y = get_config(self.config, 'players', 'reticle_box_y', default=60)
        delay_tenths = get_config(self.config, 'players', 'reticle_unhide_delay', default=5)
        delay = delay_tenths / 10.0  # Convert from tenths to seconds

        now = time.time()
        in_box = self.is_in_reticle_box(sx, sy, box_x, box_y)

        if in_box:
            # Currently in box - update timestamp and return elements to hide
            self.reticle_hide_times[actor_key] = now
            return set(hide_elements)
        elif actor_key in self.reticle_hide_times:
            # Was in box recently - check if delay has passed
            last_in_box = self.reticle_hide_times[actor_key]
            if now - last_in_box < delay:
                return set(hide_elements)
            else:
                # Delay passed, clean up and show
                del self.reticle_hide_times[actor_key]
                return set()
        return set()

    def draw_actor_shape(self, ctx, x, y, size, atype, alpha):
        """Draw shape based on config. Size 0 means no icon."""
        if size <= 0:
            return  # Size 0 = no icon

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
        if not get_config(self.config, 'effects', 'bloom', default=True):
            return
        self.draw_gradient_aura(ctx, x, y, size * 2.5, color, alpha * 0.3, inner_alpha=0.2)

    def draw_pulse_ring(self, ctx, x, y, base_size, color, alpha, atype='bot', time_offset=0):
        """Pulsing ring animation - checks per-actor-type pulse setting"""
        type_map = {'bot': 'bots', 'player': 'players'}
        cfg_type = type_map.get(atype, 'bots')
        if not get_config(self.config, cfg_type, 'pulse', default=True):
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
        """Draw gradient trail line for offscreen indicators"""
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

    def draw_health_bar(self, ctx, x, y, width, height, health, max_health, armor, alpha):
        """Enhanced health bar with gradient"""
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

        # Armor bar
        if armor and armor > 1.0:
            armor_ratio = clamp(armor / max_health, 0.0, 1.0)
            armor_w = width * armor_ratio
            ctx.set_source_rgba(0.3, 0.9, 1.0, alpha * 0.9)
            ctx.rectangle(x - width / 2, y, armor_w, max(1.0, height * 0.4))
            ctx.fill()

        # Border
        ctx.set_source_rgba(0.2, 0.2, 0.2, alpha * 0.9)
        ctx.set_line_width(1)
        ctx.rectangle(x - width / 2, y, width, height)
        ctx.stroke()

    def draw_skeleton(self, ctx, bones, color, alpha):
        """Draw skeleton lines connecting bones (dictionary format with bone ID keys)"""
        if not isinstance(bones, dict) or len(bones) < 6:
            return

        # Draw bone connections (thin lines)
        ctx.set_line_width(1.5)
        for (bone_a, bone_b) in SKELETON_CONNECTIONS:
            # Keys are string versions of bone IDs
            key_a = str(bone_a)
            key_b = str(bone_b)

            if key_a not in bones or key_b not in bones:
                continue

            b1, b2 = bones[key_a], bones[key_b]
            if not b1.get('sx') or not b2.get('sx'):
                continue

            x1, y1 = b1['sx'], b1['sy']
            x2, y2 = b2['sx'], b2['sy']

            # Skip if either point is off screen
            if not (0 <= x1 <= SCREEN_W and 0 <= y1 <= SCREEN_H):
                continue
            if not (0 <= x2 <= SCREEN_W and 0 <= y2 <= SCREEN_H):
                continue

            # Main line (no shadow for cleaner look)
            ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.9)
            ctx.move_to(x1, y1)
            ctx.line_to(x2, y2)
            ctx.stroke()

        # Draw small joint dots
        for bone_id, bone_data in bones.items():
            if not bone_data.get('sx'):
                continue
            x, y = bone_data['sx'], bone_data['sy']

            # Skip if off screen
            if not (0 <= x <= SCREEN_W and 0 <= y <= SCREEN_H):
                continue

            # Small dot at joint
            ctx.set_source_rgba(color[0], color[1], color[2], alpha)
            ctx.arc(x, y, 2, 0, 6.28)
            ctx.fill()

        # Draw head slightly larger (bone ID 7)
        if '7' in bones:
            head = bones['7']
            hx, hy = head.get('sx'), head.get('sy')
            if hx and hy and 0 <= hx <= SCREEN_W and 0 <= hy <= SCREEN_H:
                ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.5)
                ctx.arc(hx, hy, 6, 0, 6.28)
                ctx.fill()
                ctx.set_source_rgba(color[0], color[1], color[2], alpha)
                ctx.arc(hx, hy, 4, 0, 6.28)
                ctx.fill()

    def draw_3d_box(self, ctx, box_corners, color, alpha):
        """Draw 3D wireframe bounding box"""
        if len(box_corners) < 8:
            return

        def is_valid_corner(c):
            """Check if corner is within extended screen bounds"""
            if not c or len(c) < 2:
                return False
            x, y = c[0], c[1]
            return -1000 < x < 5000 and -1000 < y < 3000

        ctx.set_line_width(1.5)
        for (i1, i2) in BOX_EDGES:
            if i1 >= len(box_corners) or i2 >= len(box_corners):
                continue
            c1, c2 = box_corners[i1], box_corners[i2]

            # Skip edges where either corner is invalid
            if not is_valid_corner(c1) or not is_valid_corner(c2):
                continue

            # Shadow
            ctx.set_source_rgba(0, 0, 0, alpha * 0.6)
            ctx.move_to(c1[0] + 1, c1[1] + 1)
            ctx.line_to(c2[0] + 1, c2[1] + 1)
            ctx.stroke()

            # Main line
            ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.8)
            ctx.move_to(c1[0], c1[1])
            ctx.line_to(c2[0], c2[1])
            ctx.stroke()

    def draw_snapline(self, ctx, target_x, target_y, color, alpha, dist_m):
        """Draw snapline from bottom center of screen to target"""
        # Start from bottom center
        start_x = SCREEN_W / 2
        start_y = SCREEN_H

        # Simple solid line
        ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.5)
        ctx.set_line_width(1.0)
        ctx.move_to(start_x, start_y)
        ctx.line_to(target_x, target_y)
        ctx.stroke()

    def draw_bone_outline(self, ctx, bones, color, alpha):
        """Draw skeletal outline with enhanced style (legacy fallback)"""
        points = [(b['sx'], b['sy']) for b in bones if 'sx' in b and 'sy' in b]
        if len(points) < 3:
            return

        hull = convex_hull(points)
        if len(hull) < 3:
            return

        xs = [p[0] for p in hull]
        ys = [p[1] for p in hull]
        if (max(xs) - min(xs)) < 6 or (max(ys) - min(ys)) < 6:
            return

        # Fill with gradient
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        max_dist = max(distance_2d(cx, cy, x, y) for x, y in hull)

        pattern = cairo.RadialGradient(cx, cy, 0, cx, cy, max_dist)
        pattern.add_color_stop_rgba(0, color[0], color[1], color[2], alpha * 0.15)
        pattern.add_color_stop_rgba(1, color[0], color[1], color[2], alpha * 0.05)

        ctx.set_source(pattern)
        ctx.move_to(hull[0][0], hull[0][1])
        for px, py in hull[1:]:
            ctx.line_to(px, py)
        ctx.close_path()
        ctx.fill_preserve()

        # Outline
        ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.95)
        ctx.set_line_width(2)
        ctx.stroke()

    def draw_proximity_cluster(self, ctx, items, color):
        """Draw micro-cluster for nearby items"""
        if len(items) < 2:
            return

        # Calculate center using scaled coordinates
        cx = sum(item['sx'] for item in items) / len(items)
        cy = sum(item['sy'] for item in items) / len(items)
        count = len(items)
        avg_dist = sum(item['_dist_m'] for item in items) / count

        size = clamp(6 + count * 1.5, 8, 16)
        alpha = clamp(1.0 - (avg_dist / 100.0), 0.4, 0.9)

        # Glow
        self.draw_gradient_aura(ctx, cx, cy, size * 2, color, alpha * 0.3)

        # Diamond
        ctx.set_source_rgba(0, 0, 0, alpha * 0.7)
        self.draw_diamond(ctx, cx, cy, size + 2)
        ctx.fill()

        ctx.set_source_rgba(color[0], color[1], color[2], alpha * 0.85)
        self.draw_diamond(ctx, cx, cy, size)
        ctx.fill()

        # Count label
        if count >= 2:
            self.draw_text_with_shadow(ctx, cx, cy - size - 8, f"x{count}", 10, (1, 1, 1), alpha)

    def draw_minimap(self, ctx, actors, player_x, player_y):
        """Draw minimap in corner"""
        if not get_config(self.config, 'effects', 'minimap', default=False):
            return

        # Minimap position (top-right corner)
        map_x = SCREEN_W - MINIMAP_SIZE - 20
        map_y = 20

        # Background
        ctx.set_source_rgba(0, 0, 0, 0.7)
        ctx.rectangle(map_x, map_y, MINIMAP_SIZE, MINIMAP_SIZE)
        ctx.fill()

        # Border
        ctx.set_source_rgba(0.3, 0.3, 0.3, 0.9)
        ctx.set_line_width(2)
        ctx.rectangle(map_x, map_y, MINIMAP_SIZE, MINIMAP_SIZE)
        ctx.stroke()

        center_x = map_x + MINIMAP_SIZE / 2
        center_y = map_y + MINIMAP_SIZE / 2

        # Draw player (center)
        ctx.set_source_rgba(1, 1, 1, 0.9)
        ctx.arc(center_x, center_y, 3, 0, 6.28)
        ctx.fill()

        # Draw actors
        for actor in actors:
            dx = (actor['x'] - player_x) * MINIMAP_ZOOM / 100
            dy = (actor['y'] - player_y) * MINIMAP_ZOOM / 100

            mx = center_x + dx
            my = center_y + dy

            # Clamp to minimap bounds
            if abs(dx) > MINIMAP_SIZE/2 or abs(dy) > MINIMAP_SIZE/2:
                continue

            atype = actor.get('type', 'loot')
            if atype == 'bot':
                color = (1, 0.2, 0.2)
            elif atype == 'player':
                color = (1, 0, 1)
            elif atype == 'container':
                color = (0, 1, 1)
            else:
                color = (0.2, 1, 0.2)

            ctx.set_source_rgba(color[0], color[1], color[2], 0.8)
            ctx.arc(mx, my, 2, 0, 6.28)
            ctx.fill()

    def on_draw(self, widget, ctx):
        # FPS tracking (optional)
        now = time.time()
        if now - self.last_draw_time > 1.0:
            # print(f"FPS: {self.frame_count}", file=sys.stderr)
            self.frame_count = 0
            self.last_draw_time = now
        self.frame_count += 1

        # Clear
        ctx.set_operator(cairo.OPERATOR_SOURCE)
        ctx.set_source_rgba(0, 0, 0, 0)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)

        # Separate onscreen/offscreen
        screen_actors = []
        offscreen_actors = []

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
            dist_m = actor.get('dist', 0) / 100.0
            actor['_dist_m'] = dist_m
            actor['_elev'] = actor.get('elev', 0)  # Elevation difference in meters
            actor['_class_clean'] = clean_class_name(actor.get('class_name', ''))
            actor['_importance'] = self.get_importance_score(actor)
            actor['_lod'] = self.get_lod_level(dist_m)

            if 0 <= sx <= SCREEN_W and 0 <= sy <= SCREEN_H:
                screen_actors.append(actor)
            else:
                offscreen_actors.append(actor)

        # Config reload (alle 0.5s checken)
        now = time.time()
        if now - self.last_config_check > 0.5:
            self.config = load_config()
            self.last_config_check = now

            # Check minimap/radar toggle
            minimap_enabled = self.config['effects']['minimap']
            if minimap_enabled != self.last_minimap_state:
                self.last_minimap_state = minimap_enabled
                if minimap_enabled:
                    # Start radar
                    if self.radar_process is None:
                        import subprocess
                        self.radar_process = subprocess.Popen(['python3', 'radar_client.py'])
                        print("[RADAR] Started", file=sys.stderr)
                else:
                    # Stop radar
                    if self.radar_process:
                        self.radar_process.terminate()
                        self.radar_process = None
                        print("[RADAR] Stopped", file=sys.stderr)

        # Sort by importance (render low importance first)
        screen_actors.sort(key=lambda a: a['_importance'])

        # Group by type and filter by config
        players = [a for a in screen_actors if a.get('type') == 'player' and self.config['players']['enabled']]
        bots = [a for a in screen_actors if a.get('type') == 'bot' and self.config['bots']['enabled']]
        containers = [a for a in screen_actors if a.get('type') == 'container' and self.config['containers']['enabled']]
        loot = [a for a in screen_actors if a.get('type') == 'loot' and self.config['loot']['enabled']]

        # Proximity clustering for loot (if enabled in config)
        loot_processed = set()
        loot_clusters = []
        loot_individual = []

        clustering_enabled = get_config(self.config, 'loot', 'clustering', default=True)

        for i, item in enumerate(loot):
            if i in loot_processed:
                continue

            if clustering_enabled:
                # Find nearby items
                cluster = [item]
                loot_processed.add(i)

                for j, other in enumerate(loot[i+1:], i+1):
                    if j in loot_processed:
                        continue
                    dist = distance_2d(item['sx'], item['sy'], other['sx'], other['sy'])
                    if dist < PROXIMITY_MERGE_DIST and len(cluster) < MICRO_CLUSTER_MAX:
                        cluster.append(other)
                        loot_processed.add(j)

                if len(cluster) >= 2:
                    loot_clusters.append(cluster)
                else:
                    loot_individual.append(item)
            else:
                loot_individual.append(item)
                loot_processed.add(i)

        # Draw proximity clusters
        loot_color = self.get_actor_color('loot')
        for cluster in loot_clusters:
            self.draw_proximity_cluster(ctx, cluster, loot_color)

        # Draw individual loot
        for actor in loot_individual:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.scale_by_distance(self.get_actor_size('loot'), dist_m, min_scale=0.5, far_dist=100)
            if lod == 0:  # High detail
                alpha = 0.9
                label_dist = get_config(self.config, 'loot', 'label_dist', default=30)
                show_label = dist_m < label_dist
            elif lod == 1:  # Medium detail
                alpha = 0.7
                show_label = False
            else:  # Low detail
                alpha = 0.5
                show_label = False
            alpha = self.alpha_by_distance(alpha, dist_m, min_alpha=0.4, far_dist=100)
            alpha *= self.get_reticle_fade(sx, sy)  # Fade when near crosshair

            r, g, b = self.get_actor_color('loot')

            # Glow for close items (config controlled)
            if dist_m < 15 and get_config(self.config, 'loot', 'glow', default=True):
                self.draw_bloom(ctx, sx, sy, base_size * 3, (r, g, b), alpha * 0.5)

            # Shape from config
            self.draw_actor_shape(ctx, sx, sy, base_size, 'loot', alpha)

            # Label (config controlled)
            if show_label and get_config(self.config, 'loot', 'label', default=True):
                label = actor['_class_clean']
                if label:
                    label = shorten_text(label, 16)
                    self.draw_text_with_shadow(ctx, sx, sy - base_size - 10, label, 9, (0.9, 1, 0.9), alpha * 0.9)

        # Draw containers
        for actor in containers:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.scale_by_distance(self.get_actor_size('container'), dist_m, min_scale=0.5, far_dist=150)
            if lod == 0:
                alpha = 0.95
                show_label = True
            elif lod == 1:
                alpha = 0.8
                show_label = dist_m < CONTAINER_DETAIL_DIST
            else:
                alpha = 0.6
                show_label = False
            alpha = self.alpha_by_distance(alpha, dist_m, min_alpha=0.4, far_dist=150)
            alpha *= self.get_reticle_fade(sx, sy)  # Fade when near crosshair

            r, g, b = self.get_actor_color('container')

            # Glow (config controlled)
            if get_config(self.config, 'containers', 'glow', default=True):
                self.draw_gradient_aura(ctx, sx, sy, base_size * 2.5, (r, g, b), alpha * 0.4)

            # Shape from config
            self.draw_actor_shape(ctx, sx, sy, base_size, 'container', alpha)

            if show_label:
                # Label (config controlled)
                if get_config(self.config, 'containers', 'label', default=True):
                    label = actor['_class_clean'] or "Container"
                    label = shorten_text(label, 18)
                    self.draw_text_with_shadow(ctx, sx, sy - base_size - 12, label, 11, (0.9, 1, 1), alpha)

                # Distance (config controlled)
                if get_config(self.config, 'containers', 'distance', default=True):
                    elev = actor.get('_elev', 0)
                    dist_label = self.format_distance_with_elevation(dist_m, elev, facing=False)
                    self.draw_text_with_shadow(ctx, sx, sy + base_size + 10, dist_label, 10, (1, 1, 1), alpha * 0.9)

        # Draw bots
        for actor in bots:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            base_size = self.scale_by_distance(self.get_actor_size('bot'), dist_m, min_scale=0.6, far_dist=250)
            alpha = 0.95 if lod == 0 else (0.85 if lod == 1 else 0.7)
            alpha = self.alpha_by_distance(alpha, dist_m, min_alpha=0.5, far_dist=250)
            alpha *= self.get_reticle_fade(sx, sy)  # Fade when near crosshair
            r, g, b = self.get_actor_color('bot')

            # Critical threat effects (glow + pulse from config)
            if dist_m < THREAT_CLOSE:
                if get_config(self.config, 'bots', 'glow', default=True):
                    self.draw_bloom(ctx, sx, sy, base_size * 4, (r, g, b), alpha * 0.6)
                self.draw_pulse_ring(ctx, sx, sy, base_size + 5, (r, g, b), alpha, atype='bot')

            # 3D Bounding box (use actor color from config)
            if actor.get('box') and len(actor['box']) == 8:
                self.draw_3d_box(ctx, actor['box'], (r, g, b), alpha)

            # Skeleton lines (dictionary format from arc_esp)
            if actor.get('bones') and isinstance(actor['bones'], dict) and len(actor['bones']) >= 6:
                self.draw_skeleton(ctx, actor['bones'], (r, g, b), alpha)

            # Snapline (config controlled with min/max distance)
            if get_config(self.config, 'bots', 'snapline', default=True):
                snap_min = get_config(self.config, 'bots', 'snapline_min', default=30)
                snap_max = get_config(self.config, 'bots', 'snapline_max', default=300)
                if dist_m > snap_min and dist_m < snap_max:
                    self.draw_snapline(ctx, sx, sy, (r, g, b), alpha, dist_m)

            # Gradient background (glow)
            if get_config(self.config, 'bots', 'glow', default=True):
                self.draw_gradient_aura(ctx, sx, sy, base_size + 10, (r, g, b), alpha * 0.25)

            # Shape from config
            self.draw_actor_shape(ctx, sx, sy, base_size, 'bot', alpha)

            # Label (config controlled)
            if get_config(self.config, 'bots', 'label', default=True):
                self.draw_text_with_shadow(ctx, sx, sy - base_size - 14, "BOT", 12, (r, g, b), alpha)

            # Distance with elevation and facing indicator (config controlled)
            elev = actor.get('_elev', 0)
            facing = actor.get('facing', False)
            dist_label = self.format_distance_with_elevation(dist_m, elev, facing)

            # Health bar (config controlled)
            show_health = get_config(self.config, 'bots', 'health_bar', default=True)
            show_distance = get_config(self.config, 'bots', 'distance', default=True)

            if show_health and 'health' in actor and 'max_health' in actor:
                self.draw_health_bar(ctx, sx, sy + base_size + 6, 40, 5, actor['health'], actor['max_health'], actor.get('armor', 0), alpha)
                if show_distance:
                    self.draw_text_with_shadow(ctx, sx, sy + base_size + 18, dist_label, 10, (1, 1, 1), alpha * 0.9)
            elif show_distance:
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 10, dist_label, 10, (1, 1, 1), alpha * 0.9)

        # Draw players
        for actor in players:
            sx, sy = actor['sx'], actor['sy']
            dist_m = actor['_dist_m']
            lod = actor['_lod']

            # Get player name first (used as stable key for reticle hide tracking)
            pname = actor.get('player_name') or "Player"
            is_extracted_or_downed = (pname == "Player")

            # Use player_name as stable actor key for reticle hide tracking
            actor_key = pname

            # Get set of elements to hide due to reticle box
            hidden_elements = self.get_reticle_hidden_elements(sx, sy, actor_key)

            base_size = self.scale_by_distance(self.get_actor_size('player'), dist_m, min_scale=0.6, far_dist=250)
            alpha = 0.95 if lod == 0 else (0.85 if lod == 1 else 0.7)
            alpha = self.alpha_by_distance(alpha, dist_m, min_alpha=0.5, far_dist=250)
            # Reticle fade with configurable min opacity
            reticle_opacity = get_config(self.config, 'players', 'reticle_opacity', default=10)
            alpha *= self.get_reticle_fade(sx, sy, reticle_opacity)
            # Apply player opacity from config (0-100%)
            opacity = get_config(self.config, 'players', 'opacity', default=100)
            alpha *= (opacity / 100.0)
            r, g, b = self.get_actor_color('player')

            # 3D Bounding box (check reticle hide)
            if 'box' not in hidden_elements and actor.get('box') and len(actor['box']) == 8:
                self.draw_3d_box(ctx, actor['box'], (r, g, b), alpha)

            # Skeleton lines (dictionary format from arc_esp, check reticle hide)
            if 'skeleton' not in hidden_elements:
                if actor.get('bones') and isinstance(actor['bones'], dict) and len(actor['bones']) >= 6:
                    self.draw_skeleton(ctx, actor['bones'], (r, g, b), alpha)

            # Snapline - only for onscreen players (players list already filtered to onscreen)
            # Skip extracted/downed, check reticle hide
            if 'snapline' not in hidden_elements:
                if get_config(self.config, 'players', 'snapline', default=True) and not is_extracted_or_downed:
                    # Only draw if truly onscreen (redundant check for safety)
                    if 0 <= sx <= SCREEN_W and 0 <= sy <= SCREEN_H:
                        self.draw_snapline(ctx, sx, sy, (r, g, b), alpha, dist_m)

            # Gradient aura (glow, config controlled, check reticle hide)
            if 'glow' not in hidden_elements:
                if get_config(self.config, 'players', 'glow', default=True):
                    self.draw_gradient_aura(ctx, sx, sy, base_size + 10, (r, g, b), alpha * 0.25)

            # Shape from config (check reticle hide)
            if 'icon' not in hidden_elements:
                self.draw_actor_shape(ctx, sx, sy, base_size, 'player', alpha)

            # Name label (config controlled, check reticle hide)
            if 'name' not in hidden_elements:
                if get_config(self.config, 'players', 'name', default=True):
                    display_name = shorten_text(pname, 16)
                    self.draw_text_with_shadow(ctx, sx, sy - base_size - 14, display_name, 12, (r, g, b), alpha)

            # Distance with elevation and facing indicator (config controlled)
            elev = actor.get('_elev', 0)
            facing = actor.get('facing', False)
            dist_label = self.format_distance_with_elevation(dist_m, elev, facing)

            # Health bar (config controlled, check reticle hide for health_bar)
            show_health = get_config(self.config, 'players', 'health_bar', default=True) and 'health_bar' not in hidden_elements
            show_distance = get_config(self.config, 'players', 'distance', default=True) and 'distance' not in hidden_elements

            if show_health and 'health' in actor and 'max_health' in actor:
                self.draw_health_bar(ctx, sx, sy + base_size + 6, 42, 5, actor['health'], actor['max_health'], actor.get('armor', 0), alpha)
                if show_distance:
                    self.draw_text_with_shadow(ctx, sx, sy + base_size + 18, dist_label, 10, (1, 1, 1), alpha * 0.9)
            elif show_distance:
                self.draw_text_with_shadow(ctx, sx, sy + base_size + 10, dist_label, 10, (1, 1, 1), alpha * 0.9)

        # Draw offscreen indicators (config controlled)
        if not get_config(self.config, 'effects', 'offscreen', default=True):
            offscreen_actors = []  # Skip all offscreen indicators

        offscreen_actors.sort(key=lambda a: a.get('dist', 0))
        for actor in offscreen_actors[:12]:
            sx, sy = actor['sx'], actor['sy']
            atype = actor.get('type', 'loot')

            # Skip loot offscreen
            if atype == 'loot':
                continue

            # Skip invalid coordinates
            if not (math.isfinite(sx) and math.isfinite(sy)):
                continue

            # Calculate edge position
            edge_x = clamp(sx, 30, SCREEN_W - 30)
            edge_y = clamp(sy, 30, SCREEN_H - 30)

            # Trail line
            if atype in ('bot', 'player'):
                if atype == 'bot':
                    color = (1, 0.2, 0.2)
                else:
                    color = (1, 0, 1)
                self.draw_trail_line(ctx, edge_x, edge_y, edge_x + (sx - edge_x) * 0.15, edge_y + (sy - edge_y) * 0.15, color, 0.6)

            # Arrow
            angle = math.atan2(sy - edge_y, sx - edge_x)
            if not math.isfinite(angle):
                continue

            if atype == 'bot':
                r, g, b = 1, 0.2, 0.2
            elif atype == 'player':
                r, g, b = 1, 0, 1
            else:
                r, g, b = 0, 1, 1

            ctx.save()
            ctx.translate(edge_x, edge_y)
            ctx.rotate(angle)

            # Glow
            ctx.set_source_rgba(r, g, b, 0.3)
            ctx.move_to(10, 0)
            ctx.line_to(-5, -8)
            ctx.line_to(-5, 8)
            ctx.close_path()
            ctx.fill()

            # Arrow
            ctx.move_to(8, 0)
            ctx.line_to(-4, -6)
            ctx.line_to(-4, 6)
            ctx.close_path()
            ctx.set_source_rgba(0, 0, 0, 0.9)
            ctx.fill_preserve()
            ctx.set_source_rgba(r, g, b, 0.95)
            ctx.fill()
            ctx.restore()

        # Draw minimap
        if player_x and player_y:
            self.draw_minimap(ctx, self.actors, player_x, player_y)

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
