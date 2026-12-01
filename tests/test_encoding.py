"""HLA data encoding: the codec of the standard MIM and the codec of a FOM."""

from __future__ import annotations

import enum
import struct
from pathlib import Path

import microrti
import pytest
from microrti.encoding import (
    Enumerator,
    FomCodec,
    Variant,
    decode,
    decode_hla_unicode_string,
    encode,
    encode_hla_unicode_string,
    standard_codec,
)

from .conftest import FOM


@pytest.mark.parametrize(
    ("data_type", "value", "encoded"),
    [
        ("HLAinteger16BE", -2, b"\xff\xfe"),
        ("HLAinteger32BE", 42, b"\x00\x00\x00\x2a"),
        ("HLAinteger64BE", -1, b"\xff" * 8),
        ("HLAinteger16LE", 258, b"\x02\x01"),
        ("HLAinteger32LE", 1, b"\x01\x00\x00\x00"),
        ("HLAinteger64LE", 1, b"\x01" + b"\x00" * 7),
        ("HLAunsignedInteger16BE", 65535, b"\xff\xff"),
        ("HLAunsignedInteger32BE", 2**32 - 1, b"\xff" * 4),
        ("HLAunsignedInteger64BE", 2**64 - 1, b"\xff" * 8),
        ("HLAfloat32BE", 1.5, struct.pack(">f", 1.5)),
        ("HLAfloat64BE", -0.25, struct.pack(">d", -0.25)),
        ("HLAfloat32LE", 1.5, struct.pack("<f", 1.5)),
        ("HLAfloat64LE", -0.25, struct.pack("<d", -0.25)),
        ("HLAoctet", 200, b"\xc8"),
        ("HLAbyte", 7, b"\x07"),
        ("HLAASCIIchar", "a", b"a"),
        ("HLAunicodeChar", "é", b"\x00\xe9"),
        ("HLAboolean", True, b"\x00\x00\x00\x01"),
        ("HLAboolean", False, b"\x00\x00\x00\x00"),
        ("HLAASCIIstring", "abc", b"\x00\x00\x00\x03abc"),
        ("HLAunicodeString", "hé", b"\x00\x00\x00\x02\x00h\x00\xe9"),
        ("HLAunicodeString", "", b"\x00\x00\x00\x00"),
        ("HLAopaqueData", b"\x01\x02\x03", b"\x00\x00\x00\x03\x01\x02\x03"),
    ],
)
def test_standard_data_types(data_type: str, value: object, encoded: bytes) -> None:
    assert encode(data_type, value) == encoded
    decoded = decode(data_type, encoded)
    assert decoded == value and type(decoded) is type(value)
    assert decode(data_type, bytearray(encoded)) == value
    assert decode(data_type, memoryview(encoded)) == value


def test_unicode_string_helpers_agree_with_the_codec() -> None:
    for sample in ("", "plain", "très bien ☕", "🚀"):
        assert encode_hla_unicode_string(sample) == encode("HLAunicodeString", sample)
        assert decode_hla_unicode_string(encode("HLAunicodeString", sample)) == sample
    with pytest.raises(microrti.CouldNotDecode):
        decode_hla_unicode_string(b"\x00\x00\x00\x05\x00a")
    with pytest.raises(TypeError):
        decode_hla_unicode_string("text")  # type: ignore[arg-type]


def test_codec_errors() -> None:
    with pytest.raises(KeyError, match="HLAnoSuchType"):
        encode("HLAnoSuchType", 1)
    with pytest.raises(KeyError):
        decode("HLAnoSuchType", b"")
    with pytest.raises(microrti.CouldNotEncode):
        encode("HLAinteger16BE", 2**20)
    with pytest.raises(microrti.CouldNotEncode):
        encode("HLAinteger32BE", "text")
    with pytest.raises(microrti.CouldNotEncode):
        encode("HLAASCIIstring", "é")
    with pytest.raises(microrti.CouldNotDecode):
        decode("HLAinteger32BE", b"\x00\x00")
    with pytest.raises(microrti.CouldNotDecode):
        decode("HLAinteger32BE", b"\x00\x00\x00\x01\x02")
    with pytest.raises(microrti.CouldNotDecode):
        decode("HLAunicodeString", b"\xff\xff\xff\xff")
    with pytest.raises(TypeError, match="cannot be encoded"):
        encode("HLAinteger32BE", object())
    with pytest.raises(TypeError):
        encode("HLAinteger32BE", None)
    with pytest.raises(ValueError):
        encode("HLAinteger32BE", 2**200)
    deep: list[object] = []
    for _ in range(200):
        deep = [deep]
    with pytest.raises(ValueError, match="too deep"):
        encode("HLAopaqueData", deep)


