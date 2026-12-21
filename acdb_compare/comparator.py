"""
ACDB comparator: finds GKV entries matching a use case in two ACDB files
and reports structural and module calibration-data differences.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from .acdb_parser import AcdbFile, GkvEntry, ModuleEntry, gkv_subgraph_ids
from .kvh2xml_defs import kv_name, gkv_signature, usecase_kv, device_kv, KV_VALUE_NAMES


# ---------------------------------------------------------------------------
# GKV matching helpers
# ---------------------------------------------------------------------------

def _entry_matches_usecase(entry: GkvEntry, ucase_kv: int) -> bool:
    return ucase_kv in entry.kvs


def _entry_matches_sg(entry: GkvEntry, sg_id: int) -> bool:
    """Return True if sg_id appears in this GKV's topology blob."""
    return sg_id in gkv_subgraph_ids(entry.pool_data)


def _make_gkv_key(kvs: Tuple[int, ...]) -> str:
    return "|".join(f"{v:08x}" for v in sorted(kvs))


def find_matching_entries(acdb: AcdbFile, ucase_kv: int) -> List[GkvEntry]:
    return [e for e in acdb.gkv_entries if _entry_matches_usecase(e, ucase_kv)]


def find_entries_by_sg(acdb: AcdbFile, sg_id: int) -> List[GkvEntry]:
    """Return all GKV entries whose topology contains the given subgraph ID."""
    return [e for e in acdb.gkv_entries if _entry_matches_sg(e, sg_id)]


# ---------------------------------------------------------------------------
# Module-level parameter comparison
# ---------------------------------------------------------------------------

@dataclass
class ParamDiff:
    """Difference in a single module parameter."""
    module_iid: int
    param_id: int
    status: str            # "ADDED", "REMOVED", "CHANGED"
    size_a: int = 0
    size_b: int = 0
    data_a: bytes = field(default=b"", repr=False)
    data_b: bytes = field(default=b"", repr=False)
    tag_kvs: Optional[Tuple] = None   # set for tag-based params (MTLU key tuple)

    @property
    def byte_diffs(self) -> List[Tuple[int, int, int]]:
        diffs = []
        for i in range(min(len(self.data_a), len(self.data_b))):
            if self.data_a[i] != self.data_b[i]:
                diffs.append((i, self.data_a[i], self.data_b[i]))
        return diffs


@dataclass
class SgPairDiff:
    """Difference in a single subgraph-pair calibration entry."""
    sg_a: int
    sg_b: int
    param_index: int
    status: str            # "ADDED", "REMOVED", "CHANGED"
    size_a: int = 0
    size_b: int = 0
    data_a: bytes = field(default=b"", repr=False)
    data_b: bytes = field(default=b"", repr=False)

    @property
    def byte_diffs(self) -> List[Tuple[int, int, int]]:
        return [(i, self.data_a[i], self.data_b[i])
                for i in range(min(len(self.data_a), len(self.data_b)))
                if self.data_a[i] != self.data_b[i]]


@dataclass
class GkvModuleDiff:
    """Full module-level diff for one GKV."""
    gkv_sig: str
    # modules present in GKV subgraphs (from SGIT + topology)
    modules_a: List[Tuple[int, int]] = field(default_factory=list)  # (mid, miid)
    modules_b: List[Tuple[int, int]] = field(default_factory=list)
    # subgraph IDs
    sg_ids_a: Set[int] = field(default_factory=set)
    sg_ids_b: Set[int] = field(default_factory=set)
    # module structure changes
    modules_only_a: List[Tuple[int, int]] = field(default_factory=list)
    modules_only_b: List[Tuple[int, int]] = field(default_factory=list)
    # default calibration param diffs (CDDE/CDDO path)
    param_diffs: List[ParamDiff] = field(default_factory=list)
    params_identical: int = 0
    # tag-based calibration param diffs (MTLU/MTDE/MTDO path)
    tag_param_diffs: List[ParamDiff] = field(default_factory=list)
    tag_params_identical: int = 0
    # subgraph-pair calibration diffs (SCLU/SCDO path)
    sg_pair_diffs: List["SgPairDiff"] = field(default_factory=list)
    sg_pair_identical: int = 0

    @property
    def has_changes(self) -> bool:
        return bool(self.modules_only_a or self.modules_only_b
                    or self.param_diffs or self.tag_param_diffs or self.sg_pair_diffs
                    or self.sg_ids_a != self.sg_ids_b)


