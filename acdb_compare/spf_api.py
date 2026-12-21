"""
SPF API header parser.

Scans audioreach-graphservices/spf/api/**/*.h to extract:
  - PARAM_ID_xxx → hex value mappings
  - Struct field definitions (name, type, byte offset, enum values)

Usage:
  db = SpfApiDb("/path/to/audioreach-graphservices")
  db.decode_param(0x08001019, bytes.fromhex("000000000000000002000100"))
  → {"lpaif_type": "LPAIF(0)", "intf_idx": "I2S_INTF_TYPE_PRIMARY(0)",
     "sd_line_idx": "I2S_SD1(2)", "ws_src": "CONFIG_I2S_WS_SRC_INTERNAL(1)"}
"""

import os
import re
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Type sizes
# ---------------------------------------------------------------------------

_TYPE_SIZE = {
    "uint8_t": 1, "int8_t": 1,
    "uint16_t": 2, "int16_t": 2,
    "uint32_t": 4, "int32_t": 4,
    "uint64_t": 8, "int64_t": 8,
}

_UNPACK_FMT = {1: "B", 2: "<H", 4: "<I", 8: "<Q"}
_UNPACK_SIGNED = {1: "b", 2: "<h", 4: "<i", 8: "<q"}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FieldDef:
    name: str
    ctype: str
    byte_offset: int
    byte_size: int
    enum_values: Dict[int, str] = field(default_factory=dict)  # value → name
    description: str = ""


@dataclass
class ParamDef:
    param_id: int
    name: str                    # e.g. "PARAM_ID_I2S_INTF_CFG"
    source_file: str
    fields: List[FieldDef] = field(default_factory=list)
    struct_size: int = 0         # sum of field sizes


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

_RE_DEFINE  = re.compile(r"#define\s+(PARAM_ID_\w+)\s+(0x[0-9A-Fa-f]+|[0-9]+)\b")
_RE_FIELD   = re.compile(r"^\s*(u?int(?:8|16|32|64)_t)\s+(\w+)\s*;")
_RE_RANGE   = re.compile(r'"([^"]+)"\s*=\s*(-?\d+)')
_RE_STRUCT_START = re.compile(r"\bstruct\s+\w+\s*\{?\s*$")
_RE_STRUCT_END   = re.compile(r"^\s*\}")


def _parse_range_list(block: str) -> Dict[int, str]:
    """Extract {value: name} from @h2xmle_rangeList {"NAME"=value; ...}"""
    result: Dict[int, str] = {}
    for name, val in _RE_RANGE.findall(block):
        try:
            result[int(val)] = name
        except ValueError:
            pass
    return result


def _parse_file(path: str) -> List[ParamDef]:
    """Parse one header file → list of ParamDef."""
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return []

    lines = text.splitlines()
    results: List[ParamDef] = []

    # Find all PARAM_ID defines in this file
    param_defs: List[Tuple[int, str, int]] = []  # (param_id, name, line_idx)
    for i, line in enumerate(lines):
        m = _RE_DEFINE.search(line)
        if m:
            name = m.group(1)
            try:
                val = int(m.group(2), 0)
            except ValueError:
                continue
            param_defs.append((val, name, i))

    if not param_defs:
        return []

    # For each param define, look ahead for a struct definition
    for param_id, pname, def_line in param_defs:
        pdef = ParamDef(param_id=param_id, name=pname, source_file=os.path.basename(path))

        # Scan forward (up to 60 lines) for a struct
        in_struct = False
        fields: List[FieldDef] = []
        byte_off = 0
        comment_buf = ""
        range_buf = ""

        for j in range(def_line + 1, min(def_line + 80, len(lines))):
            line = lines[j]

            # Accumulate comment content for rangeList / description
            comment_buf += line + "\n"
            if "@h2xmle_rangeList" in line:
                range_buf = ""
            if range_buf is not None:
                range_buf += line + "\n"

            if not in_struct:
                # Detect struct start: either "struct foo_t {" on one line,
                # or "struct foo_t" then "{" on the next line
                if re.search(r"\bstruct\s+\w+\s*\{", line):
                    in_struct = True
                    comment_buf = ""
                    range_buf = ""
                elif re.search(r"\bstruct\s+\w+\s*$", line.split("//")[0].strip()):
                    # struct name on its own line — look ahead for opening brace
                    # peek at the very next non-comment line
                    for peek in range(j + 1, min(j + 4, len(lines))):
                        pl = lines[peek].strip()
                        if pl.startswith("{"):
                            in_struct = True
                            break
                        if pl and not pl.startswith("*") and not pl.startswith("/"):
                            break
                    if in_struct:
                        comment_buf = ""
                        range_buf = ""
                continue

            # Inside struct
            if _RE_STRUCT_END.match(line) and not _RE_FIELD.match(line):
                # End of struct
                break

            fm = _RE_FIELD.match(line)
            if fm:
                ctype, fname = fm.group(1), fm.group(2)
                sz = _TYPE_SIZE.get(ctype, 4)

                # Look ahead for rangeList in comments
                enums: Dict[int, str] = {}
                # scan next 20 lines for @h2xmle_rangeList
                rl_buf = ""
                in_range = False
                for k in range(j + 1, min(j + 25, len(lines))):
                    ln = lines[k]
                    if "@h2xmle_rangeList" in ln:
                        in_range = True
                    if in_range:
                        rl_buf += ln + "\n"
                        if "}" in ln:
                            break
                if in_range:
                    enums = _parse_range_list(rl_buf)

                fields.append(FieldDef(
                    name=fname, ctype=ctype,
                    byte_offset=byte_off, byte_size=sz,
                    enum_values=enums,
                ))
                byte_off += sz
                comment_buf = ""
                range_buf = ""

        if fields:
            pdef.fields = fields
            pdef.struct_size = byte_off
            results.append(pdef)

    return results


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

