"""Logical time implementations of the federate's own (4.1.5): `join_raw` joins a federation execution that
uses one, and its logical times are `bytes` in the services and the callbacks."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import microrti
import pytest
from microrti import (
    CallbackModel,
    FederateAmbassador,
    LogicalTime,
    RawJoinResult,
    ResignAction,
    RtiAmbassador,
    TimeKind,
    _native,
    callbacks,
)

from . import samples
from .conftest import WAIT, Federation, Recorder
from .generated_meta import CALLBACKS, EXCEPTIONS, SERVICES

TIME = "TestDecimal96Time"
"""A logical time implementation no library provides."""
NOON = b"\xd9\x07\x00\x00\x00\x00\x00\x00\x00\x00\x00\x07"
"""A time of `TIME`: twelve bytes, a length no time of the two standardized implementations has."""

TIME_KEYS = ("logical_time", "logical_time_interval")
TIMED_SERVICES = [service for service in SERVICES if any(key in TIME_KEYS for _, key in service[4])]
TIME_QUERIES = [service for service in SERVICES if service[5] in (*TIME_KEYS, "time_query_return")]
TIMED_CALLBACKS = [callback for callback in CALLBACKS if any(key in TIME_KEYS for _, key, _ in callback[3])]


def joined(
    federate: Any = None, model: CallbackModel = CallbackModel.EVOKED, time: bytes | None = NOON
) -> tuple[_native._MockLink, RtiAmbassador]:
    """A federate joined to a federation execution of `TIME`, whose queries answer `time`."""
    link = _native._MockLink()
    link.use_time(TIME, time)
    rti = link.ambassador()
    rti.connect(federate, model)
    assert rti.join_raw("type", "federation").time_kind is None
    link.take_requests()
    return link, rti


def drain(rti: RtiAmbassador) -> None:
    while rti.evoke_multiple_callbacks(0.0, 1.0):
        pass


def test_the_tables_name_every_place_of_a_logical_time() -> None:
    assert (len(TIMED_SERVICES), len(TIME_QUERIES), len(TIMED_CALLBACKS)) == (13, 4, 9)


# ---- Join ----


def test_join_raw_sends_the_alternative_of_its_arguments() -> None:
    module = microrti.FomModule.content("a.xml", "<objectModel/>")
    link = _native._MockLink()
    link.use_time(TIME, NOON)
    rti = link.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    typed_link = _native._MockLink()
    typed = typed_link.ambassador()
    typed.connect(None, CallbackModel.EVOKED)

    def last(link: _native._MockLink) -> str:
        return link.take_printed_requests()[-1]

    # Each request is the one of the typed Join with the same arguments.
    rti.join_raw("type", "federation")
    typed.join_federation_execution("type", "federation")
    assert (sent := last(link)) == last(typed_link) and "JoinFederationExecutionRequest" in sent
    for ambassador in (rti, typed):
        ambassador.resign_federation_execution(ResignAction.NO_ACTION)
    rti.join_raw("type", "federation", additional_fom_modules=module)
    typed.join_federation_execution_with_modules("type", "federation", [module])
    assert (sent := last(link)) == last(typed_link) and "WithModulesRequest" in sent
    for ambassador in (rti, typed):
        ambassador.resign_federation_execution(ResignAction.NO_ACTION)
    rti.join_raw("type", "federation", federate_name="name")
    typed.join_federation_execution_with_name("name", "type", "federation")
    assert (sent := last(link)) == last(typed_link) and "WithNameRequest" in sent
    for ambassador in (rti, typed):
        ambassador.resign_federation_execution(ResignAction.NO_ACTION)
    rti.join_raw("type", "federation", federate_name="name", additional_fom_modules=[module])
    typed.join_federation_execution_with_name_and_modules("name", "type", "federation", [module])
    assert (sent := last(link)) == last(typed_link) and "WithNameAndModulesRequest" in sent


def test_the_result_names_the_implementation() -> None:
    link = _native._MockLink()
    link.use_time(TIME, NOON)
    rti = link.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    assert rti.callback_time_implementation_name() is None
    result = rti.join_raw("type", "federation")
    assert result == RawJoinResult(microrti.FederateHandle(b"\x00\x00\x00\x01"), TIME, None)
    assert type(result) is RawJoinResult
    assert rti.is_joined()
    assert rti.callback_time_implementation_name() == TIME
    with pytest.raises(microrti.CouldNotCreateLogicalTimeFactory, match=TIME):
        rti.time_kind()
    # After the resignation, callbacks of the federation execution may still come.
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    assert rti.callback_time_implementation_name() == TIME
    with pytest.raises(microrti.FederateNotExecutionMember):
        rti.time_kind()
    rti.disconnect()
    assert rti.callback_time_implementation_name() is None


def test_join_raw_raises_the_exceptions_of_join() -> None:
    link = _native._MockLink()
    link.use_time(TIME, NOON)
    rti = link.ambassador()
    with pytest.raises(microrti.NotConnected):
        rti.join_raw("type", "federation", additional_fom_modules="/no/such/file.xml")
    rti.connect(None, CallbackModel.EVOKED)
    link.take_requests()
    with pytest.raises(microrti.CouldNotOpenFOM):
        rti.join_raw("type", "federation", additional_fom_modules="/no/such/file.xml")
    with pytest.raises(TypeError, match="argument 'federate_type'"):
        rti.join_raw(7, "federation")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="argument 'federate_name'"):
        rti.join_raw("type", "federation", federate_name=7)  # type: ignore[arg-type]
    assert link.take_requests() == []
    for name in EXCEPTIONS:
        link.push_exception(name, "scripted")
        with pytest.raises(getattr(microrti, name), match="scripted"):
            rti.join_raw("type", "federation")
        assert not rti.is_joined()


def test_join_raw_is_refused_inside_a_callback() -> None:
    outcomes: list[BaseException | None] = []

    def federate(_: callbacks.Callback) -> None:
        try:
            rti.join_raw("type", "federation")
            outcomes.append(None)
        except microrti.RtiError as error:
            outcomes.append(error)

    link = _native._MockLink()
    rti = link.ambassador()
    rti.connect(federate, CallbackModel.EVOKED)
    link.take_requests()
    link.push_callback("point")
    drain(rti)
    assert [type(outcome) for outcome in outcomes] == [microrti.CallNotAllowedFromWithinCallback]
    assert link.take_requests() == []


def test_the_typed_joins_still_refuse_the_federation_execution_and_resign() -> None:
    link = _native._MockLink()
    link.use_time(TIME, NOON)
    rti = link.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    link.take_requests()
    module = microrti.FomModule.content("a.xml", "<objectModel/>")
    joins: list[Callable[[], object]] = [
        lambda: rti.join_federation_execution("type", "federation"),
        lambda: rti.join_federation_execution_with_modules("type", "federation", module),
        lambda: rti.join_federation_execution_with_name("name", "type", "federation"),
        lambda: rti.join_federation_execution_with_name_and_modules("name", "type", "federation", module),
    ]
    for join in joins:
        with pytest.raises(microrti.CouldNotCreateLogicalTimeFactory, match=TIME):
            join()
        assert not rti.is_joined()
        assert link.take_requests()[1:] == ["ResignFederationExecutionRequest"]


@pytest.mark.parametrize("name", ["HLAfloat64Time", "HLAinteger64Time"])
def test_join_raw_with_a_standardized_implementation_is_a_plain_join(
    federation: Federation, name: str
) -> None:
    """On the embedded RTI: the logical times are the classes of the package, not bytes."""
    clock = federation.join("clock", time_name=name)
    other = federation.connect()
    result = other.rti.join_raw("test", federation.name, federate_name="other")
    kind = TimeKind(name)
    assert (result.logical_time_implementation_name, result.time_kind) == (name, kind)
    assert other.rti.time_kind() is kind
    assert other.rti.get_federate_name(result.federate_handle) == "other"
    other.rti.enable_time_constrained()
    enabled = other.wait_for(callbacks.TimeConstrainedEnabled)
    assert enabled.time == kind.time(0) and type(enabled.time) is type(kind.time(0))
    assert other.rti.query_logical_time() == kind.time(0)
    with pytest.raises(TypeError, match="argument 'time'"):
        other.rti.time_advance_request(kind.time(1).encode())
    # A constrained federate waits for a regulating one (8.1.6), of which there is none.
    other.rti.disable_time_constrained()
    other.rti.time_advance_request(1)
    assert other.wait_for(callbacks.TimeAdvanceGrant).time == kind.time(1)
    assert clock.rti.callback_time_implementation_name() == name


# ---- Services ----


@pytest.mark.parametrize("service", TIMED_SERVICES, ids=[service[0] for service in TIMED_SERVICES])
def test_every_service_with_a_time_sends_its_bytes(service: tuple[Any, ...]) -> None:
    method, message, _, _, fields, result = service
    link, rti = joined()
    # The typed service sends a time of 8 bytes; the same bytes make the very same request.
    typed_link = _native._MockLink()
    typed = typed_link.ambassador()
    typed.connect(None, CallbackModel.EVOKED)
    typed.join_federation_execution("type", "federation")
    typed_link.take_requests()
    typed_arguments = {name: samples.argument(key) for name, key in fields}
    name = next(name for name, key in fields if key in TIME_KEYS)
    encoded = typed_arguments[name].encode()
    getattr(typed, method)(**typed_arguments)
    returned = getattr(rti, method)(**{**typed_arguments, name: encoded})
    sent = link.take_printed_requests()
    assert sent == typed_link.take_printed_requests() and len(sent) == 1
    if result is None:
        assert returned is None
    else:
        assert returned == microrti.MessageRetractionHandle(b"\x00\x07")

    # Bytes of any length, in any of the three classes; the request is the same but for them.
    arguments = {**typed_arguments, name: NOON}
    for octets in (NOON, bytearray(NOON), memoryview(NOON)):
        getattr(rti, method)(**{**arguments, name: octets})
    first, *others = link.take_printed_requests()
    assert others == [first, first] and first != sent[0]
    getattr(rti, method)(**{**arguments, name: NOON[::-1]})
    assert link.take_printed_requests() != [first]

    # Every exception of the RTI, and an answer of another service.
    for exception in EXCEPTIONS:
        link.push_exception(exception, f"details of {exception}")
        with pytest.raises(getattr(microrti, exception), match=f"details of {exception}"):
            getattr(rti, method)(**arguments)
    assert link.take_requests() == [message] * len(EXCEPTIONS)

    # A number is no time there: nothing is sent.
    for wrong in (2, 2.5, "noon", None):
        with pytest.raises(TypeError, match=f"argument '{name}': expected bytes"):
            getattr(rti, method)(**{**arguments, name: wrong})
    # The other arguments are still checked.
    for other, key in fields:
        if other != name:
            with pytest.raises(TypeError, match=f"argument '{other}'"):
                getattr(rti, method)(**{**arguments, other: samples.wrong_argument(key)})
    assert link.take_requests() == []

    # A time of a standardized implementation goes to the RTI as no time at all, for it to raise.
    getattr(rti, method)(**{**arguments, name: b""})
    empty = link.take_printed_requests()
    getattr(rti, method)(**typed_arguments)
    assert link.take_printed_requests() == empty


@pytest.mark.parametrize("service", TIME_QUERIES, ids=[service[0] for service in TIME_QUERIES])
def test_every_query_of_a_time_returns_its_bytes(service: tuple[Any, ...]) -> None:
    method, message, _, _, _, result = service
    link, rti = joined()
    returned = getattr(rti, method)()
    assert returned == NOON and type(returned) is bytes
    assert link.take_requests() == [message]
    for exception in EXCEPTIONS:
        link.push_exception(exception, f"details of {exception}")
        with pytest.raises(getattr(microrti, exception), match=f"details of {exception}"):
            getattr(rti, method)()
    link.use_time(TIME, None)
    if result == "time_query_return":
        assert getattr(rti, method)() is None
    else:
        with pytest.raises(microrti.RTIinternalError, match="missing logical time"):
            getattr(rti, method)()


def test_a_message_that_cannot_be_retracted_has_no_handle() -> None:
    _, rti = joined(time=None)
    instance = samples.argument("object_instance_handle")
    assert rti.delete_object_instance_with_time(instance, b"", NOON) is None


def test_the_services_without_a_time_work_as_usual() -> None:
    link, rti = joined()
    assert type(rti.get_object_class_handle("HLAobjectRoot")) is microrti.ObjectClassHandle
    rti.enable_time_constrained()
    assert link.take_requests() == ["GetObjectClassHandleRequest", "EnableTimeConstrainedRequest"]


def test_bytes_outside_a_membership() -> None:
    link = _native._MockLink()
    link.use_time(TIME, NOON)
    rti = link.ambassador()
    with pytest.raises(microrti.NotConnected):
        rti.time_advance_request(NOON)
    rti.connect(None, CallbackModel.EVOKED)
    rti.join_raw("type", "federation")
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    link.take_requests()
    # The RTI knows that the federate is not joined.
    link.push_exception("FederateNotExecutionMember", "scripted")
    with pytest.raises(microrti.FederateNotExecutionMember, match="scripted"):
        rti.time_advance_request(NOON)
    assert link.take_requests() == ["TimeAdvanceRequestRequest"]
    # In a federation execution of a standardized implementation, bytes are no time.
    link.use_time("HLAinteger64Time", b"\0" * 8)
    assert rti.join_raw("type", "federation").time_kind is TimeKind.INTEGER64
    link.take_requests()
    with pytest.raises(TypeError, match="argument 'time'"):
        rti.time_advance_request(NOON)
    assert link.take_requests() == []
    assert rti.query_logical_time() == microrti.HLAinteger64Time(0)


def test_a_call_timeout_bounds_a_service_with_a_time_in_bytes() -> None:
    link, rti = joined()
    link.push_no_reply()
    with pytest.raises(microrti.RTIinternalError) as raised:
        rti.with_call_timeout(0.05).time_advance_request(NOON)
    assert microrti.is_call_timeout(raised.value)


# ---- Callbacks ----


@pytest.mark.parametrize("model", list(CallbackModel))
def test_every_callback_with_a_time_brings_its_bytes(model: CallbackModel) -> None:
    recorder = Recorder()
    link, rti = joined(recorder, model)
    pushed = link.push_timed_callbacks(NOON)
    assert pushed == [name for name, *_ in TIMED_CALLBACKS]
    if model is CallbackModel.EVOKED:
        drain(rti)
    with recorder.arrived:
        assert recorder.arrived.wait_for(lambda: len(recorder.received) == len(pushed), WAIT)
    assert [type(callback).__name__ for callback in recorder.received] == pushed
    usual = {type(value).__name__: value for value in _native._sample_callbacks()}
    for callback, (name, _, _, fields) in zip(recorder.received, TIMED_CALLBACKS, strict=True):
        number = 0
        for field, key, _ in fields:
            value = getattr(callback, field)
            if key == "logical_time":
                number += 1
                assert value == NOON + bytes([number]) and type(value) is bytes, (name, field)
            else:
                assert value == getattr(usual[name], field), (name, field)
    rti.disconnect()
    assert link.callback_responses() == [None] * len(pushed)


def test_a_federate_ambassador_method_receives_the_bytes() -> None:
    class Clock(FederateAmbassador):
        def __init__(self) -> None:
            self.granted: list[bytes] = []

        def flush_queue_grant(self, time: LogicalTime | bytes, optimistic_time: LogicalTime | bytes) -> None:
            assert isinstance(time, bytes) and isinstance(optimistic_time, bytes)
            self.granted += [time, optimistic_time]

    clock = Clock()
    link, rti = joined(clock)
    link.push_timed_callbacks(b"at ")
    drain(rti)
    assert clock.granted == [b"at \x01", b"at \x02"]


@pytest.mark.parametrize("name", [TIME, "HLAfloat64Time"])
def test_a_callback_without_its_time_is_a_failed_callback(name: str) -> None:
    received: list[callbacks.Callback] = []
    link = _native._MockLink()
    link.use_time(name, NOON)
    rti = link.ambassador()
    rti.connect(received.append, CallbackModel.EVOKED)
    rti.join_raw("type", "federation")
    link.push_grant_without_time()
    drain(rti)
    [response] = link.callback_responses()
    assert response is not None and response[0] == "FederateInternalError"
    assert "cannot decode the callback" in response[1] and "missing logical time" in response[1]
    assert received == []


def test_a_standardized_time_that_cannot_be_decoded_is_a_failed_callback() -> None:
    received: list[callbacks.Callback] = []
    link = _native._MockLink()
    rti = link.ambassador()
    rti.connect(received.append, CallbackModel.EVOKED)
    rti.join_federation_execution("type", "federation")
    pushed = link.push_timed_callbacks(NOON)
    drain(rti)
    responses = link.callback_responses()
    assert len(responses) == len(pushed) and received == []
    assert all(response and "cannot decode the callback" in response[1] for response in responses)


def test_a_callback_keeps_the_implementation_of_its_membership() -> None:
    """Callbacks of a federation execution delivered after the resignation, and after another Join."""
    seen: list[tuple[callbacks.Callback, str | None]] = []
    rti: RtiAmbassador
    link, rti = joined(lambda callback: seen.append((callback, rti.callback_time_implementation_name())))
    pushed = len(link.push_timed_callbacks(NOON))
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    # The Join takes the callbacks that wait, before the federation execution of another implementation.
    link.use_time("HLAfloat64Time", b"\0" * 8)
    rti.join_federation_execution("type", "federation")
    link.push_timed_callbacks(b"\0" * 7)
    assert rti.callback_time_implementation_name() == "HLAfloat64Time"
    drain(rti)
    assert [name for _, name in seen] == [TIME] * pushed + ["HLAfloat64Time"] * pushed
    late, new = (
        [callback.time for callback, _ in part if isinstance(callback, callbacks.TimeAdvanceGrant)]
        for part in (seen[:pushed], seen[pushed:])
    )
    assert late == [NOON + b"\x01"]
    assert new == [microrti.HLAfloat64Time.decode(b"\0" * 7 + b"\x01")]


def test_a_service_with_bytes_inside_a_callback() -> None:
    """The next advance is requested from the grant, as time-managed federates do."""
    done = threading.Event()

    class Clock(FederateAmbassador):
        def time_advance_grant(self, time: LogicalTime | bytes) -> None:
            assert isinstance(time, bytes)
            rti.time_advance_request(time + b"next")
            done.set()

    link, rti = joined(Clock(), CallbackModel.IMMEDIATE)
    link.push_timed_callbacks(NOON)
    assert done.wait(WAIT)
    rti.disconnect()
    assert link.take_requests() == ["TimeAdvanceRequestRequest", "DisconnectRequest"]
