"""
Key and value name definitions extracted from audioreach-conf/linux/kvh2xml.h.
Used to decode GKV key-value pairs into human-readable names.
"""

# Key family base values (high 24 bits of a KV uint32)
KEY_FAMILIES = {
    0xA1000000: "STREAMRX",
    0xA2000000: "DEVICERX",
    0xA3000000: "DEVICETX",
    0xA4000000: "VOLUME",
    0xA5000000: "SAMPLINGRATE",
    0xA6000000: "BITWIDTH",
    0xA7000000: "PAUSE",
    0xA8000000: "MUTE",
    0xA9000000: "CHANNELS",
    0xAA000000: "ECREF",
    0xAB000000: "INSTANCE",
    0xAC000000: "DEVICEPP_RX",
    0xAD000000: "DEVICEPP_TX",
    0xAE000000: "MEDIAFMTID",
    0xAF000000: "STREAMPP_RX",
    0xB0000000: "STREAMPP_TX",
    0xB1000000: "STREAMTX",
    0xB2000000: "SAMPLINGRATE",
    0xB4000000: "STREAM_SLIMBUS",
    0xBC000000: "STREAM_CONFIG",
    0xD1000000: "PROXY_TX_TYPE",
    0xD3000000: "STREAM",
    0xD4000000: "STREAM_CHANNELS",
    0xD7000000: "DEVICETX_EXT",
    0xE7010000: "PROXY_RX_TYPE",
}

# Full KV values → human-readable names
KV_VALUE_NAMES = {
    # STREAMRX values (key family 0xA1000000)
    0xA1000001: "PCM_DEEP_BUFFER",
    0xA1000003: "PCM_RX_LOOPBACK",
    0xA1000005: "VOIP_RX_PLAYBACK",
    0xA100000A: "COMPRESSED_OFFLOAD_PLAYBACK",
    0xA100000C: "HFP_RX_PLAYBACK",
    0xA100000D: "HFP_TX_PLAYBACK",
    0xA100000E: "PCM_LL_PLAYBACK",
    0xA100000F: "PCM_OFFLOAD_PLAYBACK",
    0xA1000010: "VOICE_CALL_RX",
    0xA1000011: "PCM_ULL_PLAYBACK",
    0xA1000012: "PCM_PROXY_PLAYBACK",
    0xA1000013: "INCALL_MUSIC",
    0xA1000014: "GENERIC_PLAYBACK",
    0xA1000015: "HAPTICS_PLAYBACK",
    0xA1000016: "VOICE_CALL_RX_HPCM_PLAYBACK",
    0xA1000017: "VOICE_CALL_TX_HPCM_PLAYBACK",
    0xA1000018: "SPATIAL_AUDIO_PLAYBACK",
    0xA1000019: "RAW_PLAYBACK",
    0xA100001A: "INCALL_MUSIC_PLUS",
    0xA100001B: "INCALL_MUSIC_COMPRESS_UPLINK",
    0xA100001C: "INCALL_MUSIC_COMPRESS_DOWNLINK",

    # DEVICERX values (key family 0xA2000000)
    0xA2000001: "DEVICERX_DEFAULT",
    0xA2000002: "HEADPHONES",
    0xA2000003: "HEADSET",
    0xA2000004: "HANDSET",
    0xA2000005: "LINEOUT",
    0xA2000006: "ANALOG_LINE",
    0xA2000007: "PROXY_RX",
    0xA2000008: "PROXY_RX_VOICE",
    0xA2000009: "HAPTICS_DEVICE",
    0xA200000A: "BT_SCO_RX",
    0xA200000B: "BT_A2DP",
    0xA200000C: "FM_RX",
    0xA200000D: "HDMI_RX",
    0xA200000E: "SPDIF_RX",
    0xA200000F: "DISPLAY_PORT",
    0xA2000010: "BT_BLE",
    0xA2000011: "USB_HEADSET",
    0xA2000012: "WIRED_HEADSET",
    0xA2000013: "DP_RX",

    # DEVICETX values (key family 0xA3000000)
    0xA3000001: "HANDSETMIC",
    0xA3000002: "HEADSETMIC",
    0xA3000003: "ANALOG_MIC",
    0xA3000004: "DIGITAL_MIC",
    0xA3000005: "PROXY_TX",
    0xA3000006: "FM_TX",
    0xA3000007: "BT_SCO_TX",
    0xA3000008: "PROXY_TX_2",
    0xA3000011: "USB_HEADSET_MIC",
    0xA3000012: "WIRED_HEADSET_MIC",

    # STREAMTX values (key family 0xB1000000)
    0xB1000001: "PCM_RECORD",
    0xB1000002: "PCM_TX_LOOPBACK",
    0xB1000003: "VOICE_UI",
    0xB1000007: "VOICE_CALL_TX",
    0xB1000008: "DEEPBUFFER_RECORD",
    0xB100000A: "PCM_ULL_RECORD",
    0xB100000B: "PCM_PROXY_RECORD",
    0xB100000C: "INCALL_RECORD",
    0xB100000E: "SENSOR_PCM_DATA",
    0xB100000F: "VOICE_CALL_RX_HPCM_RECORD",
    0xB1000010: "VOICE_CALL_TX_HPCM_RECORD",
    0xB1000011: "VOICE_RECOGNITION_RECORD",
    0xB1000012: "COMPRESS_CAPTURE",
    0xB1000009: "VOICE_CALL_TX_HPCM",

    # DEVICEPP_RX values (key family 0xAC000000)
    0xAC000001: "DEVICEPP_RX_DEFAULT",
    0xAC000002: "DEVICEPP_RX_AUDIO_MBDRC",
    0xAC000003: "DEVICEPP_RX_VOIP_MBDRC",
    0xAC000004: "DEVICEPP_RX_HFPSINK",
    0xAC000005: "DEVICEPP_RX_VOICE_DEFAULT",
    0xAC000006: "DEVICEPP_RX_ULTRASOUND",
    0xAC000007: "DEVICEPP_RX_VOICE_RVE",
    0xAC000008: "DEVICEPP_RX_HPCM",
    0xAC00000B: "DEVICEPP_RX_AUDIO_MSPP",
    0xAC00000C: "DEVICEPP_RX_BTSINK",

    # DEVICEPP_TX values (key family 0xAD000000)
    0xAD000001: "DEVICEPP_TX_FLUENCE_FFECNS",
    0xAD000002: "DEVICEPP_TX_AUDIO_FLUENCE_SMECNS",
    0xAD000003: "DEVICEPP_TX_AUDIO_FLUENCE_ENDFIRE",
    0xAD000004: "DEVICEPP_TX_AUDIO_FLUENCE_PRO",
    0xAD000005: "DEVICEPP_TX_VOIP_FLUENCE_PRO",
    0xAD000006: "DEVICEPP_TX_HFP_SINK_FLUENCE_SMECNS",
    0xAD000007: "DEVICEPP_TX_VOIP_FLUENCE_SMECNS",
    0xAD000008: "DEVICEPP_TX_VOICE_FLUENCE_SMECNS",
    0xAD000009: "DEVICEPP_TX_VOICE_FLUENCE_ENDFIRE",
    0xAD00000A: "DEVICEPP_TX_VOICE_FLUENCE_PRO",
    0xAD00000B: "DEVICEPP_TX_FLUENCE_FFNS",
    0xAD00000C: "DEVICEPP_TX_RAW_LPI",
}

