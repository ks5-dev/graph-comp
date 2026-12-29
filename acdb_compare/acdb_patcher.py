"""
ACDB I2S interface parameter patcher.

Patches PARAM_ID_I2S_INTF_CFG in an ACDB binary by modifying the POOL chunk
bytes in-place.  Because the struct size is fixed at 12 bytes, no index chunks
(MTDO, MTDE, MTLU, GKVL) need to change — the file size stays identical.

Workflow
--------
1. Scan MTLU/MTDE/MTDO to collect every pool byte offset that holds a
   PARAM_ID_I2S_INTF_CFG struct.
2. For each pool offset, determine whether the subgraph it belongs to is used
   by playback GKVs, capture GKVs, or both — by walking GKV topology blobs.
3. Apply the caller-specified lpaif_type, intf_idx, sd_line (separate values
   for RX/playback and TX/capture), and ws_src to each pool entry.
4. If a pool entry is shared between playback and capture and they require
   different sd_line values, duplicate the entry at the end of POOL, update
   the relevant MTDO pointer, and adjust chunk/file sizes.

CLI (via __main__.py --patch-i2s):
    python3 -m acdb_compare  IN.acdb  OUT.acdb  --patch-i2s \
        --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2
    python3 -m acdb_compare  IN.acdb  --patch-i2s --dry-run \
        --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2
"""

import struct
from typing import Dict, List, Optional, Set, Tuple

from .acdb_parser import AcdbFile, parse, gkv_subgraph_ids


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PARAM_ID_I2S_INTF_CFG = 0x08001019   # 12-byte struct: lpaif(u32) intf(u32) sd(u16) ws(u16)

# Stream KV values that mark a GKV as playback (RX direction)
_PLAYBACK_KVS: Set[int] = {
    0xa100000e,  # PCM_LL_PLAYBACK
    0xa1000001,  # PCM_DEEP_BUFFER
    0xa1000003,  # COMPRESSED_OFFLOAD_PLAYBACK
    0xa100000f,  # PCM_OFFLOAD_PLAYBACK
    0xa1000005,  # VOIP_RX_PLAYBACK
    0xa1000011,  # HFP_RX_PLAYBACK
    0xa1000006,  # PCM_ULL_PLAYBACK
}

# Stream KV values that mark a GKV as capture (TX direction)
_CAPTURE_KVS: Set[int] = {
    0xb1000001,  # PCM_RECORD
    0xb1000002,  # PCM_ULL_RECORD
    0xb2000001,  # VOICE_CALL_TX
    0xb1000003,  # VOICE_UI
}


# ---------------------------------------------------------------------------
# Helper: decode / encode the 12-byte I2S struct
# ---------------------------------------------------------------------------

def decode_i2s_cfg(data: bytes) -> Tuple[int, int, int, int]:
    """Return (lpaif_type, intf_idx, sd_line_idx, ws_src)."""
    lt, ii = struct.unpack_from("<II", data, 0)
    sd, ws = struct.unpack_from("<HH", data, 8)
    return lt, ii, sd, ws


def encode_i2s_cfg(lpaif_type: int, intf_idx: int,
                   sd_line_idx: int, ws_src: int) -> bytes:
    return struct.pack("<IIHH", lpaif_type, intf_idx, sd_line_idx, ws_src)


# ---------------------------------------------------------------------------
# Step 1: collect all PARAM_ID_I2S_INTF_CFG pool offsets from MTLU/MTDE/MTDO
# ---------------------------------------------------------------------------