def _get_gkv_module_map(acdb: AcdbFile, entry: GkvEntry
                        ) -> Dict[int, Tuple[int, int]]:
    """Return {module_iid: (module_id, module_iid)} for all modules in this GKV."""
    sg_ids = gkv_subgraph_ids(entry.pool_data)
    result: Dict[int, Tuple[int, int]] = {}
    for sg_id in sg_ids:
        sg = acdb.subgraphs.get(sg_id)
        if sg:
            for mod in sg.modules:
                result[mod.module_iid] = (mod.module_id, mod.module_iid)
    return result


def _diff_modules(sig: str,
                  acdb_a: AcdbFile, entry_a: GkvEntry,
                  acdb_b: AcdbFile, entry_b: GkvEntry) -> GkvModuleDiff:
    """Compare module structure and calibration parameters for two matching GKV entries."""
    diff = GkvModuleDiff(gkv_sig=sig)

    # --- Subgraph topology ---
    diff.sg_ids_a = gkv_subgraph_ids(entry_a.pool_data)
    diff.sg_ids_b = gkv_subgraph_ids(entry_b.pool_data)

    # --- Module lists from SGIT ---
    mmap_a = _get_gkv_module_map(acdb_a, entry_a)
    mmap_b = _get_gkv_module_map(acdb_b, entry_b)
    diff.modules_a = sorted(mmap_a.values())
    diff.modules_b = sorted(mmap_b.values())

    miids_a = set(mmap_a.keys())
    miids_b = set(mmap_b.keys())
    diff.modules_only_a = sorted(mmap_a[m] for m in (miids_a - miids_b))
    diff.modules_only_b = sorted(mmap_b[m] for m in (miids_b - miids_a))

    # --- Default calibration param comparison (CDDE/CDDO) ---
    common_miids = miids_a & miids_b
    for miid in sorted(common_miids):
        params_a = {pid: data for (m, pid), data in acdb_a.module_params.items() if m == miid}
        params_b = {pid: data for (m, pid), data in acdb_b.module_params.items() if m == miid}
        all_pids = set(params_a) | set(params_b)
        for pid in sorted(all_pids):
            da = params_a.get(pid)
            db = params_b.get(pid)
            if da is None:
                diff.param_diffs.append(ParamDiff(
                    module_iid=miid, param_id=pid, status="ADDED",
                    size_b=len(db), data_b=db))
            elif db is None:
                diff.param_diffs.append(ParamDiff(
                    module_iid=miid, param_id=pid, status="REMOVED",
                    size_a=len(da), data_a=da))
            elif da != db:
                diff.param_diffs.append(ParamDiff(
                    module_iid=miid, param_id=pid, status="CHANGED",
                    size_a=len(da), size_b=len(db), data_a=da, data_b=db))
            else:
                diff.params_identical += 1

    # --- Subgraph-pair calibration comparison (SCLU/SCDO) ---
    # filter to (sg_a, sg_b) pairs where BOTH SGs are in this GKV
    sg_union = diff.sg_ids_a | diff.sg_ids_b
    def sg_entries_for_gkv(sg_pair_params, sg_set):
        return {k: v for k, v in sg_pair_params.items()
                if k[0] in sg_set and k[1] in sg_set}

    sp_a = sg_entries_for_gkv(acdb_a.sg_pair_params, diff.sg_ids_a)
    sp_b = sg_entries_for_gkv(acdb_b.sg_pair_params, diff.sg_ids_b)
    all_sp_keys = set(sp_a) | set(sp_b)

    for key in sorted(all_sp_keys):
        sg_a, sg_b, idx = key
        da = sp_a.get(key)
        db = sp_b.get(key)
        if da is None:
            diff.sg_pair_diffs.append(SgPairDiff(
                sg_a=sg_a, sg_b=sg_b, param_index=idx, status="ADDED",
                size_b=len(db), data_b=db))
        elif db is None:
            diff.sg_pair_diffs.append(SgPairDiff(
                sg_a=sg_a, sg_b=sg_b, param_index=idx, status="REMOVED",
                size_a=len(da), data_a=da))
        elif da != db:
            diff.sg_pair_diffs.append(SgPairDiff(
                sg_a=sg_a, sg_b=sg_b, param_index=idx, status="CHANGED",
                size_a=len(da), size_b=len(db), data_a=da, data_b=db))
        else:
            diff.sg_pair_identical += 1

    # --- Tag-based calibration comparison (MTLU/MTDE/MTDO) ---
    # tag_params key: (miid, pid, tag_kvs_tuple)
    # Filter to modules in this GKV
    def tag_entries_for_miids(tag_params, miids):
        return {(miid, pid, kvs): data
                for (miid, pid, kvs), data in tag_params.items()
                if miid in miids}

    tp_a = tag_entries_for_miids(acdb_a.tag_params, common_miids)
    tp_b = tag_entries_for_miids(acdb_b.tag_params, common_miids)
    all_tag_keys = set(tp_a) | set(tp_b)

    for key in sorted(all_tag_keys):
        miid, pid, kvs = key
        da = tp_a.get(key)
        db = tp_b.get(key)
        if da is None:
            diff.tag_param_diffs.append(ParamDiff(
                module_iid=miid, param_id=pid, status="ADDED",
                size_b=len(db), data_b=db, tag_kvs=kvs))
        elif db is None:
            diff.tag_param_diffs.append(ParamDiff(
                module_iid=miid, param_id=pid, status="REMOVED",
                size_a=len(da), data_a=da, tag_kvs=kvs))
        elif da != db:
            diff.tag_param_diffs.append(ParamDiff(
                module_iid=miid, param_id=pid, status="CHANGED",
                size_a=len(da), size_b=len(db), data_a=da, data_b=db, tag_kvs=kvs))
        else:
            diff.tag_params_identical += 1

    return diff


