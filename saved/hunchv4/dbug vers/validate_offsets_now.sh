#!/bin/bash
# Charge le driver arc_mem puis valide les offsets (jeu en partie).
# À lancer dans un terminal : ./validate_offsets_now.sh

cd "$(dirname "$0")"
KERNEL_DIR="kernel"
MODULE="$KERNEL_DIR/arc_mem_stealth.ko"

if [ ! -c /dev/arc_mem ] 2>/dev/null; then
    echo "[*] Chargement du module arc_mem_stealth..."
    sudo insmod "$MODULE" || { echo "Échec. Lance: sudo insmod $MODULE"; exit 1; }
    sleep 0.5
fi

if [ ! -c /dev/arc_mem ] 2>/dev/null; then
    echo "[-] /dev/arc_mem absent après chargement. Vérifie: ls -la /dev/arc_mem"
    exit 1
fi

echo "[*] Validation des offsets (offsets.json)..."
python3 offset_validator.py
exit $?
