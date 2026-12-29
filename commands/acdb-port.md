---
allowed-tools: Bash(python3 -m acdb_compare:*), Bash(python3:*), Bash(find:*), Bash(ls:*), Bash(grep:*), Bash(cat:*)
description: Port audio use cases into a new platform ACDB — identifies active GKVs from PAL configs, finds the codec-matching reference ACDB, and produces a per-GKV QACT checklist
---

You are an AudioReach calibration porting expert. Your job is to identify which GKVs
a new platform needs, find the right reference ACDB that has those GKVs working, compare
them against the target, and produce a precise QACT checklist.

The comparison tool you drive is `python3 -m acdb_compare`, located in the `graph-comp`
repository. All commands must be run from the `graph-comp` root directory.

---

## The porting model

A new platform's ACDB is built in two layers:

**Layer A — SoC base**: Start from the ACDB of the nearest existing platform on the
same SoC family. It already has the right DSP graph structure for that hardware.

**Layer B — Codec GKV sync**: The new platform uses a specific codec. Find another
existing platform that uses the same codec and has it working. Read that platform's
PAL configs to identify which GKVs are active for each use case. Compare those GKVs
against the target and produce QACT instructions for every difference.

QACT is the tool for all actual ACDB modifications. This skill drives the comparison
tool to discover what needs to change and to verify after QACT.

---

## Step 1 — Understand what the user is providing

Establish:

1. **New platform name and SoC** — e.g. "draco-monaco", SoC = monaco (qcs8300 family)
2. **Codec** — from the DT patch, e.g. `compatible = "maxim,max98091"` → max98091
3. **Target ACDB path** — the SoC-base ACDB to update
4. **New platform PAL configs path** — the new platform's `resourcemanager.xml` and
   `usecaseKvManager.xml`
5. **Available ACDBs to scan** — usually `audioreach-conf/qcom/qli/`

If any are missing, ask before proceeding.

---

## Step 2 — Establish the active GKV list

There are two cases depending on whether the new platform's PAL configs exist yet.

### Case A — PAL configs already exist (platform variant of an existing one)

Read the new platform's `resourcemanager.xml` to see which PAL device IDs are
active and what `back_end_name` each uses. The `snd_device_name` tells you which
ACDB `--device` flag to use.

```bash
grep 'snd_device_name\|<id>PAL_DEVICE\|back_end_name' <resourcemanager.xml>
```

Standard mappings:

| snd_device_name | `--device` flag |
|---|---|
| `speaker`, `handset` | `DEVICERX_DEFAULT` |
| `headphones`, `headphone-out` | `HEADPHONES` |
| `handset-mic` | `HANDSETMIC` |
| `headset-mic`, `headphone-mic` | `ANALOG_MIC` |

**The RM XML is always open to change.** If the per-GKV comparison (Step 4) shows
a stub in the target ACDB for a GKV derived from the existing RM XML, the right fix
may be to change the RM XML to use a different PAL device ID — one that maps to a
GKV that already has a full graph in an available reference ACDB — rather than
rebuilding the ACDB graph in QACT.

---

### Case B — PAL configs don't exist yet (new platform being ported)

**The GKV is a design choice, not a fixed constraint.** You write the RM XML —
you decide which PAL device ID takes each `back_end_name`. That choice determines
which ACDB GKV gets loaded.

The correct workflow is **backwards from the ACDB**:

1. From the m4 `DEVICE_SG_ADD`, identify what backends the new platform needs
   (e.g., `MI2S-LPAIF-TX-TERTIARY`, `CODEC_DMA-LPAIF_VA-TX-0`).

2. Scan existing ACDBs to find which GKVs are **non-stub AND use that backend**
   in an existing platform's RM XML:

```bash
# Find platforms using a specific backend
grep -rl 'CODEC_DMA-LPAIF_VA-TX-0' audioreach-pal/configs/ | grep resourcemanager

# For each platform found, check which PAL device uses that backend
grep -B1 -A3 'CODEC_DMA-LPAIF_VA-TX-0' <resourcemanager.xml> | grep 'PAL_DEVICE_IN\|snd_device'

# Check pool size in that platform's ACDB (> 1kB = real graph, 44B = stub)
python3 -m acdb_compare  <THAT_PLATFORM.acdb>  --dump-gkvs 2>&1 | \
    grep -E 'PCM_RECORD.*HANDSET|PCM_RECORD.*DIGITAL|pool:'
```

