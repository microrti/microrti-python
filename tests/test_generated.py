"""Completeness: every service and every callback of the Federate Protocol has its Python equivalent,
the generated files are up to date, and the stubs describe the native module."""

from __future__ import annotations

import ast
import inspect
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import microrti
import pytest
from microrti import CallbackModel, FederateAmbassador, RtiAmbassador, _native, callbacks

from . import samples
from .generated_meta import CALLBACKS, EXCEPTIONS, LOCAL_SERVICES, SERVICES

ROOT = Path(__file__).parent.parent
RUST_REPOSITORY = ROOT.parent / "microrti"
"""The repository of the Rust client, when it is checked out next to this one."""

needs_rust_repository = pytest.mark.skipif(
    not (RUST_REPOSITORY / "crates" / "microrti-client" / "src" / "services.rs").is_file(),
    reason="the repository of the Rust client is not checked out next to this one",
)


def test_generated_files_are_up_to_date() -> None:
    check = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "gen_python.py"), "--check"], capture_output=True, text=True
    )
    assert check.returncode == 0, check.stdout + check.stderr


def test_the_tables_cover_the_protocol() -> None:
    # The numbers of alternatives of CallRequest and CallbackRequest in IEEE 1516.1-2025, Annex D.
    assert len(SERVICES) == 178
    assert len(CALLBACKS) == 62
    assert len({service[0] for service in SERVICES}) == 178
    assert len({callback[0] for callback in CALLBACKS}) == 62
    assert [method for method, _ in LOCAL_SERVICES] == [
        "evoke_callback",
        "evoke_multiple_callbacks",
        "enable_callbacks",
        "disable_callbacks",
    ]


@pytest.mark.parametrize("service", SERVICES, ids=[service[0] for service in SERVICES])
def test_every_service_is_a_method_with_a_docstring(service: tuple[Any, ...]) -> None:
    method, message, clause, _, fields, _ = service
    function = getattr(RtiAmbassador, method)
    assert callable(function)
    assert f"({clause})" in function.__doc__
    assert message in function.__doc__
    parameters = list(inspect.signature(function).parameters)[1:]
    if method.startswith("connect"):
        # Connect takes the federate ambassador and the callback model, which are not in the message.
        assert parameters[:2] == ["federate_ambassador", "callback_model"]
    else:
        assert parameters == [name for name, _ in fields]


def joined_mock(model: CallbackModel = CallbackModel.EVOKED) -> tuple[_native._MockLink, RtiAmbassador]:
    link = _native._MockLink()
    rti = link.ambassador()
    rti.connect(None, model)
    rti.join_federation_execution("type", "federation")
    link.take_requests()
    return link, rti


GENERATED_SERVICES = [service for service in SERVICES if not service[3]]


@pytest.mark.parametrize("service", GENERATED_SERVICES, ids=[service[0] for service in GENERATED_SERVICES])
def test_every_generated_service_sends_its_request_and_converts_its_result(service: tuple[Any, ...]) -> None:
    method, message, _, _, fields, result = service
    link, rti = joined_mock()
    arguments = [samples.argument(key) for _, key in fields]
    returned = getattr(rti, method)(*arguments)
    assert link.take_requests() == [message]
    assert samples.is_value(result, returned), (result, returned)
    # The same call with keyword arguments.
    getattr(rti, method)(**{name: samples.argument(key) for name, key in fields})
    assert link.take_requests() == [message]
    # An exception raised by the RTI is the Python exception of the same name.
    link.push_exception("InvalidLogicalTime", "scripted")
    with pytest.raises(microrti.InvalidLogicalTime, match="scripted"):
        getattr(rti, method)(*arguments)
    link.take_requests()
    # A wrong argument is a TypeError that names the argument, and nothing is sent.
    for position, (name, key) in enumerate(fields):
        wrong = list(arguments)
        wrong[position] = samples.wrong_argument(key)
        with pytest.raises(TypeError, match=f"argument '{name}'"):
            getattr(rti, method)(*wrong)
    assert link.take_requests() == []


