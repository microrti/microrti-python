"""The callback models and the interpreter lock: who runs a callback, what a callback may do, what
happens when it raises, and that nothing deadlocks or leaks."""

from __future__ import annotations

import gc
import logging
import signal
import subprocess
import sys
import textwrap
import threading
import time
import weakref
from collections.abc import Callable
from typing import Any

import microrti
import pytest
from microrti import (
    CallbackModel,
    EmbeddedRti,
    FederateAmbassador,
    ResignAction,
    RtiAmbassador,
    _native,
    callbacks,
)

from .conftest import FOM, WAIT, Federation


def mock(federate: Any, model: CallbackModel) -> tuple[_native._MockLink, RtiAmbassador]:
    link = _native._MockLink()
    rti = link.ambassador()
    rti.connect(federate, model)
    return link, rti


def wait_until(condition: Any, what: str) -> None:
    deadline = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.002)


class Labels(FederateAmbassador):
    """Records the labels of Synchronization Point Registration Succeeded and the thread that ran it."""

    def __init__(self) -> None:
        self.labels: list[str] = []
        self.threads: set[int] = set()

    def synchronization_point_registration_succeeded(self, synchronization_point_label: str) -> None:
        self.threads.add(threading.get_ident())
        self.labels.append(synchronization_point_label)


# ---- EVOKED ----


def test_evoked_callbacks_run_on_the_evoking_thread_and_only_then() -> None:
    federate = Labels()
    link, rti = mock(federate, CallbackModel.EVOKED)
    link.push_callback("one")
    link.push_callback("two")
    link.push_callback("three")
    time.sleep(0.02)
    assert federate.labels == []
    assert rti.evoke_callback(0.0) is True
    assert federate.labels == ["one"]
    assert rti.evoke_multiple_callbacks(0.0, WAIT) is False
    assert federate.labels == ["one", "two", "three"]
    assert federate.threads == {threading.get_ident()}
    assert link.callback_responses() == [None, None, None]
    assert rti.evoke_callback(0.0) is False


def test_evoke_callback_waits_for_a_callback_and_returns_when_it_came() -> None:
    federate = Labels()
    link, rti = mock(federate, CallbackModel.EVOKED)
    threading.Timer(0.05, lambda: link.push_callback("late")).start()
    started = time.monotonic()
    rti.evoke_callback(WAIT)
    assert federate.labels == ["late"]
    assert time.monotonic() - started < WAIT / 2
    # Without a callback the whole minimum time passes.
    started = time.monotonic()
    assert rti.evoke_callback(0.25) is False
    assert time.monotonic() - started >= 0.25
    started = time.monotonic()
    assert rti.evoke_multiple_callbacks(0.25, 0.25) is False
    assert time.monotonic() - started >= 0.25


def test_evoke_delivers_at_most_one_callback_even_when_it_waits() -> None:
    federate = Labels()
    link, rti = mock(federate, CallbackModel.EVOKED)

    def burst() -> None:
        for label in ("a", "b", "c"):
            link.push_callback(label)

    threading.Timer(0.15, burst).start()
    rti.evoke_callback(WAIT)
    assert federate.labels == ["a"]
    rti.evoke_multiple_callbacks(0.0, WAIT)
    assert federate.labels == ["a", "b", "c"]


def test_evoke_arguments_are_checked() -> None:
    _, rti = mock(None, CallbackModel.EVOKED)
    with pytest.raises(ValueError, match="approximate_minimum_time"):
        rti.evoke_callback(-1.0)
    with pytest.raises(ValueError, match="approximate_maximum_time"):
        rti.evoke_multiple_callbacks(0.0, float("inf"))
    with pytest.raises(TypeError, match="approximate_minimum_time"):
        rti.evoke_callback("soon")  # type: ignore[arg-type]
    assert rti.evoke_callback(0) is False


def test_disable_and_enable_callbacks() -> None:
    federate = Labels()
    link, rti = mock(federate, CallbackModel.EVOKED)
    rti.disable_callbacks()
    link.push_callback("held")
    rti.evoke_multiple_callbacks(0.05, 0.05)
    assert federate.labels == []
    rti.enable_callbacks()
    rti.evoke_multiple_callbacks(0.0, WAIT)
    assert federate.labels == ["held"]