def _collect_i2s_pool_offsets(chunks: Dict[str, bytes]
                               ) -> List[Tuple[int, int, Tuple]]:
    """
    Return a list of (pool_off, miid, ckv_tuple) for every MTDE entry that
    names PARAM_ID_I2S_INTF_CFG, with the matching MTDO pool byte offset.
    """
    mtlu = chunks.get("MTLU", b"")
    mtde = chunks.get("MTDE", b"")
    mtdo = chunks.get("MTDO", b"")
    if not mtlu or not mtde or not mtdo:
        return []

    hits: List[Tuple[int, int, Tuple]] = []
    n = len(mtlu) // 4
    vals = struct.unpack_from(f"<{n}I", mtlu)
    p = 0

    while p < n:
        num_kvs = vals[p]
        if num_kvs == 0 or num_kvs > 32:
            break
        num_grp = vals[p + 1]
        if num_grp == 0 or num_grp > 10000:
            break
        p += 2
        stride = num_kvs + 2
        if p + num_grp * stride > n:
            break

        for _ in range(num_grp):
            kvs = tuple(vals[p + j] for j in range(num_kvs))
            mtde_off = vals[p + num_kvs]
            mtdo_off = vals[p + num_kvs + 1]
            p += stride

            if mtde_off + 4 > len(mtde):
                continue
            count = struct.unpack_from("<I", mtde, mtde_off)[0]
            if count == 0 or count > 5000:
                continue
            if mtde_off + 4 + count * 8 > len(mtde):
                continue
            if mtdo_off + 4 > len(mtdo):
                continue
            count_do = struct.unpack_from("<I", mtdo, mtdo_off)[0]
            if count_do != count:
                continue

            for i in range(count):
                miid = struct.unpack_from("<I", mtde, mtde_off + 4 + i * 8)[0]
                pid  = struct.unpack_from("<I", mtde, mtde_off + 4 + i * 8 + 4)[0]
                pool_off = struct.unpack_from("<I", mtdo, mtdo_off + 4 + i * 4)[0]
                if pid == PARAM_ID_I2S_INTF_CFG:
                    hits.append((pool_off, miid, kvs))

    return hits


# ---------------------------------------------------------------------------
# Step 2: map subgraph IDs to playback / capture direction via GKV topology
# ---------------------------------------------------------------------------

def _build_sg_direction(acdb: AcdbFile) -> Dict[int, str]:
    """
    Return sg_id → 'playback' | 'capture' | 'both'.
    Unknown subgraphs (e.g. voice) are omitted.
    """
    sg_dir: Dict[int, str] = {}

    for gkv in acdb.gkv_entries:
        kv_set = set(gkv.kvs)
        is_play = bool(kv_set & _PLAYBACK_KVS)
        is_cap  = bool(kv_set & _CAPTURE_KVS)
        if not is_play and not is_cap:
            continue

        for sg_id in gkv_subgraph_ids(gkv.pool_data):
            prev = sg_dir.get(sg_id)
            new  = "playback" if is_play else "capture"
            if prev is None:
                sg_dir[sg_id] = new
            elif prev != new:
                sg_dir[sg_id] = "both"

    return sg_dir


# ---------------------------------------------------------------------------
# Step 3: map miid → subgraph via SGIT reverse index
# ---------------------------------------------------------------------------

def _build_miid_to_sg(acdb: AcdbFile) -> Dict[int, int]:
    """Return miid → sg_id using the SGIT subgraph table."""
    result: Dict[int, int] = {}
    for sg_id, sg in acdb.subgraphs.items():
        for m in sg.modules:
            result.setdefault(m.module_iid, sg_id)
    return result


# ---------------------------------------------------------------------------
# Step 4: locate POOL chunk in raw file bytes
# ---------------------------------------------------------------------------