# Device name → DEVICERX or DEVICETX KV value
DEVICE_TO_KV = {
    # RX (playback) devices
    "SPEAKER":        0xA2000001,  # alias for DEVICERX_DEFAULT
    "DEVICERX_DEFAULT": 0xA2000001,
    "HEADPHONES":     0xA2000002,
    "HEADSET":        0xA2000003,
    "HANDSET":        0xA2000004,
    "EARPIECE":       0xA2000004,  # alias
    "LINEOUT":        0xA2000005,
    "BT_SCO_RX":      0xA200000A,
    "BT_A2DP":        0xA200000B,
    "HDMI_RX":        0xA200000D,
    "SPDIF_RX":       0xA200000E,
    "DISPLAY_PORT":   0xA200000F,
    "BT_BLE":         0xA2000010,
    "USB_HEADSET":    0xA2000011,
    "DP_RX":          0xA2000013,
    # TX (capture) devices
    "HANDSETMIC":     0xA3000001,
    "HEADSETMIC":     0xA3000002,
    "ANALOG_MIC":     0xA3000003,
    "DIGITAL_MIC":    0xA3000004,
    "BT_SCO_TX":      0xA3000007,
    "USB_HEADSET_MIC": 0xA3000011,
}


def device_kv(name: str) -> int:
    """Return the KV uint32 for a device name, or raise KeyError."""
    upper = name.upper()
    if upper in DEVICE_TO_KV:
        return DEVICE_TO_KV[upper]
    for k, v in DEVICE_TO_KV.items():
        if upper in k or k in upper:
            return v
    raise KeyError(
        f"Unknown device '{name}'. Known: {list(DEVICE_TO_KV.keys())}"
    )


# Usecase name → STREAMRX/STREAMTX value for quick lookup
USECASE_TO_KV = {
    "PCM_LL_PLAYBACK":              0xA100000E,
    "PCM_ULL_PLAYBACK":             0xA1000011,
    "PCM_DEEP_BUFFER":              0xA1000001,
    "COMPRESSED_OFFLOAD_PLAYBACK":  0xA100000A,
    "VOIP_RX_PLAYBACK":             0xA1000005,
    "HFP_RX_PLAYBACK":              0xA100000C,
    "VOICE_CALL_RX":                0xA1000010,
    "GENERIC_PLAYBACK":             0xA1000014,
    "PCM_RECORD":                   0xB1000001,
    "PCM_ULL_RECORD":               0xB100000A,
    "VOICE_UI":                     0xB1000003,
    "VOICE_CALL_TX":                0xB1000007,
    "INCALL_RECORD":                0xB100000C,
    "PCM_RX_LOOPBACK":              0xA1000003,
    "SENSOR_PCM_DATA":              0xB100000E,
}


def kv_name(v: int) -> str:
    """Return human-readable name for a KV uint32 value."""
    if v in KV_VALUE_NAMES:
        return KV_VALUE_NAMES[v]
    hi = v & 0xFF000000
    if hi in KEY_FAMILIES:
        return f"{KEY_FAMILIES[hi]}:0x{v & 0xFFFFFF:x}"
    if v <= 0xFF:
        return f"INSTANCE:{v}"
    return f"0x{v:08x}"


def gkv_signature(kvs: tuple) -> str:
    """Return a canonical string representation of a GKV tuple."""
    return "  ".join(kv_name(v) for v in kvs)


def usecase_kv(name: str) -> int:
    """Return the KV uint32 for a use-case name, or raise KeyError."""
    upper = name.upper()
    if upper in USECASE_TO_KV:
        return USECASE_TO_KV[upper]
    # Also try matching by substring
    for k, v in USECASE_TO_KV.items():
        if upper in k or k in upper:
            return v
    raise KeyError(f"Unknown use case '{name}'. Known: {list(USECASE_TO_KV.keys())}")
