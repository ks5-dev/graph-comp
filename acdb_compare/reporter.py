"""
Human-readable report generation for ACDB comparison results.
"""

import os
from .comparator import ComparisonResult, GkvModuleDiff, ParamDiff, SgPairDiff
from .kvh2xml_defs import kv_name, gkv_signature
from .spf_api import auto_find_db


def _fmt_kvs(kvs) -> str:
    return "  ".join(kv_name(v) for v in kvs)


def _fmt_miid(miid: int) -> str:
    return f"0x{miid:08x}"


def _fmt_pid(pid: int) -> str:
    return f"0x{pid:08x}"


def _fmt_hex_preview(data: bytes, max_bytes: int = 16) -> str:
    preview = data[:max_bytes].hex()
    suffix = "..." if len(data) > max_bytes else ""
    return preview + suffix


def _fmt_tag_kvs(kvs) -> str:
    if kvs is None:
        return ""
    parts = []
    for v in kvs:
        hi = (v >> 24) & 0xFF
        if hi == 0xAE:
            parts.append(f"MEDIAFMTID:0x{v&0xFFFFFF:x}")
        elif v < 0x100:
            parts.append(f"ckv:{v}")
        else:
            parts.append(f"0x{v:08x}")
    return "[" + ", ".join(parts) + "]"


def _print_param_diff(d: ParamDiff, indent: str = "    ") -> None:
    _db = auto_find_db()
    pname = _db.param_name(d.param_id)
    tag_note = f"  tag={_fmt_tag_kvs(d.tag_kvs)}" if d.tag_kvs is not None else ""

    if d.status == "ADDED":
        print(f"{indent}[+ADDED  ] miid={_fmt_miid(d.module_iid)} param={pname}"
              f"{tag_note}  size={d.size_b}B  data={_fmt_hex_preview(d.data_b)}")
    elif d.status == "REMOVED":
        print(f"{indent}[-REMOVED] miid={_fmt_miid(d.module_iid)} param={pname}"
              f"{tag_note}  size={d.size_a}B  data={_fmt_hex_preview(d.data_a)}")
    else:
        size_note = f"  size:{d.size_a}→{d.size_b}B" if d.size_a != d.size_b else f"  {d.size_a}B"
        byte_diffs = d.byte_diffs
        ndiff = len(byte_diffs)
        print(f"{indent}[~CHANGED] miid={_fmt_miid(d.module_iid)} param={pname}"
              f"{tag_note}{size_note}  ({ndiff} byte(s) differ)")
        # Try to show decoded field-level diff first
        field_diffs = _db.describe_diff(d.param_id, d.data_a, d.data_b)
        if field_diffs:
            for fd in field_diffs:
                print(f"{indent}           field: {fd}")
        elif d.size_a <= 128 and d.size_b <= 128:
            # Fall back to hex if struct unknown
            print(f"{indent}         A: {_fmt_hex_preview(d.data_a, 32)}")
            print(f"{indent}         B: {_fmt_hex_preview(d.data_b, 32)}")