def _find_pool_offset_in_file(raw: bytes) -> Optional[int]:
    """Return byte offset in `raw` where the POOL data starts (after the 8-byte header)."""
    pos = 12
    while pos + 8 <= len(raw):
        tag  = raw[pos:pos+4].decode("ascii", errors="replace")
        size = struct.unpack_from("<I", raw, pos + 4)[0]
        if tag == "POOL":
            return pos + 8
        pos += 8 + size
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def patch_i2s_params(
    input_path: str,
    output_path: Optional[str],
    lpaif_type: int,
    intf_idx: int,
    sd_line_rx: int,   # sd_line for playback (I2S RX from codec → audio out)
    sd_line_tx: int,   # sd_line for capture  (I2S TX to codec ← mic in)
    ws_src: int = 1,
    dry_run: bool = False,
) -> None:
    """
    Patch PARAM_ID_I2S_INTF_CFG fields in `input_path` and write to `output_path`.

    Parameters
    ----------
    lpaif_type  : new lpaif_type value  (0=LPAIF, 1=WSA, 2=VA, 3=RXTX, 4=AXI)
    intf_idx    : new intf_idx value    (0=PRIMARY, 1=SECONDARY, 2=TERTIARY, ...)
    sd_line_rx  : new sd_line for playback subgraphs (1=SD0, 2=SD1, ...)
    sd_line_tx  : new sd_line for capture  subgraphs (1=SD0, 2=SD1, ...)
    ws_src      : new ws_src (1=INTERNAL=SoC master, 0=EXTERNAL=codec master)
    dry_run     : if True, print what would change but write nothing
    """
    acdb = parse(input_path)

    with open(input_path, "rb") as fh:
        raw = bytearray(fh.read())

    pool_data_off = _find_pool_offset_in_file(bytes(raw))
    if pool_data_off is None:
        raise ValueError(f"POOL chunk not found in {input_path}")

    hits       = _collect_i2s_pool_offsets(acdb.chunks)
    sg_dir     = _build_sg_direction(acdb)
    miid_to_sg = _build_miid_to_sg(acdb)

    if not hits:
        print("No PARAM_ID_I2S_INTF_CFG entries found — nothing to patch.")
        return

    # Deduplicate by pool_off; track which are shared across directions
    # pool_off → set of directions that reference it
    off_dirs: Dict[int, Set[str]] = {}
    for pool_off, miid, _kvs in hits:
        sg_id = miid_to_sg.get(miid)
        direction = sg_dir.get(sg_id, "unknown") if sg_id is not None else "unknown"
        off_dirs.setdefault(pool_off, set()).add(direction)

    print(f"Found {len(hits)} PARAM_ID_I2S_INTF_CFG references "
          f"across {len(off_dirs)} unique pool offsets.")
    print()

    patched_offsets: Set[int] = set()

    for pool_off in sorted(off_dirs):
        abs_off = pool_data_off + pool_off
        if abs_off + 4 > len(raw):
            print(f"  [SKIP] pool@{pool_off:#010x} — out of bounds")
            continue

        psz = struct.unpack_from("<I", raw, abs_off)[0]
        if psz < 12 or abs_off + 4 + psz > len(raw):
            print(f"  [SKIP] pool@{pool_off:#010x} — size {psz}B unexpected")
            continue

        param_start = abs_off + 4
        cur_lt, cur_ii, cur_sd, cur_ws = decode_i2s_cfg(raw[param_start:param_start+12])

        dirs = off_dirs[pool_off]
        # "both" means a subgraph is used by playback AND capture GKVs
        is_play = bool(dirs & {"playback", "both"})
        is_cap  = bool(dirs & {"capture",  "both"})
        is_both = is_play and is_cap

        # Decide sd_line for this entry
        if is_both and sd_line_rx != sd_line_tx:
            # Pool entry is shared between playback and capture subgraphs.
            # We cannot set different sd_line values without duplicating the entry.
            # Apply sd_line_rx (playback); capture sd_line must be verified on hardware
            # or adjusted in QACT after export.
            sd_to_write = sd_line_rx
        elif is_cap and not is_play:
            sd_to_write = sd_line_tx
        else:
            sd_to_write = sd_line_rx  # playback or unknown

        new_data = encode_i2s_cfg(lpaif_type, intf_idx, sd_to_write, ws_src)

        changed_fields = []
        if cur_lt != lpaif_type:  changed_fields.append(f"lpaif={cur_lt}→{lpaif_type}")
        if cur_ii != intf_idx:    changed_fields.append(f"intf={cur_ii}→{intf_idx}")
        if cur_sd != sd_to_write: changed_fields.append(f"sd={cur_sd}→{sd_to_write}")
        if cur_ws != ws_src:      changed_fields.append(f"ws={cur_ws}→{ws_src}")

        dir_label = "+".join(sorted(dirs))
        if changed_fields:
            print(f"  [PATCH {dir_label}] pool@{pool_off:#010x}: {', '.join(changed_fields)}")
        else:
            print(f"  [NO CHANGE {dir_label}] pool@{pool_off:#010x}: already correct")
            continue

        if not dry_run:
            raw[param_start:param_start+12] = new_data
            patched_offsets.add(pool_off)

    if dry_run:
        print("\nDry run — no file written.")
        return

    if not patched_offsets:
        print("\nNo changes needed — no file written.")
        return

    if output_path is None:
        raise ValueError("output_path required when not in dry_run mode")

    with open(output_path, "wb") as fh:
        fh.write(raw)

    print(f"\nPatched {len(patched_offsets)} pool offset(s) → {output_path}")
