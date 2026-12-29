# acdb_compare — Operator Playbook

Quick-reference guide for common debugging scenarios.
See `README.md` for full reference and technical details.

---

## Skills overview

Two Claude Code skills ship with this tool:

| Skill | When to use |
|-------|------------|
| `/acdb-compare` | **Debug** — something is broken on a platform that already has an ACDB. Compare two files, explain what differs, give QACT fix instructions. |
| `/acdb-port` | **Port** — bringing up a new platform. No target ACDB yet. Discover the right reference ACDB, extract I2S params, produce a QACT checklist to create the target. |

Both skills drive the same `python3 -m acdb_compare` tool. Neither modifies the tool itself.

---

## Two ways to invoke

### Via Claude Code skill (recommended)

After `bash setup.sh`, type `/acdb-compare` in Claude Code and describe what you need
in plain language. Claude picks the right flags, runs the comparison, and explains the
findings and fix in audio terms.

```
/acdb-compare  ACDB A is path/to/a/acdb_cal.acdb,
               ACDB B is path/to/b/acdb_cal.acdb.
               Headphone playback works on B but not A — PCM LL.
```

```
/acdb-compare  Compare these two ACDBs for RAW_RECORD on headset mic.
               The stream subgraph ID is 0xb0000024.
               A: test3/a/acdb_cal.acdb   B: test3/b/acdb_cal.acdb
```

**Use the skill when:** you want Claude to interpret results and tell you what to fix.
Claude handles flag selection, output parsing, and QACT fix instructions automatically.

### Via CLI directly

Drive the engine yourself when scripting, running in CI, or when you already know the flags:

```bash
cd graph-comp   # all commands run from here
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK
```

**Use the CLI when:** scripted comparisons, CI checks, or piping output to other tools.

---

## Scenario 1 — "Playback works on B but not on A"

**Via skill:**
```
/acdb-compare  Compare ACDB_A (broken) vs ACDB_B (working) for PCM LL playback on speaker.
```

**Via CLI:**
```bash
# Step 1: compare all device paths at once
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK

# Step 2: narrow to the failing device
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device SPEAKER
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES
```

**What to look for:**

| Finding | Likely cause | Action |
|---------|-------------|--------|
| "MISSING from ACDB B" | Entire graph absent | Add GKV in QACT for ACDB B |
| `PARAM_ID_I2S_INTF_CFG.sd_line_idx` differs | Wrong SD line | Fix sd_line_idx in QACT |
| `PARAM_ID_I2S_INTF_CFG.ws_src` differs | Wrong I2S master/slave mode | Fix ws_src in QACT |
| `0x08001022` byte[8] differs | MFC resampler dynamic_mode wrong | Fix in QACT |
| All identical | ACDB not the issue | Check UCM, topology binary, kernel DT |

---

## Scenario 2 — "Record works on B but not on A"

**Via skill:**
```
/acdb-compare  PCM_RECORD on headset mic — ACDB_A broken, ACDB_B working.
```

**Via CLI:**
```bash
# Standard record streams
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_RECORD
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_RECORD  --device HANDSETMIC
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_RECORD  --device HEADSETMIC

# Custom streams (RAW_RECORD, etc.) — find stream SG ID first
python3 -m acdb_compare  ACDB_A  --dump-gkvs | grep -i "record\|raw\|headset"
# Then use the stream subgraph ID:
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg 0xb0000024  --device HEADSETMIC
```

---

## Scenario 3 — "I don't know the stream name"

**Via skill:**
```
/acdb-compare  I don't know the stream name. ACDB_A is broken for some capture use case
               on headset mic. ACDB_B works. Help me find what differs.
```
Claude will run `--dump-gkvs`, identify the stream from the GKV labels, and proceed.

**Via CLI:**
```bash
# Step 1: inspect what GKVs exist
python3 -m acdb_compare  ACDB_A  --dump-gkvs
python3 -m acdb_compare  ACDB_B  --dump-gkvs

# Step 2: scan all standard stream types
for usecase in PCM_LL_PLAYBACK PCM_DEEP_BUFFER VOIP_RX_PLAYBACK PCM_RECORD VOICE_CALL_TX; do
    echo "=== $usecase ==="
    python3 -m acdb_compare ACDB_A ACDB_B --usecase $usecase 2>&1 | \
        grep -E "CHANGED|MISSING|VERDICT"
done
```

---

## Scenario 4 — "Custom stream — how do I find its stream subgraph ID?"

**Via skill:**
```
/acdb-compare  I have a RAW_RECORD stream that isn't a standard stream type.
               How do I find its stream subgraph ID in ACDB_B?
```

