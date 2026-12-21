"""
ACDB comparator CLI.

Usage:
  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK
  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --device HEADPHONES
  python3 -m acdb_compare  ACDB_A  ACDB_B  --usecase PCM_LL_PLAYBACK  --verbose
  python3 -m acdb_compare  ACDB_A  ACDB_B  --list-usecases
  python3 -m acdb_compare  ACDB_A  ACDB_B  --list-devices
  python3 -m acdb_compare  ACDB_A           --dump-gkvs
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
