"""
ACDB binary file parser.

ACDB file format:
  - 4-byte magic: "ACDB"
  - 4-byte reserved
  - 4-byte file size
  - Chunks: [4-byte tag][4-byte size][data...]

GKVL chunk (Graph Key Vector Lookup) stores GKV entries in GROUPS:
  Group format: [num_kvs: u32][num_entries: u32]
                [(kv[num_kvs]: u32[], pool_start: u32, pool_end: u32) × num_entries]

  - kv[] are either a full combined key+value (e.g. 0xA100000E = PCM_LL_PLAYBACK)
    or a bare INSTANCE value (1–16).
  - pool_start/pool_end are byte offsets into POOL chunk data.
  - The POOL blob for a GKV contains the graph TOPOLOGY: subgraph connection
    table + per-subgraph module routing lists.  It does NOT contain calibration
    parameter values; those are in CDDE/CDDO.

SGIT chunk (SubGraph Info Table):
  One entry per subgraph:
    [sg_id: u32][field1: u32][data_size: u32]
    [num_conn: u32][num_modules: u32][(module_id: u32, module_iid: u32)×num_modules]

CDDE chunk (Calibration Data Default Entry):
  Groups: [num_params: u32][(module_iid: u32, param_id: u32)×num_params] × N

CDDO chunk (Calibration Data Default Objects — pool offsets):
  Parallel to CDDE: [num_params: u32][pool_offset×num_params] × N

MTDE chunk (Module Tag Data Entry):
  Groups: [num_params: u32][(module_iid: u32, param_id: u32)×num_params] × N

MTDO chunk (Module Tag Data Objects — pool offsets):
  Parallel to MTDE: [num_params: u32][pool_offset×num_params] × N

MTLU chunk (Module Tag LookUp):
  Same group format as GKVL: [num_kvs: u32][num_entries: u32]
    [(kv[num_kvs]: u32[], mtde_byte_off: u32, mtdo_byte_off: u32) × num_entries]
  kv[] here are tag-related key values (e.g. 0xAE000001 = MEDIAFMTID:1, small
  integers for CKV variants).  mtde_byte_off / mtdo_byte_off are byte offsets
  into the MTDE / MTDO chunks at which the matching group starts.
  Each pool_offset points into POOL at a param record: [param_size: u32][data: u8[]]

GKV topology layout (the pool blob for a GKVL entry):
  [topo_size: u32][num_sg_conns: u32]
  [(sg_a: u32, sg_b: u32) × num_sg_conns]   ← subgraph connection pairs
  ... more routing data ...
  [sg_id: u32][block_size: u32][routing_data...]  × (subgraphs in graph)
"""

import struct
import hashlib
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Set, Tuple


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class GkvEntry:
    """One specific GKV (Graph Key Vector) with its topology pool blob."""
    kvs: Tuple[int, ...]
    pool_start: int
    pool_end: int
    pool_data: bytes = field(default=b"", repr=False)

    @property
    def pool_size(self) -> int:
        return self.pool_end - self.pool_start

    def data_hash(self) -> str:
        return hashlib.md5(self.pool_data).hexdigest()


@dataclass
class ModuleEntry:
    """A module instance within a subgraph."""
    module_id: int    # module type ID (e.g. 0x0700101A)
    module_iid: int   # module instance ID (e.g. 0x00004001)


@dataclass
class SubgraphInfo:
    """Subgraph from the SGIT chunk."""
    sgid: int
    modules: List[ModuleEntry] = field(default_factory=list)


@dataclass
class ModuleParam:
    """One calibration parameter for a specific module instance."""
    module_iid: int
    param_id: int
    param_data: bytes

    def data_hash(self) -> str:
        return hashlib.md5(self.param_data).hexdigest()


@dataclass
class AcdbFile:
    """Parsed ACDB file."""
    path: str
    chunks: Dict[str, bytes] = field(default_factory=dict)
    gkv_entries: List[GkvEntry] = field(default_factory=list)
    # sg_id → SubgraphInfo (all subgraphs in the file)
    subgraphs: Dict[int, SubgraphInfo] = field(default_factory=dict)
    # (module_iid, param_id) → param_data  (default calibration via CDDE/CDDO)
    module_params: Dict[Tuple[int, int], bytes] = field(default_factory=dict)
    # (module_iid, param_id, tag_key_tuple) → param_data  (tag calibration via MTDE/MTDO)
    # tag_key_tuple is a tuple of the MTLU key values for this entry (e.g. (0xAE000001,))
    tag_params: Dict[Tuple, bytes] = field(default_factory=dict)
    # (sg_a, sg_b, param_index) → param_data  (subgraph-pair calibration via SCLU/SCDO)
    sg_pair_params: Dict[Tuple[int, int, int], bytes] = field(default_factory=dict)
    file_size: int = 0

    def pool_data(self) -> bytes:
        return self.chunks.get("POOL", b"")

    def chunk_names(self) -> List[str]:
        return sorted(self.chunks.keys())