def test_the_services_written_by_hand_send_their_requests() -> None:
    configuration = microrti.RtiConfiguration("mock://rti", additional_settings="verbose=true")
    credentials = microrti.Credentials("Badge", b"\x01")
    modules = [microrti.FomModule.content("a.xml", "<objectModel/>")]
    seen: list[str] = []
    connects: list[Callable[[RtiAmbassador], object]] = [
        lambda rti: rti.connect(None, CallbackModel.EVOKED),
        lambda rti: rti.connect_with_credentials(None, CallbackModel.EVOKED, credentials),
        lambda rti: rti.connect_with_configuration(None, CallbackModel.EVOKED, configuration),
        lambda rti: rti.connect_with_configuration_and_credentials(
            None, CallbackModel.EVOKED, configuration, credentials
        ),
    ]
    for connect in connects:
        link = _native._MockLink()
        rti = link.ambassador()
        connect(rti)
        seen += link.take_requests()
        joins: list[Callable[[RtiAmbassador], microrti.JoinResult]] = [
            lambda rti: rti.join_federation_execution("type", "federation"),
            lambda rti: rti.join_federation_execution_with_modules("type", "federation", modules),
            lambda rti: rti.join_federation_execution_with_name("name", "type", "federation"),
            lambda rti: rti.join_federation_execution_with_name_and_modules(
                "name", "type", "federation", modules
            ),
        ]
        for join in joins:
            joined = join(rti)
            assert type(joined) is microrti.JoinResult and joined.time_kind is microrti.TimeKind.FLOAT64
            rti.resign_federation_execution(microrti.ResignAction.DELETE_OBJECTS)
            seen += link.take_requests()
        rti.disconnect()
        seen += link.take_requests()
    expected = {message for _, message, _, special, _, _ in SERVICES if special}
    assert set(seen) == expected and len(expected) == 10


def test_default_user_supplied_tag() -> None:
    link, rti = joined_mock()
    instance = samples.argument("object_instance_handle")
    rti.update_attribute_values(instance, samples.argument("attribute_handle_value_map"))
    rti.delete_object_instance(instance)
    assert link.take_requests() == ["UpdateAttributeValuesRequest", "DeleteObjectInstanceRequest"]


def test_plain_numbers_are_logical_times_of_the_federation() -> None:
    link, rti = joined_mock()
    rti.time_advance_request(2)
    rti.time_advance_request(2.5)
    rti.enable_time_regulation(0.5)
    assert len(link.take_requests()) == 3
    # A time of the other representation goes to the RTI as no time at all, and the RTI raises the
    # exception that applies (1.6): here the scripted RTI refuses it.
    link.push_exception("InvalidLogicalTime", "not a time of the federation execution")
    with pytest.raises(microrti.InvalidLogicalTime):
        rti.time_advance_request(microrti.HLAinteger64Time(2))
    assert link.take_requests() == ["TimeAdvanceRequestRequest"]
    with pytest.raises(TypeError, match="argument 'time'"):
        rti.time_advance_request(True)
    rti.resign_federation_execution(microrti.ResignAction.NO_ACTION)
    link.take_requests()
    with pytest.raises(microrti.FederateNotExecutionMember):
        rti.time_advance_request(2.5)
    assert link.take_requests() == []


