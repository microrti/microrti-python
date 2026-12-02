"""Handles, logical times, enumerations and the argument classes."""

from __future__ import annotations

import copy
import enum
import math
import pickle

import microrti
import pytest
from microrti import (
    AttributeHandle,
    Credentials,
    FomModule,
    HLAfloat64Interval,
    HLAfloat64Time,
    HLAinteger64Interval,
    HLAinteger64Time,
    ObjectClassHandle,
    RangeBounds,
    RtiConfiguration,
    TimeKind,
    _native,
)

from .generated_meta import ENUMS

HANDLE_CLASSES = [
    microrti.FederateHandle,
    microrti.ObjectClassHandle,
    microrti.AttributeHandle,
    microrti.InteractionClassHandle,
    microrti.ParameterHandle,
    microrti.ObjectInstanceHandle,
    microrti.DimensionHandle,
    microrti.RegionHandle,
    microrti.TransportationTypeHandle,
    microrti.MessageRetractionHandle,
]


@pytest.mark.parametrize("handle_class", HANDLE_CLASSES)
def test_handles_are_opaque_values(handle_class: type) -> None:
    one, same, other = (
        handle_class(b"\x00\x01"),
        handle_class(bytearray(b"\x00\x01")),
        handle_class(b"\x00\x02"),
    )
    assert one == same and hash(one) == hash(same)
    assert one != other
    assert one < other <= other and other > one >= same
    assert bytes(one) == one.encoded == b"\x00\x01"
    assert {one, same, other} == {one, other}
    assert {one: "x"}[same] == "x"
    assert repr(one) == f"{handle_class.__name__}(0001)"
    assert str(one) == "0001"
    assert handle_class(memoryview(b"\x00\x01")) == one
    assert pickle.loads(pickle.dumps(one)) == one
    assert copy.deepcopy(one) == one
    assert sorted([other, one]) == [one, other]


def test_handles_of_different_kinds_never_compare_equal() -> None:
    assert ObjectClassHandle(b"\x01") != AttributeHandle(b"\x01")
    assert hash(ObjectClassHandle(b"\x01")) != hash(AttributeHandle(b"\x01"))
    with pytest.raises(TypeError):
        _ = ObjectClassHandle(b"\x01") < AttributeHandle(b"\x02")  # type: ignore[operator]
    assert ObjectClassHandle(b"\x01") != b"\x01"


def test_handles_reject_bad_input() -> None:
    with pytest.raises(microrti.CouldNotDecode):
        ObjectClassHandle(b"")
    with pytest.raises(TypeError):
        ObjectClassHandle("0001")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ObjectClassHandle(1)  # type: ignore[arg-type]
    handle = ObjectClassHandle(b"\x01")
    with pytest.raises(AttributeError):
        handle.encoded = b"\x02"  # type: ignore[misc]