def test_counted_evocations_tell_what_they_delivered() -> None:
    federate = Labels()
    link, rti = mock(federate, CallbackModel.EVOKED)
    assert rti.evoke_callback_counted(0.0) == microrti.EvokeOutcome(delivered=0, pending=False)
    for label in ("one", "two", "three"):
        link.push_callback(label)
    assert rti.evoke_callback_counted(0.0) == (1, True)
    assert rti.evoke_multiple_callbacks_counted(0.0, WAIT) == (2, False)
    assert federate.labels == ["one", "two", "three"]
    # A wait cut into slices delivers at most one callback, and says when it did.
    threading.Timer(0.15, lambda: [link.push_callback(label) for label in ("a", "b")]).start()
    outcome = rti.evoke_callback_counted(WAIT)
    assert outcome.delivered == 1 and federate.labels[-1] == "a"
    with pytest.raises(ValueError, match="approximate_maximum_time"):
        rti.evoke_multiple_callbacks_counted(0.0, -1.0)
    # The IMMEDIATE model delivers on its own thread: an evocation delivers nothing.
    _, immediate = mock(None, CallbackModel.IMMEDIATE)
    assert immediate.evoke_callback_counted(0.0) == (0, False)
    assert immediate.evoke_multiple_callbacks_counted(0.0, 0.0) == (0, False)


def test_a_duration_beyond_the_clock_waits_without_end() -> None:
    """A duration too long to be added to the current instant waits until a callback comes."""

    def stop(callback: callbacks.Callback) -> None:
        raise KeyboardInterrupt

    federate = Labels()
    link, rti = mock(federate, CallbackModel.EVOKED)
    longest = 1.8e19  # seconds: a valid duration, beyond any instant of the clock
    threading.Timer(0.15, lambda: link.push_callback("late")).start()
    assert rti.evoke_callback(longest) is False
    link.push_callback("now")
    assert rti.evoke_multiple_callbacks(0.0, longest) is False
    assert federate.labels == ["late", "now"]
    link, rti = mock(stop, CallbackModel.EVOKED)
    threading.Timer(0.15, lambda: link.push_callback("stop")).start()
    with pytest.raises(KeyboardInterrupt):
        rti.evoke_multiple_callbacks_counted(longest, longest)


# ---- IMMEDIATE ----


def test_immediate_callbacks_run_on_a_thread_of_the_ambassador() -> None:
    federate = Labels()
    link, rti = mock(federate, CallbackModel.IMMEDIATE)
    for label in ("one", "two", "three"):
        link.push_callback(label)
    wait_until(lambda: len(federate.labels) == 3, "the three callbacks")
    assert federate.labels == ["one", "two", "three"]
    assert len(federate.threads) == 1 and threading.get_ident() not in federate.threads
    wait_until(lambda: link.callback_responses() == [None, None, None], "the callback responses")
    # Evoking has no effect in this model.
    started = time.monotonic()
    assert rti.evoke_callback(5.0) is False
    assert rti.evoke_multiple_callbacks(5.0, 5.0) is False
    assert time.monotonic() - started < 2.0
    rti.disconnect()


def test_disable_callbacks_waits_for_the_callback_in_progress() -> None:
    entered, release = threading.Event(), threading.Event()
    finished: list[float] = []

    def slow(callback: callbacks.Callback) -> None:
        entered.set()
        release.wait(WAIT)
        finished.append(time.monotonic())

    link, rti = mock(slow, CallbackModel.IMMEDIATE)
    link.push_callback("slow")
    assert entered.wait(WAIT)
    threading.Timer(0.1, release.set).start()
    # The main thread holds no interpreter lock while it waits here, or the callback could not finish.
    rti.disable_callbacks()
    returned = time.monotonic()
    assert finished and finished[0] <= returned
    link.push_callback("held")
    time.sleep(0.05)
    assert len(link.callback_responses()) == 1
    rti.enable_callbacks()
    wait_until(lambda: len(link.callback_responses()) == 2, "the held callback")
    rti.disconnect()


# ---- A callback that raises ----