def test_collections_accept_any_iterable_but_not_text() -> None:
    link, rti = joined_mock()
    attribute = samples.argument("attribute_handle")
    object_class = samples.argument("object_class_handle")
    for attributes in ([attribute], (attribute,), {attribute}, frozenset({attribute}), iter([attribute])):
        rti.publish_object_class_attributes(object_class, attributes)
    assert len(link.take_requests()) == 5
    with pytest.raises(TypeError, match="argument 'attributes'"):
        rti.publish_object_class_attributes(object_class, attribute)
    with pytest.raises(TypeError, match="argument 'object_instance_names'"):
        rti.reserve_multiple_object_instance_names("one name")
    with pytest.raises(TypeError, match="argument 'attribute_values'"):
        rti.update_attribute_values(samples.argument("object_instance_handle"), [attribute])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="argument 'attribute_values'"):
        rti.update_attribute_values(samples.argument("object_instance_handle"), {attribute: "text"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match=r"argument 'range_bounds'"):
        rti.set_range_bounds(samples.argument("region_handle"), samples.argument("dimension_handle"), (-1, 5))
    rti.set_range_bounds(samples.argument("region_handle"), samples.argument("dimension_handle"), (1, 5))
    assert link.take_requests() == ["SetRangeBoundsRequest"]


def test_exceptions_are_complete() -> None:
    assert _native._exception_names() == EXCEPTIONS
    for name in EXCEPTIONS:
        exception = getattr(microrti, name)
        assert issubclass(exception, microrti.RtiError) and exception.exception_name == name
        assert name in microrti.__all__


def test_every_exception_of_the_rti_becomes_its_python_class() -> None:
    link, rti = joined_mock()
    for name in EXCEPTIONS:
        link.push_exception(name, f"details of {name}")
        with pytest.raises(getattr(microrti, name), match=f"details of {name}") as raised:
            rti.query_logical_time()
        assert type(raised.value) is getattr(microrti, name)
    link.push_exception("NoSuchException", "strange")
    with pytest.raises(microrti.RTIinternalError, match="NoSuchException"):
        rti.query_logical_time()


@pytest.mark.parametrize("callback", CALLBACKS, ids=[callback[0] for callback in CALLBACKS])
def test_every_callback_has_a_class_and_a_method(callback: tuple[Any, ...]) -> None:
    name, method, clause, fields = callback
    callback_class = getattr(callbacks, name)
    assert issubclass(callback_class, callbacks.Callback)
    assert (callback_class.method, callback_class.clause) == (method, clause)
    assert callback_class.__slots__ == tuple(field for field, _, _ in fields)
    function = getattr(FederateAmbassador, method)
    assert list(inspect.signature(function).parameters)[1:] == [field for field, _, _ in fields]
    assert f"({clause})" in function.__doc__ and f"({clause})" in callback_class.__doc__


def test_callback_classes_are_in_protocol_order() -> None:
    assert [callback_class.__name__ for callback_class in callbacks.CALLBACKS] == [
        name for name, *_ in CALLBACKS
    ]
    assert sorted(callbacks.__all__) == sorted(["CALLBACKS", "Callback", *(name for name, *_ in CALLBACKS)])


def test_every_callback_of_the_rust_client_converts_to_its_value() -> None:
    values = _native._sample_callbacks()
    assert [type(value).__name__ for value in values] == [name for name, *_ in CALLBACKS]
    for value, (_, _, _, fields) in zip(values, CALLBACKS, strict=True):
        for field, key, optional in fields:
            assert samples.is_value(key, getattr(value, field), optional), (value, field)
        assert value.arguments() == tuple(getattr(value, field) for field, _, _ in fields)
        assert value == type(value)(*value.arguments())


def recording_federate() -> tuple[FederateAmbassador, list[tuple[str, tuple[Any, ...]]]]:
    """A federate ambassador whose every callback method records its name and arguments."""
    calls: list[tuple[str, tuple[Any, ...]]] = []

    def recorder(method: str) -> Any:
        return lambda self, *arguments: calls.append((method, arguments))

    methods = {method: recorder(method) for _, method, _, _ in CALLBACKS}
    return type("Recording", (FederateAmbassador,), methods)(), calls


def test_every_callback_reaches_its_federate_ambassador_method() -> None:
    federate, calls = recording_federate()
    outcomes = _native._deliver_sample_callbacks(federate)
    assert outcomes == [None] * len(CALLBACKS)
    assert [method for method, _ in calls] == [method for _, method, _, _ in CALLBACKS]
    for (_, arguments), value in zip(calls, _native._sample_callbacks(), strict=True):
        assert arguments == value.arguments()


def test_every_callback_reaches_a_function_as_a_value() -> None:
    received: list[callbacks.Callback] = []
    assert _native._deliver_sample_callbacks(received.append) == [None] * len(CALLBACKS)
    assert received == _native._sample_callbacks()


def test_default_methods_accept_every_callback() -> None:
    assert _native._deliver_sample_callbacks(FederateAmbassador()) == [None] * len(CALLBACKS)
    assert _native._deliver_sample_callbacks(None) == [None] * len(CALLBACKS)


def test_callback_values_match() -> None:
    discovered = _native._sample_callbacks()[[name for name, *_ in CALLBACKS].index("DiscoverObjectInstance")]
    match discovered:
        case callbacks.DiscoverObjectInstance(object_instance_name=name, object_instance=instance):
            assert name == "text" and type(instance) is microrti.ObjectInstanceHandle
        case _:
            pytest.fail("the callback value did not match its class")
    with pytest.raises(AttributeError):
        discovered.object_instance_name = "other"  # type: ignore[misc]


def stub_classes() -> dict[str, ast.ClassDef]:
    tree = ast.parse((ROOT / "python" / "microrti" / "_native.pyi").read_text())
    return {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}


def stub_members(node: ast.ClassDef) -> set[str]:
    functions = {item.name for item in node.body if isinstance(item, ast.FunctionDef)}
    attributes = {
        item.target.id
        for item in node.body
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
    }
    return functions | attributes


def test_the_stubs_describe_the_native_module() -> None:
    stubs = stub_classes()
    tree = ast.parse((ROOT / "python" / "microrti" / "_native.pyi").read_text())
    functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    public = {name for name in dir(_native) if not name.startswith("__")}
    described = set(stubs) | functions
    assert public - described == set()
    assert {name for name in described if not name.startswith("_")} - public == set()
    for name, node in stubs.items():
        if name.startswith("_") and name != "_MockLink":
            continue
        native = getattr(_native, name)
        members = stub_members(node)
        for base in node.bases:
            if isinstance(base, ast.Name) and base.id in ("_Handle", "RtiError"):
                members |= stub_members(stubs[base.id])
        actual = {member for member in vars(native) if not member.startswith("_")}
        assert actual - members == set(), name
        assert {member for member in members if not member.startswith("_")} - actual == set(), name


def test_the_stub_of_every_service_has_the_signature_of_the_method() -> None:
    methods = {
        item.name: item for item in stub_classes()["RtiAmbassador"].body if isinstance(item, ast.FunctionDef)
    }
    for method, _, _, special, fields, _ in SERVICES:
        stub = methods[method]
        arguments = [argument.arg for argument in stub.args.args][1:]
        actual = list(inspect.signature(getattr(RtiAmbassador, method)).parameters)[1:]
        assert arguments == actual, method
        if not special:
            assert arguments == [name for name, _ in fields], method
        assert ast.get_docstring(stub), method


@needs_rust_repository
def test_every_service_of_the_rust_client_has_its_python_method() -> None:
    client = RUST_REPOSITORY / "crates" / "microrti-client" / "src"
    generated = re.findall(r"^\s+fn (\w+)\(", (client / "services.rs").read_text(), flags=re.M)
    assert len(generated) == len(GENERATED_SERVICES)
    ambassador = (client / "ambassador.rs").read_text()
    public = re.findall(
        r"^    pub fn (\w+)\(", ambassador[ambassador.index("impl RtiAmbassador {") :], flags=re.M
    )
    constructors = {"new", "with_connectors", "with_connector", "with_link", "downgrade"}
    # For bindings that encode the Federate Protocol messages themselves: this package invokes the typed
    # services (the generated methods, Connect and Join) and receives callbacks decoded into their classes,
    # so it joins only the two standardized time implementations and has no use for the name of the time
    # implementation a raw callback is to be decoded with.
    raw = {"call_raw", "connect_raw", "join_raw", "callback_time_implementation_name"}
    assert raw <= set(public)
    rust = set(generated) | (set(public) - constructors - raw)
    python = {name for name in dir(RtiAmbassador) if not name.startswith("_")}
    assert rust - python == set()
    assert python - rust == set()


@needs_rust_repository
def test_every_callback_of_the_rust_client_has_its_python_method() -> None:
    source = (RUST_REPOSITORY / "crates" / "microrti-client" / "src" / "callback.rs").read_text()
    trait = source[source.index("pub trait FederateAmbassador {") :]
    rust = set(re.findall(r"^    fn (\w+)\(", trait, flags=re.M))
    python = {name for name in vars(FederateAmbassador) if not name.startswith("_")}
    assert rust == python and len(rust) == len(CALLBACKS) + 1


@needs_rust_repository
def test_the_protocol_files_are_the_ones_of_the_rust_client() -> None:
    for name in ("RTIambassador.proto", "FederateAmbassador.proto", "datatypes.proto"):
        ours = (ROOT / "proto" / name).read_bytes()
        assert ours == (RUST_REPOSITORY / "crates" / "microrti-proto" / "proto" / name).read_bytes(), name
    ours = json.loads((ROOT / "tools" / "hla4_clauses.json").read_text())
    theirs = json.loads((RUST_REPOSITORY / "tools" / "hla4_clauses.json").read_text())
    assert (ours["calls"], ours["callbacks"]) == (theirs["calls"], theirs["callbacks"])