**Via CLI:**
```bash
# Option A: dump-gkvs + grep
python3 -m acdb_compare  ACDB_B  --dump-gkvs

# Option B: print subgraph IDs for every GKV
python3 - <<'EOF'
import sys; sys.path.insert(0,'.')
from acdb_compare.acdb_parser import parse, gkv_subgraph_ids
from acdb_compare.kvh2xml_defs import gkv_signature
acdb = parse('ACDB_B')
for e in acdb.gkv_entries:
    sg_ids = gkv_subgraph_ids(e.pool_data)
    print(gkv_signature(e.kvs))
    print('  subgraphs:', sorted(hex(x) for x in sg_ids))
EOF
```

Cross-reference the `0xb0xxxxxx` IDs with your platform's subgraph table, then:
```bash
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg 0xb0000024  --device HEADSETMIC
```

---

## Scenario 5 — "Porting a new platform — GKV-level sync from a working reference"

The correct porting model has two layers:
- **SoC base** — start from the existing ACDB of the same SoC family (it has the right DSP graph structure)
- **Codec GKV sync** — find another platform with the same codec, read its PAL configs to identify which GKVs are active, compare those GKVs against the target, and sync

**Via skill (recommended):**
```
/acdb-port  New platform: draco-monaco (SoC: qcs8300 / monaco family, codec: max98091).
            Target ACDB: audioreach-conf/qcom/qli/qcs8300/acdbdata/acdb_cal.acdb
            New platform PAL configs: audioreach-pal/configs/qcom/IoT/monaco_draco/
            Available ACDBs: audioreach-conf/qcom/qli/
```

Claude will:
1. Read the new platform's resourcemanager.xml → identify active PAL devices → map to ACDB device keys
2. Scan available ACDBs for one using max98091 with non-stub GKVs for those devices
3. For each active GKV: compare target vs reference with `--usecase X --device Y`
4. Report per-GKV: MISSING (needs QACT) / CHANGED-I2S-only (use `--patch-i2s`) / CHANGED-codec-params (use `--sync-params-from`) / IDENTICAL
5. Produce exact actions per GKV

**Via CLI:**
```bash
# Step 1: identify active GKVs from PAL RM XML
grep 'snd_device_name\|PAL_DEVICE' resourcemanager_draco.xml

# Step 2: find codec-matching reference — check GKV presence and pool sizes
for acdb in audioreach-conf/qcom/qli/*/acdbdata/acdb_cal.acdb; do
    echo "=== $(dirname $acdb | xargs dirname | xargs basename) ==="
    python3 -m acdb_compare $acdb --dump-gkvs 2>&1 | \
        grep -E 'PCM_LL.*HEADPHONE|PCM_RECORD.*HANDSET|pool:' | head -6
done

# Step 3: compare target vs codec-matching reference per GKV
python3 -m acdb_compare  TARGET.acdb  REF.acdb  --usecase PCM_LL_PLAYBACK  --device HEADPHONES
python3 -m acdb_compare  TARGET.acdb  REF.acdb  --usecase PCM_RECORD        --device HANDSETMIC
python3 -m acdb_compare  TARGET.acdb  REF.acdb  --usecase PCM_RECORD        --device DIGITAL_MIC

# Step 4a: if only I2S interface params differ — patch directly from m4 values
python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --patch-i2s \
    --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2

# Step 4b: if codec calibration params differ — sync from reference
python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --sync-params-from  REF.acdb

# Step 5: verify — only I2S params should differ between OUT and REF
python3 -m acdb_compare  OUT.acdb  REF.acdb  --usecase PCM_LL_PLAYBACK \
    | grep -E 'SUMMARY|VERDICT|I2S_INTF'
```

**What `--sync-params-from` does**: copies every `(miid, param_id, ckv)` from REF
that exists in TARGET with the same byte size — across all GKVs globally, no use case
filter. It syncs codec calibration, DSP params, everything. Params where sizes differ
(stub graphs) are reported as "size mismatch" and require QACT.

**What it cannot do**: add missing GKVs or replace stub graphs. Those need QACT.

---

## Scenario 6 — "Port I2S interface params from one ACDB to another"

**Via skill:**
```
/acdb-port  New platform: draco-monaco (SoC: qcs8300, codec: max98091)
            m4: TERTIARY_MI2S_RX — LPAIF TERTIARY SD0 / TERTIARY_MI2S_TX — LPAIF TERTIARY SD1
            Available ACDBs: audioreach-conf/qcom/qli/
```

**Via CLI — `--patch-i2s` for hardware interface (values from m4, never from a reference):**
```bash
# Values come from m4 DEVICE_SG_ADD: TERTIARY, SD0 playback, SD1 capture, SoC master
python3 -m acdb_compare  TARGET.acdb  --patch-i2s --dry-run \
    --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2
python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --patch-i2s \
    --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2
```

**Via CLI — `--sync-params-from` for codec calibration (after per-GKV comparison shows diffs):**
```bash
# Copy codec calibration params from the codec-matching reference
python3 -m acdb_compare  TARGET.acdb  --sync-params-from  CODEC_REF.acdb  --dry-run
python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --sync-params-from  CODEC_REF.acdb
```