# ---------------------------------------------------------------------------
# Pool-data (topology) diff
# ---------------------------------------------------------------------------

@dataclass
class TopologyDiff:
    gkv_sig: str
    size_a: int
    size_b: int
    identical: bool
    sg_ids_a: Set[int] = field(default_factory=set)
    sg_ids_b: Set[int] = field(default_factory=set)

    @property
    def sg_changed(self) -> bool:
        return self.sg_ids_a != self.sg_ids_b


# ---------------------------------------------------------------------------
# Full comparison result
# ---------------------------------------------------------------------------

@dataclass
class ComparisonResult:
    usecase: str            # stream name or "SG:0xb0000024" when matched by subgraph
    usecase_kv_val: int     # stream KV, or 0 when matched by subgraph
    acdb_a: str
    acdb_b: str
    device_filter: Optional[str] = None
    device_kv_val: Optional[int] = None
    stream_sg: Optional[int] = None          # stream subgraph ID when --stream-sg was used

    only_in_a: List[GkvEntry] = field(default_factory=list)
    only_in_b: List[GkvEntry] = field(default_factory=list)
    common_unchanged: List[GkvModuleDiff] = field(default_factory=list)
    common_changed: List[GkvModuleDiff] = field(default_factory=list)


def compare(acdb_a: AcdbFile, acdb_b: AcdbFile, usecase: str,
            device: Optional[str] = None,
            sg_id: Optional[int] = None) -> ComparisonResult:
    dev_kv: Optional[int] = None
    if device:
        dev_kv = device_kv(device)

    # --- Determine match strategy ---
    if sg_id is not None:
        # Match by stream subgraph ID in topology (alternative to stream KV)
        ucase_kv_val = 0
        ucase_label = f"stream-sg:0x{sg_id:08x}"
        raw_a = find_entries_by_sg(acdb_a, sg_id)
        raw_b = find_entries_by_sg(acdb_b, sg_id)
    else:
        ucase_kv_val = usecase_kv(usecase)
        ucase_label = usecase
        raw_a = find_matching_entries(acdb_a, ucase_kv_val)
        raw_b = find_matching_entries(acdb_b, ucase_kv_val)

    result = ComparisonResult(
        usecase=ucase_label, usecase_kv_val=ucase_kv_val,
        acdb_a=acdb_a.path, acdb_b=acdb_b.path,
        device_filter=device.upper() if device else None,
        device_kv_val=dev_kv,
        stream_sg=sg_id,
    )

    matches_a = {_make_gkv_key(e.kvs): e for e in raw_a
                 if dev_kv is None or dev_kv in e.kvs}
    matches_b = {_make_gkv_key(e.kvs): e for e in raw_b
                 if dev_kv is None or dev_kv in e.kvs}

    for k in sorted(set(matches_a) - set(matches_b)):
        result.only_in_a.append(matches_a[k])
    for k in sorted(set(matches_b) - set(matches_a)):
        result.only_in_b.append(matches_b[k])

    for k in sorted(set(matches_a) & set(matches_b)):
        ea, eb = matches_a[k], matches_b[k]
        sig = gkv_signature(ea.kvs)
        mod_diff = _diff_modules(sig, acdb_a, ea, acdb_b, eb)
        if mod_diff.has_changes:
            result.common_changed.append(mod_diff)
        else:
            result.common_unchanged.append(mod_diff)

    return result
