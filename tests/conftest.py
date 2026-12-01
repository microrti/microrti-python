"""Shared fixtures: the test FOM, an embedded RTI and federates that record their callbacks."""

from __future__ import annotations

import contextlib
import itertools
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TypeVar

import microrti
import pytest
from microrti import CallbackModel, EmbeddedRti, FederateAmbassador, ResignAction, RtiAmbassador, callbacks

FOM = Path(__file__).parent / "fom" / "Fleet.xml"
WAIT = 10.0
"""Longest time a test waits for something that must happen. Only a failing test waits that long."""

T = TypeVar("T")
_names = itertools.count(1)


class Recorder(FederateAmbassador):
    """A federate ambassador that keeps every callback value, in the order of delivery."""

    def __init__(self) -> None:
        self.received: list[callbacks.Callback] = []
        self.arrived = threading.Condition()

    def handle_callback(self, callback: callbacks.Callback) -> None:
        with self.arrived:
            self.received.append(callback)
            self.arrived.notify_all()
        super().handle_callback(callback)

    def of(self, kind: type[T]) -> list[T]:
        with self.arrived:
            return [callback for callback in self.received if isinstance(callback, kind)]


class Federate:
    """One federate: an RTI ambassador, its recorder and helpers that wait for callbacks."""

    def __init__(self, rti: RtiAmbassador, recorder: Recorder, model: CallbackModel) -> None:
        self.rti = rti
        self.recorder = recorder
        self.model = model
        self.joined_as: microrti.FederateHandle | None = None

    @property
    def handle(self) -> microrti.FederateHandle:
        """The handle of the federate, once it has joined."""
        assert self.joined_as is not None
        return self.joined_as

    def pump(self, seconds: float = 0.0) -> None:
        """Lets callbacks arrive: evokes them in the EVOKED model, waits in the IMMEDIATE model."""
        if self.model is CallbackModel.EVOKED:
            self.rti.evoke_multiple_callbacks(seconds, seconds + 1.0)
        else:
            with self.recorder.arrived:
                self.recorder.arrived.wait(seconds)

    def wait_for(self, kind: type[T], accept: Callable[[T], bool] = lambda _: True, start: int = 0) -> T:
        """The first callback of the given class (after position `start`) that `accept` takes."""
        deadline = time.monotonic() + WAIT
        while True:
            with self.recorder.arrived:
                for callback in self.recorder.received[start:]:
                    if isinstance(callback, kind) and accept(callback):
                        return callback
            if time.monotonic() >= deadline:
                seen = [type(callback).__name__ for callback in self.recorder.received]
                raise AssertionError(f"no {kind.__name__} callback arrived; received {seen}")
            self.pump(0.01)

    def mark(self) -> int:
        """Position after the callbacks received so far, for `wait_for(start=...)`."""
        with self.recorder.arrived:
            return len(self.recorder.received)

    def settle(self) -> None:
        """Delivers what is immediately available."""
        if self.model is CallbackModel.EVOKED:
            while self.rti.evoke_multiple_callbacks(0.0, 1.0):
                pass


class Federation:
    """A federation execution on an embedded RTI and the federates the test joined."""

    def __init__(self, rti: EmbeddedRti, name: str) -> None:
        self.embedded = rti
        self.name = name
        self.federates: list[Federate] = []
        self.created = False

    def connect(self, model: CallbackModel = CallbackModel.EVOKED) -> Federate:
        recorder = Recorder()
        rti = self.embedded.ambassador()
        rti.connect(recorder, model)
        federate = Federate(rti, recorder, model)
        self.federates.append(federate)
        return federate

    def join(
        self, name: str, model: CallbackModel = CallbackModel.EVOKED, time_name: str | None = None
    ) -> Federate:
        federate = self.connect(model)
        if not self.created:
            if time_name is None:
                federate.rti.create_federation_execution(self.name, FOM)
            else:
                federate.rti.create_federation_execution_with_time(self.name, FOM, time_name)
            self.created = True
        joined = federate.rti.join_federation_execution_with_name(name, "test", self.name)
        federate.joined_as = joined.federate_handle
        return federate

    def close(self) -> None:
        for federate in self.federates:
            with contextlib.suppress(microrti.RtiError):
                federate.rti.resign_federation_execution(ResignAction.NO_ACTION)
        for federate in self.federates:
            with contextlib.suppress(microrti.RtiError):
                federate.rti.destroy_federation_execution(self.name)
            with contextlib.suppress(microrti.RtiError):
                federate.rti.disconnect()


@pytest.fixture
def embedded() -> EmbeddedRti:
    return EmbeddedRti(tick_period=0.01)


@pytest.fixture
def federation(embedded: EmbeddedRti) -> Iterator[Federation]:
    federation = Federation(embedded, f"Fleet{next(_names)}")
    yield federation
    federation.close()
