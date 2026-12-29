"""
ACDB parameter patcher.

Patches ACDB calibration parameters by copying values from a reference ACDB
into a target ACDB in-place.  Because only fixed-size params are patched, no
index chunks (MTDO, MTDE, MTLU, GKVL) need to change — file size stays identical.

Three modes
-----------
--sync-params-from REF.acdb [--param PARAM_ID]
    Copy every tag and default calibration param from REF that exists in TARGET
    with the same size, globally across all GKVs.

--sync-gkv-from REF.acdb --usecase X --device Y
    Copy calibration only for the specific GKV matching (usecase, device) in REF.
    Restricts the sync to module IIDs that belong to that GKV's subgraphs.
    Only works when source and target GKVs have the SAME graph structure (same
    subgraph IDs, same module layout). If structures differ, QACT is needed.

--patch-i2s
    Patches PARAM_ID_I2S_INTF_CFG using explicit field values from the m4
    DEVICE_SG_ADD params (--lpaif-type, --intf-idx, --sd-line-rx, --sd-line-tx).
    Applied globally to all I2S GKVs in one pass.

What can and cannot be patched in-place
----------------------------------------
CAN:   Any param that already exists in TARGET with the same byte size as in REF,
       AND the source and target GKVs have matching graph structure.
CANNOT: GKVs with different subgraph IDs or different module lists between source
       and target.  These require QACT (different hardware endpoint modules, e.g.
       I2S vs CodecDMA, have completely different graph structures).

Usage:
    python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --sync-params-from  REF.acdb
    python3 -m acdb_compare  TARGET.acdb  OUT.acdb  --sync-params-from  REF.acdb \\
        --param 0x08001019
    python3 -m acdb_compare  TARGET.acdb  --sync-params-from  REF.acdb  --dry-run
"""

import struct
from typing import Dict, List, Optional, Set, Tuple

from .acdb_parser import AcdbFile, parse, gkv_subgraph_ids
from .spf_api import auto_find_db

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PARAM_ID_I2S_INTF_CFG = 0x08001019   # 12-byte struct: lpaif(u32) intf(u32) sd(u16) ws(u16)

# Stream KV values that identify GKVs as playback (RX)
_PLAYBACK_KVS: Set[int] = {
    0xa100000e,  # PCM_LL_PLAYBACK
    0xa1000001,  # PCM_DEEP_BUFFER
    0xa1000003,  # COMPRESSED_OFFLOAD_PLAYBACK
    0xa100000f,  # PCM_OFFLOAD_PLAYBACK
    0xa1000005,  # VOIP_RX_PLAYBACK
    0xa1000011,  # HFP_RX_PLAYBACK
    0xa1000006,  # PCM_ULL_PLAYBACK
}
# Stream KV values that identify GKVs as capture (TX)
_CAPTURE_KVS: Set[int] = {
    0xb1000001,  # PCM_RECORD
    0xb1000002,  # PCM_ULL_RECORD
    0xb2000001,  # VOICE_CALL_TX
    0xb1000003,  # VOICE_UI
}

# ---------------------------------------------------------------------------
# Low-level: collect tag/default param pool offsets from a parsed ACDB
# ---------------------------------------------------------------------------

# Key: (miid, param_id, ckv_tuple) where ckv_tuple is the MTLU key for tag params
# or the special sentinel () for default params (CDDE/CDDO).
_ParamKey = Tuple[int, int, Tuple]


def _collect_tag_param_offsets(chunks: Dict[str, bytes],
                                param_filter: Optional[int] = None
                                ) -> Dict[_ParamKey, int]:
    """
    Scan MTLU/MTDE/MTDO and return a dict:
        (miid, param_id, ckv_tuple) → pool_byte_offset
    for every tag calibration parameter.

    pool_byte_offset points to the [param_size: u32][data...] record in POOL.
    If param_filter is set, only return entries for that param_id.
    """
    mtlu = chunks.get("MTLU", b"")
    mtde = chunks.get("MTDE", b"")
    mtdo = chunks.get("MTDO", b"")
    if not mtlu or not mtde or not mtdo:
        return {}

    result: Dict[_ParamKey, int] = {}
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

                if param_filter is not None and pid != param_filter:
                    continue

                key: _ParamKey = (miid, pid, kvs)
                result.setdefault(key, pool_off)   # first occurrence wins

    return result


