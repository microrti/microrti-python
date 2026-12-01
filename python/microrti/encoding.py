"""HLA data encoding: attribute and parameter values to and from `bytes`.

Attribute and parameter values are opaque bytes for the RTI; federates agree on their layout through the
data types of the FOM. `FomCodec` implements the encodings of those data types, padding included, and
works by the name of the data type:

    >>> from microrti.encoding import FomCodec, decode, encode
    >>> encode("HLAunicodeString", "hi")
    b'\\x00\\x00\\x00\\x02\\x00h\\x00i'
    >>> decode("HLAinteger32BE", b"\\x00\\x00\\x00\\x2a")
    42

`encode` and `decode` know the data types of the HLA standard MIM. For the data types of a FOM, build a
codec from its modules: `FomCodec(["Chat.xml"]).encode("ChatMessage", {...})`.

How data types map to Python values:

| Data type | Python value |
| --- | --- |
| integer representations (`HLAinteger16BE` ... `HLAunsignedInteger64LE`, `HLAoctetPairBE`) | `int` |
| `HLAfloat32BE/LE`, `HLAfloat64BE/LE` | `float` |
| basic representations a FOM defines | `int` up to 64 bits (`float` if floating point), `bytes` above |
| `HLAoctet`, `HLAbyte` | `int` |
| `HLAASCIIchar`, `HLAunicodeChar` | `str` of one character |
| `HLAboolean` | `bool` |
| other enumerated data types | `Enumerator`; to encode, also a name, a number or an `enum.Enum` member |
| arrays of characters (`HLAASCIIstring`, `HLAunicodeString`) | `str` |
| arrays of bytes (`HLAopaqueData`, `HLAlogicalTime`) | `bytes`; a logical time object to encode |
| the handle arrays of the MIM (`HLAfederateHandle` ...) | `bytes`; a handle object to encode |
| other arrays | `list` |
| fixed records | `dict` by field name, in the order of the data type |
| variant records | `Variant` |
| data types that cannot be resolved | `bytes` |
"""

from __future__ import annotations

from functools import cache
from typing import Any, NamedTuple

from ._native import FomCodec, decode_hla_unicode_string, encode_hla_unicode_string

__all__ = [
    "Enumerator",
    "FomCodec",
    "Variant",
    "decode",
    "decode_hla_unicode_string",
    "encode",
    "encode_hla_unicode_string",
    "standard_codec",
]


class Enumerator(NamedTuple):
    """An enumerator of an enumerated data type, given by name, by number or by both.

    Decoding fills in the number and, when the number is an enumerator of the data type, the name.
    """

    name: str | None
    value: int | None = None


class Variant(NamedTuple):
    """The content of a variant record."""

    discriminant: Enumerator | str | int
    """The discriminant; decoding gives an `Enumerator`."""
    value: Any = None
    """The value of the alternative; `None` when the discriminant carries no data."""
    alternative: str | None = None
    """Name of the alternative the discriminant selects, when the FOM names it."""


@cache
def standard_codec() -> FomCodec:
    """The codec of the data types of the HLA standard MIM, shared by `encode` and `decode`."""
    return FomCodec()


def encode(data_type: str, value: Any) -> bytes:
    """Encodes `value` as a data type of the HLA standard MIM, for example `HLAfloat64BE`."""
    return standard_codec().encode(data_type, value)


def decode(data_type: str, data: bytes | bytearray | memoryview) -> Any:
    """Decodes `data` as a data type of the HLA standard MIM."""
    return standard_codec().decode(data_type, data)
