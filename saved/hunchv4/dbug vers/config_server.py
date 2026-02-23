#!/usr/bin/env python3
"""Simple HTTP server for ESP config"""
import http.server
import socketserver
import os
import json
import subprocess
import sys
import socket
import time
import threading

PORT = 8080
DIRECTORY = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(DIRECTORY, '.esp_config.json')
RADAR_SCRIPT = os.path.join(DIRECTORY, 'radar_client.py')
AIM_ASSIST_SCRIPT = os.path.join(DIRECTORY, 'aim_assist_simple.py')
AIM_ASSIST_CONFIG_PORT = 5560

# mem_server feed (TCP)
MEM_SERVER_HOST = '127.0.0.1'
MEM_SERVER_PORT = 5555
MEM_SERVER_RECONNECT_DELAY = 1.0
CMD_SOCKET_PATH = '/tmp/mem_server_cmd.sock'

# Cache for detected containers
detected_containers_cache = []
last_container_fetch = 0
container_fetch_lock = threading.Lock()

def _extract_containers_from_msg(msg):
    containers = []
    actors = msg.get('actors', [])
    if not isinstance(actors, list):
        return containers

    for actor in actors:
        atype = actor.get('type')
        if atype not in ('container', 'loot'):
            continue
        fname_id = actor.get('fname_id')
        if not fname_id:
            continue
        fname_str = actor.get('fname_str') or actor.get('class_name') or actor.get('name') or '?'
        try:
            # mem_server distances are in cm; config UI expects meters
            dist = float(actor.get('dist', 0.0)) / 100.0
        except (TypeError, ValueError):
            dist = 0.0
        containers.append({
            'fname_id': fname_id,
            'fname_str': fname_str,
            'dist': dist,
            'type': atype,
        })
    return containers

RUST_CONTAINERS_FILE = '/tmp/detected_containers.json'

def mem_server_listener():
    """Maintain a background connection to mem_server for container data."""
    global detected_containers_cache, last_container_fetch
    buffer = ""
    last_error_log = 0.0

    while True:
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2.0)
            sock.connect((MEM_SERVER_HOST, MEM_SERVER_PORT))
            sock.settimeout(0.5)
            buffer = ""

            while True:
                data = sock.recv(65536)
                if not data:
                    raise ConnectionError("mem_server disconnected")

                buffer += data.decode('utf-8', errors='ignore')
                lines = buffer.split('\n')
                buffer = lines[-1]

                for line in lines[:-1]:
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    containers = _extract_containers_from_msg(msg)
                    with container_fetch_lock:
                        detected_containers_cache = containers
                        last_container_fetch = time.time()
        except Exception as e:
            now = time.time()
            if now - last_error_log >= 5:
                print(f"[MEM] Container feed unavailable: {e}", file=sys.stderr)
                last_error_log = now
            time.sleep(MEM_SERVER_RECONNECT_DELAY)
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

def rust_containers_listener():
    """Poll /tmp/detected_containers.json from Rust overlay."""
    global detected_containers_cache, last_container_fetch
    last_mtime = 0

    while True:
        try:
            if os.path.exists(RUST_CONTAINERS_FILE):
                mtime = os.path.getmtime(RUST_CONTAINERS_FILE)
                if mtime > last_mtime:
                    last_mtime = mtime
                    with open(RUST_CONTAINERS_FILE) as f:
                        data = json.load(f)
                    containers = data.get('containers', [])
                    with container_fetch_lock:
                        detected_containers_cache = containers
                        last_container_fetch = time.time()
        except Exception:
            pass
        time.sleep(0.5)

threading.Thread(target=mem_server_listener, daemon=True).start()
threading.Thread(target=rust_containers_listener, daemon=True).start()

def send_mem_server_command(cmd):
    if not os.path.exists(CMD_SOCKET_PATH):
        return False, "mem_server command socket not found"
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        sock.sendto(cmd.encode('utf-8'), CMD_SOCKET_PATH)
        return True, None
    except Exception as e:
        return False, str(e)
    finally:
        sock.close()

RADAR_PROCESS = None
AIM_ASSIST_PROCESS = None
LAST_MINIMAP = None
LAST_AIMASSIST = None