def _collect_default_param_offsets(chunks: Dict[str, bytes],
                                    param_filter: Optional[int] = None
                                    ) -> Dict[_ParamKey, int]:
    """
    Scan CSLU/CDDE/CDDO and return a dict:
        (miid, param_id, ()) → pool_byte_offset
    for every default calibration parameter.
    """
    cdde = chunks.get("CDDE", b"")
    cddo = chunks.get("CDDO", b"")
    cslu = chunks.get("CSLU", b"")
    if not cdde or not cddo:
        return {}

    result: Dict[_ParamKey, int] = {}

    # Build ordered cddo byte offsets from CSLU
    cddo_offsets: List[int] = []
    if cslu and len(cslu) >= 4:
        n_cs = len(cslu) // 4
        vals_cs = struct.unpack_from(f"<{n_cs}I", cslu)
        p = 1
        while p < n_cs:
            sg_id = vals_cs[p]
            if (sg_id >> 24) != 0xB0:
                break
            num_ckv = vals_cs[p + 1]
            p += 2
            for _ in range(num_ckv):
                if p + 1 >= n_cs:
                    break
                cddo_offsets.append(vals_cs[p + 1])
                p += 2

    n_de = len(cdde) // 4
    n_do = len(cddo) // 4
    vals_de = struct.unpack_from(f"<{n_de}I", cdde)
    vals_do = struct.unpack_from(f"<{n_do}I", cddo)

    p_de = 0
    group_idx = 0
    while p_de < n_de:
        cnt = vals_de[p_de]
        if cnt == 0 or cnt > 5000:
            break
        p_de += 1

        cddo_start = (cddo_offsets[group_idx] // 4) if group_idx < len(cddo_offsets) else None

        for i in range(cnt):
            if p_de + 1 >= n_de:
                break
            miid = vals_de[p_de]
            pid  = vals_de[p_de + 1]
            p_de += 2

            if cddo_start is not None:
                do_idx = cddo_start + i
                if do_idx < n_do:
                    pool_off = vals_do[do_idx]
                    if param_filter is None or pid == param_filter:
                        key: _ParamKey = (miid, pid, ())
                        result.setdefault(key, pool_off)

        group_idx += 1

    return result


# ---------------------------------------------------------------------------
# Locate POOL chunk in raw file bytes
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
# Human-readable param name
# ---------------------------------------------------------------------------

def _param_name(param_id: int) -> str:
    try:
        db = auto_find_db()
        name = db.param_name(param_id)
        return name if name else f"0x{param_id:08x}"
    except Exception:
        return f"0x{param_id:08x}"


# ---------------------------------------------------------------------------
# Public API: generic param sync
# ---------------------------------------------------------------------------

def sync_params_from(
    input_path: str,
    output_path: Optional[str],
    source_path: str,
    param_filter: Optional[int] = None,
    dry_run: bool = False,
    include_default: bool = True,
    include_tag: bool = True,
    _miid_filter: Optional[Set[int]] = None,
) -> None:
    """
    Copy parameter values from source_path into input_path and write to output_path.

    For each (miid, param_id, ckv) that exists in both files with matching size,
    the source bytes are written into the target's pool.

    Parameters
    ----------
    param_filter  : if set, only sync this specific param_id (e.g. PARAM_ID_I2S_INTF_CFG)
    include_tag   : sync tag calibration params (MTDE/MTDO)
    include_default: sync default calibration params (CDDE/CDDO)
    """
    target_acdb = parse(input_path)
    source_acdb = parse(source_path)

    with open(input_path, "rb") as fh:
        raw = bytearray(fh.read())

    pool_data_off = _find_pool_offset_in_file(bytes(raw))
    if pool_data_off is None:
        raise ValueError(f"POOL chunk not found in {input_path}")

    source_pool = source_acdb.chunks.get("POOL", b"")

    # Build target lookup: key → target pool offset
    target_tag_offs: Dict[_ParamKey, int] = {}
    target_def_offs: Dict[_ParamKey, int] = {}
    if include_tag:
        target_tag_offs = _collect_tag_param_offsets(target_acdb.chunks, param_filter)
    if include_default:
        target_def_offs = _collect_default_param_offsets(target_acdb.chunks, param_filter)

    # Build source lookup: key → source data
    source_tag_offs: Dict[_ParamKey, int] = {}
    source_def_offs: Dict[_ParamKey, int] = {}
    if include_tag:
        source_tag_offs = _collect_tag_param_offsets(source_acdb.chunks, param_filter)
    if include_default:
        source_def_offs = _collect_default_param_offsets(source_acdb.chunks, param_filter)

    patched = 0
    skipped_missing = 0
    skipped_size = 0
    skipped_same = 0

    def _apply(target_offs: Dict[_ParamKey, int],
               source_offs: Dict[_ParamKey, int],
               cal_type: str) -> None:
        nonlocal patched, skipped_missing, skipped_size, skipped_same

        for key, src_pool_off in source_offs.items():
            miid, pid, ckv = key

            if _miid_filter is not None and miid not in _miid_filter:
                continue

            if key not in target_offs:
                skipped_missing += 1
                continue

            tgt_pool_off = target_offs[key]

            # Read source data
            if src_pool_off + 4 > len(source_pool):
                continue
            src_sz = struct.unpack_from("<I", source_pool, src_pool_off)[0]
            if src_pool_off + 4 + src_sz > len(source_pool):
                continue
            src_data = source_pool[src_pool_off + 4: src_pool_off + 4 + src_sz]

            # Read target data at pool offset
            abs_off = pool_data_off + tgt_pool_off
            if abs_off + 4 > len(raw):
                continue
            tgt_sz = struct.unpack_from("<I", raw, abs_off)[0]
            if tgt_sz != src_sz:
                skipped_size += 1
                continue

            tgt_data = bytes(raw[abs_off + 4: abs_off + 4 + tgt_sz])
            if tgt_data == src_data:
                skipped_same += 1
                continue

            # Decode changed bytes for display
            pname = _param_name(pid)
            ckv_label = f"ckv:{ckv[0]}" if ckv else "default"
            diff_count = sum(1 for a, b in zip(tgt_data, src_data) if a != b)
            print(f"  [{cal_type}] miid=0x{miid:08x}  param={pname}  "
                  f"tag=[{ckv_label}]  {src_sz}B  ({diff_count} byte(s) changed)")

            if not dry_run:
                raw[abs_off + 4: abs_off + 4 + tgt_sz] = src_data
                patched += 1
            else:
                patched += 1   # count for dry-run summary too

    _apply(target_tag_offs, source_tag_offs, "tag")
    _apply(target_def_offs, source_def_offs, "default")

    print()
    print(f"Would patch : {patched}")
    print(f"Skipped (not in target)      : {skipped_missing}")
    print(f"Skipped (size mismatch/stub) : {skipped_size}")
    print(f"Skipped (already identical)  : {skipped_same}")

    if skipped_size > 0:
        print(f"\n  ⚠  {skipped_size} param(s) skipped due to size mismatch.")
        print(f"     These are likely stub graphs in the target that need to be")
        print(f"     rebuilt from scratch in QACT using the source as reference.")

    if dry_run:
        print("\nDry run — no file written.")
        return

    if patched == 0:
        print("\nNo changes needed — no file written.")
        return

    if output_path is None:
        raise ValueError("output_path required when not in dry_run mode")

    with open(output_path, "wb") as fh:
        fh.write(raw)
    print(f"\nPatched {patched} param(s) → {output_path}")


# ---------------------------------------------------------------------------
# GKV-scoped sync: copy calibration for one specific GKV from a reference
# ---------------------------------------------------------------------------

def sync_gkv_from(
    input_path: str,
    output_path: Optional[str],
    source_path: str,
    usecase: str,
    device: Optional[str] = None,
    dry_run: bool = False,
) -> None:
    """
    Copy calibration for a specific GKV from source into target.

    Finds the GKV matching (usecase, device) in source, extracts the module IIDs
    for its subgraphs, and copies calibration only for those modules — leaving
    all other GKVs (and their codec calibration) untouched.

    IMPORTANT: Only works when source and target GKVs have the SAME graph structure
    (same subgraph IDs, same module layout). If the comparison shows "Subgraphs only
    in A/B" or "Modules only in A/B", the structures differ — QACT is required.

    Use /acdb-compare first to confirm structures match before using this command.
    """
    from .kvh2xml_defs import usecase_kv, device_kv

    source_acdb = parse(source_path)

    ukv = usecase_kv(usecase)
    dkv = device_kv(device) if device else None

    source_gkvs = [e for e in source_acdb.gkv_entries if ukv in e.kvs]
    if dkv:
        source_gkvs = [e for e in source_gkvs if dkv in e.kvs]

    if not source_gkvs:
        label = usecase + (f" + {device}" if device else "")
        print(f"GKV not found in source: {label}")
        return

    # Collect subgraph IDs and module IIDs for the GKV
    source_sg_ids: Set[int] = set()
    for gkv in source_gkvs:
        source_sg_ids |= gkv_subgraph_ids(gkv.pool_data)

    source_miids: Set[int] = set()
    for sg_id in source_sg_ids:
        sg = source_acdb.subgraphs.get(sg_id)
        if sg:
            for m in sg.modules:
                source_miids.add(m.module_iid)

    label = usecase + (f" + {device}" if device else "")
    print(f"GKV: {label}")
    print(f"  Subgraphs in source: {len(source_sg_ids)}, unique module IIDs: {len(source_miids)}")
    if not source_miids:
        print("  No modules found — cannot sync.")
        return
    print()

    # Delegate to sync_params_from with miid filter
    sync_params_from(
        input_path=input_path,
        output_path=output_path,
        source_path=source_path,
        param_filter=None,
        dry_run=dry_run,
        _miid_filter=source_miids,
    )


# ---------------------------------------------------------------------------
# Legacy: I2S interface field-value patcher (kept for backwards compatibility)
# ---------------------------------------------------------------------------

def decode_i2s_cfg(data: bytes) -> Tuple[int, int, int, int]:
    lt, ii = struct.unpack_from("<II", data, 0)
    sd, ws = struct.unpack_from("<HH", data, 8)
    return lt, ii, sd, ws


def encode_i2s_cfg(lpaif_type: int, intf_idx: int,
                   sd_line_idx: int, ws_src: int) -> bytes:
    return struct.pack("<IIHH", lpaif_type, intf_idx, sd_line_idx, ws_src)


def _build_sg_direction(acdb: AcdbFile) -> Dict[int, str]:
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


def _build_miid_to_sg(acdb: AcdbFile) -> Dict[int, int]:
    result: Dict[int, int] = {}
    for sg_id, sg in acdb.subgraphs.items():
        for m in sg.modules:
            result.setdefault(m.module_iid, sg_id)
    return result


def patch_i2s_params(
    input_path: str,
    output_path: Optional[str],
    lpaif_type: int,
    intf_idx: int,
    sd_line_rx: int,
    sd_line_tx: int,
    ws_src: int = 1,
    dry_run: bool = False,
) -> None:
    """
    Patch PARAM_ID_I2S_INTF_CFG fields using explicit values (no reference ACDB needed).
    For sourcing values from a reference ACDB, use sync_params_from() instead.
    """
    acdb = parse(input_path)

    with open(input_path, "rb") as fh:
        raw = bytearray(fh.read())

    pool_data_off = _find_pool_offset_in_file(bytes(raw))
    if pool_data_off is None:
        raise ValueError(f"POOL chunk not found in {input_path}")

    hits = _collect_tag_param_offsets(acdb.chunks, PARAM_ID_I2S_INTF_CFG)
    sg_dir = _build_sg_direction(acdb)
    miid_to_sg = _build_miid_to_sg(acdb)

    if not hits:
        print("No PARAM_ID_I2S_INTF_CFG entries found — nothing to patch.")
        return

    # Group by pool offset to deduplicate
    off_dirs: Dict[int, Set[str]] = {}
    for (miid, _pid, _ckv), pool_off in hits.items():
        sg_id = miid_to_sg.get(miid)
        direction = sg_dir.get(sg_id, "unknown") if sg_id is not None else "unknown"
        off_dirs.setdefault(pool_off, set()).add(direction)

    print(f"Found {len(hits)} PARAM_ID_I2S_INTF_CFG references "
          f"across {len(off_dirs)} unique pool offsets.")
    print()

    pool = acdb.chunks.get("POOL", b"")
    patched_offsets: Set[int] = set()

    for pool_off in sorted(off_dirs):
        abs_off = pool_data_off + pool_off
        if abs_off + 4 > len(raw):
            continue
        psz = struct.unpack_from("<I", raw, abs_off)[0]
        if psz < 12 or abs_off + 4 + psz > len(raw):
            continue

        param_start = abs_off + 4
        cur_lt, cur_ii, cur_sd, cur_ws = decode_i2s_cfg(raw[param_start:param_start+12])

        dirs = off_dirs[pool_off]
        is_play = bool(dirs & {"playback", "both"})
        is_cap  = bool(dirs & {"capture",  "both"})
        is_both = is_play and is_cap

        sd_to_write = sd_line_rx if (is_play or is_both) else sd_line_tx

        new_data = encode_i2s_cfg(lpaif_type, intf_idx, sd_to_write, ws_src)

        changed_fields = []
        if cur_lt != lpaif_type:    changed_fields.append(f"lpaif={cur_lt}→{lpaif_type}")
        if cur_ii != intf_idx:      changed_fields.append(f"intf={cur_ii}→{intf_idx}")
        if cur_sd != sd_to_write:   changed_fields.append(f"sd={cur_sd}→{sd_to_write}")
        if cur_ws != ws_src:        changed_fields.append(f"ws={cur_ws}→{ws_src}")

        dir_label = "+".join(sorted(dirs))
        if changed_fields:
            print(f"  [PATCH {dir_label}] pool@{pool_off:#010x}: {', '.join(changed_fields)}")
        else:
            continue

        if not dry_run:
            raw[param_start:param_start+12] = new_data
            patched_offsets.add(pool_off)
        else:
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
