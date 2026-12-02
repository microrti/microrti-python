"""Federates over the network: the Python client against the real `microrti` binary on every transport,
and a Python federate in the same room as the `chat` federate written in Rust.

The binaries come from the repository of MicroRTI checked out next to this one (built into this
repository's `target/` directory, nothing is written there), or from the environment variables
`MICRORTI_BIN` and `MICRORTI_CHAT_BIN`. Without either, the tests are skipped.
"""

from __future__ import annotations

import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import microrti
import pytest
from microrti import (
    AdditionalSettingsResultCode,
    CallbackModel,
    ConfigurationResult,
    Credentials,
    FomModule,
    ResignAction,
    RtiAmbassador,
    RtiConfiguration,
    callbacks,
)
from microrti.encoding import decode, encode

from .conftest import FOM, WAIT, Federate, Recorder

ROOT = Path(__file__).parent.parent
RUST_REPOSITORY = ROOT.parent / "microrti"
CHAT_EXAMPLE = ROOT / "examples" / "chat.py"


@pytest.fixture(scope="session")
def binaries() -> dict[str, Path]:
    """Paths of the `microrti` and `chat` binaries."""
    from_environment = {
        "microrti": os.environ.get("MICRORTI_BIN"),
        "chat": os.environ.get("MICRORTI_CHAT_BIN"),
    }
    if all(from_environment.values()):
        return {name: Path(path) for name, path in from_environment.items() if path}
    if not (RUST_REPOSITORY / "Cargo.toml").is_file():
        pytest.skip(
            "no MicroRTI binaries: set MICRORTI_BIN and MICRORTI_CHAT_BIN, or check out the repository"
        )
    cargo = shutil.which("cargo")
    if cargo is None:
        pytest.skip("cargo is not installed: cannot build the MicroRTI binaries")
    target = ROOT / "target" / "rust-repository"
    build = [cargo, "build", "--locked", "--manifest-path", str(RUST_REPOSITORY / "Cargo.toml")]
    build += ["-p", "microrti", "-p", "microrti-examples", "--bin", "microrti", "--bin", "chat"]
    build += ["--target-dir", str(target)]
    subprocess.run(build, check=True, capture_output=True)
    suffix = ".exe" if sys.platform == "win32" else ""
    return {name: target / "debug" / (name + suffix) for name in ("microrti", "chat")}


