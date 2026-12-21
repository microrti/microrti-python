"""Connect, Disconnect, Join and Resign against the embedded RTI (4.2, 4.3, 4.11, 4.12)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable

import microrti
import pytest
from microrti import (
    AdditionalSettingsResultCode,
    CallbackModel,
    ConfigurationResult,
    Credentials,
    EmbeddedRti,
    FederateAmbassador,
    ResignAction,
    RtiAmbassador,
    RtiConfiguration,
    TimeKind,
    _native,
)

from .conftest import FOM, WAIT, Federation


def test_connect_and_disconnect(embedded: EmbeddedRti) -> None:
    rti = embedded.ambassador()
    assert not rti.is_connected()
    assert rti.callback_model() is None
    result = rti.connect(FederateAmbassador(), CallbackModel.EVOKED)
    assert result == ConfigurationResult(False, False, AdditionalSettingsResultCode.SETTINGS_IGNORED, "")
    assert rti.is_connected()
    assert rti.callback_model() is CallbackModel.EVOKED
    with pytest.raises(microrti.AlreadyConnected):
        rti.connect(FederateAmbassador(), CallbackModel.EVOKED)
    rti.disconnect()
    assert not rti.is_connected()
    rti.disconnect()  # does nothing when not connected


def test_every_connect_variant(embedded: EmbeddedRti) -> None:
    configuration = RtiConfiguration("anywhere", additional_settings="x=1")
    credentials = Credentials.no_credentials()
    rti = embedded.ambassador()
    connects: list[Callable[[], object]] = [
        lambda: rti.connect(None, CallbackModel.EVOKED),
        lambda: rti.connect(None, CallbackModel.IMMEDIATE, configuration, credentials),
        lambda: rti.connect(None, CallbackModel.EVOKED, credentials=credentials),
        lambda: rti.connect_with_configuration(None, CallbackModel.EVOKED, configuration),
        lambda: rti.connect_with_configuration(None, CallbackModel.EVOKED, "an address"),
        lambda: rti.connect_with_credentials(None, CallbackModel.IMMEDIATE, credentials),
        lambda: rti.connect_with_configuration_and_credentials(
            None, CallbackModel.EVOKED, configuration, credentials
        ),
    ]
    for connect in connects:
        connect()
        assert rti.is_connected()
        rti.disconnect()


def test_the_configuration_result_of_the_embedded_rti(embedded: EmbeddedRti) -> None:
    rti = embedded.ambassador()
    # Without a network session the settings of the federate side, FED_* and TLS_* in any case, have no
    # effect, readable or not, and the result says so; the RTI names the other keys, which it ignores. The
    # address is not used: this ambassador reaches its RTI whatever the address (4.2).
    settings = "FED_INT_HEART=5\ntls_server_name=x\nFED_NO_SUCH_SETTING=soon\ncolor=blue"
    result = rti.connect_with_configuration(
        None, CallbackModel.EVOKED, RtiConfiguration("anywhere", additional_settings=settings)
    )
    assert result == ConfigurationResult(
        False,
        False,
        AdditionalSettingsResultCode.SETTINGS_IGNORED,
        "without effect on the federate side: FED_INT_HEART, TLS_SERVER_NAME, FED_NO_SUCH_SETTING; "
        "additional settings ignored by the RTI: color",
    )
    rti.disconnect()


def test_services_need_a_connection(embedded: EmbeddedRti) -> None:
    rti = embedded.ambassador()
    with pytest.raises(microrti.NotConnected) as raised:
        rti.list_federation_executions()
    assert raised.value.exception_name == "NotConnected"
    assert isinstance(raised.value, microrti.RtiError)
    assert str(raised.value)
    with pytest.raises(microrti.NotConnected):
        rti.time_kind()


def test_password_protected_rti() -> None:
    embedded = EmbeddedRti(password="open sesame")
    rti = embedded.ambassador()
    with pytest.raises(microrti.Unauthorized):
        rti.connect(None, CallbackModel.EVOKED)
    assert not rti.is_connected()
    with pytest.raises(microrti.RtiError):
        rti.connect_with_credentials(None, CallbackModel.EVOKED, Credentials.plain_text_password("wrong"))
    rti.connect_with_credentials(None, CallbackModel.EVOKED, Credentials.plain_text_password("open sesame"))
    assert rti.is_connected()
    rti.disconnect()


def test_join_and_resign(federation: Federation) -> None:
    federate = federation.connect()
    rti = federate.rti
    with pytest.raises(microrti.FederationExecutionDoesNotExist):
        rti.join_federation_execution("test", federation.name)
    rti.create_federation_execution(federation.name, FOM)
    with pytest.raises(microrti.FederationExecutionAlreadyExists):
        rti.create_federation_execution(federation.name, microrti.FomModule.file(FOM))
    joined = rti.join_federation_execution("test", federation.name)
    assert joined.logical_time_implementation_name == "HLAfloat64Time"
    assert joined.time_kind is TimeKind.FLOAT64
    assert rti.time_kind() is TimeKind.FLOAT64
    assert isinstance(joined.federate_handle, microrti.FederateHandle)
    assert rti.get_federate_name(joined.federate_handle)
    with pytest.raises(microrti.FederateAlreadyExecutionMember):
        rti.join_federation_execution("test", federation.name)
    with pytest.raises(microrti.FederatesCurrentlyJoined):
        rti.destroy_federation_execution(federation.name)
    with pytest.raises(microrti.FederateIsExecutionMember):
        rti.disconnect()
    rti.resign_federation_execution(ResignAction.NO_ACTION)
    with pytest.raises(microrti.FederateNotExecutionMember):
        rti.resign_federation_execution(ResignAction.NO_ACTION)
    rti.destroy_federation_execution(federation.name)
    with pytest.raises(microrti.FederationExecutionDoesNotExist):
        rti.destroy_federation_execution(federation.name)


def test_every_join_variant(federation: Federation) -> None:
    first = federation.join("first", time_name="HLAinteger64Time")
    assert first.rti.time_kind() is TimeKind.INTEGER64
    second = federation.connect()
    joined = second.rti.join_federation_execution_with_name_and_modules(
        "second", "test", federation.name, [FOM]
    )
    assert second.rti.get_federate_name(joined.federate_handle) == "second"
    assert second.rti.get_federate_handle("first") == first.handle
    third = federation.connect()
    third.rti.join_federation_execution_with_modules("test", federation.name, FOM)
    fourth = federation.connect()
    with pytest.raises(microrti.FederateNameAlreadyInUse):
        fourth.rti.join_federation_execution_with_name("second", "test", federation.name)
    first.rti.list_federation_execution_members(federation.name)
    report = first.wait_for(microrti.callbacks.ReportFederationExecutionMembers)
    assert report.federation_name == federation.name
    names = {member.federate_name for member in report.report}
    assert {"first", "second"} <= names and len(names) == 3
    assert {member.federate_type for member in report.report} == {"test"}


def test_registered_scheme_reaches_the_embedded_rti(embedded: EmbeddedRti) -> None:
    embedded.register("embedded-test")
    rti = RtiAmbassador()
    result = rti.connect_with_configuration(None, CallbackModel.EVOKED, "embedded-test:")
    assert rti.is_connected()
    # The scheme of the address chose the connector: the address was used (4.2).
    assert result == ConfigurationResult(False, True, AdditionalSettingsResultCode.SETTINGS_IGNORED, "")
    rti.disconnect()
    with pytest.raises(microrti.ConnectionFailed):
        rti.connect_with_configuration(None, CallbackModel.EVOKED, "no-such-scheme://nowhere")


def reached_through(address: str, first: EmbeddedRti, second: EmbeddedRti) -> EmbeddedRti:
    """Which of two embedded RTIs `RtiAmbassador()` reaches at `address`: the one where the federation
    execution it creates already exists."""
    # A new name each time: the clock of Windows can give the same reading to two calls in a row.
    name = f"Reached{uuid.uuid4().hex}"
    with RtiAmbassador() as rti:
        rti.connect_with_configuration(None, CallbackModel.EVOKED, address)
        rti.create_federation_execution(name, FOM)
    found: list[EmbeddedRti] = []
    for embedded in (first, second):
        with embedded.ambassador() as rti:
            rti.connect(None, CallbackModel.EVOKED)
            try:
                rti.create_federation_execution(name, FOM)
            except microrti.FederationExecutionAlreadyExists:
                found.append(embedded)
    assert len(found) == 1
    return found[0]


def test_an_embedded_rti_unregisters_only_the_schemes_that_still_lead_to_it() -> None:
    first = EmbeddedRti(tick_period=0.01)
    second = EmbeddedRti(tick_period=0.01)
    assert first.registered_schemes() == []
    first.register("Python-First")
    first.register("python-taken")
    assert first.registered_schemes() == ["python-first", "python-taken"]
    assert reached_through("python-taken://anywhere", first, second) is first
    # A scheme registered since for another RTI is no longer the first one's: it stays with the second.
    second.register("PYTHON-TAKEN")
    assert first.registered_schemes() == ["python-first"]
    assert second.registered_schemes() == ["python-taken"]
    assert not first.unregister("python-taken")
    assert reached_through("python-taken://anywhere", first, second) is second
    # Schemes are case insensitive; removing a scheme again, or one never registered, returns False.
    assert reached_through("python-first://anywhere", first, second) is first
    assert first.unregister("PYTHON-first")
    assert not first.unregister("python-first")
    assert not first.unregister("python-never")
    assert first.registered_schemes() == []
    with pytest.raises(microrti.ConnectionFailed):
        RtiAmbassador().connect_with_configuration(None, CallbackModel.EVOKED, "python-first://anywhere")
    assert second.unregister("python-taken")
    assert second.registered_schemes() == []
    with pytest.raises(microrti.ConnectionFailed):
        RtiAmbassador().connect_with_configuration(None, CallbackModel.EVOKED, "python-taken://anywhere")


def test_wrong_argument_types_are_type_errors(embedded: EmbeddedRti) -> None:
    rti = embedded.ambassador()
    with pytest.raises(TypeError, match="callback_model"):
        rti.connect(None, "evoked")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="federate_ambassador"):
        rti.connect(42, CallbackModel.EVOKED)  # type: ignore[arg-type]
    rti.connect(None, CallbackModel.EVOKED)
    with pytest.raises(TypeError, match="federation_name"):
        rti.destroy_federation_execution(7)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="resign_action"):
        rti.resign_federation_execution(1)  # type: ignore[arg-type]
    rti.disconnect()


# ---- Extensions of the library: close, the with block, the call timeout ----


def test_close_ends_the_connection_and_the_rti_resigns_the_federate(federation: Federation) -> None:
    leaving = federation.join("leaving")
    staying = federation.join("staying")
    staying.rti.resign_federation_execution(ResignAction.NO_ACTION)
    with pytest.raises(microrti.FederatesCurrentlyJoined):
        staying.rti.destroy_federation_execution(federation.name)
    leaving.rti.close()
    assert not leaving.rti.is_connected()
    with pytest.raises(microrti.NotConnected):
        leaving.rti.list_federation_executions()
    # The RTI resigned the federate whose connection ended: the federation execution has no member left.
    staying.rti.destroy_federation_execution(federation.name)
    # Nothing was lost: no Connection Lost for the federate that closed.
    leaving.settle()
    assert leaving.recorder.of(microrti.callbacks.ConnectionLost) == []
    # A second close, and one without a connection, do nothing; the ambassador may connect again.
    leaving.rti.close()
    leaving.rti.connect(None, CallbackModel.EVOKED)
    assert leaving.rti.is_connected()
    leaving.rti.close()
    embedded = federation.embedded.ambassador()
    embedded.close()
    assert not embedded.is_connected()


def test_a_with_block_closes_the_ambassador(federation: Federation) -> None:
    staying = federation.join("staying")
    with federation.embedded.ambassador() as rti:
        rti.connect(None, CallbackModel.EVOKED)
        rti.join_federation_execution_with_name("inside", "test", federation.name)
        assert rti.get_federate_handle("inside")
    assert not rti.is_connected()
    with pytest.raises(ValueError, match="raised in the block"), federation.embedded.ambassador() as other:
        other.connect(None, CallbackModel.EVOKED)
        raise ValueError("raised in the block")
    assert not other.is_connected()
    # Both federates were resigned by the RTI when their connections ended.
    staying.rti.resign_federation_execution(ResignAction.NO_ACTION)
    staying.rti.destroy_federation_execution(federation.name)


def test_a_handle_with_a_call_timeout_gives_up_waiting() -> None:
    link = _native._MockLink()
    rti = link.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    assert rti.call_timeout() is None
    bounded = rti.with_call_timeout(0.05)
    assert bounded.call_timeout() == 0.05 and rti.call_timeout() is None
    assert bounded.with_call_timeout(None).call_timeout() is None
    assert bounded.with_call_timeout(2).call_timeout() == 2.0
    link.take_requests()
    link.push_no_reply()
    started = time.monotonic()
    with pytest.raises(microrti.RTIinternalError) as raised:
        bounded.list_federation_executions()
    assert time.monotonic() - started < WAIT
    assert microrti.is_call_timeout(raised.value)
    # The request was sent; the connection stays and the next invocation has its own response.
    assert link.take_requests() == ["ListFederationExecutionsRequest"]
    bounded.list_federation_executions()
    assert rti.is_connected() and bounded.is_connected()
    # Other exceptions are not timeouts.
    link.push_exception("RTIinternalError", "the RTI failed")
    with pytest.raises(microrti.RTIinternalError) as other:
        bounded.list_federation_executions()
    assert not microrti.is_call_timeout(other.value)
    assert not microrti.is_call_timeout(ValueError("no response from the RTI within the call timeout"))
    with pytest.raises(ValueError, match="timeout"):
        rti.with_call_timeout(-1.0)
    with pytest.raises(TypeError, match="timeout"):
        rti.with_call_timeout("soon")  # type: ignore[arg-type]
    # Both handles are the same ambassador: Disconnect through one ends the connection of the other.
    bounded.disconnect()
    assert not rti.is_connected()


def test_a_handle_with_a_call_timeout_is_the_same_federate(federation: Federation) -> None:
    federate = federation.join("bounded")
    bounded = federate.rti.with_call_timeout(WAIT)
    assert bounded.get_federate_handle("bounded") == federate.handle
    hail = bounded.get_interaction_class_handle("Hail")
    bounded.subscribe_interaction_class(hail)
    sender = federation.join("sender")
    sender.rti.publish_interaction_class(hail)
    sender.rti.send_interaction(hail, {})
    # The callbacks go to the federate ambassador given at Connect, whichever handle evokes them.
    assert bounded.evoke_callback_counted(WAIT) == (1, False)
    assert len(federate.recorder.of(microrti.callbacks.ReceiveInteraction)) == 1
    bounded.resign_federation_execution(ResignAction.NO_ACTION)
    with pytest.raises(microrti.FederateNotExecutionMember):
        federate.rti.resign_federation_execution(ResignAction.NO_ACTION)


def test_is_joined_from_a_successful_join_until_the_membership_ends(federation: Federation) -> None:
    assert not federation.embedded.ambassador().is_joined()
    federate = federation.connect()
    rti = federate.rti
    assert not rti.is_joined()
    rti.create_federation_execution(federation.name, FOM)
    federation.created = True
    with pytest.raises(microrti.FederationExecutionDoesNotExist):
        rti.join_federation_execution("test", "NoSuchFederation")
    assert not rti.is_joined()
    rti.join_federation_execution("test", federation.name)
    assert rti.is_joined()
    # Every handle of the ambassador is the same federate.
    assert rti.with_call_timeout(WAIT).is_joined()
    # A resignation the RTI refuses leaves the federate joined (4.12).
    vehicle = rti.get_object_class_handle("Vehicle")
    rti.publish_object_class_attributes(vehicle, {rti.get_attribute_handle(vehicle, "Name")})
    rti.register_object_instance(vehicle)
    with pytest.raises(microrti.FederateOwnsAttributes):
        rti.resign_federation_execution(ResignAction.NO_ACTION)
    assert rti.is_joined()
    rti.resign_federation_execution(ResignAction.DELETE_OBJECTS)
    assert not rti.is_joined()
    assert not rti.with_call_timeout(WAIT).is_joined()
    rti.join_federation_execution("test", federation.name)
    assert rti.is_joined()
    rti.close()
    assert not rti.is_joined()
    # The RTI resigned the federate whose connection ended.
    rti.connect(None, CallbackModel.EVOKED)
    assert not rti.is_joined()
    rti.destroy_federation_execution(federation.name)
    federation.created = False


def test_a_lost_connection_ends_the_membership_without_an_evoke() -> None:
    link = _native._MockLink()
    rti = link.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    rti.join_federation_execution("test", "Federation")
    assert rti.is_joined()
    link.lose_connection("the cable was cut")
    assert not rti.is_joined()
    assert not rti.is_connected()
