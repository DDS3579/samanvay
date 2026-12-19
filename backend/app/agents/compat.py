"""Compatibility shim for the LangGraph import path on locked-down hosts.

LangGraph imports its checkpoint serializer module even when the graph has no
checkpointer. That module imports the optional compiled package ``ormsgpack``.
On this Windows host an Application Control policy blocks the compiled DLL.
When the real module cannot load, a small JSON-backed module with the same
names used by LangGraph's serializer keeps the stateless StateGraph runnable.
Checkpointing is not used by S-22.
"""

from __future__ import annotations

import json
import sys
import types
from typing import Any


def _install_ormsgpack_shim() -> None:
    if "ormsgpack" in sys.modules:
        return
    try:
        import ormsgpack  # noqa: F401

        return
    except Exception:  # noqa: BLE001 - fall back only when the compiled module fails
        pass

    module = types.ModuleType("ormsgpack")
    module.__version__ = "json-shim"

    class MsgpackEncodeError(Exception):
        pass

    class Ext:
        def __init__(self, code: int, data: bytes) -> None:
            self.code = code
            self.data = data

    OPT_NON_STR_KEYS = 1

    def _json_default(obj: Any) -> Any:
        if isinstance(obj, Ext):
            return {"__ext__": [obj.code, obj.data.decode("latin-1")]}
        if isinstance(obj, (set, frozenset, tuple)):
            return list(obj)
        if isinstance(obj, bytes):
            return {"__bytes__": obj.decode("latin-1")}
        if hasattr(obj, "model_dump"):
            return obj.model_dump(mode="json")
        raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")

    def encodeb(obj: Any, default: Any = None, option: Any = None) -> bytes:
        try:
            return json.dumps(
                obj,
                default=default or _json_default,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        except Exception as exc:  # noqa: BLE001
            raise MsgpackEncodeError(str(exc)) from exc

    def unpackb(data: Any, ext_hook: Any = None, option: Any = None) -> Any:
        if isinstance(data, (bytes, bytearray, memoryview)):
            data = bytes(data).decode("utf-8")
        return json.loads(data)

    module.MsgpackEncodeError = MsgpackEncodeError  # type: ignore[attr-defined]
    module.Ext = Ext  # type: ignore[attr-defined]
    module.OPT_NON_STR_KEYS = OPT_NON_STR_KEYS  # type: ignore[attr-defined]
    module.encodeb = encodeb  # type: ignore[attr-defined]
    module.packb = encodeb  # type: ignore[attr-defined]
    module.unpackb = unpackb  # type: ignore[attr-defined]
    module.__all__ = [  # type: ignore[attr-defined]
        "Ext",
        "MsgpackEncodeError",
        "OPT_NON_STR_KEYS",
        "encodeb",
        "packb",
        "unpackb",
    ]
    sys.modules["ormsgpack"] = module


_install_ormsgpack_shim()