def test_an_exception_in_a_callback_is_a_failed_callback_for_the_rti(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Failing(Labels):
        def synchronization_point_registration_succeeded(self, synchronization_point_label: str) -> None:
            super().synchronization_point_registration_succeeded(synchronization_point_label)
            if synchronization_point_label == "bad":
                raise ValueError("cannot use this label")
            if synchronization_point_label == "internal":
                raise microrti.FederateInternalError("gave up")

    federate = Failing()
    link, rti = mock(federate, CallbackModel.EVOKED)
    for label in ("good", "bad", "internal", "after"):
        link.push_callback(label)
    with caplog.at_level(logging.ERROR, logger="microrti"):
        # The exception does not reach the caller of evoke, and the next callbacks are delivered.
        assert rti.evoke_multiple_callbacks(0.0, WAIT) is False
    assert federate.labels == ["good", "bad", "internal", "after"]
    assert link.callback_responses() == [
        None,
        ("FederateInternalError", "ValueError: cannot use this label"),
        ("FederateInternalError", "gave up"),
        None,
    ]
    failures = [record for record in caplog.records if record.name == "microrti"]
    assert len(failures) == 2
    assert "SynchronizationPointRegistrationSucceeded" in failures[0].getMessage()
    exc_info = failures[0].exc_info
    assert isinstance(exc_info, tuple) and exc_info[0] is ValueError
    # The ambassador still works.
    assert rti.is_connected()
    rti.disconnect()


def test_an_exception_in_an_immediate_callback_does_not_stop_the_delivery_thread() -> None:
    seen: list[str] = []

    def failing(callback: callbacks.Callback) -> None:
        assert isinstance(callback, callbacks.SynchronizationPointRegistrationSucceeded)
        seen.append(callback.synchronization_point_label)
        raise RuntimeError(f"no {callback.synchronization_point_label}")

    link, rti = mock(failing, CallbackModel.IMMEDIATE)
    link.push_callback("first")
    link.push_callback("second")
    wait_until(lambda: len(link.callback_responses()) == 2, "the two failed callbacks")
    assert seen == ["first", "second"]
    assert link.callback_responses() == [
        ("FederateInternalError", "RuntimeError: no first"),
        ("FederateInternalError", "RuntimeError: no second"),
    ]
    rti.disconnect()


def test_a_handler_with_the_wrong_signature_is_a_failed_callback() -> None:
    class Wrong(FederateAmbassador):
        def synchronization_point_registration_succeeded(self) -> None:  # type: ignore[override]
            pass

    link, rti = mock(Wrong(), CallbackModel.EVOKED)
    link.push_callback("label")
    rti.evoke_multiple_callbacks(0.0, WAIT)
    (response,) = link.callback_responses()
    assert response is not None and response[0] == "FederateInternalError" and "TypeError" in response[1]


def test_keyboard_interrupt_in_a_callback_leaves_evoke() -> None:
    def interrupted(callback: callbacks.Callback) -> None:
        raise KeyboardInterrupt

    link, rti = mock(interrupted, CallbackModel.EVOKED)
    link.push_callback("stop")
    with pytest.raises(KeyboardInterrupt):
        rti.evoke_multiple_callbacks(0.0, WAIT)
    link.push_callback("stop again")
    with pytest.raises(KeyboardInterrupt):
        rti.evoke_callback(WAIT)
    assert [response is not None for response in link.callback_responses()] == [True, True]
    assert rti.evoke_callback(0.0) is False


def test_connection_lost_is_delivered_and_ends_the_connection() -> None:
    federate_calls: list[callbacks.Callback] = []
    link, rti = mock(federate_calls.append, CallbackModel.EVOKED)
    link.lose_connection("the cable was cut")
    rti.evoke_multiple_callbacks(0.0, WAIT)
    wait_until(lambda: not rti.is_connected(), "the end of the connection")
    rti.evoke_multiple_callbacks(0.0, WAIT)
    assert federate_calls == [callbacks.ConnectionLost("the cable was cut")]
    with pytest.raises(microrti.NotConnected):
        rti.query_logical_time()


# ---- A callback that invokes services ----


@pytest.mark.parametrize("model", list(CallbackModel))
def test_a_callback_may_invoke_services(federation: Federation, model: CallbackModel) -> None:
    names: list[str] = []
    errors: list[BaseException] = []

    class Curious(FederateAmbassador):
        rti: RtiAmbassador

        def discover_object_instance(
            self,
            object_instance: microrti.ObjectInstanceHandle,
            object_class: microrti.ObjectClassHandle,
            object_instance_name: str,
            producing_federate: microrti.FederateHandle,
        ) -> None:
            try:
                # Services that answer at once, and one that makes the RTI call the other federate.
                assert self.rti.get_object_instance_name(object_instance) == object_instance_name
                class_name = self.rti.get_object_class_name(object_class)
                owner = self.rti.get_federate_name(producing_federate)
                self.rti.request_instance_attribute_value_update(
                    object_instance, {self.rti.get_attribute_handle(object_class, "Name")}, b"who are you"
                )
                names.append(f"{object_instance_name}:{class_name}:{owner}")
            except BaseException as error:
                errors.append(error)
                raise

    watcher_federate = Curious()
    watcher_rti = federation.embedded.ambassador()
    watcher_federate.rti = watcher_rti
    watcher_rti.connect(watcher_federate, model)
    owner = federation.join(f"owner-{model.name}")
    watcher_rti.join_federation_execution("watcher", federation.name)
    vehicle = owner.rti.get_object_class_handle("Vehicle")
    name = owner.rti.get_attribute_handle(vehicle, "Name")
    owner.rti.publish_object_class_attributes(vehicle, {name})
    watcher_rti.subscribe_object_class_attributes(watcher_rti.get_object_class_handle("Vehicle"), {name})
    instance = owner.rti.register_object_instance(vehicle)
    instance_name = owner.rti.get_object_instance_name(instance)
    deadline = time.monotonic() + WAIT
    while not names and not errors and time.monotonic() < deadline:
        watcher_rti.evoke_multiple_callbacks(0.01, 0.1)
    assert errors == []
    assert names == [f"{instance_name}:HLAobjectRoot.Vehicle:owner-{model.name}"]
    # The service the callback invoked reached the other federate.
    provide = owner.wait_for(callbacks.ProvideAttributeValueUpdate)
    assert provide.object_instance == instance and provide.user_supplied_tag == b"who are you"
    watcher_rti.resign_federation_execution(ResignAction.NO_ACTION)
    watcher_rti.disconnect()
    owner.rti.resign_federation_execution(ResignAction.DELETE_OBJECTS)


@pytest.mark.parametrize("model", list(CallbackModel))
def test_the_services_of_12_8_are_refused_inside_a_callback(model: CallbackModel) -> None:
    refused: dict[str, type[BaseException] | None] = {}
    done = threading.Event()

    class Forbidden(FederateAmbassador):
        rti: RtiAmbassador

        def synchronization_point_registration_succeeded(self, synchronization_point_label: str) -> None:
            attempts: dict[str, Callable[[], object]] = {
                "connect": lambda: self.rti.connect(None, CallbackModel.EVOKED),
                "disconnect": self.rti.disconnect,
                "join": lambda: self.rti.join_federation_execution("type", "federation"),
                "resign": lambda: self.rti.resign_federation_execution(ResignAction.NO_ACTION),
                "evoke": lambda: self.rti.evoke_callback(0.0),
                "evoke multiple": lambda: self.rti.evoke_multiple_callbacks(0.0, 0.0),
            }
            for name, attempt in attempts.items():
                try:
                    attempt()
                    refused[name] = None
                except BaseException as error:
                    refused[name] = type(error)
            # Everything else is allowed, Disable Callbacks included.
            self.rti.query_logical_time()
            self.rti.disable_callbacks()
            self.rti.enable_callbacks()
            done.set()

    federate = Forbidden()
    link, rti = mock(federate, model)
    federate.rti = rti
    rti.join_federation_execution("type", "federation")
    link.push_callback("now")
    if model is CallbackModel.EVOKED:
        rti.evoke_multiple_callbacks(0.0, WAIT)
    assert done.wait(WAIT)
    assert refused == dict.fromkeys(
        ("connect", "disconnect", "join", "resign", "evoke", "evoke multiple"),
        microrti.CallNotAllowedFromWithinCallback,
    )
    wait_until(lambda: link.callback_responses() == [None], "the callback response")
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    rti.disconnect()


@pytest.mark.parametrize("model", list(CallbackModel))
def test_is_within_callback_only_on_the_thread_that_runs_the_callback(model: CallbackModel) -> None:
    # Per callback: its class, the answer on its thread, through another handle of the same ambassador,
    # and on another thread while it runs.
    seen: list[tuple[str, bool, bool, list[bool]]] = []
    link = _native._MockLink()
    rti = link.ambassador()

    def record(callback: callbacks.Callback) -> None:
        elsewhere: list[bool] = []
        other = threading.Thread(target=lambda: elsewhere.append(rti.is_within_callback()))
        other.start()
        other.join(WAIT)
        here = rti.is_within_callback()
        seen.append(
            (type(callback).__name__, here, rti.with_call_timeout(WAIT).is_within_callback(), elsewhere)
        )

    assert not rti.is_within_callback()
    rti.connect(record, model)
    assert not rti.is_within_callback()
    link.push_callback("now")
    link.lose_connection("the cable was cut")
    if model is CallbackModel.EVOKED:
        rti.evoke_multiple_callbacks(0.0, WAIT)
    wait_until(lambda: len(seen) == 2, "the two callbacks")
    # The callbacks of the RTI and the Connection Lost of the library alike.
    assert seen == [
        ("SynchronizationPointRegistrationSucceeded", True, True, [False]),
        ("ConnectionLost", True, True, [False]),
    ]
    assert not rti.is_within_callback()


# ---- Several federates, several threads ----


def chatter(
    federation: Federation,
    name: str,
    model: CallbackModel,
    lines: int,
    peers: int,
    ready: threading.Barrier,
    results: dict[str, list[str]],
    errors: list[BaseException],
) -> None:
    """One federate living on one Python thread: says `lines` lines and hears those of its peers."""
    try:
        heard: list[str] = []

        class Ear(FederateAmbassador):
            def receive_interaction(
                self, interaction_class: Any, parameter_values: dict[Any, bytes], *rest: Any
            ) -> None:
                heard.append(microrti.encoding.decode("HLAunicodeString", parameter_values[text]))

        rti = federation.embedded.ambassador()
        rti.connect(Ear(), model)
        rti.join_federation_execution_with_name(name, "chatter", federation.name)
        hail = rti.get_interaction_class_handle("Hail")
        text = rti.get_parameter_handle(hail, "Text")
        rti.publish_interaction_class(hail)
        rti.subscribe_interaction_class(hail)
        ready.wait(WAIT)
        for number in range(lines):
            rti.send_interaction(
                hail, {text: microrti.encoding.encode("HLAunicodeString", f"{name} {number}")}
            )
            if model is CallbackModel.EVOKED:
                rti.evoke_multiple_callbacks(0.0, 0.05)
        deadline = time.monotonic() + WAIT
        while len(heard) < lines * peers and time.monotonic() < deadline:
            if model is CallbackModel.EVOKED:
                rti.evoke_multiple_callbacks(0.005, 0.05)
            else:
                time.sleep(0.002)
        results[name] = heard
        rti.resign_federation_execution(ResignAction.NO_ACTION)
        rti.disconnect()
    except BaseException as error:
        errors.append(error)
        ready.abort()


@pytest.mark.parametrize(
    "models",
    [
        (CallbackModel.EVOKED, CallbackModel.EVOKED),
        (CallbackModel.IMMEDIATE, CallbackModel.IMMEDIATE),
        (CallbackModel.EVOKED, CallbackModel.IMMEDIATE, CallbackModel.EVOKED, CallbackModel.IMMEDIATE),
    ],
    ids=["two evoked", "two immediate", "four mixed"],
)
def test_federates_on_their_own_python_threads_talk_to_each_other(
    federation: Federation, models: tuple[CallbackModel, ...]
) -> None:
    creator = federation.join("creator")
    lines = 200
    results: dict[str, list[str]] = {}
    errors: list[BaseException] = []
    ready = threading.Barrier(len(models))
    threads = [
        threading.Thread(
            target=chatter,
            args=(federation, f"f{index}", model, lines, len(models) - 1, ready, results, errors),
        )
        for index, model in enumerate(models)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(3 * WAIT)
    assert not any(thread.is_alive() for thread in threads), "a federate thread is stuck"
    assert errors == []
    for index in range(len(models)):
        heard = results[f"f{index}"]
        assert len(heard) == lines * (len(models) - 1)
        for peer in range(len(models)):
            if peer != index:
                # Everything a peer said arrived, in the order it was said.
                assert [line for line in heard if line.startswith(f"f{peer} ")] == [
                    f"f{peer} {number}" for number in range(lines)
                ]
    creator.rti.resign_federation_execution(ResignAction.NO_ACTION)


def test_services_from_many_threads_while_callbacks_are_delivered() -> None:
    """Threads hammer one ambassador with services while its delivery thread runs Python callbacks."""
    count = 0

    def counting(callback: callbacks.Callback) -> None:
        nonlocal count
        count += 1

    link, rti = mock(counting, CallbackModel.IMMEDIATE)
    rti.join_federation_execution("type", "federation")
    errors: list[BaseException] = []

    def caller() -> None:
        try:
            for _ in range(300):
                rti.query_logical_time()
                rti.get_object_class_handle("Vehicle")
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=caller) for _ in range(4)]
    for thread in threads:
        thread.start()
    for number in range(300):
        link.push_callback(str(number))
    for thread in threads:
        thread.join(3 * WAIT)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    wait_until(lambda: count == 300, "the 300 callbacks")
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    rti.disconnect()