class SpfApiDb:
    """Loaded set of PARAM_ID definitions from SPF headers."""

    def __init__(self, graphservices_root: str = ""):
        self._params: Dict[int, ParamDef] = {}
        if graphservices_root:
            self.load(graphservices_root)

    def load(self, root: str) -> int:
        """Scan all .h files under root/spf/api/. Returns count of params loaded."""
        api_dir = os.path.join(root, "spf", "api")
        if not os.path.isdir(api_dir):
            api_dir = root
        count = 0
        for dirpath, _, fnames in os.walk(api_dir):
            for fname in fnames:
                if not fname.endswith(".h"):
                    continue
                for pdef in _parse_file(os.path.join(dirpath, fname)):
                    if pdef.param_id not in self._params:
                        self._params[pdef.param_id] = pdef
                        count += 1
        return count

    # ------------------------------------------------------------------
    # JSON knowledge-base serialisation
    # ------------------------------------------------------------------

    def save_kb(self, path: str) -> int:
        """Serialise all loaded params to a JSON knowledge-base file."""
        import json
        data = []
        for pid, p in sorted(self._params.items()):
            entry = {
                "param_id": pid,
                "name": p.name,
                "source_file": p.source_file,
                "struct_size": p.struct_size,
                "fields": [
                    {
                        "name": f.name,
                        "ctype": f.ctype,
                        "byte_offset": f.byte_offset,
                        "byte_size": f.byte_size,
                        "enum_values": {str(v): n for v, n in f.enum_values.items()},
                        "description": f.description,
                    }
                    for f in p.fields
                ],
            }
            data.append(entry)
        with open(path, "w") as fh:
            json.dump(data, fh, indent=2)
        return len(data)

    def load_kb(self, path: str) -> int:
        """Load params from a JSON knowledge-base file."""
        import json
        try:
            with open(path) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return 0
        count = 0
        for entry in data:
            pid = entry["param_id"]
            if pid in self._params:
                continue
            fields = [
                FieldDef(
                    name=f["name"],
                    ctype=f["ctype"],
                    byte_offset=f["byte_offset"],
                    byte_size=f["byte_size"],
                    enum_values={int(v): n for v, n in f["enum_values"].items()},
                    description=f.get("description", ""),
                )
                for f in entry.get("fields", [])
            ]
            self._params[pid] = ParamDef(
                param_id=pid,
                name=entry["name"],
                source_file=entry.get("source_file", ""),
                fields=fields,
                struct_size=entry.get("struct_size", 0),
            )
            count += 1
        return count

    def lookup(self, param_id: int) -> Optional[ParamDef]:
        return self._params.get(param_id)

    def param_name(self, param_id: int) -> str:
        """Return 'PARAM_ID_XXX' or '0x08XXXXXX' if unknown."""
        p = self._params.get(param_id)
        return p.name if p else f"0x{param_id:08x}"

    def decode_param(self, param_id: int, data: bytes) -> Dict[str, str]:
        """Decode raw param bytes into {field_name: value_string}.
        Returns empty dict if param unknown or data too short."""
        p = self._params.get(param_id)
        if not p or not p.fields:
            return {}
        result: Dict[str, str] = {}
        for f in p.fields:
            if f.byte_offset + f.byte_size > len(data):
                break
            raw = data[f.byte_offset: f.byte_offset + f.byte_size]
            fmt = _UNPACK_FMT.get(f.byte_size, "<I")
            try:
                val = struct.unpack(fmt, raw)[0]
            except struct.error:
                continue
            if val in f.enum_values:
                result[f.name] = f"{f.enum_values[val]}({val})"
            else:
                result[f.name] = f"0x{val:x}"
        return result

    def describe_diff(self, param_id: int, data_a: bytes, data_b: bytes) -> List[str]:
        """Return list of 'field: A_val → B_val' strings for fields that differ."""
        p = self._params.get(param_id)
        if not p or not p.fields:
            return []
        lines = []
        for f in p.fields:
            end = f.byte_offset + f.byte_size
            if end > len(data_a) or end > len(data_b):
                continue
            raw_a = data_a[f.byte_offset:end]
            raw_b = data_b[f.byte_offset:end]
            if raw_a == raw_b:
                continue
            fmt = _UNPACK_FMT.get(f.byte_size, "<I")
            try:
                va = struct.unpack(fmt, raw_a)[0]
                vb = struct.unpack(fmt, raw_b)[0]
            except struct.error:
                continue

            def fmt_val(v):
                return f"{f.enum_values[v]}({v})" if v in f.enum_values else f"0x{v:x}({v})"

            lines.append(f"{f.name}: {fmt_val(va)} → {fmt_val(vb)}")
        return lines


