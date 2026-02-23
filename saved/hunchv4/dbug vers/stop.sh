#!/bin/bash
# Stop all ESP processes

echo "[*] Stopping ESP processes..."

pkill -f mem_server.py 2>/dev/null && echo "[+] mem_server stopped"
pkill -f esp_overlay.py 2>/dev/null && echo "[+] esp_overlay stopped"
pkill -f config_server.py 2>/dev/null && echo "[+] config_server stopped"
pkill -f aim_assist_simple.py 2>/dev/null && echo "[+] aim_assist stopped"

# Cleanup sockets (needs sudo if created by root)
sudo rm -f /tmp/mem_server_cmd.sock 2>/dev/null

echo "[+] Done"
