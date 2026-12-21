# acdb_compare — Operator Playbook

Quick-reference guide for common debugging scenarios.
See `README.md` for full CLI reference and technical details.

---

## Prerequisite

```bash
cd graph-comp
# all commands are relative to the graph-comp root
```

---

## Scenario 1 — "Playback works on B but not on A — same use case"

```bash
# Step 1: compare all device paths for the stream
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK

# Step 2: narrow to the failing device
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device SPEAKER
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES
```

**What to look for:**

| Finding | Likely cause | Action |
|---------|-------------|--------|
| "MISSING from ACDB B" | Graph entry absent | Add GKV in QACT for ACDB B |
| `PARAM_ID_I2S_INTF_CFG.sd_line_idx` differs | Wrong SD line | Fix sd_line_idx in QACT |
| `PARAM_ID_I2S_INTF_CFG.ws_src` differs | Wrong I2S master/slave | Fix ws_src in QACT |
| `0x08001022` byte[8] differs | MFC resampler config wrong | Fix dynamic_mode in QACT |
| All identical | ACDB not the issue | Check UCM, topology binary, kernel DT |

---

## Scenario 2 — "Record works on B but not on A"

```bash
# Standard record streams
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_RECORD
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_RECORD  --device HANDSETMIC
python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_RECORD  --device HEADSETMIC

# Custom streams (RAW_RECORD, etc.) — find SG ID first
python3 -m acdb_compare  ACDB_A  --dump-gkvs | grep -i "record\|raw\|headset"
# Note the stream subgraph ID from the topology, then:
python3 -m acdb_compare  ACDB_A  ACDB_B  --stream-sg 0xb0000024  --device HEADSETMIC
```

---

## Scenario 3 — "I don't know the stream name — just find all differences"

```bash
# Step 1: see what GKVs exist in both ACDBs
python3 -m acdb_compare  ACDB_A  --dump-gkvs
python3 -m acdb_compare  ACDB_B  --dump-gkvs

# Step 2: try each stream type and see what changes
for usecase in PCM_LL_PLAYBACK PCM_DEEP_BUFFER VOIP_RX_PLAYBACK PCM_RECORD VOICE_CALL_TX; do
    echo "=== $usecase ==="
    python3 -m acdb_compare ACDB_A ACDB_B --usecase $usecase 2>&1 | \
        grep -E "CHANGED|MISSING|VERDICT"
done
```

---

## Scenario 4 — "How do I find the stream subgraph ID for a custom stream?"

```bash
# Dump all GKVs from a known-good (working) ACDB
python3 -m acdb_compare  ACDB_B  --dump-gkvs

# Each GKV's pool blob contains its topology — the stream subgraph
# is typically one of the 0xb0xxxxxx IDs. Cross-reference with
# the platform's subgraph ID table or use:
python3 -c "
import sys; sys.path.insert(0,'.')
from acdb_compare.acdb_parser import parse, gkv_subgraph_ids
from acdb_compare.kvh2xml_defs import gkv_signature
acdb = parse('ACDB_B')
for e in acdb.gkv_entries:
    sg_ids = gkv_subgraph_ids(e.pool_data)
    print(gkv_signature(e.kvs))
    print('  subgraphs:', sorted(hex(x) for x in sg_ids))
"
```

---

## Scenario 5 — "Adding a new platform — does its ACDB match the reference?"

```bash
# Compare new platform ACDB against a known-good reference
REFERENCE=audioreach-conf/qcom/qli/qcs9100/acdbdata/acdb_cal.acdb
NEW_PLATFORM=path/to/new_platform/acdb_cal.acdb

python3 -m acdb_compare  $NEW_PLATFORM  $REFERENCE  --usecase PCM_LL_PLAYBACK
python3 -m acdb_compare  $NEW_PLATFORM  $REFERENCE  --usecase PCM_RECORD
python3 -m acdb_compare  $NEW_PLATFORM  $REFERENCE  --usecase VOICE_CALL_RX
```

---

## Scenario 6 — "Param shows as 0x08001022 — I want its name"

The param `0x08001022` (PARAM_ID_MFC_RESAMPLER_CFG) is not in the public
audioreach-graphservices headers. Add the internal Qualcomm SPF headers and rebuild:

```bash
python3 -m acdb_compare \
    --build-kb \
    --graphservices /path/to/internal-audioreach-graphservices

# Verify new params were picked up
python3 -c "
import sys; sys.path.insert(0,'.')
from acdb_compare.spf_api import auto_find_db
db = auto_find_db()
print(db.param_name(0x08001022))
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
    [~CHANGED] miid=0x0000404c param=PARAM_ID_I2S_INTF_CFG  tag=[ckv:1]  12B  (1 byte(s) differ)
               field: sd_line_idx: I2S_SD1(2) → I2S_SD0(1)
                      ─────────────────────────────────────
                      struct field name    value in A   value in B (working)
```

- **GKV label** — the full graph key vector; each term is a KV name (stream, device, instance, post-proc)
- **tag=[ckv:N]** — the CKV variant this calibration applies to (0=default, 1=alternate)
- **miid** — module instance ID (unique within the graph)
- **param** — parameter name from SPF headers, or hex ID if unknown
- **field: X → Y** — struct field that changed, with enum value names where known

---

## All Use Cases and Devices

```bash
python3 -m acdb_compare --list-usecases
python3 -m acdb_compare --list-devices
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| "No GKV entries found" for `--usecase` | Stream type not standard KV | Use `--stream-sg` with the stream SG ID |
| "No GKV entries found" for `--stream-sg + --device` | That device has no GKV with this stream SG | Drop `--device` and check all device paths |
| `0x08XXXXXX` shown instead of param name | Param not in `param_kb.json` | Add internal headers + run `--build-kb` |
| All params identical, still failing | ACDB is not the issue | Check UCM, topology `.bin`, kernel DT, codec driver |
| Large size difference (e.g. 52B → 86268B) | Different number of modules/subgraphs | Topology mismatch — check tplg binary |
| Self-comparison shows changes | Bug in the tool | File an issue |
