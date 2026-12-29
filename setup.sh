#!/usr/bin/env bash
# setup.sh — first-time setup for acdb_compare
#
# What this does:
#   1. Checks Python 3.7+
#   2. Optionally rebuilds param_kb.json from audioreach-graphservices headers
#      (the bundled KB has 371 public params; internal Qualcomm headers add more)
#   3. Installs the Claude Code skill (commands/acdb-compare.md → ~/.claude/commands/)
#   4. Runs the test suite to confirm everything works
#
# Usage:
#   bash setup.sh                          # check + test only (use bundled KB)
#   bash setup.sh --build-kb               # auto-clone audioreach-graphservices + rebuild KB
#   bash setup.sh --graphservices PATH     # rebuild KB from an existing local clone
#   bash setup.sh --skip-skill             # skip Claude Code skill installation
#   bash setup.sh --help

set -euo pipefail
cd "$(dirname "$0")"    # always run from graph-comp root

# ── colours ──────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[0;33m'; BOLD='\033[1m'; NC='\033[0m'
ok()   { echo -e "${GREEN}  ✓${NC}  $*"; }
warn() { echo -e "${YELLOW}  ⚠${NC}  $*"; }
err()  { echo -e "${RED}  ✗${NC}  $*"; }
info() { echo -e "     $*"; }

# ── argument parsing ──────────────────────────────────────────────────────────
BUILD_KB=false
GRAPHSERVICES_PATH=""
GRAPHSERVICES_URL="https://github.com/AudioReach/audioreach-graphservices.git"
SKIP_TESTS=false
SKIP_SKILL=false

usage() {
    echo "Usage: bash setup.sh [OPTIONS]"
    echo ""
    echo "Options:"
    echo "  --build-kb                Clone audioreach-graphservices and rebuild param_kb.json"
    echo "  --graphservices PATH      Use an existing local clone to rebuild param_kb.json"
    echo "  --skip-tests              Skip the test suite"
    echo "  --skip-skill              Skip Claude Code skill installation"
    echo "  --help                    Show this message"
    echo ""
    echo "Without options: verifies Python version, installs the Claude Code skill, and runs tests."
    exit 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --build-kb)       BUILD_KB=true; shift;;
        --graphservices)  GRAPHSERVICES_PATH="$2"; BUILD_KB=true; shift 2;;
        --skip-tests)     SKIP_TESTS=true; shift;;
        --skip-skill)     SKIP_SKILL=true; shift;;
        --help|-h)        usage;;
        *) echo "Unknown option: $1"; usage;;
    esac
done

echo ""
echo -e "${BOLD}acdb_compare — setup${NC}"
echo "──────────────────────────────────────────────────────────────────────"

# ── 1. Python version check ───────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[1] Python version${NC}"
PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" &>/dev/null; then
    err "python3 not found. Install Python 3.7 or newer."
    exit 1
fi

PY_VERSION=$("$PYTHON" -c "import sys; print('%d.%d' % sys.version_info[:2])")
PY_MAJOR=$("$PYTHON" -c "import sys; print(sys.version_info[0])")
PY_MINOR=$("$PYTHON" -c "import sys; print(sys.version_info[1])")

if [[ $PY_MAJOR -lt 3 ]] || { [[ $PY_MAJOR -eq 3 ]] && [[ $PY_MINOR -lt 7 ]]; }; then
    err "Python $PY_VERSION found — need 3.7+."
    exit 1
fi
ok "Python $PY_VERSION"

# Confirm no external packages needed
ok "No pip dependencies (stdlib only)"

# ── 2. Verify skill is importable ─────────────────────────────────────────────
echo ""
echo -e "${BOLD}[2] Skill import check${NC}"
if "$PYTHON" -c "import acdb_compare" 2>/dev/null; then
    ok "acdb_compare package imports cleanly"
else
    err "Could not import acdb_compare. Run setup.sh from the graph-comp root directory."
    exit 1
fi

# ── 3. param_kb.json — check or rebuild ──────────────────────────────────────
echo ""
echo -e "${BOLD}[3] Parameter knowledge base (param_kb.json)${NC}"

KB_PATH="acdb_compare/param_kb.json"

