from typing import Dict, Optional

from aiodogstatsd import typedefs

__all__ = ("build", "build_tags")


def _build_escape_table(chars: str) -> Dict[int, str]:
    # Control characters are never allowed: agents split datagrams on newlines, so an
    # unescaped newline ends the current metric and starts a new one.
    controls = (*range(0x00, 0x20), *range(0x7F, 0xA0))
    return dict.fromkeys((*controls, *map(ord, chars)), "_")


# Characters which have a special meaning in the protocol, depending on the position.
# Everything else is sent as is, e.g. `/hello/{name}` is a valid tag value.
_NAME_ESCAPE_TABLE = _build_escape_table(":|")
_VALUE_ESCAPE_TABLE = _build_escape_table(":|")
_TAG_KEY_ESCAPE_TABLE = _build_escape_table(":|,#")
_TAG_VALUE_ESCAPE_TABLE = _build_escape_table("|,#")


def build(
    *,
    name: typedefs.MName,
    namespace: Optional[typedefs.MNamespace],
    value: typedefs.MDisplayValue,
    type_: typedefs.MType,
    tags: typedefs.MTags,
    sample_rate: typedefs.MSampleRate,
) -> bytes:
    p_name = f"{namespace}.{name}" if namespace is not None else name
    p_name = p_name.translate(_NAME_ESCAPE_TABLE)
    p_value = f"{value}".translate(_VALUE_ESCAPE_TABLE)
    p_sample_rate = f"|@{sample_rate}" if sample_rate != 1 else ""

    p_tags = build_tags(tags)
    p_tags = f"|#{p_tags}" if p_tags else ""

    return f"{p_name}:{p_value}|{type_.value}{p_sample_rate}{p_tags}".encode("utf-8")


def build_tags(tags: typedefs.MTags) -> str:
    if not tags:
        return ""

    return ",".join(
        f"{k}".translate(_TAG_KEY_ESCAPE_TABLE)
        + ":"
        + f"{v}".translate(_TAG_VALUE_ESCAPE_TABLE)
        for k, v in tags.items()
    )
