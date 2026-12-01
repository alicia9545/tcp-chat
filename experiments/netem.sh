#!/usr/bin/env bash
# Controlled impairment with Linux tc/netem. Needs root. Default device: loopback.
#   sudo ./netem.sh loss 5        # drop 5% of packets
#   sudo ./netem.sh delay 100     # add 100 ms delay
#   sudo ./netem.sh both 50 5     # 50 ms delay + 5% loss
#   sudo ./netem.sh show | clear
# WARNING: on `lo` this affects ALL loopback traffic on the machine. Only run on
# a machine you own, and ALWAYS run `clear` afterwards.
set -euo pipefail
DEV="${DEV:-lo}"
case "${1:-}" in
  loss)  tc qdisc replace dev "$DEV" root netem loss "${2:?percent}%" ;;
  delay) tc qdisc replace dev "$DEV" root netem delay "${2:?ms}ms" ;;
  both)  tc qdisc replace dev "$DEV" root netem delay "${2:?ms}ms" loss "${3:?percent}%" ;;
  clear) tc qdisc del dev "$DEV" root 2>/dev/null || true ;;
  show)  tc qdisc show dev "$DEV" ;;
  *) sed -n '2,9p' "$0"; exit 1 ;;
esac
tc qdisc show dev "$DEV"
