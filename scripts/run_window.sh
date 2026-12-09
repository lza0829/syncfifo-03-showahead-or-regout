#!/bin/sh
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"

RTL="rtl/fifo_mem.v rtl/fifo_ptr.v rtl/fifo_flags.v rtl/sync_fifo.v rtl/sync_fifo_regout.v"

iverilog -g2012 -I rtl -o "$OUT/tb_pop_window.vvp" \
  $RTL tb/tb_pop_window.v
vvp "$OUT/tb_pop_window.vvp" | tee "$OUT/pop_window.log"
grep -q "WINDOW_TB_PASS" "$OUT/pop_window.log"

# Policy-aware 对拍 / 窗权翻面 / 甲乙隔离 / 波形-首字一致性，产出 window_report.json
python3 harness/window_gate.py | tee "$OUT/window_gate.log"
grep -q "WINDOW_GATE_PASS" "$OUT/window_gate.log"