class Process:
    """A child process whose output lines are read by threads, so that a test can wait for one."""

    def __init__(self, command: list[str], environment: dict[str, str] | None = None) -> None:
        self.command = command
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONUNBUFFERED": "1", **(environment or {})},
        )
        self.lines: queue.Queue[str] = queue.Queue()
        self.seen: list[str] = []
        self.errors: list[str] = []
        threading.Thread(target=self._read, args=(self.process.stdout, self.lines.put), daemon=True).start()
        threading.Thread(
            target=self._read, args=(self.process.stderr, self.errors.append), daemon=True
        ).start()

    @staticmethod
    def _read(stream: object, sink: Callable[[str], object]) -> None:
        for line in stream:  # type: ignore[attr-defined]
            sink(line.rstrip("\n"))

    def expect_line(self, what: str, accept: Callable[[str], bool]) -> str:
        """The next output line `accept` takes; the lines before it are skipped."""
        deadline = time.monotonic() + 3 * WAIT
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise AssertionError(
                    f"{self.command[0]}: no line for {what}; output so far {self.seen}, errors {self.errors}"
                ) from None
            self.seen.append(line)
            if accept(line):
                return line

    def say(self, line: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def close_input(self) -> None:
        assert self.process.stdin is not None
        self.process.stdin.close()

    def finish(self) -> int:
        return self.process.wait(3 * WAIT)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(WAIT)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()


class Rti:
    """A running `microrti` process and the addresses it listens on, by transport."""

    def __init__(self, process: Process, transports: list[str]) -> None:
        self.process = process
        self.addresses: dict[str, str] = {}
        for _ in transports:
            line = process.expect_line("a listener", lambda line: line.startswith("listening on "))
            address = line.removeprefix("listening on ")
            self.addresses[address.split("://")[0]] = address


@pytest.fixture
def start_rti(binaries: dict[str, Path]) -> Iterator[Callable[..., Rti]]:
    started: list[Process] = []

    def start(
        *transports: str, options: tuple[str, ...] = (), environment: dict[str, str] | None = None
    ) -> Rti:
        command = [str(binaries["microrti"]), "--log-level", "warn", *options]
        for transport in transports:
            command += ["--listen", f"{transport}://127.0.0.1:0"]
        process = Process(command, environment)
        started.append(process)
        return Rti(process, list(transports))

    yield start
    for process in started:
        process.stop()


def connect(address: str, model: CallbackModel, settings: str = "") -> Federate:
    recorder = Recorder()
    rti = RtiAmbassador()
    rti.connect_with_configuration(recorder, model, RtiConfiguration(address, additional_settings=settings))
    return Federate(rti, recorder, model)


@pytest.mark.parametrize(
    ("transport", "model"),
    [
        ("tcp", CallbackModel.EVOKED),
        ("tcp", CallbackModel.IMMEDIATE),
        ("ws", CallbackModel.EVOKED),
        ("tls", CallbackModel.IMMEDIATE),
        ("wss", CallbackModel.EVOKED),
    ],
)
def test_two_python_federates_through_the_server(
    start_rti: Callable[..., Rti], transport: str, model: CallbackModel
) -> None:
    options = ("--tls-self-signed",) if transport in ("tls", "wss") else ()
    address = start_rti(transport, options=options).addresses[transport]
    owner, watcher = connect(address, model), connect(address, model)
    owner.rti.create_federation_execution("Network", FOM)
    owner.joined_as = owner.rti.join_federation_execution_with_name(
        "owner", "test", "Network"
    ).federate_handle
    watcher.rti.join_federation_execution_with_name("watcher", "test", "Network")
    vehicle = owner.rti.get_object_class_handle("Vehicle")
    name = owner.rti.get_attribute_handle(vehicle, "Name")
    hail = owner.rti.get_interaction_class_handle("Hail")
    text = owner.rti.get_parameter_handle(hail, "Text")
    # Handles are the same bytes for every federate of the federation execution.
    assert watcher.rti.get_object_class_handle("Vehicle") == vehicle

    owner.rti.publish_object_class_attributes(vehicle, {name})
    owner.rti.publish_interaction_class(hail)
    watcher.rti.subscribe_object_class_attributes(vehicle, {name})
    watcher.rti.subscribe_interaction_class(hail)
    car = owner.rti.register_object_instance(vehicle)
    discovered = watcher.wait_for(callbacks.DiscoverObjectInstance)
    assert discovered.object_instance == car and discovered.producing_federate == owner.handle
    owner.rti.update_attribute_values(car, {name: encode("HLAunicodeString", "über das Netz")}, b"tag")
    reflected = watcher.wait_for(callbacks.ReflectAttributeValues)
    assert decode("HLAunicodeString", reflected.attribute_values[name]) == "über das Netz"
    assert reflected.user_supplied_tag == b"tag"
    big = bytes(range(256)) * 400
    owner.rti.send_interaction(hail, {text: big})
    assert watcher.wait_for(callbacks.ReceiveInteraction).parameter_values == {text: big}

    # A time-managed exchange through the wire: logical times travel in both directions.
    owner.rti.enable_time_regulation(1.0)
    assert owner.wait_for(callbacks.TimeRegulationEnabled).time == microrti.HLAfloat64Time(0.0)
    owner.rti.time_advance_request(2.5)
    assert owner.wait_for(callbacks.TimeAdvanceGrant).time == microrti.HLAfloat64Time(2.5)
    assert owner.rti.query_logical_time() == microrti.HLAfloat64Time(2.5)

    with pytest.raises(microrti.FederatesCurrentlyJoined):
        watcher.rti.destroy_federation_execution("Network")
    owner.rti.resign_federation_execution(ResignAction.DELETE_OBJECTS)
    assert watcher.wait_for(callbacks.RemoveObjectInstance).object_instance == car
    watcher.rti.resign_federation_execution(ResignAction.NO_ACTION)
    watcher.rti.destroy_federation_execution("Network")
    owner.rti.disconnect()
    watcher.rti.disconnect()
    assert not owner.rti.is_connected()


def test_connection_failures(start_rti: Callable[..., Rti], tmp_path: Path) -> None:
    rti = start_rti("tcp", "tls", "wss", options=("--tls-self-signed",))
    ambassador = RtiAmbassador()
    # Nobody listens on a port the system has just given back.
    closed_port = rti.addresses["tcp"].rsplit(":", 1)[0] + ":1"
    with pytest.raises(microrti.ConnectionFailed):
        ambassador.connect_with_configuration(
            None,
            CallbackModel.EVOKED,
            RtiConfiguration(closed_port, additional_settings="FED_TIMEOUT_CONNECT=2"),
        )
    # Over TLS, a TLS line the federate side cannot use may be the trust anchors written wrong: rather than
    # connect without validating the certificate of the RTI, Connect fails and names the line. (An unusable
    # FED_* line does not fail Connect, see test_the_configuration_result_tells_what_the_federate_side_did.)
    for transport in ("tls", "wss"):
        for settings in ("TLS_TRUST_ANCHORS=", "TLS_TRUST_ANCHOR=/etc/rti/ca.pem"):
            key = settings.split("=")[0]
            with pytest.raises(microrti.ConnectionFailed, match=f"line 1: {key}:"):
                ambassador.connect_with_configuration(
                    None,
                    CallbackModel.EVOKED,
                    RtiConfiguration(rti.addresses[transport], additional_settings=settings),
                )
    # The certificate of the RTI does not chain to the trust anchors given: no connection.
    anchors = tmp_path / "anchors.pem"
    anchors.write_text(OTHER_CERTIFICATE)
    with pytest.raises(microrti.ConnectionFailed):
        ambassador.connect_with_configuration(
            None,
            CallbackModel.EVOKED,
            RtiConfiguration(rti.addresses["tls"], additional_settings=f"TLS_TRUST_ANCHORS={anchors}"),
        )
    assert not ambassador.is_connected()
    ambassador.connect_with_configuration(None, CallbackModel.EVOKED, rti.addresses["tls"])
    assert ambassador.is_connected()
    ambassador.disconnect()


def test_the_configuration_result_tells_what_the_federate_side_did(start_rti: Callable[..., Rti]) -> None:
    address = start_rti("tcp").addresses["tcp"]
    ambassador = RtiAmbassador()

    def connect_with(address: str, settings: str) -> ConfigurationResult:
        result = ambassador.connect_with_configuration(
            None, CallbackModel.EVOKED, RtiConfiguration(address, additional_settings=settings)
        )
        # Whatever the settings, the connection is made and serves (4.2).
        assert ambassador.is_connected()
        ambassador.create_federation_execution("Settings", FOM)
        ambassador.destroy_federation_execution("Settings")
        ambassador.disconnect()
        return result

    # The link reached the RTI at the address given, with or without the scheme.
    for given in (address, address.removeprefix("tcp://")):
        assert connect_with(given, "") == ConfigurationResult(
            False, True, AdditionalSettingsResultCode.SETTINGS_IGNORED, ""
        )
    # The settings of the federate side it applied are named; the RTI names those it ignores.
    applied = connect_with(address, "FED_INT_HEART=5\nFED_TIMEOUT_HEART=20\ncolor=blue")
    assert applied == ConfigurationResult(
        False,
        True,
        AdditionalSettingsResultCode.SETTINGS_APPLIED,
        "applied on the federate side: FED_INT_HEART, FED_TIMEOUT_HEART; "
        "additional settings ignored by the RTI: color",
    )
    # A line that cannot be used does not fail Connect: it is named, with its line and the reason, and
    # takes precedence over the lines applied.
    unknown = connect_with(address, "FED_INT_HEART=5\nFED_NO_SUCH_SETTING=1")
    assert unknown.additional_settings_result_code is AdditionalSettingsResultCode.SETTINGS_FAILED_TO_PARSE
    assert unknown.address_used
    assert unknown.message.startswith(
        "applied on the federate side: FED_INT_HEART; "
        "not usable on the federate side: line 2: FED_NO_SUCH_SETTING: unknown setting"
    )
    unreadable = connect_with(address, "FED_INT_HEART=soon")
    assert unreadable.additional_settings_result_code is AdditionalSettingsResultCode.SETTINGS_FAILED_TO_PARSE
    assert unreadable.message == (
        "not usable on the federate side: line 1: FED_INT_HEART: `soon` is not a number of seconds"
    )
    # Without TLS, a TLS line that cannot be used is a setting like the others (it fails Connect over TLS,
    # see test_connection_failures).
    misspelled = connect_with(address, "TLS_TRUST_ANCHOR=/etc/rti/ca.pem")
    assert misspelled.additional_settings_result_code is AdditionalSettingsResultCode.SETTINGS_FAILED_TO_PARSE
    assert "line 1: TLS_TRUST_ANCHOR: unknown setting" in misspelled.message


def test_the_server_reads_modules_named_by_url_unless_its_operator_restricts_it(
    start_rti: Callable[..., Rti], tmp_path: Path
) -> None:
    modules, outside = tmp_path / "modules", tmp_path / "outside"
    for directory in (modules, outside):
        directory.mkdir()
        shutil.copy(FOM, directory / "Fleet.xml")
    inside_url, outside_url = (modules / "Fleet.xml").as_uri(), (outside / "Fleet.xml").as_uri()

    def classes_of(rti: Rti, module: FomModule) -> str:
        """Creates a federation execution from `module` and returns the name of its class `Vehicle`."""
        ambassador = RtiAmbassador()
        ambassador.connect_with_configuration(None, CallbackModel.EVOKED, rti.addresses["tcp"])
        ambassador.create_federation_execution("ByUrl", module)
        ambassador.join_federation_execution_with_name("reader", "Reader", "ByUrl")
        name = ambassador.get_object_class_name(ambassador.get_object_class_handle("Vehicle"))
        ambassador.resign_federation_execution(ResignAction.NO_ACTION)
        ambassador.destroy_federation_execution("ByUrl")
        ambassador.disconnect()
        return name

    def refused(rti: Rti, module: FomModule) -> None:
        """The module is not read, as a FOM module nor as a MIM, and no federation execution is created."""
        ambassador = RtiAmbassador()
        ambassador.connect_with_configuration(None, CallbackModel.EVOKED, rti.addresses["tcp"])
        with pytest.raises(microrti.CouldNotOpenFOM):
            ambassador.create_federation_execution("ByUrl", module)
        with pytest.raises(microrti.CouldNotOpenMIM):
            ambassador.create_federation_execution_with_mim("ByUrl", [FomModule.file(FOM)], module)
        with pytest.raises(microrti.FederationExecutionDoesNotExist):
            ambassador.destroy_federation_execution("ByUrl")
        ambassador.disconnect()

    # By default the server reads every file: URL, wherever it leads; a path without a scheme is not a
    # URL, and without a directory a file: URL names an absolute path.
    default = start_rti("tcp")
    assert classes_of(default, FomModule.url(outside_url)) == "HLAobjectRoot.Vehicle"
    refused(default, FomModule.url(str(outside / "Fleet.xml")))
    refused(default, FomModule.url("file:Fleet.xml"))
    # `--fom-urls none`: no URL is read; a module sent by content is not concerned.
    closed = start_rti("tcp", options=("--fom-urls", "none"))
    refused(closed, FomModule.url(outside_url))
    assert classes_of(closed, FomModule.file(outside / "Fleet.xml")) == "HLAobjectRoot.Vehicle"
    # `--fom-url-directory`: the files inside the directory only, a relative file: URL relative to it.
    confined = start_rti("tcp", options=("--fom-url-directory", str(modules)))
    assert classes_of(confined, FomModule.url("file:Fleet.xml")) == "HLAobjectRoot.Vehicle"
    assert classes_of(confined, FomModule.url(inside_url)) == "HLAobjectRoot.Vehicle"
    refused(confined, FomModule.url(outside_url))
    refused(confined, FomModule.url("file:../outside/Fleet.xml"))
    refused(confined, FomModule.url("Fleet.xml"))


def test_password_over_the_network(start_rti: Callable[..., Rti]) -> None:
    rti = start_rti(
        "tcp",
        options=("--authorization", "true", "--password-env", "TEST_RTI_PASSWORD"),
        environment={"TEST_RTI_PASSWORD": "sésame"},
    )
    ambassador = RtiAmbassador()
    with pytest.raises(microrti.Unauthorized):
        ambassador.connect_with_configuration(None, CallbackModel.EVOKED, rti.addresses["tcp"])
    with pytest.raises(microrti.RtiError):
        ambassador.connect(
            None, CallbackModel.EVOKED, rti.addresses["tcp"], Credentials.plain_text_password("no")
        )
    ambassador.connect_with_configuration_and_credentials(
        None, CallbackModel.EVOKED, rti.addresses["tcp"], Credentials.plain_text_password("sésame")
    )
    assert ambassador.is_connected()
    ambassador.disconnect()


def test_the_federate_is_told_when_the_rti_goes_away(start_rti: Callable[..., Rti]) -> None:
    rti = start_rti("tcp")
    settings = "FED_TIMEOUT_RECONNECT=1\nFED_INT_RECONNECT=0.1\nFED_TIMEOUT_CONNECT=1"
    federate = connect(rti.addresses["tcp"], CallbackModel.IMMEDIATE, settings)
    federate.rti.create_federation_execution("Doomed", FOM)
    federate.rti.join_federation_execution("test", "Doomed")
    rti.process.process.kill()
    lost = federate.wait_for(callbacks.ConnectionLost)
    assert lost.fault_description
    assert not federate.rti.is_connected()
    with pytest.raises(microrti.NotConnected):
        federate.rti.query_logical_time()


@pytest.mark.parametrize("model", ["immediate", "evoked"])
def test_python_and_rust_chat_federates_share_a_room(
    start_rti: Callable[..., Rti], binaries: dict[str, Path], model: str
) -> None:
    address = start_rti("tcp").addresses["tcp"]
    processes: list[Process] = []
    try:
        # The Rust federate enters first and creates the room.
        alice = Process([str(binaries["chat"]), "--name", "alice", "--federation", "Lobby", "--rti", address])
        processes.append(alice)
        alice.expect_line("its own arrival", lambda line: line.startswith("* alice joined Lobby at "))
        bob = Process(
            [
                *(
                    sys.executable,
                    str(CHAT_EXAMPLE),
                    "--name",
                    "bob",
                    "--federation",
                    "Lobby",
                    "--rti",
                    address,
                ),
                *("--callback-model", model),
            ]
        )
        processes.append(bob)
        bob.expect_line("its own arrival", lambda line: line.startswith("* bob joined Lobby at "))
        bob.expect_line("bob discovers alice", lambda line: line == "* alice joined")
        alice.expect_line("alice discovers bob", lambda line: line == "* bob joined")

        alice.say("hello bob")
        bob.expect_line("what alice said", lambda line: line == "<alice> hello bob")
        bob.say("hi alice, how are you?")
        alice.expect_line("what bob said", lambda line: line == "<bob> hi alice, how are you?")
        bob.say("très bien ☕ = 1 + 1")
        alice.expect_line("a line beyond ASCII", lambda line: line == "<bob> très bien ☕ = 1 + 1")
        for number in range(50):
            alice.say(f"line {number}")
        for number in range(50):
            line = bob.expect_line("the next line of alice", lambda line: line.startswith("<alice> line"))
            assert line == f"<alice> line {number}"

        # A third participant, Python again, arrives late and still learns who is there.
        carol = Process(
            [sys.executable, str(CHAT_EXAMPLE), "--name", "carol", "--federation", "Lobby", "--rti", address]
        )
        processes.append(carol)
        carol.expect_line("its own arrival", lambda line: line.startswith("* carol joined Lobby at "))
        arrived = {
            carol.expect_line("a participant", lambda line: line.endswith(" joined")) for _ in range(2)
        }
        assert arrived == {"* alice joined", "* bob joined"}
        alice.expect_line("alice discovers carol", lambda line: line == "* carol joined")
        carol.close_input()
        alice.expect_line("carol leaving", lambda line: line == "* carol left")
        assert carol.finish() == 0
        assert carol.expect_line("the farewell", lambda line: line.startswith("* left")) == "* left Lobby"

        # The Python federate leaves at the end of its input; the Rust one is told and closes the room.
        bob.close_input()
        alice.expect_line("bob leaving", lambda line: line == "* bob left")
        assert bob.finish() == 0
        assert bob.expect_line("the farewell", lambda line: line.startswith("* left")) == "* left Lobby"
        assert bob.errors == []
        alice.close_input()
        assert alice.finish() == 0
        farewell = alice.expect_line("the farewell", lambda line: line.startswith("* left"))
        assert farewell == "* left Lobby; the room is closed"
    finally:
        for process in processes:
            process.stop()


def test_the_python_chat_creates_the_room_for_the_rust_chat(
    start_rti: Callable[..., Rti], binaries: dict[str, Path]
) -> None:
    address = start_rti("ws").addresses["ws"]
    processes: list[Process] = []
    try:
        bob = Process(
            [sys.executable, str(CHAT_EXAMPLE), "--name", "bob", "--federation", "Den", "--rti", address]
        )
        processes.append(bob)
        bob.expect_line("its own arrival", lambda line: line.startswith("* bob joined Den at "))
        alice = Process([str(binaries["chat"]), "--name", "alice", "--federation", "Den", "--rti", address])
        processes.append(alice)
        alice.expect_line("alice discovers bob", lambda line: line == "* bob joined")
        bob.expect_line("bob discovers alice", lambda line: line == "* alice joined")
        bob.say("welcome")
        alice.expect_line("what bob said", lambda line: line == "<bob> welcome")
        alice.close_input()
        bob.expect_line("alice leaving", lambda line: line == "* alice left")
        assert alice.finish() == 0
        # Ctrl-C ends the Python federate in an orderly way: it resigns and closes the room.
        bob.process.send_signal(signal.SIGINT)
        assert bob.expect_line("the farewell", lambda line: line.startswith("* left")) == (
            "* left Den; the room is closed"
        )
        assert bob.finish() == 0
    finally:
        for process in processes:
            process.stop()


# A self-signed certificate that has nothing to do with the RTI under test (generated for this file; its
# private key was discarded).
OTHER_CERTIFICATE = """\
-----BEGIN CERTIFICATE-----
MIICtjCCAZ4CCQDHua7sqBg4RDANBgkqhkiG9w0BAQsFADAcMRowGAYDVQQDDBF1
bnJlbGF0ZWQuaW52YWxpZDAgFw0yNjEyMDEwMDQ1MTNaGA8yMTI2MTEwNzAwNDUx
M1owHDEaMBgGA1UEAwwRdW5yZWxhdGVkLmludmFsaWQwggEiMA0GCSqGSIb3DQEB
AQUAA4IBDwAwggEKAoIBAQDFPDU35+PiXUX1bwUG8avvQvjNKz3y/GLG2/GX25+S
01YPz3LYEfga/ywlPkDaiYqqvJ+hUtzkbMvKfc6w3h7/kSewHTx62K2DjgJdQuo4
j04hz47T4olTadkXkQVWenkQkZ76rkRguQTowf+jsoEYSHjnXs6oT1jDJQ4ZD5Kk
o43Q2uH5nKW9/M0NzH92TAz/YjF1lIWC8RQ5exZi529fOQwgNGdv0rPPRdzuO0Ro
Ja8+fnpXkamZLKNMeeU3+6NUGglJl0e+1DtVP38wWFmS1hKsB2eHiIiRBT0vPRrF
HN5y/sTH8PS5byojR5s3PMFXoym9YeZgVSbxfA0peFqrAgMBAAEwDQYJKoZIhvcN
AQELBQADggEBAAGmWY0bAK2l+uZrb0w5lnpFPjWvJQ19oc76T0TVAHRsqf9rcwK5
NN+toBl1nVjt0ae63wA3FXNVEPk3fibQ5MLEBYiBkjgsF/8sZOUaOgMf3m/ax9sY
s0M3Pt+dJJeX0kt6Ba1vbf0TJB5lC4A6uQkvX7SVnosLOZEaVQ/aI1xeBur2Qa6a
djsuEnEZf/raDhqkwEbH9HrlHdw/bBfEx6FBiUGQU+QKhEFiWnF8EB7FPj9/GPjv
RELYXcmN5q45kysnBhijBmxggEdsSkFhRZNvJK2R6S0AbQtAZjqVNr+YCqCvCXIC
5FNnzLlYxNucG1j+vPyQucNNUPWf9Yq/rM8=
-----END CERTIFICATE-----
"""