# ---- Lifetime ----


def test_disconnect_releases_the_federate_ambassador() -> None:
    federate = Labels()
    reference = weakref.ref(federate)
    _, rti = mock(federate, CallbackModel.IMMEDIATE)
    del federate
    gc.collect()
    assert reference() is not None, "the ambassador keeps its federate ambassador alive while connected"
    rti.disconnect()
    gc.collect()
    assert reference() is None


def test_close_releases_the_federate_ambassador() -> None:
    federate = Labels()
    reference = weakref.ref(federate)
    _, rti = mock(federate, CallbackModel.IMMEDIATE)
    del federate
    gc.collect()
    assert reference() is not None
    rti.close()
    gc.collect()
    assert reference() is None


@pytest.mark.parametrize("model", list(CallbackModel))
def test_close_inside_a_callback_ends_the_connection_at_once(model: CallbackModel) -> None:
    seen: list[str] = []
    finished = threading.Event()

    def leave(callback: callbacks.Callback) -> None:
        assert isinstance(callback, callbacks.SynchronizationPointRegistrationSucceeded)
        seen.append(callback.synchronization_point_label)
        rti.close()
        try:
            rti.list_federation_executions()
        except microrti.NotConnected:
            seen.append("NotConnected")
        finished.set()

    link, rti = mock(leave, model)
    link.push_callback("one")
    link.push_callback("two")
    if model is CallbackModel.EVOKED:
        assert rti.evoke_multiple_callbacks_counted(0.0, WAIT).delivered == 1
    assert finished.wait(WAIT)
    wait_until(lambda: not rti.is_connected(), "the end of the connection")
    # The second callback is never delivered; the first one succeeded.
    time.sleep(0.05)
    assert seen == ["one", "NotConnected"]
    assert link.callback_responses() == [None]