# Kernel client for pushing config
_kernel_client = None

def get_kernel_client():
    """Get or create kernel client (lazy init)"""
    global _kernel_client
    if _kernel_client is None:
        try:
            from kernel_client import KernelClient
            _kernel_client = KernelClient()
        except Exception as e:
            print(f"[KERNEL] Failed to create client: {e}")
            return None
    return _kernel_client

def push_config_to_kernel(config):
    """Push config to kernel ESP module via netlink"""
    try:
        client = get_kernel_client()
        if client is None:
            return False

        # Check if kernel module is responding
        if not client.ping():
            print("[KERNEL] Module not responding, skipping config push")
            return False

        # Send the config
        if client.send_esp_config(config):
            print(f"[KERNEL] Config pushed ({len(config.get('container_types', {}))} container types)")
            return True
        else:
            print("[KERNEL] Config push failed")
            return False
    except Exception as e:
        print(f"[KERNEL] Push error: {e}")
        return False


def push_config_to_overlay(config):
    """Notify the Rust overlay of the latest config via UDP"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.2)
            payload = json.dumps(config).encode('utf-8')
            sock.sendto(payload, ('127.0.0.1', AIM_ASSIST_CONFIG_PORT))
        print("[CONFIG] Sent aim assist config to overlay")
    except Exception as e:
        print(f"[CONFIG] Failed to notify overlay: {e}")

def is_process_running(proc):
    return proc is not None and proc.poll() is None

def start_aimassist():
    global AIM_ASSIST_PROCESS
    if is_process_running(AIM_ASSIST_PROCESS):
        return
    if not os.path.exists(AIM_ASSIST_SCRIPT):
        print(f"[-] Aim assist not found: {AIM_ASSIST_SCRIPT}")
        return
    # Start with sudo for /dev/input access
    AIM_ASSIST_PROCESS = subprocess.Popen(['sudo', sys.executable, AIM_ASSIST_SCRIPT], cwd=DIRECTORY)
    print("[+] Aim assist started (with sudo)")

def stop_aimassist():
    global AIM_ASSIST_PROCESS
    if not is_process_running(AIM_ASSIST_PROCESS):
        AIM_ASSIST_PROCESS = None
        return
    # Kill the sudo process and its child
    try:
        subprocess.run(['sudo', 'kill', str(AIM_ASSIST_PROCESS.pid)], timeout=2)
    except:
        pass
    try:
        AIM_ASSIST_PROCESS.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(['sudo', 'kill', '-9', str(AIM_ASSIST_PROCESS.pid)], timeout=2)
        except:
            pass
    AIM_ASSIST_PROCESS = None
    print("[*] Aim assist stopped")

def sync_aimassist(enabled):
    global LAST_AIMASSIST
    if LAST_AIMASSIST is None:
        LAST_AIMASSIST = enabled
        if enabled:
            start_aimassist()
        return
    if enabled and not LAST_AIMASSIST:
        start_aimassist()
    elif not enabled and LAST_AIMASSIST:
        stop_aimassist()
    LAST_AIMASSIST = enabled

def load_aimassist_state():
    if not os.path.exists(CONFIG_FILE):
        return False
    try:
        with open(CONFIG_FILE) as f:
            data = json.load(f)
        return bool(data.get('aimassist', {}).get('enabled', False))
    except Exception:
        return False

def load_minimap_state():
    if not os.path.exists(CONFIG_FILE):
        return None
    try:
        with open(CONFIG_FILE) as f:
            data = json.load(f)
        return bool(data.get('effects', {}).get('minimap', False))
    except Exception:
        return None

def start_radar():
    global RADAR_PROCESS
    if is_process_running(RADAR_PROCESS):
        return
    if not os.path.exists(RADAR_SCRIPT):
        print(f"[-] Radar client not found: {RADAR_SCRIPT}")
        return
    RADAR_PROCESS = subprocess.Popen([sys.executable, RADAR_SCRIPT], cwd=DIRECTORY)
    print("[+] Radar client started")

def stop_radar():
    global RADAR_PROCESS
    if not is_process_running(RADAR_PROCESS):
        RADAR_PROCESS = None
        return
    RADAR_PROCESS.terminate()
    try:
        RADAR_PROCESS.wait(timeout=2)
    except subprocess.TimeoutExpired:
        RADAR_PROCESS.kill()
    RADAR_PROCESS = None
    print("[*] Radar client stopped")

def sync_radar(minimap_enabled):
    global LAST_MINIMAP
    if LAST_MINIMAP is None:
        LAST_MINIMAP = minimap_enabled
        return
    if minimap_enabled and not LAST_MINIMAP:
        start_radar()
    elif not minimap_enabled and LAST_MINIMAP:
        stop_radar()
    LAST_MINIMAP = minimap_enabled

LAST_MINIMAP = load_minimap_state()
if LAST_MINIMAP is None:
    LAST_MINIMAP = False

LAST_AIMASSIST = load_aimassist_state()
# Disabled - aim assist now handled by Rust overlay via SHM
# if LAST_AIMASSIST:
#     start_aimassist()

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def do_GET(self):
        if self.path == '/' or self.path == '/config':
            self.path = '/config.html'
        elif self.path == '/detected_containers':
            with container_fetch_lock:
                containers = detected_containers_cache[:]
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'containers': containers}).encode())
            return
        elif self.path == '/dump_closest_bytes':
            # Run dump script and return output
            try:
                dump_script = os.path.join(os.path.dirname(DIRECTORY), 'dump_actor_bytes.py')
                result = subprocess.run(['python3', dump_script], capture_output=True, text=True, timeout=10)
                output = result.stdout if result.stdout else result.stderr
                self.send_response(200)
                self.send_header('Content-type', 'text/plain')
                self.end_headers()
                self.wfile.write(output.encode())
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'text/plain')
                self.end_headers()
                self.wfile.write(f'Error: {e}'.encode())
            return
        return super().do_GET()

    def do_POST(self):
        if self.path == '/save_config':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            try:
                config = json.loads(post_data.decode('utf-8'))
                with open(CONFIG_FILE, 'w') as f:
                    json.dump(config, f)
                minimap_enabled = bool(config.get('effects', {}).get('minimap', False))
                sync_radar(minimap_enabled)
                # Disabled - aim assist now handled by Rust overlay via SHM
                # aimassist_enabled = bool(config.get('aimassist', {}).get('enabled', False))
                # sync_aimassist(aimassist_enabled)

                # Push config to kernel ESP module (async, don't block response)
                threading.Thread(target=push_config_to_kernel, args=(config,), daemon=True).start()
                # Notify the Rust overlay (UDP listener)
                threading.Thread(target=push_config_to_overlay, args=(config,), daemon=True).start()

                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(e).encode())
        elif self.path == '/spawn_dummy':
            # Spawn test dummy - try kernel first, then mem_server
            try:
                ok = False
                err = None
                # Try kernel client first
                client = get_kernel_client()
                if client and client.ping():
                    ok = client.spawn_dummy()
                    if not ok:
                        err = "kernel spawn_dummy failed"
                else:
                    # Fall back to mem_server
                    ok, err = send_mem_server_command('spawn_dummy')

                if ok:
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok"}')
                else:
                    self.send_response(503)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    msg = err or "spawn_dummy unavailable"
                    self.wfile.write(json.dumps({"status":"error","message":msg}).encode())
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status":"error","message":str(e)}).encode())
        elif self.path == '/despawn_dummy':
            # Despawn test dummy via mem_server command socket
            try:
                ok, err = send_mem_server_command('despawn_dummy')
                if ok:
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok"}')
                else:
                    self.send_response(503)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    msg = err or "mem_server unavailable"
                    self.wfile.write(json.dumps({"status":"error","message":msg}).encode())
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status":"error","message":str(e)}).encode())
        else:
            self.send_response(404)
            self.end_headers()

os.chdir(DIRECTORY)
socketserver.TCPServer.allow_reuse_address = True
with socketserver.TCPServer(("", PORT), Handler) as httpd:
    print(f"[+] Config server running at http://localhost:{PORT}")
    httpd.serve_forever()