def test_integer_time() -> None:
    time = HLAinteger64Time(5)
    assert time.value == 5 and int(time) == 5 and float(time) == 5.0
    assert time == HLAinteger64Time(5) and hash(time) == hash(HLAinteger64Time(5))
    assert time < HLAinteger64Time(6)
    assert time + HLAinteger64Interval(3) == HLAinteger64Time(8)
    assert time - HLAinteger64Interval(3) == HLAinteger64Time(2)
    assert time.distance(HLAinteger64Time(-1)) == HLAinteger64Interval(6)
    assert time.encode() == b"\x00\x00\x00\x00\x00\x00\x00\x05"
    assert HLAinteger64Time.decode(time.encode()) == time
    assert HLAinteger64Time() == HLAinteger64Time.initial() and HLAinteger64Time.initial().is_initial()
    assert HLAinteger64Time.final().is_final() and HLAinteger64Time.final().value == 2**63 - 1
    assert repr(time) == "HLAinteger64Time(5)" and str(time) == "5"
    assert pickle.loads(pickle.dumps(time)) == time
    with pytest.raises(microrti.IllegalTimeArithmetic):
        _ = HLAinteger64Time.final() + HLAinteger64Interval(1)
    with pytest.raises(TypeError):
        HLAinteger64Time(1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HLAinteger64Time(2**63)
    with pytest.raises(TypeError):
        _ = time + 1  # type: ignore[operator]
    with pytest.raises(TypeError):
        _ = time + HLAfloat64Interval(1.0)  # type: ignore[operator]
    with pytest.raises(microrti.CouldNotDecode):
        HLAinteger64Time.decode(b"\x00")


def test_float_time() -> None:
    time = HLAfloat64Time(1.5)
    assert time.value == 1.5 and float(time) == 1.5
    assert HLAfloat64Time(2) == HLAfloat64Time(2.0)
    assert HLAfloat64Time(-0.0) == HLAfloat64Time(0.0) and hash(HLAfloat64Time(-0.0)) == hash(
        HLAfloat64Time(0.0)
    )
    assert time + HLAfloat64Interval(0.5) == HLAfloat64Time(2.0)
    assert time - HLAfloat64Interval(0.5) == HLAfloat64Time(1.0)
    assert time.distance(HLAfloat64Time(4.0)) == HLAfloat64Interval(2.5)
    assert HLAfloat64Time.decode(time.encode()) == time and len(time.encode()) == 8
    assert HLAfloat64Time.final().value == float.fromhex("0x1.fffffffffffffp+1023")
    assert repr(time) == "HLAfloat64Time(1.5)"
    # Adding the smallest interval always moves the time (12.4).
    assert HLAfloat64Time(1e300) + HLAfloat64Interval.epsilon() > HLAfloat64Time(1e300)
    with pytest.raises(ValueError):
        HLAfloat64Time(math.nan)
    with pytest.raises(TypeError):
        HLAfloat64Time("1.5")  # type: ignore[arg-type]
    assert HLAfloat64Time(1.0) != HLAinteger64Time(1)
    with pytest.raises(TypeError):
        _ = HLAfloat64Time(1.0) < HLAinteger64Time(2)  # type: ignore[operator]


def test_intervals() -> None:
    assert HLAinteger64Interval.zero().is_zero() and HLAinteger64Interval().is_zero()
    assert HLAinteger64Interval.epsilon() == HLAinteger64Interval(1)
    assert HLAinteger64Interval.epsilon().is_epsilon()
    assert HLAinteger64Interval(2) + HLAinteger64Interval(3) == HLAinteger64Interval(5)
    assert HLAinteger64Interval(2) - HLAinteger64Interval(3) == HLAinteger64Interval(-1)
    assert int(HLAinteger64Interval(4)) == 4
    assert HLAfloat64Interval.epsilon().value == 5e-324 and HLAfloat64Interval.epsilon().is_epsilon()
    assert HLAfloat64Interval(0.25) + HLAfloat64Interval(0.5) == HLAfloat64Interval(0.75)
    assert HLAfloat64Interval(0.25) < HLAfloat64Interval(0.5)
    assert HLAfloat64Interval.decode(HLAfloat64Interval(0.25).encode()) == HLAfloat64Interval(0.25)
    assert repr(HLAfloat64Interval(0.25)) == "HLAfloat64Interval(0.25)"
    with pytest.raises(microrti.IllegalTimeArithmetic):
        _ = HLAinteger64Interval(2**63 - 1) + HLAinteger64Interval(1)


def test_time_kind_builds_times() -> None:
    assert TimeKind.FLOAT64.value == "HLAfloat64Time" and TimeKind.INTEGER64.value == "HLAinteger64Time"
    assert TimeKind.FLOAT64.time(2) == HLAfloat64Time(2.0)
    assert TimeKind.INTEGER64.time(2) == HLAinteger64Time(2)
    assert TimeKind.FLOAT64.interval(0.5) == HLAfloat64Interval(0.5)
    assert TimeKind.INTEGER64.interval(1) == HLAinteger64Interval(1)
    with pytest.raises(TypeError):
        TimeKind.INTEGER64.time(0.5)


@pytest.mark.parametrize("name", sorted(ENUMS))
def test_enumerations_mirror_the_protocol(name: str) -> None:
    enumeration = getattr(microrti, name)
    assert issubclass(enumeration, enum.Enum)
    assert [(member.name, member.value) for member in enumeration] == ENUMS[name]


@pytest.mark.parametrize("name", sorted(ENUMS))
def test_enumerations_have_the_numbers_of_the_rust_client(name: str) -> None:
    # Each member goes to the enumeration of the Rust client by its number and comes back as itself.
    for member in getattr(microrti, name):
        assert _native._enum_round_trip(member) is member
    with pytest.raises(TypeError):
        _native._enum_round_trip(TimeKind.FLOAT64)


def test_range_bounds_is_a_named_pair() -> None:
    bounds = RangeBounds(3, 9)
    assert bounds == (3, 9) and bounds.lower == 3 and bounds.upper == 9


def test_fom_module_designators() -> None:
    assert repr(FomModule.file("a/b.xml")) == "FomModule.file('a/b.xml')".replace("'", '"')
    assert FomModule.content("a.xml", "<x/>") == FomModule.content("a.xml", b"<x/>")
    assert FomModule.content("a.xml", "<x/>") != FomModule.content("b.xml", "<x/>")
    assert "3 bytes" in repr(FomModule.compressed(b"abc"))
    assert repr(FomModule.url("https://example.org/a.xml")) == 'FomModule.url("https://example.org/a.xml")'
    with pytest.raises(TypeError):
        FomModule.content("a.xml", 3)  # type: ignore[arg-type]


def test_configuration_and_credentials() -> None:
    configuration = RtiConfiguration("tcp://host:1", configuration_name="c", additional_settings="K=V")
    assert configuration.rti_address == "tcp://host:1"
    assert configuration.configuration_name == "c"
    assert configuration.additional_settings == "K=V"
    assert RtiConfiguration().rti_address == ""
    assert "tcp://host:1" in repr(configuration)
    credentials = Credentials("Badge", b"\x01\x02")
    assert credentials.credentials_type == "Badge" and credentials.data == b"\x01\x02"
    assert Credentials.no_credentials().credentials_type == "HLAnoCredentials"
    password = Credentials.plain_text_password("secret")
    assert password.credentials_type == "HLAplainTextPassword"
    assert microrti.encoding.decode_hla_unicode_string(password.data) == "secret"
    assert "secret" not in repr(password)


def test_exception_classes() -> None:
    assert issubclass(microrti.RtiError, Exception)
    assert microrti.NotConnected.exception_name == "NotConnected"
    assert microrti.NotConnected.__module__ == "microrti"
    error = microrti.InvalidLookahead("too short")
    assert str(error) == "too short" and isinstance(error, microrti.RtiError)
    assert pickle.loads(pickle.dumps(error)).args == ("too short",)
