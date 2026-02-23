#!/bin/sh
# ARC Raiders ESP Launcher (POSIX-compatible for sudo sh start.sh)

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "==================================="
echo "  ARC Raiders ESP - Launcher"
echo "==================================="
echo ""
echo "Select mode:"
echo "  [1] Normal     - hidden from lsmod, rmmod works"
echo "  [2] Stealth    - hidden from lsmod AND /sys (no rmmod, reboot to unload)"
echo "  [3] Already loaded module"
echo "  [4] /proc/mem  - no kernel, needs root"
echo ""
read -p "Choice [1-4]: " choice

case $choice in
    1)
        echo "[*] Normal mode"
        ARCMEM="$SCRIPT_DIR/kernel/arc_mem.ko"
        MOUSE="$SCRIPT_DIR/kernel/mouse_hook.ko"
        ;;
    2)
        echo "[*] STEALTH mode (no rmmod!)"
        ARCMEM="$SCRIPT_DIR/kernel/arc_mem_stealth.ko"
        MOUSE="$SCRIPT_DIR/kernel/mouse_hook_stealth.ko"
        ;;
    3)
        echo "[+] Using already loaded module"
        if [ -e "/dev/arc_mem" ]; then
            MEM_MODE="arcmem"
        else
            echo "[-] No module detected"
            exit 1
        fi
        ;;
    4)
        echo "[+] Using /proc/mem (needs root)"
        MEM_MODE="proc"
        ;;
    *)
        echo "[-] Invalid"
        exit 1
        ;;
esac

# Load kernel modules for options 1 and 2
if [ "$choice" = "1" ] || [ "$choice" = "2" ]; then
    # Build if needed (kernel build does not support M= path with spaces)
    if [ ! -f "$ARCMEM" ]; then
        echo "[*] Building kernel modules..."
        KERNEL_SRC="$SCRIPT_DIR/kernel"
        case "$SCRIPT_DIR" in
            *' '*)
                BUILD_DIR="$(cd "$SCRIPT_DIR/.." && pwd)/kernel_build"
                echo "[*] Path has space: building in $BUILD_DIR then copying .ko back"
                rm -rf "$BUILD_DIR"
                mkdir -p "$BUILD_DIR"
                cp -a "$KERNEL_SRC"/* "$BUILD_DIR/"
                (cd "$BUILD_DIR" && make) || { echo "[-] Build failed"; exit 1; }
                cp -a "$BUILD_DIR"/*.ko "$KERNEL_SRC/"
                rm -rf "$BUILD_DIR"
                ;;
            *)
                (cd "$KERNEL_SRC" && make) || { echo "[-] Build failed"; exit 1; }
                ;;
        esac
    fi

    # Load arc_mem
    if [ -e "/dev/arc_mem" ]; then
        echo "[+] arc_mem already loaded"
    else
        echo "[*] Loading arc_mem..."
        sudo insmod "$ARCMEM" || echo "[*] Might be hidden, continuing..."
        sleep 0.3
    fi

    if [ ! -e "/dev/arc_mem" ]; then
        echo "[-] /dev/arc_mem not found"
        exit 1
    fi
    echo "[+] /dev/arc_mem ready"

    # Load mouse hook
    if [ ! -e "/proc/aim_inject" ]; then
        sudo insmod "$MOUSE" 2>/dev/null && echo "[+] mouse_hook loaded"
    else
        echo "[+] aim_inject already loaded"
    fi

    MEM_MODE="arcmem"
fi

echo ""

# When running under sudo, GUI (overlay) must run as real user to access display
RUN_OVERLAY_AS_USER=""
REAL_HOME=""
USER_XDG_RUNTIME=""
if [ "$(id -u)" = "0" ] && [ -n "${SUDO_USER:-}" ]; then
    RUN_OVERLAY_AS_USER="$SUDO_USER"
    REAL_HOME=$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6)
    [ -z "$REAL_HOME" ] && REAL_HOME="/home/$SUDO_USER"
    USER_UID=$(id -u "$SUDO_USER" 2>/dev/null)
    [ -n "$USER_UID" ] && USER_XDG_RUNTIME="/run/user/$USER_UID"
fi

# Start mem_server
echo "[*] Starting mem_server (mode: $MEM_MODE)..."
if [ "$MEM_MODE" = "proc" ]; then
    sudo python3 "$SCRIPT_DIR/mem_server.py" --mode "$MEM_MODE" &
else
    python3 "$SCRIPT_DIR/mem_server.py" --mode "$MEM_MODE" &
fi
MEM_SERVER_PID=$!
sleep 1

if ! kill -0 $MEM_SERVER_PID 2>/dev/null; then
    echo "[-] mem_server failed"
    exit 1
fi
echo "[+] mem_server (PID: $MEM_SERVER_PID)"

# Start config server
echo "[*] Starting config server..."
python3 "$SCRIPT_DIR/config_server.py" &
CONFIG_PID=$!

# Start ESP overlay (X11 pour rester au-dessus du jeu fullscreen sous Wayland)
# Si tu es sous Wayland et que l'overlay ne s'affiche pas, il est lancé en X11.
echo "[*] Starting ESP overlay..."
if [ -n "$RUN_OVERLAY_AS_USER" ]; then
    sudo -u "$SUDO_USER" env \
        DISPLAY="${DISPLAY:-:0}" \
        WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-}" \
        XAUTHORITY="${XAUTHORITY:-$REAL_HOME/.Xauthority}" \
        XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-$USER_XDG_RUNTIME}" \
        DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-}" \
        ESP_USE_X11=1 \
        sh -c "cd '$SCRIPT_DIR' && python3 esp_overlay.py" &
else
    env ESP_USE_X11=1 python3 "$SCRIPT_DIR/esp_overlay.py" &
fi
ESP_PID=$!

# Start aim assist
echo "[*] Starting aim assist..."
python3 "$SCRIPT_DIR/aim_assist_simple.py" &
AIM_PID=$!

echo ""
echo "==================================="
echo "  ESP Running - Mode: $MEM_MODE"
echo "==================================="
echo "  mem_server:  $MEM_SERVER_PID"
echo "  overlay:     $ESP_PID"
echo "  config:      $CONFIG_PID"
echo "  aim_assist:  $AIM_PID"
echo "  Config UI:   http://localhost:8080"
echo ""
echo "Press Ctrl+C to stop..."

cleanup() {
    echo ""
    echo "[*] Stopping..."
    kill $MEM_SERVER_PID $ESP_PID $CONFIG_PID $AIM_PID 2>/dev/null
    exit
}

trap cleanup INT TERM
wait