# ---------------------------------------------------------------------------
# Chunk reader
# ---------------------------------------------------------------------------

def _read_chunks(data: bytes) -> Dict[str, bytes]:
    if data[:4] != b"ACDB":
        raise ValueError("Not a valid ACDB file (missing ACDB magic)")
    chunks: Dict[str, bytes] = {}
    pos = 12
    while pos + 8 <= len(data):
        tag = data[pos:pos+4].decode("ascii", errors="replace")
        size = struct.unpack_from("<I", data, pos + 4)[0]
        end = pos + 8 + size
        if end > len(data):
            break
        chunks[tag] = data[pos + 8:end]
        pos = end
    return chunks


# ---------------------------------------------------------------------------
# GKVL parser
# ---------------------------------------------------------------------------

def _parse_gkvl(raw: bytes, pool_size: int) -> List[GkvEntry]:
    """Parse all GKV entries.  Group format: [num_kvs][num_entries][...]"""
    n = len(raw) // 4
    vals = struct.unpack_from(f"<{n}I", raw)
    p = 0
    entries: List[GkvEntry] = []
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
            ps, pe = vals[p + num_kvs], vals[p + num_kvs + 1]
            p += stride
            if ps <= pe <= pool_size:
                entries.append(GkvEntry(kvs=kvs, pool_start=ps, pool_end=pe))
    return entries


# ---------------------------------------------------------------------------
# SGIT parser
# ---------------------------------------------------------------------------

def _parse_sgit(raw: bytes) -> Dict[int, SubgraphInfo]:
    """Parse SubGraph Info Table.
    Entry: [sg_id][field1][data_size][num_conn][num_modules][(mid,miid)×N]
    """
    if len(raw) < 4:
        return {}
    num = struct.unpack_from("<I", raw, 0)[0]
    p = 4
    result: Dict[int, SubgraphInfo] = {}
    for _ in range(num):
        if p + 12 > len(raw):
            break
        sg_id = struct.unpack_from("<I", raw, p)[0]
        # field1 at p+4 (unused)
        data_size = struct.unpack_from("<I", raw, p + 8)[0]
        data_start = p + 12
        data_end = min(data_start + data_size, len(raw))
        # Within data: [num_conn][num_modules][(mid, miid)×num_modules]
        modules: List[ModuleEntry] = []
        if data_end - data_start >= 8:
            # num_conn = struct.unpack_from("<I", raw, data_start)[0]  (unused)
            num_mods = struct.unpack_from("<I", raw, data_start + 4)[0]
            mp = data_start + 8
            for _ in range(num_mods):
                if mp + 8 > data_end:
                    break
                mid = struct.unpack_from("<I", raw, mp)[0]
                miid = struct.unpack_from("<I", raw, mp + 4)[0]
                modules.append(ModuleEntry(module_id=mid, module_iid=miid))
                mp += 8
        result[sg_id] = SubgraphInfo(sgid=sg_id, modules=modules)
        p = data_start + data_size
    return result


# ---------------------------------------------------------------------------
# CDDE / CDDO parser  (module calibration parameters)
# ---------------------------------------------------------------------------

