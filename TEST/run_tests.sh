#!/usr/bin/env bash
# run_tests.sh — validate all acdb_compare test cases
#
# Run from the graph-comp root:
#   cd /path/to/graph-comp
#   bash TEST/run_tests.sh
#
# Each test checks that the tool finds the expected parameter difference.
# Exit code: 0 if all pass, non-zero otherwise.

set -euo pipefail
cd "$(dirname "$0")/.."   # ensure we're at graph-comp root

PASS=0
FAIL=0
SKIP=0

# ── colour helpers ──────────────────────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'
pass() { echo -e "${GREEN}  PASS${NC}  $1"; PASS=$((PASS+1)); }
fail() { echo -e "${RED}  FAIL${NC}  $1"; FAIL=$((FAIL+1)); }

# ── runner ───────────────────────────────────────────────────────────────────
# run_test <label> <expect_grep_pattern> -- <acdb_compare args...>
run_test() {
    local label="$1"
    local pattern="$2"
    shift 2
    # strip the "--" separator
    if [[ "$1" == "--" ]]; then shift; fi

    echo ""
    echo "──────────────────────────────────────────────────────────────────────"
    echo "TEST: $label"
    local output
    output=$(python3 -m acdb_compare "$@" 2>&1)
    echo "$output"
    if echo "$output" | grep -q "$pattern"; then
        pass "$label"
    else
        fail "$label  (expected pattern not found: '$pattern')"
    fi
}

echo "======================================================================"
echo "  acdb_compare test suite"
echo "  Running from: $(pwd)"
echo "======================================================================"

# ── Test 1 ───────────────────────────────────────────────────────────────────
# Bug: sd_line_idx is I2S_SD1 in ACDB A but should be I2S_SD0
# Use case: PCM_LL_PLAYBACK, any device (all three paths affected)
run_test \
    "test1: PCM_LL_PLAYBACK — sd_line_idx wrong (I2S_SD1 → I2S_SD0)" \
    "sd_line_idx" \
    -- TEST/test1/a/acdb_cal.acdb TEST/test1/b/acdb_cal.acdb \
       --usecase PCM_LL_PLAYBACK

# Narrowed to headphones only
run_test \
    "test1: PCM_LL_PLAYBACK + HEADPHONES — sd_line_idx (narrowed)" \
    "sd_line_idx: I2S_SD1(2).*I2S_SD0(1)" \
    -- TEST/test1/a/acdb_cal.acdb TEST/test1/b/acdb_cal.acdb \
       --usecase PCM_LL_PLAYBACK --device HEADPHONES

# ── Test 2 ───────────────────────────────────────────────────────────────────
# Bug 1: ws_src = EXTERNAL (slave mode) instead of INTERNAL (master)
# Bug 2: MFC resampler dynamic_mode byte wrong
# Use case: PCM_LL_PLAYBACK + SPEAKER
run_test \
    "test2: PCM_LL_PLAYBACK + SPEAKER — ws_src wrong (EXTERNAL → INTERNAL)" \
    "ws_src.*CONFIG_I2S_WS_SRC_EXTERNAL.*CONFIG_I2S_WS_SRC_INTERNAL" \
    -- TEST/test2/a/acdb_cal.acdb TEST/test2/b/acdb_cal.acdb \
       --usecase PCM_LL_PLAYBACK --device SPEAKER

run_test \
    "test2: PCM_LL_PLAYBACK + SPEAKER — MFC resampler param (0x08001022) also differs" \
    "0x08001022" \
    -- TEST/test2/a/acdb_cal.acdb TEST/test2/b/acdb_cal.acdb \
       --usecase PCM_LL_PLAYBACK --device SPEAKER

# ── Test 3 ───────────────────────────────────────────────────────────────────
# Bug: custom RAW_RECORD stream (identified by stream subgraph 0xb0000024)
# on HEADSETMIC — both sd_line_idx and ws_src wrong (note ws_src direction
# is opposite to test2: INTERNAL→EXTERNAL because this is a capture path)
run_test \
    "test3: stream-sg 0xb0000024 + HEADSETMIC — sd_line_idx differs" \
    "sd_line_idx" \
    -- TEST/test3/a/acdb_cal.acdb TEST/test3/b/acdb_cal.acdb \
       --stream-sg 0xb0000024 --device HEADSETMIC

run_test \
    "test3: stream-sg 0xb0000024 + HEADSETMIC — ws_src differs" \
    "ws_src" \
    -- TEST/test3/a/acdb_cal.acdb TEST/test3/b/acdb_cal.acdb \
       --stream-sg 0xb0000024 --device HEADSETMIC

run_test \
    "test3: stream-sg 0xb0000024 + HEADSETMIC — 2 params differ in total" \
    "Tag params.*: 2 differ" \
    -- TEST/test3/a/acdb_cal.acdb TEST/test3/b/acdb_cal.acdb \
       --stream-sg 0xb0000024 --device HEADSETMIC

# ── Summary ──────────────────────────────────────────────────────────────────
echo ""
echo "======================================================================"
echo -e "  Results:  ${GREEN}${PASS} passed${NC}  ${RED}${FAIL} failed${NC}"
echo "======================================================================"
[[ $FAIL -eq 0 ]]   # exit 0 if all pass, 1 otherwise