def _print_gkv_diff(diff: GkvModuleDiff, verbose: bool = False) -> None:
    print(f"\n  GKV: {diff.gkv_sig}")

    # Subgraph structural changes
    sg_only_a = diff.sg_ids_a - diff.sg_ids_b
    sg_only_b = diff.sg_ids_b - diff.sg_ids_a
    if sg_only_a:
        print(f"    Subgraphs only in A: {[hex(x) for x in sorted(sg_only_a)]}")
    if sg_only_b:
        print(f"    Subgraphs only in B: {[hex(x) for x in sorted(sg_only_b)]}")

    # Module structural changes
    if diff.modules_only_a:
        print(f"    Modules only in A ({len(diff.modules_only_a)}):")
        for mid, miid in diff.modules_only_a:
            print(f"      module_id=0x{mid:08x}  miid={_fmt_miid(miid)}")
    if diff.modules_only_b:
        print(f"    Modules only in B ({len(diff.modules_only_b)}):")
        for mid, miid in diff.modules_only_b:
            print(f"      module_id=0x{mid:08x}  miid={_fmt_miid(miid)}")

    # Parameter-level diff
    total_def_changed = len(diff.param_diffs)
    total_tag_changed = len(diff.tag_param_diffs)
    total_sg_changed  = len(diff.sg_pair_diffs)
    no_param_changes = (total_def_changed == 0 and total_tag_changed == 0
                        and total_sg_changed == 0
                        and not diff.modules_only_a and not diff.modules_only_b
                        and not sg_only_a and not sg_only_b)
    if no_param_changes:
        print(f"    Default params: {diff.params_identical} identical  "
              f"Tag params: {diff.tag_params_identical} identical  "
              f"SG-pair params: {diff.sg_pair_identical} identical  (all match)")
        return

    print(f"    Default params : {total_def_changed} differ, {diff.params_identical} identical")
    print(f"    Tag params     : {total_tag_changed} differ, {diff.tag_params_identical} identical")
    print(f"    SG-pair params : {total_sg_changed} differ, {diff.sg_pair_identical} identical")

    # Default calibration diffs grouped by module
    if diff.param_diffs:
        print(f"    --- Default calibration (CDDE/CDDO) ---")
        by_module: dict = {}
        for d in diff.param_diffs:
            by_module.setdefault(d.module_iid, []).append(d)
        for miid, pdiffs in sorted(by_module.items()):
            print(f"    Module miid={_fmt_miid(miid)}  ({len(pdiffs)} param(s) differ):")
            for d in pdiffs:
                _print_param_diff(d)

    # Tag-based calibration diffs grouped by module
    if diff.tag_param_diffs:
        print(f"    --- Tag calibration (MTLU/MTDE/MTDO) ---")
        by_module2: dict = {}
        for d in diff.tag_param_diffs:
            by_module2.setdefault(d.module_iid, []).append(d)
        for miid, pdiffs in sorted(by_module2.items()):
            print(f"    Module miid={_fmt_miid(miid)}  ({len(pdiffs)} tag param(s) differ):")
            for d in pdiffs:
                _print_param_diff(d)

    # Subgraph-pair calibration diffs
    if diff.sg_pair_diffs:
        print(f"    --- Subgraph-pair calibration (SCLU/SCDO) ---")
        by_pair: dict = {}
        for d in diff.sg_pair_diffs:
            by_pair.setdefault((d.sg_a, d.sg_b), []).append(d)
        for (sg_a, sg_b), sdiffs in sorted(by_pair.items()):
            print(f"    SG pair (0x{sg_a:08x}, 0x{sg_b:08x})  ({len(sdiffs)} param(s) differ):")
            for d in sdiffs:
                size_note = f"  size:{d.size_a}→{d.size_b}B" if d.size_a != d.size_b else f"  {d.size_a}B"
                ndiff = len(d.byte_diffs)
                print(f"      [{d.status:<7}] param_index={d.param_index}{size_note}  ({ndiff} byte(s) differ)")
                if max(d.size_a, d.size_b) <= 128:
                    if d.data_a:
                        print(f"               A: {_fmt_hex_preview(d.data_a, 32)}")
                    if d.data_b:
                        print(f"               B: {_fmt_hex_preview(d.data_b, 32)}")


