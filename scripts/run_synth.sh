#!/bin/sh
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"

RTL_FILES="rtl/fifo_mem.v rtl/fifo_ptr.v rtl/fifo_flags.v rtl/sync_fifo.v rtl/sync_fifo_regout.v"

{
  echo "=== synth top: sync_fifo (default 当拍窗 READ_REG=0) ==="
  yosys -Q -p "
    read_verilog -I rtl $RTL_FILES
    hierarchy -check -top sync_fifo
    proc; opt; fsm; opt; memory; opt
    check -assert
    stat
  "
  echo "=== synth top: sync_fifo_regout (下一拍窗 READ_REG=1) ==="
  yosys -Q -p "
    read_verilog -I rtl $RTL_FILES
    hierarchy -check -top sync_fifo_regout
    proc; opt; fsm; opt; memory; opt
    check -assert
    stat
  "
} 2>&1 | tee "$OUT/synth.log"

if grep -E "\\$_DLATCH|\\$dlatch" "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL latch_markers_present" | tee -a "$OUT/synth.log"
  exit 1
fi

# Positive latch wording without an explicit zero-latch excuse.
if grep -Ei "inferred latch|latches were inferred" "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL inferred_latch_wording" | tee -a "$OUT/synth.log"
  exit 1
fi

# Hard yosys / check failures (the pipeline masks yosys exit status).
if grep -E "^ERROR:" "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL yosys_error" | tee -a "$OUT/synth.log"
  exit 1
fi

echo "SYNTH_PASS no_latch_markers both_tops_checked" | tee -a "$OUT/synth.log"