@pytest.mark.parametrize("model", list(CallbackModel))
def test_a_cycle_through_a_handle_with_a_call_timeout_is_collected(model: CallbackModel) -> None:
    class Holding(FederateAmbassador):
        def __init__(self, rti: RtiAmbassador) -> None:
            self.rti = rti

    link = _native._MockLink()
    rti = link.ambassador()
    # The federate ambassador holds the only reference to the handle, which holds its origin.
    federate = Holding(rti.with_call_timeout(WAIT))
    federate.rti.connect(federate, model)
    link.push_callback("before")
    if model is CallbackModel.EVOKED:
        federate.rti.evoke_multiple_callbacks(0.0, WAIT)
    wait_until(lambda: link.callback_responses() == [None], "the callback response")
    reference = weakref.ref(federate)
    del federate, rti
    gc.collect()
    assert reference() is None
    # The connection was released with the last handle: nothing is delivered any more.
    link.push_callback("after")
    time.sleep(0.05)
    assert link.callback_responses() == [None]


def test_keyboard_interrupt_leaves_the_evoke_of_a_handle_with_a_call_timeout() -> None:
    def stop(callback: callbacks.Callback) -> None:
        raise KeyboardInterrupt

    link, rti = mock(stop, CallbackModel.EVOKED)
    bounded = rti.with_call_timeout(WAIT)
    link.push_callback("stop")
    with pytest.raises(KeyboardInterrupt):
        bounded.evoke_callback(WAIT)


