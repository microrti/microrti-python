#!/usr/bin/env python3
"""Time management (clause 8): a time-regulating federate paces a time-constrained one.

The `clock` federate sends one timestamped interaction per step and advances its logical time. The
`follower` asks to advance further than the clock has promised, so the RTI grants it time only as the
clock moves on, and delivers every interaction in timestamp order before the grant that passes it.

Both federates run in this script on an embedded RTI, each on its own thread, with the IMMEDIATE callback
model: callbacks arrive on a thread of the RTI ambassador and wake the federate through a condition.

    python examples/time_management.py
"""

from __future__ import annotations

import threading
from pathlib import Path

import microrti
from microrti import CallbackModel, EmbeddedRti, FederateAmbassador, HLAfloat64Interval, ResignAction
from microrti.encoding import decode, encode

FOM = Path(__file__).parent / "fom" / "Chat.xml"
FEDERATION = "Clockwork"
STEPS = 5
LOOKAHEAD = 1.0


class TimedFederate(FederateAmbassador):
    """Keeps the logical time the RTI granted and lets the federate wait for the next grant."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.changed = threading.Condition()
        self.granted: microrti.LogicalTime | None = None
        self.enabled = False

    def time_regulation_enabled(self, time: microrti.LogicalTime) -> None:
        self._enabled()

    def time_constrained_enabled(self, time: microrti.LogicalTime) -> None:
        self._enabled()

    def _enabled(self) -> None:
        with self.changed:
            self.enabled = True
            self.changed.notify_all()

    def time_advance_grant(self, time: microrti.LogicalTime) -> None:
        with self.changed:
            self.granted = time
            self.changed.notify_all()

    def receive_interaction_with_time(
        self,
        interaction_class: microrti.InteractionClassHandle,
        parameter_values: dict[microrti.ParameterHandle, bytes],
        user_supplied_tag: bytes,
        transportation_type: microrti.TransportationTypeHandle,
        producing_federate: microrti.FederateHandle,
        sent_regions: list[dict[microrti.DimensionHandle, microrti.RangeBounds]] | None,
        time: microrti.LogicalTime,
        sent_order_type: microrti.OrderType,
        received_order_type: microrti.OrderType,
        retraction: microrti.MessageRetractionHandle | None,
    ) -> None:
        words = [decode("HLAunicodeString", value) for value in parameter_values.values()]
        print(f"{self.name}: at {time} received {' '.join(sorted(words))} ({received_order_type.name})")

    def wait_until_enabled(self) -> None:
        with self.changed:
            assert self.changed.wait_for(lambda: self.enabled, timeout=10)

    def wait_for_grant(self) -> microrti.LogicalTime:
        with self.changed:
            assert self.changed.wait_for(lambda: self.granted is not None, timeout=10)
            granted, self.granted = self.granted, None
            assert granted is not None
            return granted


def join(embedded: EmbeddedRti, name: str) -> tuple[microrti.RtiAmbassador, TimedFederate]:
    federate = TimedFederate(name)
    rti = embedded.ambassador()
    rti.connect(federate, CallbackModel.IMMEDIATE)
    rti.join_federation_execution_with_name(name, "example", FEDERATION)
    return rti, federate


def clock(embedded: EmbeddedRti, ready: threading.Barrier) -> None:
    rti, federate = join(embedded, "clock")
    communication = rti.get_interaction_class_handle("Communication")
    message = rti.get_parameter_handle(communication, "Message")
    rti.publish_interaction_class(communication)
    rti.change_interaction_order_type(communication, microrti.OrderType.TIMESTAMP)
    rti.enable_time_regulation(HLAfloat64Interval(LOOKAHEAD))
    federate.wait_until_enabled()
    ready.wait(10)
    for step in range(1, STEPS + 1):
        # A regulating federate may send no earlier than its time plus its lookahead.
        timestamp = float(rti.query_logical_time()) + float(rti.query_lookahead())
        rti.send_interaction_with_time(
            communication, {message: encode("HLAunicodeString", f"tick {step}")}, b"", timestamp
        )
        rti.time_advance_request(float(step))
        print(f"clock: granted {federate.wait_for_grant()}")
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    rti.disconnect()


def follower(embedded: EmbeddedRti, ready: threading.Barrier) -> None:
    rti, federate = join(embedded, "follower")
    communication = rti.get_interaction_class_handle("Communication")
    rti.subscribe_interaction_class(communication)
    rti.enable_time_constrained()
    federate.wait_until_enabled()
    ready.wait(10)
    # Plain numbers are logical times of the representation of the federation execution.
    rti.time_advance_request(STEPS)
    print(f"follower: granted {federate.wait_for_grant()}")
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    rti.disconnect()


def main() -> None:
    embedded = EmbeddedRti()
    creator = embedded.ambassador()
    creator.connect(None, CallbackModel.EVOKED)
    creator.create_federation_execution_with_time(FEDERATION, FOM, "HLAfloat64Time")

    ready = threading.Barrier(2)
    threads = [
        threading.Thread(target=clock, args=(embedded, ready)),
        threading.Thread(target=follower, args=(embedded, ready)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    creator.destroy_federation_execution(FEDERATION)
    creator.disconnect()
    print("done")


if __name__ == "__main__":
    main()