def print_report(result: ComparisonResult, verbose: bool = False) -> None:
    sep = "=" * 72

    print(sep)
    title = f"ACDB COMPARISON  —  use case: {result.usecase}"
    if result.device_filter:
        title += f"  +  device: {result.device_filter}"
    print(title)
    print(f"  ACDB A: {os.path.basename(result.acdb_a)}")
    print(f"          {result.acdb_a}")
    print(f"  ACDB B: {os.path.basename(result.acdb_b)}")
    print(f"          {result.acdb_b}")
    if result.stream_sg is not None:
        print(f"  Stream : identified by stream subgraph ID = 0x{result.stream_sg:08x}")
    else:
        print(f"  Stream : {kv_name(result.usecase_kv_val)} = 0x{result.usecase_kv_val:08x}")
    if result.device_filter:
        print(f"  Device : {kv_name(result.device_kv_val)} = 0x{result.device_kv_val:08x}")
    print(sep)

    total_a = len(result.only_in_a) + len(result.common_unchanged) + len(result.common_changed)
    total_b = len(result.only_in_b) + len(result.common_unchanged) + len(result.common_changed)
    print(f"\nSUMMARY")
    print(f"  Graphs in ACDB A with this use case : {total_a}")
    print(f"  Graphs in ACDB B with this use case : {total_b}")
    print(f"  Common graphs, identical            : {len(result.common_unchanged)}")
    print(f"  Common graphs, CHANGED              : {len(result.common_changed)}")
    print(f"  Only in ACDB A (missing from B)     : {len(result.only_in_a)}")
    print(f"  Only in ACDB B (missing from A)     : {len(result.only_in_b)}")

    if total_a == 0 and total_b == 0:
        if result.stream_sg is not None:
            print(f"\n  [!] No GKV entries contain stream subgraph 0x{result.stream_sg:08x} in either ACDB.")
            print(f"      Use --dump-gkvs to inspect available graphs.")
        else:
            print(f"\n  [!] No GKV entries found for '{result.usecase}' in either ACDB.")
            if result.device_filter:
                print(f"      Device '{result.device_filter}' may not appear in this stream's GKVs.")
            print(f"      Use --list-usecases or --dump-gkvs to inspect.")
        print(sep)
        return

    # --- Only in A ---
    if result.only_in_a:
        print(f"\n{'─'*72}")
        print(f"GRAPHS ONLY IN ACDB A  ({len(result.only_in_a)}) — MISSING from ACDB B\n")
        for e in result.only_in_a:
            print(f"  GKV: {_fmt_kvs(e.kvs)}")
            print(f"       pool: {e.pool_size}B  hash: {e.data_hash()[:12]}")

    # --- Only in B ---
    if result.only_in_b:
        print(f"\n{'─'*72}")
        print(f"GRAPHS ONLY IN ACDB B  ({len(result.only_in_b)})\n")
        for e in result.only_in_b:
            print(f"  GKV: {_fmt_kvs(e.kvs)}")
            print(f"       pool: {e.pool_size}B  hash: {e.data_hash()[:12]}")

    # --- Changed ---
    if result.common_changed:
        print(f"\n{'─'*72}")
        print(f"GRAPHS PRESENT IN BOTH — CHANGES DETECTED  ({len(result.common_changed)})")
        for diff in result.common_changed:
            _print_gkv_diff(diff, verbose=verbose)

    # --- Unchanged (verbose) ---
    if result.common_unchanged and verbose:
        print(f"\n{'─'*72}")
        print(f"GRAPHS IDENTICAL  ({len(result.common_unchanged)})")
        for diff in result.common_unchanged:
            print(f"  GKV: {diff.gkv_sig}  ({diff.params_identical} params all match)")

    print()
    print(sep)

    # Quick verdict
    if not result.only_in_a and not result.only_in_b and not result.common_changed:
        print("VERDICT: ACDBs are IDENTICAL for this use case.")
    elif result.only_in_a:
        print("VERDICT: ACDB A has graphs MISSING in ACDB B — primary suspect for failure.")
    elif result.only_in_b:
        print("VERDICT: ACDB B has extra graphs not in ACDB A.")
    elif result.common_changed:
        print("VERDICT: Same graph structure, but module calibration DATA differs.")
    print(sep)


def format_report(result: ComparisonResult, verbose: bool = False) -> str:
    import io, sys
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        print_report(result, verbose=verbose)
    finally:
        sys.stdout = old
    return buf.getvalue()