@pytest.mark.parametrize("model", list(CallbackModel))
def test_a_forgotten_connection_is_collected_with_its_cycle(model: CallbackModel) -> None:
    """A federate ambassador that holds its RTI ambassador is a cycle through native code."""

    class Holding(FederateAmbassador):
        def __init__(self, rti: RtiAmbassador) -> None:
            self.rti = rti

    link = _native._MockLink()
    rti = link.ambassador()
    federate = Holding(rti)
    rti.connect(federate, model)
    link.push_callback("before")
    if model is CallbackModel.EVOKED:
        rti.evoke_multiple_callbacks(0.0, WAIT)
    wait_until(lambda: link.callback_responses() == [None], "the callback response")
    references = weakref.ref(federate)
    del federate, rti
    gc.collect()
    assert references() is None
    # Dropping the ambassador released the connection: the link is closed and nothing is delivered.
    link.push_callback("after")
    time.sleep(0.05)
    assert link.callback_responses() == [None]


def test_dropping_an_ambassador_while_its_delivery_thread_is_busy_does_not_deadlock() -> None:
    entered = threading.Event()
    release = threading.Event()

    def slow(callback: callbacks.Callback) -> None:
        entered.set()
        release.wait(WAIT)

    link, rti = mock(slow, CallbackModel.IMMEDIATE)
    link.push_callback("slow")
    assert entered.wait(WAIT)
    threading.Timer(0.1, release.set).start()
    started = time.monotonic()
    del rti  # joins the delivery thread, which needs the interpreter to finish the callback
    gc.collect()
    assert time.monotonic() - started < WAIT / 2
    assert release.is_set()