def test_decode_prefix_and_introspection() -> None:
    codec = standard_codec()
    assert codec is standard_codec()
    assert codec.decode_prefix("HLAinteger16BE", b"\x00\x05rest") == (5, 2)
    assert codec.has_data_type("HLAunicodeString") and not codec.has_data_type("Position")
    names = codec.data_type_names()
    assert names == sorted(names) and "HLAfloat64BE" in names
    assert codec.attribute_data_type("HLAobjectRoot", "HLAprivilegeToDeleteObject") is not None
    assert codec.attribute_data_type("NoSuchClass", "Name") is None


def test_handles_and_times_encode_as_their_bytes() -> None:
    handle = microrti.FederateHandle(b"\x00\x00\x00\x09")
    assert encode("HLAfederateHandle", handle) == b"\x00\x00\x00\x04\x00\x00\x00\x09"
    assert decode("HLAfederateHandle", encode("HLAfederateHandle", handle)) == bytes(handle)
    time = microrti.HLAfloat64Time(2.5)
    assert decode("HLAlogicalTime", encode("HLAlogicalTime", time)) == time.encode()


def test_fom_data_types() -> None:
    codec = FomCodec([FOM])
    assert codec.has_data_type("Position") and codec.has_data_type("HLAunicodeString")
    assert codec.attribute_data_type("Vehicle", "Position") == "Position"
    assert codec.attribute_data_type("HLAobjectRoot.Vehicle.Truck", "Name") == "HLAunicodeString"
    assert codec.attribute_data_type("Vehicle", "Wings") is None
    assert codec.parameter_data_type("Tick", "Count") == "HLAinteger32BE"
    assert codec.parameter_data_type("Tick", "Nope") is None

    position = {"X": 1.5, "Y": -2.0}
    encoded = codec.encode("Position", position)
    assert encoded == struct.pack(">dd", 1.5, -2.0)
    assert codec.decode("Position", encoded) == position
    # Fields in another order, and an integer where a float is expected.
    assert codec.encode("Position", {"Y": -2, "X": 1.5}) == encoded
    with pytest.raises(microrti.CouldNotEncode):
        codec.encode("Position", {"X": 1.5})

    with pytest.raises(microrti.CouldNotEncode):
        codec.encode("Plate", [1, 2, 3])
    with pytest.raises(microrti.CouldNotEncode):
        codec.encode("Plate", b"\x01\x02")
    assert codec.decode("Plate", b"\x01\x02\x03") == b"\x01\x02\x03"
    assert codec.encode("Plate", b"\x01\x02\x03") == b"\x01\x02\x03"

    assert codec.decode("VehicleKind", b"\x00\x00\x00\x02") == Enumerator("Truck", 2)
    assert codec.decode("VehicleKind", b"\x00\x00\x00\x09") == Enumerator(None, 9)
    for truck in ("Truck", 2, Enumerator("Truck"), Enumerator(None, 2), Enumerator("Truck", 2)):
        assert codec.encode("VehicleKind", truck) == b"\x00\x00\x00\x02"

    class Kind(enum.Enum):
        Car = "car"
        Truck = "truck"

    assert codec.encode("VehicleKind", Kind.Truck) == b"\x00\x00\x00\x02"
    with pytest.raises(microrti.CouldNotEncode):
        codec.encode("VehicleKind", "Boat")

    report = {
        "Kind": Enumerator("Car", 1),
        "Moving": True,
        "Label": "été",
        "Route": [{"X": 0.0, "Y": 0.0}, {"X": 3.0, "Y": 4.0}],
    }
    encoded = codec.encode("Report", report)
    assert codec.decode("Report", encoded) == report
    assert list(codec.decode("Report", encoded)) == ["Kind", "Moving", "Label", "Route"]
    # Two 4-octet fields, a count and three UTF-16 units, 6 octets of padding to the 8-octet boundary
    # of the array (the boundary of its elements), its count, 4 of padding, and two positions.
    assert len(encoded) == 4 + 4 + (4 + 6) + 6 + 4 + 4 + 32

    for cargo, kind, expected_alternative in (
        (Variant("Car", 4), "Car", "Seats"),
        (Variant(Enumerator("Truck"), 7.5), "Truck", "Tons"),
        (Variant("Bicycle"), "Bicycle", None),
    ):
        decoded = codec.decode("Cargo", codec.encode("Cargo", cargo))
        assert type(decoded) is Variant
        assert type(decoded.discriminant) is Enumerator and decoded.discriminant.name == kind
        assert decoded.value == cargo.value
        assert decoded.alternative == expected_alternative
        assert codec.encode("Cargo", decoded) == codec.encode("Cargo", cargo)


