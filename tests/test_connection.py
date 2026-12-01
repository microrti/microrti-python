"""Connect, Disconnect, Join and Resign against the embedded RTI (4.2, 4.3, 4.11, 4.12)."""

from __future__ import annotations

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
)

from .conftest import FOM, Federation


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
