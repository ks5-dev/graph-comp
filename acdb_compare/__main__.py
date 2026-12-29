"""
ACDB comparator and I2S interface patcher CLI.

Compare mode:
  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK
  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES
  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --verbose
  python3 -m acdb_compare  ACDB_A           --dump-gkvs
  python3 -m acdb_compare  --list-usecases
  python3 -m acdb_compare  --list-devices

Patch mode (modify I2S interface params in-place from a reference ACDB):
  python3 -m acdb_compare  REF.acdb  OUT.acdb  --patch-i2s \
      --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2
  python3 -m acdb_compare  REF.acdb  --patch-i2s --dry-run \
      --lpaif-type 0  --intf-idx 2  --sd-line-rx 1  --sd-line-tx 2

  --lpaif-type : 0=LPAIF  1=LPAIF_WSA  2=LPAIF_VA  3=LPAIF_RXTX  4=LPAIF_AXI
  --intf-idx   : 0=PRIMARY  1=SECONDARY  2=TERTIARY  3=QUATERNARY
  --sd-line-rx : sd_line for playback subgraphs (1=SD0  2=SD1  3=SD2  4=SD3)
  --sd-line-tx : sd_line for capture  subgraphs (1=SD0  2=SD1  3=SD2  4=SD3)
  --ws-src     : 1=INTERNAL (SoC master)  0=EXTERNAL (codec master)  [default: 1]
"""

import argparse
import sys
import os

from typing import Optional
from .acdb_parser import parse
from .comparator import compare
from .reporter import print_report
from .kvh2xml_defs import USECASE_TO_KV, DEVICE_TO_KV, kv_name, gkv_signature, device_kv
from .spf_api import build_kb, _kb_path
from .acdb_patcher import patch_i2s_params, sync_params_from, sync_gkv_from


def _dump_gkvs(path: str) -> None:
    """Print all GKV entries in an ACDB file."""
    acdb = parse(path)
    print(f"ACDB: {path}")
    print(f"  Chunks : {', '.join(acdb.chunk_names())}")
    print(f"  POOL   : {len(acdb.pool_data())} bytes")
    print(f"  GKVs   : {len(acdb.gkv_entries)} entries\n")
    for i, e in enumerate(acdb.gkv_entries):
        print(f"  [{i:3d}] {gkv_signature(e.kvs)}")
        print(f"         pool: [{e.pool_start}..{e.pool_end}] {e.pool_size}B  "
              f"hash:{e.data_hash()[:12]}")


def _list_usecases() -> None:
    print("Known use cases:")
    for name, kv in sorted(USECASE_TO_KV.items()):
        print(f"  {name:<40}  ({kv_name(kv)} = 0x{kv:08x})")


