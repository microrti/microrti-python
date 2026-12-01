#!/usr/bin/env python3
"""A chat room on an HLA 4 federation execution: the smallest useful federate.

Every line read from the standard input is sent as an interaction of class Communication; the lines of
the other participants are printed as `<name> text`. Each participant registers one object instance of
class Participant, so that the others see `* name joined` and `* name left`.

The program uses the FOM module and the conventions of the `chat` example of MicroRTI (Rust), so both
can sit in the same room:

    microrti --listen tcp://127.0.0.1:15164          start an RTI (another terminal)
    python examples/chat.py --name alice             join the room `Chat` of the RTI on this machine
    python examples/chat.py --name bob --rti ws://rti.example:8080

Leave with the end of the input (Ctrl-D) or with Ctrl-C.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import queue
import sys
import threading
from pathlib import Path

import microrti
from microrti import CallbackModel, ResignAction, RtiAmbassador, callbacks
from microrti.encoding import decode, encode

FOM = Path(__file__).parent / "fom" / "Chat.xml"
ANSWER_TIMEOUT = 10.0


def say(line: str) -> None:
    print(line, flush=True)


def text_of(value: bytes | None) -> str:
    if value is None:
        return "(missing)"
    try:
        return str(decode("HLAunicodeString", value))
    except microrti.CouldNotDecode as error:
        return f"(not an HLAunicodeString: {error})"


class Room:
    """One participant: the connection, the handles of the FOM and the callbacks waiting to be handled."""

    def __init__(self, rti_address: str, federation: str, name: str, model: CallbackModel) -> None:
        self.federation = federation
        self.name = name
        self.model = model
        self.events: queue.Queue[callbacks.Callback] = queue.Queue()
        self.rti = RtiAmbassador()
        # The callbacks arrive as values; this works the same way in both callback models.
        self.rti.connect_with_configuration(self.events.put, model, rti_address)

    def next_callback(self, timeout: float) -> callbacks.Callback | None:
        """The next callback, waiting up to `timeout` seconds for it."""
        if self.model is CallbackModel.EVOKED and self.events.empty():
            self.rti.evoke_callback(timeout)
            timeout = 0.0
        try:
            return self.events.get(timeout=timeout) if timeout > 0 else self.events.get_nowait()
        except queue.Empty:
            return None

    def enter(self) -> None:
        with contextlib.suppress(microrti.FederationExecutionAlreadyExists):
            self.rti.create_federation_execution(self.federation, FOM)
        self.rti.join_federation_execution_with_name(self.name, "chat", self.federation)

    def leave(self) -> bool:
        """Resigns and disconnects. Returns whether this participant was the last and closed the room."""
        self.rti.resign_federation_execution(ResignAction.CANCEL_THEN_DELETE_THEN_DIVEST)
        try:
            self.rti.destroy_federation_execution(self.federation)
            closed = True
        except (microrti.FederatesCurrentlyJoined, microrti.FederationExecutionDoesNotExist):
            closed = False
        self.rti.disconnect()
        return closed

    def register(self, participant: microrti.ObjectClassHandle) -> microrti.ObjectInstanceHandle:
        """Registers the participant object, named after the participant when the name is free."""
        try:
            self.rti.reserve_object_instance_name(self.name)
        except microrti.RtiError:
            return self.rti.register_object_instance(participant)
        waited = 0.0
        while waited < ANSWER_TIMEOUT:
            match self.next_callback(0.05):
                case callbacks.ObjectInstanceNameReservationSucceeded(object_instance_name=self.name):
                    return self.rti.register_object_instance_with_name(participant, self.name)
                case callbacks.ObjectInstanceNameReservationFailed(object_instance_name=self.name):
                    return self.rti.register_object_instance(participant)
                case None:
                    waited += 0.05
                case _:
                    pass
        raise TimeoutError("no answer to the reservation of the object instance name")

    def converse(self, rti_address: str, lines: queue.Queue[str | None], stop: threading.Event) -> None:
        rti = self.rti
        participant = rti.get_object_class_handle("Participant")
        name_attribute = rti.get_attribute_handle(participant, "Name")
        communication = rti.get_interaction_class_handle("Communication")
        sender = rti.get_parameter_handle(communication, "Sender")
        message = rti.get_parameter_handle(communication, "Message")

        rti.publish_object_class_attributes(participant, {name_attribute})
        rti.publish_interaction_class(communication)
        me = self.register(participant)
        my_name = {name_attribute: encode("HLAunicodeString", self.name)}
        rti.update_attribute_values(me, my_name)

        # Listening starts with the interactions, so that whoever is announced below can be heard already.
        rti.subscribe_interaction_class(communication)
        rti.subscribe_object_class_attributes(participant, {name_attribute})
        say(
            f"* {self.name} joined {self.federation} at {rti_address}; "
            "type a line to say it, end the input (Ctrl-D) to leave"
        )

        room: dict[microrti.ObjectInstanceHandle, str] = {}
        while not stop.is_set():
            try:
                while True:
                    line = lines.get_nowait()
                    if line is None:
                        stop.set()
                        break
                    said = {
                        sender: encode("HLAunicodeString", self.name),
                        message: encode("HLAunicodeString", line),
                    }
                    rti.send_interaction(communication, said)
            except queue.Empty:
                pass
            match self.next_callback(0.02):
                case callbacks.DiscoverObjectInstance(object_instance=instance, object_instance_name=who):
                    say(f"* {who} joined")
                    room[instance] = who
                case callbacks.ReflectAttributeValues(object_instance=instance, attribute_values=values):
                    # A participant whose object could not be named after it tells its name here.
                    if name_attribute in values and instance in room:
                        told = text_of(values[name_attribute])
                        if room[instance] != told:
                            say(f"* {room[instance]} is {told}")
                            room[instance] = told
                case callbacks.ReceiveInteraction(interaction_class=heard, parameter_values=values) if (
                    heard == communication
                ):
                    say(f"<{text_of(values.get(sender))}> {text_of(values.get(message))}")
                case callbacks.RemoveObjectInstance(object_instance=instance):
                    if instance in room:
                        say(f"* {room.pop(instance)} left")
                case callbacks.ProvideAttributeValueUpdate(object_instance=instance) if instance == me:
                    rti.update_attribute_values(me, my_name)
                case callbacks.ConnectionLost(fault_description=fault):
                    raise ConnectionError(fault)
                case _:
                    pass
        rti.delete_object_instance(me)


def read_lines(lines: queue.Queue[str | None]) -> None:
    """Reads the standard input on a thread of its own; `None` marks the end of the input."""
    for line in sys.stdin:
        lines.put(line.rstrip("\n"))
    lines.put(None)


def main() -> int:
    parser = argparse.ArgumentParser(description="A chat room on an HLA 4 federation execution")
    parser.add_argument("--rti", default="tcp://localhost:15164", help="address of the RTI")
    parser.add_argument("--federation", default="Chat", help="name of the federation execution: the room")
    parser.add_argument("--name", default=getpass.getuser(), help="your name in the room")
    parser.add_argument(
        "--callback-model",
        choices=["immediate", "evoked"],
        default="immediate",
        help="how callbacks are delivered: on a thread of the RTI ambassador, or evoked by the main loop",
    )
    options = parser.parse_args()
    model = CallbackModel[options.callback_model.upper()]

    lines: queue.Queue[str | None] = queue.Queue()
    stop = threading.Event()
    try:
        room = Room(options.rti, options.federation, options.name, model)
        room.enter()
    except microrti.RtiError as error:
        print(f"chat: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    threading.Thread(target=read_lines, args=(lines,), daemon=True).start()
    status = 0
    try:
        room.converse(options.rti, lines, stop)
    except KeyboardInterrupt:
        pass
    except (microrti.RtiError, ConnectionError, TimeoutError) as error:
        print(f"chat: {type(error).__name__}: {error}", file=sys.stderr)
        status = 1
    try:
        closed = room.leave()
        say(f"* left {options.federation}{'; the room is closed' if closed else ''}")
    except microrti.RtiError as error:
        print(f"chat: {type(error).__name__}: {error}", file=sys.stderr)
        status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