# ---------------------------------------------------------------------------
# Module-level singleton (lazy-loaded)
# ---------------------------------------------------------------------------

_DB: Optional[SpfApiDb] = None
_DB_ROOT: str = ""


def get_db(graphservices_root: str = "") -> SpfApiDb:
    """Return the global SpfApiDb, loading from graphservices_root if not yet loaded."""
    global _DB, _DB_ROOT
    if _DB is None or (graphservices_root and graphservices_root != _DB_ROOT):
        _DB = SpfApiDb(graphservices_root)
        _DB_ROOT = graphservices_root
    return _DB


_KB_FILENAME = "param_kb.json"


def _kb_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), _KB_FILENAME)


def auto_find_db() -> SpfApiDb:
    """Return the global SpfApiDb.

    Load order:
      1. Bundled param_kb.json inside the skill directory  (preferred — no repo needed)
      2. Live scan of audioreach-graphservices headers      (fallback if KB missing)
      3. Empty DB — graceful degradation (hex IDs shown instead of names)
    """
    global _DB
    if _DB is not None:
        return _DB

    _DB = SpfApiDb()
    kb = _kb_path()
    if os.path.isfile(kb):
        n = _DB.load_kb(kb)
        if n > 0:
            _DB_ROOT = kb
            return _DB

    # Fallback: live scan
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "..", "audioreach-graphservices"),
        os.path.join(here, "audioreach-graphservices"),
    ]
    for c in candidates:
        c = os.path.normpath(c)
        if os.path.isdir(os.path.join(c, "spf", "api")):
            _DB.load(c)
            break

    return _DB


def build_kb(graphservices_root: str = "", output_path: str = "") -> int:
    """Scan headers and write a param_kb.json for standalone use.

    If graphservices_root is empty, searches the default candidate locations.
    If output_path is empty, writes to the skill's param_kb.json.
    Returns the number of params saved.
    """
    db = SpfApiDb()
    if not graphservices_root:
        here = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(here, "..", "audioreach-graphservices"),
            os.path.join(here, "audioreach-graphservices"),
        ]
        for c in candidates:
            c = os.path.normpath(c)
            if os.path.isdir(os.path.join(c, "spf", "api")):
                graphservices_root = c
                break
    if not graphservices_root:
        raise FileNotFoundError("audioreach-graphservices repo not found")
    db.load(graphservices_root)
    out = output_path or _kb_path()
    return db.save_kb(out)