if [[ "$BUILD_KB" == true ]]; then
    # --- locate or clone audioreach-graphservices ---
    if [[ -z "$GRAPHSERVICES_PATH" ]]; then
        GRAPHSERVICES_PATH="$(pwd)/.audioreach-graphservices"
        if [[ -d "$GRAPHSERVICES_PATH/spf/api" ]]; then
            info "Using existing clone at $GRAPHSERVICES_PATH"
        else
            info "Cloning audioreach-graphservices (public headers only)..."
            if ! command -v git &>/dev/null; then
                err "git not found — cannot clone. Pass --graphservices PATH to use a local copy."
                exit 1
            fi
            git clone --depth=1 "$GRAPHSERVICES_URL" "$GRAPHSERVICES_PATH"
            ok "Cloned to $GRAPHSERVICES_PATH"
        fi
    fi

    if [[ ! -d "$GRAPHSERVICES_PATH/spf/api" ]]; then
        err "$GRAPHSERVICES_PATH does not look like an audioreach-graphservices repo (missing spf/api/)."
        exit 1
    fi

    info "Building param_kb.json from $GRAPHSERVICES_PATH ..."
    "$PYTHON" -m acdb_compare --build-kb --graphservices "$GRAPHSERVICES_PATH"
    PARAM_COUNT=$("$PYTHON" -c "
import json, sys
with open('$KB_PATH') as f: data = json.load(f)
print(len(data))
")
    ok "param_kb.json rebuilt — $PARAM_COUNT params"
    warn "Tip: for internal Qualcomm params (e.g. PARAM_ID_MFC_RESAMPLER_CFG),"
    info "    add your internal SPF headers to the graphservices tree and re-run:"
    info "    bash setup.sh --graphservices /path/to/internal-graphservices"
else
    # --- use the bundled KB ---
    if [[ -f "$KB_PATH" ]]; then
        PARAM_COUNT=$("$PYTHON" -c "
import json
with open('$KB_PATH') as f: data = json.load(f)
print(len(data))
")
        ok "Using bundled param_kb.json ($PARAM_COUNT params from public audioreach-graphservices)"
        info "To add internal/proprietary params, run:"
        info "    bash setup.sh --graphservices /path/to/audioreach-graphservices"
        info "    bash setup.sh --build-kb      (auto-clones the public repo)"
    else
        warn "param_kb.json not found — param IDs will show as hex. Rebuilding from public repo..."
        "$PYTHON" -m acdb_compare --build-kb
        ok "param_kb.json built"
    fi
fi

# ── 4. Claude Code skill installation ────────────────────────────────────────
echo ""
echo -e "${BOLD}[4] Claude Code skills${NC}"

SKILL_DST_DIR="${HOME}/.claude/commands"

if [[ "$SKIP_SKILL" == true ]]; then
    warn "Skill installation skipped (--skip-skill)"
else
    mkdir -p "$SKILL_DST_DIR"

    # acdb-compare: debug — diff two ACDBs for a known use case
    if [[ -f "commands/acdb-compare.md" ]]; then
        cp "commands/acdb-compare.md" "${SKILL_DST_DIR}/acdb-compare.md"
        ok "Skill installed → ${SKILL_DST_DIR}/acdb-compare.md"
        info "Use as: /acdb-compare  (debug: diff two ACDBs, explain what broke)"
    else
        warn "commands/acdb-compare.md not found — skipping"
    fi

    # acdb-port: porting — discover reference, produce QACT checklist for new platform
    if [[ -f "commands/acdb-port.md" ]]; then
        cp "commands/acdb-port.md" "${SKILL_DST_DIR}/acdb-port.md"
        ok "Skill installed → ${SKILL_DST_DIR}/acdb-port.md"
        info "Use as: /acdb-port    (port: find reference ACDB, produce QACT checklist)"
    else
        warn "commands/acdb-port.md not found — skipping"
    fi
fi

# ── 5. Test suite ─────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[5] Test suite${NC}"

if [[ "$SKIP_TESTS" == true ]]; then
    warn "Tests skipped (--skip-tests)"
else
    if [[ ! -f "TEST/run_tests.sh" ]]; then
        warn "TEST/run_tests.sh not found — skipping tests."
    else
        bash TEST/run_tests.sh 2>&1 | tail -4
        # run_tests.sh exits non-zero on failure, which will trigger set -e above
        ok "All tests passed"
    fi
fi

# ── Done ──────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}Setup complete.${NC}"
echo ""
echo "Quick start (CLI):"
echo "  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK"
echo "  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES"
echo "  python3 -m acdb_compare  ACDB_A  --dump-gkvs"
echo ""
echo "Claude Code skills:"
echo "  /acdb-compare   debug: diff two ACDBs, explain what broke, give QACT fix"
echo "  /acdb-port      port:  find reference ACDB, produce QACT checklist for new platform"
echo ""
echo "See README.md and PLAYBOOK.md for more."
echo ""