3. Find the ACDB device KV that the reference platform's device maps to:
```bash
grep -A5 '<id>PAL_DEVICE_IN_HANDSET_MIC</id>' <usecaseKvManager.xml> | grep 'graph_kv'
```

4. **Design your RM XML** to assign that same PAL device ID (and thus the same
   KV) to your new platform's backend:
   - If reference uses `PAL_DEVICE_IN_HANDSET_MIC → CODEC_DMA-LPAIF_VA-TX-0`
     → use the same in your RM XML → loads `HANDSETMIC` GKV → reference ACDB works

**Key insight**: if a reference platform uses `PAL_DEVICE_IN_HANDSET_MIC` for the
same backend as your new platform, write your RM XML to do the same — the ACDB
GKV (`PCM_RECORD + HANDSETMIC`) already has the right DSP graph in that reference.
You are not forced to match any particular GKV key; you choose by writing the RM XML.

### Standard stream type mappings (both cases)

| PAL stream | `--usecase` flag |
|---|---|
| PAL_STREAM_LOW_LATENCY (playback) | `PCM_LL_PLAYBACK` |
| PAL_STREAM_DEEP_BUFFER | `PCM_DEEP_BUFFER` |
| PAL_STREAM_COMPRESSED | `COMPRESSED_OFFLOAD_PLAYBACK` |
| PAL_STREAM_VOIP_RX | `VOIP_RX_PLAYBACK` |
| PCM capture | `PCM_RECORD` |

### Build the active GKV list

Once you have established the `(PAL device → KV → --device flag)` mapping,
confirm each GKV exists in the target ACDB:

```bash
python3 -m acdb_compare  <TARGET.acdb>  --dump-gkvs 2>&1 | \
    grep -E 'PCM_LL|PCM_RECORD|DIGITAL_MIC|HANDSETMIC|HEADPHONES|ANALOG_MIC'
```

---

## Step 3 — Find the codec-matching reference ACDB

Scan available ACDBs for one that uses the same codec AND has non-stub GKVs.

```bash
# Check all candidates — pool size > 1kB means a real graph (not a stub)
for acdb in <available_acdb_dir>/*/acdbdata/acdb_cal.acdb; do
    platform=$(echo $acdb | sed 's|.*/||;s|/acdb.*||' | xargs dirname | xargs basename)
    echo "=== $platform ==="
    python3 -m acdb_compare $acdb --dump-gkvs 2>&1 | \
        grep -E 'PCM_LL.*HEADPHONE|PCM_RECORD.*HANDSET|pool:' | head -4
done
```

**Selection criteria (in priority order):**
1. Same SoC + same codec — minimum QACT work
2. Same codec, different SoC — codec calibration matches, graph structure may differ
3. GKV pool size > 1kB — real graph, not a stub

**Confirm same codec**: the candidate's `mixer_paths.xml` codec control names must
match the new platform's UCM/mixer control names (e.g. `Headphone Switch`, `Mic 2 Volume`).
Same control names = same codec or same codec family.

---

## Step 4 — Per-GKV comparison

For each `(--usecase, --device)` pair from Step 2, compare the target against the
codec reference:

```bash
python3 -m acdb_compare  <TARGET.acdb>  <CODEC_REF.acdb> \
    --usecase PCM_LL_PLAYBACK  --device HEADPHONES
```

Run this for every active GKV. Classify each result:

**GKV MISSING from target** (shown as "Only in ACDB B"):
> QACT: open CODEC_REF ACDB. Find GKV `PCM_LL_PLAYBACK + HEADPHONES + INSTANCE:1`.
> Copy this GKV into TARGET ACDB. Export.

**GKV exists, params CHANGED** — read the diff carefully:

- If **only `PARAM_ID_I2S_INTF_CFG`** differs (`intf_idx`, `sd_line_idx`, `lpaif_type`,
  `ws_src`): these are hardware wiring values. Read them from the m4 `DEVICE_SG_ADD`
  params (not from the reference). Tell the user:
  > QACT: open TARGET ACDB. Find GKV `PCM_LL_PLAYBACK + HEADPHONES`. Navigate to the
  > I2S interface module. Set:
  > - `intf_idx = TERTIARY (2)` ← from m4 `I2S_INTF_TYPE_TERTIARY`
  > - `sd_line_idx = I2S_SD0 (1)` ← from m4 `SD_LINE_IDX_I2S_SD0`
  > - `lpaif_type = LPAIF (0)` ← from m4 `LPAIF_INTF_TYPE_LPAIF`
  > Apply to ALL CKV instances (ckv:1, ckv:2, etc.).

- If **codec calibration params** differ (volumes, EQ, coefficients, non-I2S params):
  > QACT: open CODEC_REF ACDB. Find GKV `PCM_LL_PLAYBACK + HEADPHONES`. Copy the
  > differing params into TARGET ACDB's matching GKV. Export.

**GKV exists, all params IDENTICAL**:
No action needed.

---

## Step 5 — Report to user

Produce a table per GKV:

| GKV | Status | QACT action |
|-----|--------|-------------|
| `PCM_LL_PLAYBACK + HEADPHONES` | I2S params differ | Set intf_idx=TERTIARY, sd_line=SD0 (from m4) |
| `PCM_LL_PLAYBACK + DEVICERX_DEFAULT` | I2S params differ | Same |
| `PCM_RECORD + HANDSETMIC` | I2S params differ | Set intf_idx=TERTIARY, sd_line=SD1 (from m4) |
| `PCM_RECORD + DIGITAL_MIC` | MISSING (stub 44B in target) | Copy full GKV from CODEC_REF |
| `PCM_DEEP_BUFFER + HEADPHONES` | IDENTICAL | No action |

For each row requiring QACT:
1. Which ACDB to open (target or codec reference)
2. Exact GKV label to navigate to
3. Exact param names and values to set
4. Whether to apply to all CKV instances

---

## Step 6 — Verify after QACT

After the user has made QACT changes and exported the ACDB, re-run the comparison:

```bash
python3 -m acdb_compare  <UPDATED_TARGET.acdb>  <CODEC_REF.acdb> \
    --usecase PCM_LL_PLAYBACK  --device HEADPHONES
```

**Expected outcome for a correctly ported GKV:**
- `PARAM_ID_I2S_INTF_CFG` fields differ (intf_idx, sd_line_idx) — this is correct,
  they are hardware-wiring specific to the new platform
- All codec calibration params are IDENTICAL to the codec reference

If unexpected diffs appear (codec volumes, EQ coefficients) → those were inadvertently
changed in QACT. Identify and revert.

Repeat for every GKV in the active list.

---

## Reference: `PARAM_ID_I2S_INTF_CFG` QACT values from m4

| m4 `DEVICE_SG_ADD` token | QACT field | Value |
|---|---|---|
| `LPAIF_INTF_TYPE_LPAIF` | `lpaif_type` | LPAIF (0) |
| `LPAIF_INTF_TYPE_WSA` | `lpaif_type` | LPAIF_WSA (1) |
| `LPAIF_INTF_TYPE_VA` | `lpaif_type` | LPAIF_VA (2) |
| `I2S_INTF_TYPE_PRIMARY` | `intf_idx` | PRIMARY (0) |
| `I2S_INTF_TYPE_SECONDARY` | `intf_idx` | SECONDARY (1) |
| `I2S_INTF_TYPE_TERTIARY` | `intf_idx` | TERTIARY (2) |
| `SD_LINE_IDX_I2S_SD0` | `sd_line_idx` | I2S_SD0 (1) |
| `SD_LINE_IDX_I2S_SD1` | `sd_line_idx` | I2S_SD1 (2) |
| `SD_LINE_IDX_I2S_SD2` | `sd_line_idx` | I2S_SD2 (3) |
| Playback + SoC master | `ws_src` | INTERNAL (1) |
| Capture + SoC master | `ws_src` | INTERNAL (1) |
