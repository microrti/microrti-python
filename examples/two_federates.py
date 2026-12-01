#!/usr/bin/env python3
"""Two federates in one script, on an RTI embedded in the process: no server to start.

A publisher registers an object instance and updates an attribute; a subscriber, written as a
`FederateAmbassador` subclass, discovers the object and reflects the update. Run it:

    python examples/two_federates.py
"""

from __future__ import annotations

from pathlib import Path

import microrti
from microrti import CallbackModel, EmbeddedRti, FederateAmbassador, ResignAction
from microrti.encoding import decode, encode

FOM = Path(__file__).parent / "fom" / "Chat.xml"


class Listener(FederateAmbassador):
    """Prints who is in the room. Only the callbacks of interest are overridden."""

    def __init__(self) -> None:
        self.names: dict[microrti.ObjectInstanceHandle, str] = {}

    def discover_object_instance(
        self,
        object_instance: microrti.ObjectInstanceHandle,
        object_class: microrti.ObjectClassHandle,
        object_instance_name: str,
        producing_federate: microrti.FederateHandle,
    ) -> None:
        print(f"listener: discovered the object instance {object_instance_name}")

    def reflect_attribute_values(
        self,
        object_instance: microrti.ObjectInstanceHandle,
        attribute_values: dict[microrti.AttributeHandle, bytes],
        user_supplied_tag: bytes,
        transportation_type: microrti.TransportationTypeHandle,
        producing_federate: microrti.FederateHandle,
        sent_regions: list[dict[microrti.DimensionHandle, microrti.RangeBounds]] | None,
    ) -> None:
        for value in attribute_values.values():
            self.names[object_instance] = decode("HLAunicodeString", value)
            print(f"listener: its name is {self.names[object_instance]}")


def main() -> None:
    embedded = EmbeddedRti()

    # The first federate creates the federation execution; callbacks are ignored (None).
    speaker = embedded.ambassador()
    speaker.connect(None, CallbackModel.EVOKED)
    speaker.create_federation_execution("Room", FOM)
    speaker.join_federation_execution_with_name("speaker", "example", "Room")

    # The second federate receives its callbacks when it evokes them.
    listener_ambassador = Listener()
    listener = embedded.ambassador()
    listener.connect(listener_ambassador, CallbackModel.EVOKED)
    listener.join_federation_execution_with_name("listener", "example", "Room")

    # Handles come from the RTI, by the names of the FOM.
    participant = speaker.get_object_class_handle("Participant")
    name = speaker.get_attribute_handle(participant, "Name")
    speaker.publish_object_class_attributes(participant, {name})
    listener.subscribe_object_class_attributes(participant, {name})

    alice = speaker.register_object_instance(participant)
    speaker.update_attribute_values(alice, {name: encode("HLAunicodeString", "Alice")})

    # EVOKED model: the callbacks run here, on this thread.
    while not listener_ambassador.names:
        listener.evoke_multiple_callbacks(0.01, 0.1)

    for rti in (speaker, listener):
        rti.resign_federation_execution(ResignAction.DELETE_OBJECTS_THEN_DIVEST)
    speaker.destroy_federation_execution("Room")
    for rti in (speaker, listener):
        rti.disconnect()
    print("done")


if __name__ == "__main__":
    main()