def _list_devices() -> None:
    print("Known device names (--device):")
    seen = set()
    for name, kv in sorted(DEVICE_TO_KV.items()):
        if kv in seen:
            print(f"  {name:<30}  alias for 0x{kv:08x}")
        else:
            print(f"  {name:<30}  0x{kv:08x}")
            seen.add(kv)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="Compare two ACDB files for a specific audio use case",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("acdb_a", nargs="?", help="Path to first ACDB file")
    p.add_argument("acdb_b", nargs="?", help="Path to second ACDB file")
    p.add_argument("--usecase", "-u", default="PCM_LL_PLAYBACK",
                   help="Stream use case name (default: PCM_LL_PLAYBACK). "
                        "Ignored when --stream-sg is used.")
    p.add_argument("--stream-sg", dest="stream_sg", default=None,
                   metavar="SG_ID",
                   help="Identify the stream by its stream subgraph ID instead of "
                        "a use case name. The stream subgraph is the specific SG "
                        "that defines the stream type within the graph (e.g. "
                        "RAW_RECORD uses SG 0xb0000024 rather than a stream KV). "
                        "Accepts hex (0xb0000024) or decimal.")
    p.add_argument("--device", "-d", default=None,
                   help="Optional device filter, e.g. HEADPHONES, SPEAKER, HEADSETMIC")
    p.add_argument("--verbose", "-v", action="store_true",
                   help="Show byte-level diffs and identical entries")
    p.add_argument("--dump-gkvs", action="store_true",
                   help="Dump all GKV entries in ACDB_A and exit")
    p.add_argument("--list-usecases", action="store_true",
                   help="List all known use case names and exit")
    p.add_argument("--list-devices", action="store_true",
                   help="List all known device names and exit")
    p.add_argument("--build-kb", action="store_true",
                   help="Scan audioreach-graphservices headers and write param_kb.json, then exit")
    p.add_argument("--graphservices", default="",
                   metavar="PATH",
                   help="Path to audioreach-graphservices repo (used with --build-kb)")

    # --- sync-gkv-from mode ---
    p.add_argument("--sync-gkv-from", metavar="REF.acdb", default=None,
                   help="Copy calibration for one specific GKV from REF into ACDB_A. "
                        "Only works when source and target have the same graph structure. "
                        "Requires --usecase and optionally --device to identify the GKV.")

    # --- sync-params-from mode ---
    p.add_argument("--sync-params-from", metavar="REF.acdb", default=None,
                   help="Copy every param from REF that exists in ACDB_A with the same size. "
                        "ACDB_A is the target, ACDB_B is the output. "
                        "Use --param to filter to one specific param_id.")
    p.add_argument("--param", type=lambda x: int(x, 0), default=None, metavar="PARAM_ID",
                   help="With --sync-params-from: only sync this param_id (hex or decimal)")

    # --- patch-i2s mode ---
    p.add_argument("--patch-i2s", action="store_true",
                   help="Patch PARAM_ID_I2S_INTF_CFG fields in ACDB_A and write to ACDB_B")
    p.add_argument("--lpaif-type", type=int, default=None, metavar="N",
                   help="New lpaif_type value (0=LPAIF 1=WSA 2=VA 3=RXTX 4=AXI)")
    p.add_argument("--intf-idx", type=int, default=None, metavar="N",
                   help="New intf_idx value (0=PRIMARY 1=SECONDARY 2=TERTIARY 3=QUATERNARY)")
    p.add_argument("--sd-line-rx", type=int, default=None, metavar="N",
                   help="sd_line for playback subgraphs (1=SD0 2=SD1 3=SD2 4=SD3)")
    p.add_argument("--sd-line-tx", type=int, default=None, metavar="N",
                   help="sd_line for capture subgraphs (1=SD0 2=SD1 3=SD2 4=SD3)")
    p.add_argument("--ws-src", type=int, default=1, metavar="N",
                   help="ws_src (1=INTERNAL/SoC-master  0=EXTERNAL/codec-master)  [default: 1]")
    p.add_argument("--dry-run", action="store_true",
                   help="With --patch-i2s: show what would change but write nothing")

    args = p.parse_args(argv)

    if args.list_usecases:
        _list_usecases()
        return 0

    if args.list_devices:
        _list_devices()
        return 0

    if args.build_kb:
        try:
            n = build_kb(graphservices_root=args.graphservices)
            print(f"param_kb.json written to {_kb_path()}  ({n} params)")
            return 0
        except FileNotFoundError as e:
            print(f"Error: {e}", file=sys.stderr)
            print("Pass --graphservices PATH to specify the repo location.", file=sys.stderr)
            return 1

    if not args.acdb_a:
        p.print_help()
        return 1

    if not os.path.isfile(args.acdb_a):
        print(f"Error: '{args.acdb_a}' not found", file=sys.stderr)
        return 1

    if args.dump_gkvs:
        _dump_gkvs(args.acdb_a)
        return 0

    if args.sync_gkv_from:
        if not args.dry_run and not args.acdb_b:
            print("Error: ACDB_B required as output path (or use --dry-run)", file=sys.stderr)
            return 1
        sync_gkv_from(
            input_path  = args.acdb_a,
            output_path = args.acdb_b if not args.dry_run else None,
            source_path = args.sync_gkv_from,
            usecase     = args.usecase,
            device      = args.device,
            dry_run     = args.dry_run,
        )
        return 0

    if args.sync_params_from:
        if not args.dry_run and not args.acdb_b:
            print("Error: ACDB_B required as output path (or use --dry-run)", file=sys.stderr)
            return 1
        sync_params_from(
            input_path  = args.acdb_a,
            output_path = args.acdb_b if not args.dry_run else None,
            source_path = args.sync_params_from,
            param_filter= args.param,
            dry_run     = args.dry_run,
        )
        return 0

    if args.patch_i2s:
        missing = [f for f, v in [("--lpaif-type", args.lpaif_type),
                                   ("--intf-idx",   args.intf_idx),
                                   ("--sd-line-rx", args.sd_line_rx),
                                   ("--sd-line-tx", args.sd_line_tx)] if v is None]
        if missing:
            print(f"Error: --patch-i2s requires: {', '.join(missing)}", file=sys.stderr)
            return 1
        output = args.acdb_b if not args.dry_run else None
        if not args.dry_run and not output:
            print("Error: --patch-i2s requires ACDB_B as output path (or use --dry-run)",
                  file=sys.stderr)
            return 1
        patch_i2s_params(
            input_path  = args.acdb_a,
            output_path = output,
            lpaif_type  = args.lpaif_type,
            intf_idx    = args.intf_idx,
            sd_line_rx  = args.sd_line_rx,
            sd_line_tx  = args.sd_line_tx,
            ws_src      = args.ws_src,
            dry_run     = args.dry_run,
        )
        return 0

    if not args.acdb_b:
        print("Error: ACDB_B required for comparison", file=sys.stderr)
        return 1

    if not os.path.isfile(args.acdb_b):
        print(f"Error: '{args.acdb_b}' not found", file=sys.stderr)
        return 1

    try:
        acdb_a = parse(args.acdb_a)
        acdb_b = parse(args.acdb_b)
    except Exception as exc:
        print(f"Error parsing ACDB: {exc}", file=sys.stderr)
        return 1

    # Parse --stream-sg if provided
    sg_id: Optional[int] = None
    if args.stream_sg:
        try:
            sg_id = int(args.stream_sg, 0)  # accepts 0xb0000024 or decimal
        except ValueError:
            print(f"Error: --stream-sg '{args.stream_sg}' is not a valid integer "
                  f"(use hex like 0xb0000024)",
                  file=sys.stderr)
            return 1

    try:
        result = compare(acdb_a, acdb_b, args.usecase, device=args.device, sg_id=sg_id)
    except KeyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        print("Use --list-usecases / --list-devices to see valid names.", file=sys.stderr)
        return 1

    print_report(result, verbose=args.verbose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