def _parse_module_params(cdde: bytes, cddo: bytes, cslu: bytes, pool: bytes
                         ) -> Dict[Tuple[int, int], bytes]:
    """Build a dict: (module_iid, param_id) → param_data.

    CDDE: groups of [count][(miid, pid)×count]
    CDDO: flat array of pool_offsets (NO count headers).
    CSLU: maps (SG, CKV) pairs sequentially to CDDE groups and CDDO byte offsets.
      Format: [num_sgs][(sg_id, num_ckv, (ckv_key, cddo_byte_off)×num_ckv)×num_sgs]

    Each CSLU (SG, CKV) pair maps to a CDDE group at the same sequential index.
    cddo_byte_off is the byte offset into the flat CDDO array for that group's pool offsets.
    Pool at pool_offset: [param_size: u32][data: u8[param_size]]
    """
    result: Dict[Tuple[int, int], bytes] = {}

    n_de = len(cdde) // 4
    n_do = len(cddo) // 4
    if n_de == 0 or n_do == 0:
        return result

    vals_de = struct.unpack_from(f"<{n_de}I", cdde)
    vals_do = struct.unpack_from(f"<{n_do}I", cddo)  # flat array of pool offsets

    # Build ordered list of cddo_byte_offs from CSLU (one per CDDE group, in order)
    cddo_offsets: List[int] = []
    if cslu and len(cslu) >= 4:
        n_cs = len(cslu) // 4
        vals_cs = struct.unpack_from(f"<{n_cs}I", cslu)
        p = 1  # skip num_sgs header
        while p < n_cs:
            sg_id = vals_cs[p]
            if (sg_id >> 24) != 0xB0:
                break
            num_ckv = vals_cs[p + 1]
            p += 2
            for _ in range(num_ckv):
                if p + 1 >= n_cs:
                    break
                # _ckv_key = vals_cs[p]  (unused for param lookup)
                cddo_offsets.append(vals_cs[p + 1])
                p += 2

    # Walk CDDE groups sequentially, using cddo_offsets[group_idx] for each
    p_de = 0
    group_idx = 0
    while p_de < n_de:
        cnt = vals_de[p_de]
        if cnt == 0 or cnt > 5000:
            break
        p_de += 1

        # Get the CDDO byte offset for this group
        if group_idx < len(cddo_offsets):
            cddo_start = cddo_offsets[group_idx] // 4  # convert byte offset → uint32 index
        else:
            # Fallback: sequential (for simpler ACDBs without CSLU)
            cddo_start = p_de - 1  # approximate, will be inaccurate without CSLU
            cddo_start = None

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
                    if pool_off + 4 <= len(pool):
                        psz = struct.unpack_from("<I", pool, pool_off)[0]
                        if pool_off + 4 + psz <= len(pool):
                            pdata = pool[pool_off + 4: pool_off + 4 + psz]
                            if (miid, pid) not in result:
                                result[(miid, pid)] = pdata

        group_idx += 1

    return result


# ---------------------------------------------------------------------------
# SCLU / SCDE / SCDO parser  (subgraph-pair calibration)
# ---------------------------------------------------------------------------

def _parse_sg_pair_params(sclu: bytes, scde: bytes, scdo: bytes, pool: bytes
                           ) -> Dict[Tuple[int, int, int], bytes]:
    """Build a dict: (sg_a, sg_b, param_index) → param_data.

    SCLU: [num_entries][(sg_a, sg_b, scde_off, scdo_off) × num_entries]
    SCDO at scdo_off: [count][pool_offset × count]
    SCDE at scde_off: [count][(miid, pid) × count]   (optional — used only for labelling)
    Pool at pool_offset: [param_size][data]

    Key uses param_index (0-based within the SCDO group) rather than (miid, pid)
    because SCDE may map a fixed set of well-known param IDs to each SG pair and
    the index position is the stable identifier across ACDBs.
    """
    result: Dict[Tuple[int, int, int], bytes] = {}
    if not sclu or not scdo:
        return result

    if len(sclu) < 4:
        return result
    num = struct.unpack_from("<I", sclu, 0)[0]
    if num == 0 or num > 100000:
        return result

    for i in range(num):
        entry_off = 4 + i * 16
        if entry_off + 16 > len(sclu):
            break
        sg_a, sg_b, scde_off, scdo_off = struct.unpack_from("<IIII", sclu, entry_off)

        # Read the SCDO group at scdo_off
        if scdo_off + 4 > len(scdo):
            continue
        count = struct.unpack_from("<I", scdo, scdo_off)[0]
        if count == 0 or count > 5000:
            continue
        if scdo_off + 4 + count * 4 > len(scdo):
            continue

        for j in range(count):
            pool_off = struct.unpack_from("<I", scdo, scdo_off + 4 + j * 4)[0]
            if pool_off + 4 <= len(pool):
                psz = struct.unpack_from("<I", pool, pool_off)[0]
                if pool_off + 4 + psz <= len(pool):
                    pdata = pool[pool_off + 4: pool_off + 4 + psz]
                    key = (sg_a, sg_b, j)
                    if key not in result:
                        result[key] = pdata

    return result


