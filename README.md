# acdb_compare — AudioReach ACDB Calibration Comparator

A self-contained Python tool for comparing two AudioReach ACDB (Audio Calibration
Database) files at the use-case level. Given a stream type and optional device, it
reports every difference across all three calibration layers — missing graphs, changed
module parameters, and hardware interface config — with struct field names and enum
values decoded automatically from SPF API headers.

---

## Table of Contents

1. [What it does](#1-what-it-does)
2. [Requirements](#2-requirements)
3. [Setup](#3-setup)
4. [Two Ways to Use](#4-two-ways-to-use)
5. [Quick Start — CLI](#5-quick-start--cli)
6. [CLI Reference](#6-cli-reference)
7. [Identifying Your Use Case](#7-identifying-your-use-case)
8. [Examples](#8-examples)
9. [Reading the Output](#9-reading-the-output)
10. [Patching a New Platform ACDB](#10-patching-a-new-platform-acdb)
11. [Extending the Param Knowledge Base](#11-extending-the-param-knowledge-base)
12. [Running the Tests](#12-running-the-tests)
13. [Project Layout](#13-project-layout)
14. [How It Works — Technical Reference](#14-how-it-works--technical-reference)
15. [Troubleshooting](#15-troubleshooting)

---

## 1. What it does

This repo provides two distinct capabilities:

**Compare** — when something is broken on a platform that already has an ACDB:

When PCM LL playback works on one platform but not another, the calibration in their
ACDB files may differ. This tool finds exactly what differs — not just "these two
files are different" but:

- **Which graphs are missing** — the entire GKV entry is absent in one ACDB
- **Which modules were added or removed** — subgraph or module structure changed
- **Which parameter values changed** — specific calibration bytes, with the struct
  field name (e.g. `sd_line_idx`, `ws_src`) and enum value name decoded
- **Which calibration path contains the change** — default calibration, tag-based
  calibration, or subgraph-pair calibration

It compares all device variants for a stream in one shot (speaker, headphones, BT,
DP, …) and can be narrowed to a specific device with `--device`.

**Patch** — when creating a new platform ACDB from a reference:

When porting audio support to a new platform, you need to start from a reference
ACDB and change the hardware interface parameters (I2S interface index, SD line,
LPAIF type) to match the new platform's wiring. The patcher does this in-place:

- `--patch-i2s` — patch `PARAM_ID_I2S_INTF_CFG` using explicit values derived
  from the m4 `DEVICE_SG_ADD` params (`--lpaif-type`, `--intf-idx`, `--sd-line-rx`,
  `--sd-line-tx`). Hardware wiring is platform-specific — values come from m4, not
  from another ACDB.
- `--sync-params-from REF.acdb` — copy codec calibration params from a
  codec-matching reference into the target. Use after per-GKV comparison shows
  codec param differences. Never use for I2S interface params.
- `--dry-run` — preview what would change before writing.

Both commands patch POOL bytes in-place. File size stays identical because only
existing same-size params are modified. Stub graphs (e.g. a 44B placeholder for
a full 60kB DMIC graph) are reported as size-mismatch and require QACT.

---

## 2. Requirements

- **Python 3.7 or newer** — no other dependencies (stdlib only: `struct`, `hashlib`,
  `json`, `re`, `os`, `dataclasses`, `typing`)
- No pip packages to install
- No repos required at runtime — `param_kb.json` is bundled

---

## 3. Setup

Clone the repo and run the setup script:

```bash
git clone https://github.com/ks5-dev/graph-comp
cd graph-comp
bash setup.sh
```

`setup.sh` will:
1. Verify Python 3.7+
2. Confirm the package imports cleanly
3. Report the bundled `param_kb.json` coverage (371 params from public SPF headers)
4. Install the Claude Code skill to `~/.claude/commands/acdb-compare.md`
5. Run all 7 built-in tests to confirm everything works

**Expected output:**

```
acdb_compare — setup
────────────────────────────────────────────────────────
  ✓  Python 3.10
  ✓  No pip dependencies (stdlib only)
  ✓  acdb_compare package imports cleanly
  ✓  Using bundled param_kb.json (371 params)
  ✓  Skill installed → ~/.claude/commands/acdb-compare.md
  ✓  All tests passed

Setup complete.
```

### Setup options

```bash
bash setup.sh                                      # basic check + tests (uses bundled KB)
bash setup.sh --build-kb                           # auto-clone audioreach-graphservices + rebuild KB
bash setup.sh --graphservices /path/to/repo        # rebuild KB from an existing local clone
bash setup.sh --skip-tests                         # skip test suite
```

### Optional: install as a system command

```bash
pip install .
# Now available as:
acdb-compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK
```

---

## 4. Two Ways to Use

This repo provides both a **Python CLI engine** and a **Claude Code skill** that
drives it. Use whichever fits your workflow.

### A — Claude Code skill (recommended)

After `bash setup.sh`, the skill is installed and available in Claude Code as
`/acdb-compare`. Just describe what you want in plain language — Claude picks the
right flags, runs the comparison, interprets the output, and explains the fix:

```
/acdb-compare  ACDB A is test/a/acdb_cal.acdb, ACDB B is test/b/acdb_cal.acdb.
               Compare PCM LL playback on headphones.
```

Claude will:
1. Run `--dump-gkvs` if the stream or device is unclear
2. Choose `--usecase` vs `--stream-sg` based on the stream type
3. Run the comparison with the right flags
4. Decode every field diff and explain it in audio terms
5. Tell you exactly what to fix in QACT

**When to use:** Day-to-day debugging where you want interpretation, not just raw output.

---

### B — CLI engine directly

Drive `python3 -m acdb_compare` yourself when you want raw output, scripting, or
CI integration:

```bash
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg 0xb0000024  --device HEADSETMIC
```

**When to use:** Scripted comparisons, CI checks, or when you already know the flags.

---

## 5. Quick Start — CLI

```bash
# All device variants for PCM LL playback
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK

# Narrow to headphones only
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES

# Speaker only
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device SPEAKER

# Custom stream identified by stream subgraph ID (e.g. RAW_RECORD)
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg 0xb0000024  --device HEADSETMIC

# Inspect all GKV graphs in an ACDB
python3 -m acdb_compare  ACDB_A  --dump-gkvs

# List all supported stream names
python3 -m acdb_compare  --list-usecases

# List all supported device names
python3 -m acdb_compare  --list-devices
```

---

## 6. CLI Reference

```
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase <NAME>  [options]
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg <SG_ID>  [options]
python3 -m acdb_compare  ACDB_A  --dump-gkvs
```

### Positional arguments

| Argument | Description |
|----------|-------------|
| `ACDB_A` | Path to the first ACDB file (the one under investigation / "broken") |
| `ACDB_B` | Path to the second ACDB file (the reference / "working") |

### Stream selection (use one)

| Flag | Description |
|------|-------------|
| `--usecase NAME` | Match GKVs by stream KV name. Default: `PCM_LL_PLAYBACK`. See `--list-usecases` for all names. |
| `--stream-sg SG_ID` | Match GKVs by **stream subgraph ID** instead of a KV name. Use when the stream type is defined by a subgraph (e.g. RAW_RECORD) rather than a standard STREAMRX/STREAMTX key. Accepts hex (`0xb0000024`) or decimal. |

### Filters

| Flag | Short | Description |
|------|-------|-------------|
| `--device NAME` | `-d` | Narrow to one device path. Without this, all device variants (speaker, headphones, BT, DP, …) for the stream are compared. See `--list-devices`. |

### Output control

| Flag | Short | Description |
|------|-------|-------------|
| `--verbose` | `-v` | Also show GKV entries with no differences and byte-level hex diffs |

### Discovery commands (no ACDB_B needed)

| Flag | Description |
|------|-------------|
| `--dump-gkvs` | Print every GKV in ACDB_A: KV names, pool size, hash. Use to find stream names, SG IDs, and graph structure before running a comparison. |
| `--list-usecases` | Print all known stream use case names and their KV values. |
| `--list-devices` | Print all known device names and their KV values. |

### Knowledge-base management

| Flag | Description |
|------|-------------|
| `--build-kb` | Scan SPF API headers and regenerate `acdb_compare/param_kb.json`. |
| `--graphservices PATH` | Path to `audioreach-graphservices` repo for `--build-kb`. |

---

## 7. Identifying Your Use Case

### Standard streams — use `--usecase`

Standard AudioReach streams are identified by a STREAMRX or STREAMTX KV key inside
the GKV. Use `--usecase NAME` with one of:

| Name | Direction | KV Value |
|------|-----------|----------|
| `PCM_LL_PLAYBACK` | RX | 0xA100000E |
| `PCM_ULL_PLAYBACK` | RX | 0xA1000011 |
| `PCM_DEEP_BUFFER` | RX | 0xA1000001 |
| `COMPRESSED_OFFLOAD_PLAYBACK` | RX | 0xA100000A |
| `VOIP_RX_PLAYBACK` | RX | 0xA1000005 |
| `HFP_RX_PLAYBACK` | RX | 0xA100000C |
| `VOICE_CALL_RX` | RX | 0xA1000010 |
| `PCM_RECORD` | TX | 0xB1000001 |
| `PCM_ULL_RECORD` | TX | 0xB100000A |
| `VOICE_CALL_TX` | TX | 0xB1000007 |
| `VOICE_UI` | TX | 0xB1000003 |
| `SENSOR_PCM_DATA` | TX | 0xB100000E |

Run `python3 -m acdb_compare --list-usecases` for the full list.

### Custom/RAW streams — use `--stream-sg`

Some streams (RAW_RECORD, ULTRA_LOW_LATENCY, platform-specific streams) are **not**
identified by a STREAMRX/STREAMTX KV. Instead, they are identified by their
**stream subgraph ID** in the graph topology.

**Step 1 — find the stream subgraph ID:**
```bash
python3 -m acdb_compare  ACDB_B  --dump-gkvs
```

This prints every GKV with its GKV KV labels and pool size. For graphs you can't
identify by name, run this Python snippet to also print the subgraph IDs inside
each GKV's topology:

```bash
python3 - <<'EOF'
import sys
sys.path.insert(0, '.')
from acdb_compare.acdb_parser import parse, gkv_subgraph_ids
from acdb_compare.kvh2xml_defs import gkv_signature
acdb = parse('ACDB_B')
for e in acdb.gkv_entries:
    sg_ids = sorted(gkv_subgraph_ids(e.pool_data))
    print(gkv_signature(e.kvs))
    print('  subgraphs:', [hex(x) for x in sg_ids])
EOF
```

**Step 2 — compare using the stream SG ID:**
```bash
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg 0xb0000024  --device HEADSETMIC
```

### Device filter — use `--device`

Without `--device`, all device paths for the stream are compared together. Use
`--device` to focus on one:

```bash
# See all device names
python3 -m acdb_compare  --list-devices
```

| Name | KV Value | Description |
|------|----------|-------------|
| `SPEAKER` | 0xA2000001 | Built-in speaker (alias for DEVICERX_DEFAULT) |
| `HEADPHONES` | 0xA2000002 | 3.5mm headphones |
| `HEADSET` | 0xA2000003 | Headset (combined headphone + mic) |
| `HANDSET` / `EARPIECE` | 0xA2000004 | Earpiece / in-call handset |
| `BT_A2DP` | 0xA200000B | Bluetooth A2DP |
| `BT_BLE` | 0xA2000010 | Bluetooth LE audio |
| `HDMI_RX` | 0xA200000D | HDMI output |
| `DP_RX` | 0xA2000013 | DisplayPort output |
| `USB_HEADSET` | 0xA2000011 | USB headset |
| `HANDSETMIC` | 0xA3000001 | Built-in microphone |
| `HEADSETMIC` | 0xA3000002 | Headset microphone (3.5mm) |
| `ANALOG_MIC` | 0xA3000003 | Analog microphone |
| `DIGITAL_MIC` | 0xA3000004 | Digital microphone |

---

## 8. Examples

### Example 1 — wrong `sd_line_idx` (TEST/test1/)

ACDB A has the I2S serial data line set to SD1 instead of SD0 on the headphones path.

```bash
# Compare all PCM_LL device variants at once
python3 -m acdb_compare  TEST/test1/a/acdb_cal.acdb  TEST/test1/b/acdb_cal.acdb \
    --usecase PCM_LL_PLAYBACK

# Narrow to headphones specifically
python3 -m acdb_compare  TEST/test1/a/acdb_cal.acdb  TEST/test1/b/acdb_cal.acdb \
    --usecase PCM_LL_PLAYBACK  --device HEADPHONES
```

**Output (headphones, abbreviated):**
```
ACDB COMPARISON  —  use case: PCM_LL_PLAYBACK  +  device: HEADPHONES
  Stream : PCM_LL_PLAYBACK = 0xa100000e
  Device : HEADPHONES = 0xa2000002

SUMMARY
  Common graphs, CHANGED  : 1

  GKV: PCM_LL_PLAYBACK  HEADPHONES  INSTANCE:1  DEVICEPP_RX_AUDIO_MBDRC
    Tag params  : 1 differ, 189 identical
    --- Tag calibration ---
    [~CHANGED] miid=0x0000404c param=PARAM_ID_I2S_INTF_CFG  tag=[ckv:1]  12B
               field: sd_line_idx: I2S_SD1(2) → I2S_SD0(1)

VERDICT: Same graph structure, but module calibration DATA differs.
```

**Root cause:** `PARAM_ID_I2S_INTF_CFG.sd_line_idx` is `I2S_SD1` in ACDB A but should
be `I2S_SD0`. Audio data is routed to the wrong physical I2S pin, so nothing plays.

**Fix in QACT:** Set `sd_line_idx = I2S_SD0 (1)` on the I2S interface module for
the PCM LL + Headphones graph.

---

### Example 2 — `ws_src` wrong + MFC resampler misconfigured (TEST/test2/)

ACDB A has two bugs on the speaker path: the I2S interface is configured as an
external clock slave (no WS signal generated), and the MFC resampler has an
incorrect mode flag.

```bash
python3 -m acdb_compare  TEST/test2/a/acdb_cal.acdb  TEST/test2/b/acdb_cal.acdb \
    --usecase PCM_LL_PLAYBACK  --device SPEAKER
```

**Output (abbreviated):**
```
ACDB COMPARISON  —  use case: PCM_LL_PLAYBACK  +  device: SPEAKER

  GKV: PCM_LL_PLAYBACK  DEVICERX_DEFAULT  INSTANCE:1  DEVICEPP_RX_AUDIO_MBDRC
    Default params : 1 differ, 919 identical
    Tag params     : 1 differ, 185 identical
    --- Default calibration ---
    [~CHANGED] miid=0x00004043 param=0x08001022  12B  (1 byte differ)
             A: 000000000000000001000000
             B: 000000000000000000000000
    --- Tag calibration ---
    [~CHANGED] miid=0x0000415d param=PARAM_ID_I2S_INTF_CFG  tag=[ckv:1]  12B
               field: ws_src: CONFIG_I2S_WS_SRC_EXTERNAL(0) → CONFIG_I2S_WS_SRC_INTERNAL(1)
```

**Root causes:**
1. `PARAM_ID_I2S_INTF_CFG.ws_src = EXTERNAL(0)` — interface is in slave mode.
   Without an external WS clock source, no audio data moves to the speaker hardware.
2. `param=0x08001022` (PARAM_ID_MFC_RESAMPLER_CFG) — `dynamic_mode` byte is `0x01`
   (enabled) in ACDB A, should be `0x00`. This param shows as a hex ID because it is
   defined in internal Qualcomm SPF headers not in the public repo — see
   [Section 9](#9-extending-the-param-knowledge-base) to add it.

---

### Example 3 — custom RAW_RECORD stream via stream subgraph ID (TEST/test3/)

RAW_RECORD is a custom stream type not defined by a standard STREAMTX KV. It is
identified in the graph topology by stream subgraph `0xb0000024`.

```bash
# Step 1: inspect the ACDB to confirm the stream SG ID
python3 -m acdb_compare  TEST/test3/a/acdb_cal.acdb  --dump-gkvs | grep -i headset

# Step 2: compare using stream-sg + device
python3 -m acdb_compare  TEST/test3/a/acdb_cal.acdb  TEST/test3/b/acdb_cal.acdb \
    --stream-sg 0xb0000024  --device HEADSETMIC
```

**Output (abbreviated):**
```
ACDB COMPARISON  —  use case: stream-sg:0xb0000024  +  device: HEADSETMIC
  Stream : identified by stream subgraph ID = 0xb0000024
  Device : HEADSETMIC = 0xa3000002

  GKV: HFP_RX_PLAYBACK  DEVICERX_DEFAULT  HEADSETMIC  STREAM_SLIMBUS:0x1
    Tag params  : 2 differ
    [~CHANGED] miid=0x000040b1 param=0x08001036  tag=[ckv:0]  4B
             A: 00000000
             B: 01000000
    [~CHANGED] miid=0x00004132 param=PARAM_ID_I2S_INTF_CFG  tag=[ckv:1]  12B
               field: sd_line_idx: I2S_SD1(2) → I2S_SD0(1)
               field: ws_src: CONFIG_I2S_WS_SRC_INTERNAL(1) → CONFIG_I2S_WS_SRC_EXTERNAL(0)
```

**Note:** For capture paths (TX), `ws_src = EXTERNAL` is typically correct (the codec
generates the clock, the DSP is the slave). The direction is the opposite of RX paths.

---

## 9. Reading the Output

### Report structure

```
ACDB COMPARISON  —  use case: PCM_LL_PLAYBACK  +  device: HEADPHONES
  ACDB A: acdb_cal.acdb   ← the file under investigation
  ACDB B: acdb_cal.acdb   ← the reference (working) file
  Stream : PCM_LL_PLAYBACK = 0xa100000e
  Device : HEADPHONES = 0xa2000002

SUMMARY
  Graphs in ACDB A with this use case : N   ← total GKVs found in A
  Graphs in ACDB B with this use case : N   ← total GKVs found in B
  Common graphs, identical            : N   ← same GKV, no calibration change
  Common graphs, CHANGED              : N   ← same GKV, calibration differs
  Only in ACDB A (missing from B)     : N   ← entire graph absent in B
  Only in ACDB B (missing from A)     : N   ← entire graph absent in A
```

### GKV label

```
GKV: PCM_LL_PLAYBACK  HEADPHONES  INSTANCE:1  DEVICEPP_RX_AUDIO_MBDRC
     │                │            │            │
     STREAMRX key     DEVICERX key  INSTANCE     post-processing key
```

A GKV (Graph Key Vector) identifies a unique audio path. Each term is a decoded
KV name: stream type, device, instance number, post-processing variant.

### Calibration path summary

```
Default params : 0 differ, 49 identical    ← CDDE/CDDO path
Tag params     : 1 differ, 189 identical   ← MTLU/MTDE/MTDO path  ← bug here
SG-pair params : 0 differ, 78 identical    ← SCLU/SCDO path
```

The tool checks three separate calibration paths. A bug is usually in just one.

### Parameter diff line

```
[~CHANGED] miid=0x0000404c  param=PARAM_ID_I2S_INTF_CFG  tag=[ckv:1]  12B  (1 byte differ)
           field: sd_line_idx: I2S_SD1(2) → I2S_SD0(1)
  │               │                            │          └─ value in ACDB B (working)
  │               │                            └─ value in ACDB A (broken)
  │               └─ struct field name from SPF API header
  └─ status: CHANGED / ADDED / REMOVED

miid       — Module Instance ID (unique within the graph)
param      — Parameter ID resolved to PARAM_ID_xxx name, or hex if unknown
tag=[ckv:N]— Only shown for tag-based calibration. N is the CKV variant (0=default)
12B        — Payload size in bytes
```

### When param shows as hex (e.g. `param=0x08001022`)

The param ID is not in `param_kb.json`. The raw hex bytes of A and B are shown.
You can still identify the bug from the byte values. Add the defining header and
run `--build-kb` to get the name — see [Section 9](#9-extending-the-param-knowledge-base).

### VERDICT line

| Verdict | Meaning |
|---------|---------|
| ACDBs are IDENTICAL | No difference found for this use case |
| ACDB A has graphs MISSING in ACDB B | Entire GKV absent in B — most likely cause of failure |
| ACDB B has extra graphs not in ACDB A | B has graphs A doesn't |
| Same graph structure, but calibration DATA differs | Structural match, parameter values differ |

---

## 10. Patching a New Platform ACDB

### The correct porting model

Porting an ACDB to a new platform has two layers:

**Layer A — SoC base**: Start from the existing ACDB of the same SoC family.
It has the right DSP graph structure for that hardware.

**Layer B — Codec GKV sync**: The new platform may use a different codec than the base.
Find another platform that uses the same codec. Read its PAL configs (resourcemanager.xml,
usecaseKvManager.xml) to identify which GKVs are active for each use case. Compare those
GKVs against the target ACDB and sync the differences.

The PAL configs are the authoritative source for which GKVs are active — never guess.
Map `snd_device_name` from resourcemanager.xml to the ACDB `--device` flag, and read
usecaseKvManager.xml for stream type mappings.

Use `--dump-gkvs` and `--usecase --device` to compare GKVs. The patcher commands
(`--sync-params-from` and `--patch-i2s`) handle same-size param differences. QACT
handles missing GKVs and stub → full graph replacements.

---

The two patcher commands serve different purposes — one for hardware wiring,
one for codec calibration. Use the right one for the right job.

### `--patch-i2s` — hardware interface params (values come from m4, not from a reference)

`PARAM_ID_I2S_INTF_CFG` fields (`lpaif_type`, `intf_idx`, `sd_line_idx`, `ws_src`)
are platform-specific hardware wiring. Their correct values come from the m4
`DEVICE_SG_ADD` params, **not** from another platform's ACDB. Use `--patch-i2s`
with explicit values:

```bash
# Dry run — see what would change
python3 -m acdb_compare  TARGET.acdb  --patch-i2s --dry-run \
    --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2

# Apply
python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --patch-i2s \
    --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2
```

**Field values — read from m4 `DEVICE_SG_ADD`:**

| Flag | 0 | 1 | 2 | 3 | 4 |
|------|---|---|---|---|---|
| `--lpaif-type` | LPAIF | LPAIF_WSA | LPAIF_VA | LPAIF_RXTX | LPAIF_AXI |
| `--intf-idx` | PRIMARY | SECONDARY | TERTIARY | QUATERNARY | — |
| `--sd-line-rx` (playback) | — | SD0 | SD1 | SD2 | SD3 |
| `--sd-line-tx` (capture) | — | SD0 | SD1 | SD2 | SD3 |
| `--ws-src` | EXTERNAL (codec master) | INTERNAL (SoC master) | — | — | — |

### `--sync-params-from` — codec calibration params (values come from a codec-matching reference)

After the per-GKV comparison (using `--usecase --device`) shows that codec
calibration params differ between the target and a known-working codec reference,
use `--sync-params-from` to copy them:

```bash
# Dry run — preview all param changes
python3 -m acdb_compare  TARGET.acdb  --sync-params-from  CODEC_REF.acdb  --dry-run

# Apply — copy all matching same-size params globally
python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --sync-params-from  CODEC_REF.acdb
```

**What it does**: for every `(miid, param_id, ckv)` that exists in both CODEC_REF
and TARGET with the same byte size, the CODEC_REF bytes are written into TARGET's
POOL — globally across all GKVs, no use-case filter.

**What it skips** (reported as "size mismatch/stub"): params where the size differs
(e.g. a 44B stub graph vs a 60kB full graph). Those require QACT.

**Do NOT use `--sync-params-from` for I2S interface params.** Those are
hardware-wiring specific to the new platform and must come from the m4, not from
any reference ACDB. Use `--patch-i2s` for those.

### Verify after patching

```bash
python3 -m acdb_compare  OUT.acdb  CODEC_REF.acdb \
    --usecase PCM_LL_PLAYBACK  --device HEADPHONES \
    | grep -E 'SUMMARY|VERDICT|I2S_INTF'
```

Expected: only `PARAM_ID_I2S_INTF_CFG` fields differ (hardware wiring);
all codec calibration params identical to the reference.

---

## 11. Extending the Param Knowledge Base

The bundled `param_kb.json` contains 371 param definitions parsed from the public
[audioreach-graphservices](https://github.com/AudioReach/audioreach-graphservices)
SPF API headers. This covers all standard AudioReach params including
`PARAM_ID_I2S_INTF_CFG`, `PARAM_ID_HW_EP_MF_CFG`, volume, EQ, codec, and more.

**What it covers:** All params in `audioreach-graphservices/spf/api/**/*.h`

**What it may miss:** Internal Qualcomm params (e.g. `PARAM_ID_MFC_RESAMPLER_CFG`
= `0x08001022`) defined in non-public SPF headers. These show as hex IDs.

### Adding internal params

If you have access to internal Qualcomm SPF headers:

```bash
# Option A: rebuild from a local clone that includes internal headers
bash setup.sh --graphservices /path/to/internal-audioreach-graphservices

# Option B: rebuild using the public repo (adds nothing new)
bash setup.sh --build-kb

# Option C: rebuild manually
python3 -m acdb_compare --build-kb --graphservices /path/to/repo
```

The script scans all `.h` files under `repo/spf/api/`, extracts every
`#define PARAM_ID_xxx 0x08xxxxxx` and the following struct definition,
and writes the result to `acdb_compare/param_kb.json`.

**Commit the updated `param_kb.json`** — no repo needed on other machines.

### Verifying KB coverage

```bash
python3 - <<'EOF'
import sys
sys.path.insert(0, '.')
from acdb_compare.spf_api import auto_find_db
db = auto_find_db()
print(f"Loaded {len(db._params)} params")
# Check a specific param
print("0x08001019:", db.param_name(0x08001019))   # should print PARAM_ID_I2S_INTF_CFG
print("0x08001022:", db.param_name(0x08001022))   # hex if not in KB
EOF
```

---

## 12. Running the Tests

The `TEST/` directory contains three real ACDB pairs with known bugs, and a
`run_tests.sh` script that validates the tool finds each one:

```bash
bash TEST/run_tests.sh
```

**Expected output:**
```
======================================================================
  acdb_compare test suite
======================================================================
  PASS  test1: PCM_LL_PLAYBACK — sd_line_idx wrong (I2S_SD1 → I2S_SD0)
  PASS  test1: PCM_LL_PLAYBACK + HEADPHONES — sd_line_idx (narrowed)
  PASS  test2: PCM_LL_PLAYBACK + SPEAKER — ws_src wrong (EXTERNAL → INTERNAL)
  PASS  test2: PCM_LL_PLAYBACK + SPEAKER — MFC resampler param (0x08001022) also differs
  PASS  test3: stream-sg 0xb0000024 + HEADSETMIC — sd_line_idx differs
  PASS  test3: stream-sg 0xb0000024 + HEADSETMIC — ws_src differs
  PASS  test3: stream-sg 0xb0000024 + HEADSETMIC — 2 params differ in total
======================================================================
  Results:  7 passed  0 failed
======================================================================
```

| Test | ACDB pair | Bug |
|------|-----------|-----|
| test1 | TEST/test1/ | `PARAM_ID_I2S_INTF_CFG.sd_line_idx = I2S_SD1` instead of `I2S_SD0` on PCM_LL |
| test2 | TEST/test2/ | `ws_src = EXTERNAL` (slave mode) + wrong MFC resampler `dynamic_mode` on PCM_LL |
| test3 | TEST/test3/ | Same `sd_line_idx` + `ws_src` bugs on a custom RAW_RECORD stream (via stream SG ID) |

---

## 13. Project Layout

```
graph-comp/
  setup.sh             ← run first: Python check + optional KB build + tests
  README.md            ← this file
  PLAYBOOK.md          ← quick debug scenarios (read this for day-to-day use)
  pyproject.toml       ← pip install . support (registers acdb-compare CLI command)
  .gitignore
  acdb_compare/        ← the Python package (copy anywhere, Python 3.7+ only)
    __init__.py
    __main__.py        ← CLI entry point
    acdb_parser.py     ← ACDB binary parser
    comparator.py      ← GKV matching and three-layer diff engine
    reporter.py        ← human-readable output with field-name decoding
    kvh2xml_defs.py    ← KV key/value name definitions from kvh2xml.h
    spf_api.py         ← SPF header parser + param_kb.json loader
    param_kb.json      ← 371 param definitions (self-contained, no repo needed)
  TEST/
    run_tests.sh       ← test runner (7 tests, grep-based pass/fail)
    test1/             ← sd_line_idx bug — PCM_LL_PLAYBACK
      a/acdb_cal.acdb  ← broken
      b/acdb_cal.acdb  ← working
    test2/             ← ws_src + MFC resampler — PCM_LL_PLAYBACK
      a/acdb_cal.acdb
      b/acdb_cal.acdb
    test3/             ← stream-sg RAW_RECORD — HEADSETMIC
      a/acdb_cal.acdb
      b/acdb_cal.acdb
```

---

## 14. How It Works — Technical Reference

### ACDB binary format

```
"ACDB" [4B magic] + reserved [4B] + file_size [4B]
Then chunks: [tag: 4B ASCII][size: 4B little-endian][data: size bytes] ...
```

Chunks read by this tool:

| Chunk | Role |
|-------|------|
| `GKVL` | Graph Key Vector Lookup. Group format: `[num_kvs][num_entries][(kv[] pool_start pool_end)×N]`. Each KV is a combined key+value uint32 (e.g. `0xA100000E` = PCM_LL_PLAYBACK). INSTANCE key is stored as a bare integer (1–16). `pool_start`/`pool_end` are byte offsets into POOL data. |
| `POOL` | Flat data store for both graph topology blobs (from GKVL) and calibration param payloads (from CDDO/MTDO/SCDO). |
| `SGIT` | SubGraph Info Table. Per-entry: `[sg_id][field1][data_size][num_conn][num_mods][(module_id, module_iid)×num_mods]`. Maps SG IDs → module instance IDs. |
| `CSLU` | Calibration SG LookUp. Variable-length entries: `[sg_id, num_ckv, (ckv_key, cddo_byte_off)×num_ckv]`. Maps each (SG, CKV) pair to a byte offset in CDDO. |
| `CDDE` | Calibration Data Default Entry. Sequential groups: `[count][(miid, pid)×count]`. One group per (SG, CKV) pair from CSLU, in the same order. |
| `CDDO` | Calibration Data Default Objects. **Flat array of pool offsets** — no count headers. Each pool offset is indexed by CSLU's `cddo_byte_off`. Pool at that offset: `[param_size: u32][data: u8[param_size]]`. |
| `MTLU` | Module Tag LookUp. Same group format as GKVL, keyed by tag/CKV values. Each entry maps (tag_kvs) → (mtde_byte_off, mtdo_byte_off). |
| `MTDE` | Module Tag Data Entry. Groups: `[count][(miid, pid)×count]`. Parallel to MTDO. |
| `MTDO` | Module Tag Data Objects. Groups: `[count][pool_offset×count]`. Each pool offset: `[param_size][data]`. |
| `SCLU` | SubGraph Calibration LookUp. Fixed 16-byte entries: `[sg_a, sg_b, scde_off, scdo_off]`. Maps SG-pair connections to calibration data locations. |
| `SCDO` | SubGraph Calibration Data Objects. Groups: `[count][pool_offset×count]`. Each pool offset: `[param_size][data]`. |

### GKV (Graph Key Vector)

A GKV identifies a unique audio path as a set of key-value pairs:

```
PCM_LL_PLAYBACK   HEADPHONES   INSTANCE:1   DEVICEPP_RX_AUDIO_MBDRC
0xA100000E        0xA2000002   1            0xAC000002
│                 │            │            │
STREAMRX key      DEVICERX key  INSTANCE     post-processing key
```

The GKV's topology blob (from GKVL → POOL) contains the subgraph connection
table for that graph. The stream subgraph ID lives inside this blob as one of
the `0xb0xxxxxx` values.

### Two ways to match a stream

| Method | Used when | How |
|--------|-----------|-----|
| `--usecase PCM_LL_PLAYBACK` | Stream has a standard STREAMRX/STREAMTX KV | Checks if `0xA100000E` is in the GKV's kv list |
| `--stream-sg 0xb0000024` | Stream is a custom type (RAW_RECORD, etc.) | Scans the GKV's topology blob for the SG ID |

### Critical parser note: CDDO is a flat array

CDDE has count headers: `[count][(miid,pid)×count]` per group.
CDDO does **not** — it is a flat array of uint32 pool offsets with no count
headers. The count comes from the matching CDDE group; the starting index in
CDDO comes from CSLU's `cddo_byte_off` field. The wrong interpretation (treating
CDDO as also having count headers) causes the parser to only find ~3% of all
calibration entries.

---

## 15. Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| "No GKV entries found" for `--usecase` | Stream type not a standard KV | Use `--dump-gkvs` to find the stream SG ID, then `--stream-sg` |
| "No GKV entries found" for `--stream-sg + --device` | That device has no GKV containing this stream SG | Drop `--device` and inspect all paths |
| `param=0x08XXXXXX` shown instead of name | Param not in `param_kb.json` | Add internal SPF headers + run `bash setup.sh --graphservices PATH` |
| All params identical, still failing | ACDB is not the issue | Check UCM conf, topology `.bin`, kernel DT, codec driver |
| Large size difference (e.g. 52B → 86268B) | Different number of modules or subgraphs | Topology mismatch — check the platform topology binary |
| Self-comparison shows changes | Bug in the tool | File an issue |
| `ModuleNotFoundError: acdb_compare` | Running from wrong directory | Run from the `graph-comp` root |
| Tests fail after modifying parser | Regression introduced | Re-read CDDO flat-array note above — it's a common pitfall |