def run_script(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", textwrap.dedent(script)],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_the_interpreter_exits_cleanly_with_a_live_immediate_connection() -> None:
    """A script that forgets to disconnect must still end, with callbacks arriving until the end."""
    finished = run_script(
        f"""
        import microrti, threading
        from microrti import CallbackModel, EmbeddedRti
        embedded = EmbeddedRti(tick_period=0.001)
        heard = threading.Event()
        listener = embedded.ambassador()
        listener.connect(lambda callback: heard.set(), CallbackModel.IMMEDIATE)
        listener.create_federation_execution("Exit", {str(FOM)!r})
        listener.join_federation_execution("listener", "Exit")
        hail = listener.get_interaction_class_handle("Hail")
        listener.subscribe_interaction_class(hail)
        talker = embedded.ambassador()
        talker.connect(None, CallbackModel.IMMEDIATE)
        talker.join_federation_execution("talker", "Exit")
        talker.publish_interaction_class(hail)
        def talk():
            while True:
                talker.send_interaction(hail, {{}})
        threading.Thread(target=talk, daemon=True).start()
        assert heard.wait(10)
        print("leaving")
        """
    )
    assert finished.returncode == 0, finished.stderr
    assert finished.stdout.strip() == "leaving"
    assert "Fatal" not in finished.stderr and "panicked" not in finished.stderr


def test_sys_exit_in_an_evoked_callback_ends_the_script() -> None:
    finished = run_script(
        """
        import sys
        from microrti import CallbackModel, _native
        link = _native._MockLink()
        rti = link.ambassador()
        def leave(callback):
            sys.exit(7)
        rti.connect(leave, CallbackModel.EVOKED)
        link.push_callback("go")
        rti.evoke_multiple_callbacks(0.0, 10.0)
        print("not reached")
        """
    )
    assert finished.returncode == 7, finished.stderr
    assert finished.stdout == ""


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signals")
@pytest.mark.parametrize("call", ["rti.evoke_callback(60.0)", "rti.evoke_multiple_callbacks(60.0, 60.0)"])
def test_ctrl_c_interrupts_a_long_evoke(call: str) -> None:
    script = f"""
        import sys
        from microrti import CallbackModel, EmbeddedRti
        rti = EmbeddedRti().ambassador()
        rti.connect(None, CallbackModel.EVOKED)
        try:
            print("waiting", flush=True)
            {call}
        except KeyboardInterrupt:
            print("interrupted", flush=True)
            sys.exit(3)
        """
    process = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "waiting"
        started = time.monotonic()
        process.send_signal(signal.SIGINT)
        output, errors = process.communicate(timeout=WAIT)
    finally:
        process.kill()
        process.wait()
    assert (process.returncode, output.strip()) == (3, "interrupted"), errors
    assert time.monotonic() - started < WAIT


def test_embedded_rti_outlives_its_python_object() -> None:
    rti = EmbeddedRti().ambassador()
    gc.collect()
    rti.connect(None, CallbackModel.EVOKED)
    rti.list_federation_executions()
    rti.disconnect()