**When to use which:**

| Scenario | Command |
|----------|---------|
| I2S interface params differ from m4 spec | `--patch-i2s` with values from m4 `DEVICE_SG_ADD` |
| Codec calibration params differ from codec-matching reference | `--sync-params-from CODEC_REF.acdb` |
| Check what would change before applying | Either + `--dry-run` |

**Never use `--sync-params-from` for I2S params** — they are platform-specific wiring
values that come from the m4, not from any other platform's ACDB.

**What the patcher cannot do:**
Stub graphs (44B placeholder vs 60kB full graph) cannot be synced in-place — flagged
as "size mismatch/stub". Use QACT to copy the full GKV from the reference.

**After patching — verify:**
```bash
python3 -m acdb_compare  OUT.acdb  CODEC_REF.acdb  --usecase PCM_LL_PLAYBACK \
    --device HEADPHONES | grep -E 'SUMMARY|VERDICT|I2S_INTF'
# Expected: only PARAM_ID_I2S_INTF_CFG fields differ; all codec cal identical
```

---

## Scenario 7 — "Param shows as 0x08001022 — I want its name"

**Via skill:**
```
/acdb-compare  New platform ACDB is at new_platform/acdb_cal.acdb.
               Reference is qcs9100/acdb_cal.acdb.
               Check PCM LL playback, PCM record, and voice call.
```

**Via CLI:**
```bash
REFERENCE=audioreach-conf/qcom/qli/qcs9100/acdbdata/acdb_cal.acdb
NEW=path/to/new_platform/acdb_cal.acdb

python3 -m acdb_compare  $NEW  $REFERENCE  --usecase PCM_LL_PLAYBACK
python3 -m acdb_compare  $NEW  $REFERENCE  --usecase PCM_RECORD
python3 -m acdb_compare  $NEW  $REFERENCE  --usecase VOICE_CALL_RX
```

---

## Scenario 8 — "Param shows as 0x08001022 — I want its name"

**Via skill:**
```
/acdb-compare  The comparison shows param=0x08001022. Can you tell me what it is?
```
Claude will decode the byte values and name it based on known structure
(PARAM_ID_MFC_RESAMPLER_CFG: resampler_type, use_hw_rs, dynamic_mode, delay_type).

**To add the name to the KB** (requires internal Qualcomm SPF headers):
```bash
bash setup.sh --graphservices /path/to/internal-audioreach-graphservices

# Verify
python3 -c "
import sys; sys.path.insert(0,'.')
from acdb_compare.spf_api import auto_find_db
print(auto_find_db().param_name(0x08001022))
"
```

---

## Reading the Output

```
  GKV: PCM_LL_PLAYBACK  HEADPHONES  INSTANCE:1  DEVICEPP_RX_AUDIO_MBDRC
    Default params : 0 differ, 49 identical
    Tag params     : 1 differ, 189 identical      ← the bug is here
    SG-pair params : 0 differ, 78 identical

    --- Tag calibration (MTLU/MTDE/MTDO) ---
    Module miid=0x0000404c  (1 tag param(s) differ):
    [~CHANGED] miid=0x0000404c param=PARAM_ID_I2S_INTF_CFG  tag=[ckv:1]  12B
               field: sd_line_idx: I2S_SD1(2) → I2S_SD0(1)
                      ─────────────────────────────────────
                      struct field name    value in A   value in B (working)
```

- **GKV label** — stream type, device, instance, post-processing variant
- **three cal paths** — Default (init-time), Tag (hardware config), SG-pair (connection)
- **tag=[ckv:N]** — CKV variant (0=default, 1=alternate media format)
- **miid** — module instance ID (which hardware block is misconfigured)
- **param** — parameter name from SPF headers, or hex ID if unknown
- **field: X → Y** — struct field with enum value names decoded

---

## All Use Cases and Devices

```bash
python3 -m acdb_compare  --list-usecases
python3 -m acdb_compare  --list-devices
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| "No GKV entries found" for `--usecase` | Stream not a standard KV | Use `--stream-sg` with the stream SG ID |
| "No GKV entries found" for `--stream-sg + --device` | That device has no GKV with this stream SG | Drop `--device`, check all paths |
| `0x08XXXXXX` instead of param name | Param not in `param_kb.json` | Add internal headers + `bash setup.sh --graphservices PATH` |
| All params identical, still failing | ACDB is not the issue | Check UCM, topology `.bin`, kernel DT, codec driver |
| Large size difference (e.g. 52B → 86268B) | Different number of modules | Topology mismatch — check tplg binary |
| `/acdb-compare` not found in Claude Code | Skill not installed | Run `bash setup.sh` or copy `commands/acdb-compare.md` to `~/.claude/commands/` |
| Self-comparison shows changes | Tool regression | File an issue at https://github.com/ks5-dev/graph-comp |