def test_basic_representations_of_a_fom() -> None:
    codec = FomCodec(
        [
            microrti.FomModule.content(
                "Basics.xml",
                """<?xml version="1.0"?>
<objectModel xmlns="http://standards.ieee.org/IEEE1516-2025">
  <dataTypes>
    <basicDataRepresentations>
      <basicData><name>Integer24BE</name><size>24</size><interpretation>Integer in the range [-2^23, 2^23 - 1]
        </interpretation><endian>Big</endian><encoding>24-bit two's complement</encoding></basicData>
      <basicData><name>Opaque128</name><size>128</size><interpretation>Opaque</interpretation>
        <endian>Big</endian><encoding>16 octets</encoding></basicData>
    </basicDataRepresentations>
    <fixedRecordDataTypes><fixedRecordData><name>Sample</name><encoding>HLAfixedRecord</encoding>
      <field><name>Level</name><dataType>Integer24BE</dataType></field>
      <field><name>Flag</name><dataType>HLAoctet</dataType></field>
    </fixedRecordData></fixedRecordDataTypes>
  </dataTypes>
</objectModel>""",
            )
        ]
    )
    # Three octets on a 4-octet boundary (IEEE 1516.2-2025 4.14.10): an int, not the rest of the input.
    assert codec.encode("Integer24BE", -2) == b"\xff\xff\xfe"
    assert codec.decode("Integer24BE", b"\xff\xff\xfe") == -2
    assert codec.encode("Sample", {"Level": 5, "Flag": 7}) == b"\x00\x00\x05\x07"
    assert codec.decode("Sample", b"\x00\x00\x05\x07") == {"Level": 5, "Flag": 7}
    with pytest.raises(microrti.CouldNotEncode):
        codec.encode("Integer24BE", 2**23)
    # Above 64 bits, the octets as they travel.
    assert codec.decode("Opaque128", bytes(range(16))) == bytes(range(16))


def test_fom_codec_sources(tmp_path: Path) -> None:
    content = FOM.read_bytes()
    for modules in (
        [FOM],
        [str(FOM)],
        FOM,
        str(FOM),
        microrti.FomModule.file(FOM),
        [microrti.FomModule.content("Fleet.xml", content)],
        (microrti.FomModule.content("Fleet.xml", content.decode()),),
    ):
        assert FomCodec(modules).has_data_type("Cargo")
    assert not FomCodec().has_data_type("Cargo")
    assert "data types" in repr(FomCodec())
    with pytest.raises(OSError):
        FomCodec([tmp_path / "missing.xml"])
    with pytest.raises(ValueError):
        FomCodec([microrti.FomModule.url("https://example.org/fom.xml")])
    broken = tmp_path / "broken.xml"
    broken.write_text("<objectModel")
    with pytest.raises(microrti.ErrorReadingFOM):
        FomCodec([broken])
    with pytest.raises(TypeError):
        FomCodec(42)  # type: ignore[arg-type]