# ---------------------------------------------------------------------------
# MTLU / MTDE / MTDO parser  (tag-based calibration)
# ---------------------------------------------------------------------------

def _parse_tag_params(mtlu: bytes, mtde: bytes, mtdo: bytes, pool: bytes
                      ) -> Dict[Tuple, bytes]:
    """Build a dict: (module_iid, param_id, tag_key_tuple) → param_data.

    MTLU group format (same as GKVL):
      [num_kvs][num_entries][(kv[] mtde_byte_off mtdo_byte_off) × num_entries]

    At mtde_byte_off in MTDE: [num_params][( miid, pid) × num_params]
    At mtdo_byte_off in MTDO: [num_params][pool_offset × num_params]
    Pool at pool_offset: [param_size: u32][data: u8[param_size]]
    """
    result: Dict[Tuple, bytes] = {}
    if not mtlu or not mtde or not mtdo:
        return result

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

            # Read the MTDE group at mtde_off
            if mtde_off + 4 > len(mtde):
                continue
            count = struct.unpack_from("<I", mtde, mtde_off)[0]
            if count == 0 or count > 5000:
                continue
            if mtde_off + 4 + count * 8 > len(mtde):
                continue

            # Read the parallel MTDO group at mtdo_off
            if mtdo_off + 4 > len(mtdo):
                continue
            count_do = struct.unpack_from("<I", mtdo, mtdo_off)[0]
            if count_do != count:
                continue
            if mtdo_off + 4 + count * 4 > len(mtdo):
                continue

            for i in range(count):
                miid = struct.unpack_from("<I", mtde, mtde_off + 4 + i * 8)[0]
                pid  = struct.unpack_from("<I", mtde, mtde_off + 4 + i * 8 + 4)[0]
                pool_off = struct.unpack_from("<I", mtdo, mtdo_off + 4 + i * 4)[0]

                if pool_off + 4 <= len(pool):
                    psz = struct.unpack_from("<I", pool, pool_off)[0]
                    if pool_off + 4 + psz <= len(pool):
                        pdata = pool[pool_off + 4: pool_off + 4 + psz]
                        key = (miid, pid, kvs)
                        if key not in result:
                            result[key] = pdata

    return result


# ---------------------------------------------------------------------------
# GKV topology: extract subgraph IDs
# ---------------------------------------------------------------------------

_SG_HI = 0xB0  # subgraph ID high byte

def gkv_subgraph_ids(pool_data: bytes) -> Set[int]:
    """Extract the set of subgraph IDs referenced by a GKV's topology blob."""
    if len(pool_data) < 8:
        return set()
    topo_size = struct.unpack_from("<I", pool_data, 0)[0]
    n = min(len(pool_data), max(topo_size, len(pool_data))) // 4
    vals = struct.unpack_from(f"<{n}I", pool_data[:n * 4])
    sg_ids: Set[int] = set()
    for v in vals:
        if (v >> 24) == _SG_HI:
            sg_ids.add(v)
    return sg_ids


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def parse(path: str) -> AcdbFile:
    """Parse an ACDB file and return an AcdbFile with all decoded structures."""
    with open(path, "rb") as fh:
        data = fh.read()

    chunks = _read_chunks(data)
    pool   = chunks.get("POOL", b"")

    gkv_entries = _parse_gkvl(chunks.get("GKVL", b""), len(pool))
    for entry in gkv_entries:
        entry.pool_data = pool[entry.pool_start:entry.pool_end]

    subgraphs = _parse_sgit(chunks.get("SGIT", b""))

    module_params = _parse_module_params(
        chunks.get("CDDE", b""),
        chunks.get("CDDO", b""),
        chunks.get("CSLU", b""),
        pool,
    )

    tag_params = _parse_tag_params(
        chunks.get("MTLU", b""),
        chunks.get("MTDE", b""),
        chunks.get("MTDO", b""),
        pool,
    )

    sg_pair_params = _parse_sg_pair_params(
        chunks.get("SCLU", b""),
        chunks.get("SCDE", b""),
        chunks.get("SCDO", b""),
        pool,
    )

    return AcdbFile(
        path=path,
        chunks=chunks,
        gkv_entries=gkv_entries,
        subgraphs=subgraphs,
        module_params=module_params,
        tag_params=tag_params,
        sg_pair_params=sg_pair_params,
        file_size=len(data),
    )
