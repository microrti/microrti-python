"""Federates on the embedded RTI: objects, interactions, ownership, time, synchronization, save and
restore, data distribution management and support services, with the exceptions each can raise."""

from __future__ import annotations

import tomllib
from pathlib import Path

import microrti
import pytest
from microrti import (
    CallbackModel,
    HLAfloat64Interval,
    HLAfloat64Time,
    HLAinteger64Interval,
    HLAinteger64Time,
    OrderType,
    RangeBounds,
    ResignAction,
    callbacks,
)
from microrti.encoding import decode, encode

from .conftest import Federate, Federation

MODELS = list(CallbackModel)


class Fleet:
    """The handles of the test FOM, as one federate sees them."""

    def __init__(self, federate: Federate) -> None:
        rti = federate.rti
        self.vehicle = rti.get_object_class_handle("Vehicle")
        self.truck = rti.get_object_class_handle("HLAobjectRoot.Vehicle.Truck")
        self.name = rti.get_attribute_handle(self.vehicle, "Name")
        self.position = rti.get_attribute_handle(self.vehicle, "Position")
        self.load = rti.get_attribute_handle(self.truck, "Load")
        self.hail = rti.get_interaction_class_handle("Hail")
        self.sender = rti.get_parameter_handle(self.hail, "Sender")
        self.text = rti.get_parameter_handle(self.hail, "Text")
        self.tick = rti.get_interaction_class_handle("Tick")
        self.count = rti.get_parameter_handle(self.tick, "Count")
        self.sector = rti.get_dimension_handle("Sector")


def text(value: str) -> bytes:
    return encode("HLAunicodeString", value)


# ---- Clauses 5 and 6: declaration and object management ----


@pytest.mark.parametrize("model", MODELS)
def test_object_lifecycle(federation: Federation, model: CallbackModel) -> None:
    owner = federation.join("owner", model)
    watcher = federation.join("watcher", model)
    fleet = Fleet(owner)
    owner.rti.publish_object_class_attributes(fleet.vehicle, {fleet.name, fleet.position})
    watcher.rti.subscribe_object_class_attributes(fleet.vehicle, [fleet.name, fleet.position])

    owner.rti.reserve_object_instance_name("car-1")
    reserved = owner.wait_for(callbacks.ObjectInstanceNameReservationSucceeded)
    assert reserved.object_instance_name == "car-1"
    car = owner.rti.register_object_instance_with_name(fleet.vehicle, "car-1")
    assert owner.rti.get_object_instance_name(car) == "car-1"
    assert owner.rti.get_object_instance_handle("car-1") == car
    assert owner.rti.get_known_object_class_handle(car) == fleet.vehicle

    discovered = watcher.wait_for(callbacks.DiscoverObjectInstance)
    assert discovered == callbacks.DiscoverObjectInstance(car, fleet.vehicle, "car-1", owner.handle)

    values = {fleet.name: text("Alice"), fleet.position: b"\x01\x02"}
    owner.rti.update_attribute_values(car, values, b"first update")
    reflected = watcher.wait_for(callbacks.ReflectAttributeValues)
    assert reflected.object_instance == car
    assert reflected.attribute_values == values
    assert decode("HLAunicodeString", reflected.attribute_values[fleet.name]) == "Alice"
    assert reflected.user_supplied_tag == b"first update"
    assert reflected.producing_federate == owner.handle
    assert reflected.transportation_type == watcher.rti.get_transportation_type_handle("HLAreliable")
    assert reflected.sent_regions is None

    watcher.rti.request_instance_attribute_value_update(car, {fleet.name}, b"again please")
    provide = owner.wait_for(callbacks.ProvideAttributeValueUpdate)
    assert provide == callbacks.ProvideAttributeValueUpdate(car, {fleet.name}, b"again please")

    owner.rti.delete_object_instance(car, b"sold")
    removed = watcher.wait_for(callbacks.RemoveObjectInstance)
    assert removed == callbacks.RemoveObjectInstance(car, b"sold", owner.handle)
    with pytest.raises(microrti.ObjectInstanceNotKnown):
        owner.rti.update_attribute_values(car, values)


def test_a_subclass_instance_is_discovered_as_the_subscribed_class(federation: Federation) -> None:
    owner = federation.join("owner")
    watcher = federation.join("watcher")
    fleet = Fleet(owner)
    owner.rti.publish_object_class_attributes(fleet.truck, {fleet.name, fleet.load})
    watcher.rti.subscribe_object_class_attributes(fleet.vehicle, {fleet.name})
    truck = owner.rti.register_object_instance(fleet.truck)
    discovered = watcher.wait_for(callbacks.DiscoverObjectInstance)
    assert discovered.object_instance == truck and discovered.object_class == fleet.vehicle
    owner.rti.update_attribute_values(truck, {fleet.name: text("Big"), fleet.load: b"\x00"})
    reflected = watcher.wait_for(callbacks.ReflectAttributeValues)
    assert reflected.attribute_values == {fleet.name: text("Big")}


def test_object_management_exceptions(federation: Federation) -> None:
    owner = federation.join("owner")
    other = federation.join("other")
    fleet = Fleet(owner)
    rti = owner.rti
    with pytest.raises(microrti.NameNotFound):
        rti.get_object_class_handle("Spaceship")
    with pytest.raises(microrti.NameNotFound):
        rti.get_attribute_handle(fleet.vehicle, "Wings")
    with pytest.raises(microrti.ObjectClassNotPublished):
        rti.register_object_instance(fleet.vehicle)
    with pytest.raises(microrti.ObjectClassNotDefined):
        rti.publish_object_class_attributes(microrti.ObjectClassHandle(b"\xff\xff\xff\xff"), {fleet.name})
    with pytest.raises(microrti.AttributeNotDefined):
        rti.publish_object_class_attributes(fleet.vehicle, {fleet.load})
    rti.publish_object_class_attributes(fleet.vehicle, {fleet.name})
    with pytest.raises(microrti.ObjectInstanceNameNotReserved):
        rti.register_object_instance_with_name(fleet.vehicle, "nobody reserved this")
    with pytest.raises(microrti.IllegalName):
        rti.reserve_object_instance_name("HLAreserved")
    car = rti.register_object_instance(fleet.vehicle)
    with pytest.raises(microrti.AttributeNotOwned):
        rti.update_attribute_values(car, {fleet.position: b""})
    with pytest.raises(microrti.AttributeNotDefined):
        rti.update_attribute_values(car, {fleet.load: b""})
    with pytest.raises(microrti.ObjectInstanceNotKnown):
        other.rti.delete_object_instance(car)
    with pytest.raises(microrti.ObjectInstanceNotKnown):
        rti.get_object_instance_name(microrti.ObjectInstanceHandle(b"\x00" * 8))
    with pytest.raises(microrti.InvalidLogicalTime):
        rti.update_attribute_values_with_time(car, {fleet.name: b""}, b"", HLAinteger64Time(1))
    # A second reservation of the same name fails through the callback, not through an exception.
    rti.reserve_object_instance_name("twice")
    owner.wait_for(callbacks.ObjectInstanceNameReservationSucceeded)
    other.rti.reserve_object_instance_name("twice")
    failed = other.wait_for(callbacks.ObjectInstanceNameReservationFailed)
    assert failed.object_instance_name == "twice"


@pytest.mark.parametrize("model", MODELS)
def test_interactions(federation: Federation, model: CallbackModel) -> None:
    sender = federation.join("sender", model)
    receiver = federation.join("receiver", model)
    fleet = Fleet(sender)
    with pytest.raises(microrti.InteractionClassNotPublished):
        sender.rti.send_interaction(fleet.hail, {})
    sender.rti.publish_interaction_class(fleet.hail)
    receiver.rti.subscribe_interaction_class(fleet.hail)
    said = {fleet.sender: text("sender"), fleet.text: text("bonjour ☕")}
    sender.rti.send_interaction(fleet.hail, said, b"greeting")
    received = receiver.wait_for(callbacks.ReceiveInteraction)
    assert received.interaction_class == fleet.hail
    assert received.parameter_values == said
    assert decode("HLAunicodeString", received.parameter_values[fleet.text]) == "bonjour ☕"
    assert received.user_supplied_tag == b"greeting"
    assert received.producing_federate == sender.handle
    with pytest.raises(microrti.InteractionParameterNotDefined):
        sender.rti.send_interaction(fleet.hail, {fleet.count: b""})
    with pytest.raises(microrti.InteractionClassNotDefined):
        sender.rti.publish_interaction_class(microrti.InteractionClassHandle(b"\xff\xff\xff\xff"))
    # After unsubscribing nothing arrives any more; the next subscribed interaction is the witness.
    receiver.rti.unsubscribe_interaction_class(fleet.hail)
    sender.rti.send_interaction(fleet.hail, {fleet.text: text("unheard")})
    receiver.rti.subscribe_interaction_class(fleet.hail)
    sender.rti.send_interaction(fleet.hail, {fleet.text: text("heard")})
    position = receiver.mark()
    last = receiver.wait_for(
        callbacks.ReceiveInteraction, lambda c: c.parameter_values == {fleet.text: text("heard")}
    )
    assert last is receiver.recorder.of(callbacks.ReceiveInteraction)[1]
    assert position <= receiver.mark()


# ---- Clause 7: ownership management ----


@pytest.mark.parametrize("model", MODELS)
def test_ownership_transfer(federation: Federation, model: CallbackModel) -> None:
    owner = federation.join("owner", model)
    taker = federation.join("taker", model)
    fleet = Fleet(owner)
    attributes = {fleet.name, fleet.position}
    for federate in (owner, taker):
        federate.rti.publish_object_class_attributes(fleet.vehicle, attributes)
        federate.rti.subscribe_object_class_attributes(fleet.vehicle, attributes)
    car = owner.rti.register_object_instance(fleet.vehicle)
    taker.wait_for(callbacks.DiscoverObjectInstance)
    assert owner.rti.is_attribute_owned_by_federate(car, fleet.name) is True
    assert taker.rti.is_attribute_owned_by_federate(car, fleet.name) is False

    with pytest.raises(microrti.AttributeNotOwned):
        taker.rti.update_attribute_values(car, {fleet.name: b""})
    with pytest.raises(microrti.FederateOwnsAttributes):
        owner.rti.attribute_ownership_acquisition(car, {fleet.name}, b"")
    with pytest.raises(microrti.AttributeNotOwned):
        taker.rti.unconditional_attribute_ownership_divestiture(car, {fleet.name})

    taker.rti.attribute_ownership_acquisition(car, {fleet.name}, b"mine now")
    asked = owner.wait_for(callbacks.RequestAttributeOwnershipRelease)
    assert asked == callbacks.RequestAttributeOwnershipRelease(car, {fleet.name}, b"mine now")
    divested = owner.rti.attribute_ownership_divestiture_if_wanted(car, {fleet.name})
    assert divested == {fleet.name}
    notified = taker.wait_for(callbacks.AttributeOwnershipAcquisitionNotification)
    assert notified.object_instance == car and notified.secured_attributes == {fleet.name}
    assert taker.rti.is_attribute_owned_by_federate(car, fleet.name) is True
    assert owner.rti.is_attribute_owned_by_federate(car, fleet.name) is False

    # The new owner updates, the old owner reflects.
    taker.rti.update_attribute_values(car, {fleet.name: text("Taken")})
    reflected = owner.wait_for(callbacks.ReflectAttributeValues)
    assert reflected.attribute_values == {fleet.name: text("Taken")}
    assert reflected.producing_federate == taker.handle

    owner.rti.query_attribute_ownership(car, {fleet.name, fleet.position})
    informed = owner.wait_for(callbacks.InformAttributeOwnership, lambda c: c.attributes == {fleet.name})
    assert informed.federate == taker.handle
    informed = owner.wait_for(callbacks.InformAttributeOwnership, lambda c: c.attributes == {fleet.position})
    assert informed.federate == owner.handle


# ---- Clause 8: time management ----


@pytest.mark.parametrize("model", MODELS)
def test_time_management(federation: Federation, model: CallbackModel) -> None:
    regulating = federation.join("regulating", model)
    constrained = federation.join("constrained", model)
    fleet = Fleet(regulating)
    assert regulating.rti.query_logical_time() == HLAfloat64Time(0.0)
    with pytest.raises(microrti.InvalidLookahead):
        regulating.rti.enable_time_regulation(HLAfloat64Interval(-1.0))
    with pytest.raises(microrti.InvalidLookahead):
        regulating.rti.enable_time_regulation(HLAinteger64Interval(1))
    with pytest.raises(microrti.TimeRegulationIsNotEnabled):
        regulating.rti.query_lookahead()
    regulating.rti.enable_time_regulation(HLAfloat64Interval(1.0))
    assert regulating.wait_for(callbacks.TimeRegulationEnabled).time == HLAfloat64Time(0.0)
    with pytest.raises(microrti.TimeRegulationAlreadyEnabled):
        regulating.rti.enable_time_regulation(1.0)
    assert regulating.rti.query_lookahead() == HLAfloat64Interval(1.0)
    constrained.rti.enable_time_constrained()
    assert constrained.wait_for(callbacks.TimeConstrainedEnabled).time == HLAfloat64Time(0.0)
    with pytest.raises(microrti.TimeConstrainedAlreadyEnabled):
        constrained.rti.enable_time_constrained()
    assert constrained.rti.query_galt() == HLAfloat64Time(1.0)
    assert regulating.rti.query_galt() is None

    regulating.rti.publish_interaction_class(fleet.tick)
    constrained.rti.subscribe_interaction_class(fleet.tick)
    with pytest.raises(microrti.InvalidLogicalTime):
        regulating.rti.send_interaction_with_time(fleet.tick, {}, b"", HLAfloat64Time(0.5))
    retraction = regulating.rti.send_interaction_with_time(
        fleet.tick, {fleet.count: encode("HLAinteger32BE", 5)}, b"t5", HLAfloat64Time(5.0)
    )
    assert isinstance(retraction, microrti.MessageRetractionHandle)
    regulating.rti.send_interaction_with_time(
        fleet.tick, {fleet.count: encode("HLAinteger32BE", 3)}, b"t3", 3.0
    )
    assert constrained.rti.query_lits() == HLAfloat64Time(1.0)

    # The constrained federate cannot pass the regulating one: no grant yet, and no interaction.
    constrained.rti.time_advance_request(HLAfloat64Time(10.0))
    with pytest.raises(microrti.InTimeAdvancingState):
        constrained.rti.time_advance_request(11.0)
    constrained.pump(0.05)
    assert constrained.recorder.of(callbacks.TimeAdvanceGrant) == []
    assert constrained.recorder.of(callbacks.ReceiveInteractionWithTime) == []

    regulating.rti.time_advance_request(20.0)
    assert regulating.wait_for(callbacks.TimeAdvanceGrant).time == HLAfloat64Time(20.0)
    granted = constrained.wait_for(callbacks.TimeAdvanceGrant)
    assert granted.time == HLAfloat64Time(10.0)
    assert constrained.rti.query_logical_time() == HLAfloat64Time(10.0)
    # Both interactions were delivered before the grant, in timestamp order whatever the sending order.
    received = constrained.recorder.of(callbacks.ReceiveInteractionWithTime)
    assert [(c.time, c.user_supplied_tag) for c in received] == [
        (HLAfloat64Time(3.0), b"t3"),
        (HLAfloat64Time(5.0), b"t5"),
    ]
    assert all(c.sent_order_type is OrderType.TIMESTAMP for c in received)
    assert all(c.received_order_type is OrderType.TIMESTAMP for c in received)
    assert received[1].retraction == retraction
    assert decode("HLAinteger32BE", received[0].parameter_values[fleet.count]) == 3
    order = [type(c) for c in constrained.recorder.received]
    assert order.index(callbacks.TimeAdvanceGrant) > max(
        index for index, kind in enumerate(order) if kind is callbacks.ReceiveInteractionWithTime
    )

    with pytest.raises(microrti.LogicalTimeAlreadyPassed):
        constrained.rti.time_advance_request(HLAfloat64Time(1.0))
    regulating.rti.disable_time_regulation()
    with pytest.raises(microrti.TimeRegulationIsNotEnabled):
        regulating.rti.disable_time_regulation()
    constrained.rti.disable_time_constrained()
    with pytest.raises(microrti.TimeConstrainedIsNotEnabled):
        constrained.rti.disable_time_constrained()


def test_integer_time_federation_takes_plain_integers(federation: Federation) -> None:
    federate = federation.join("solo", time_name="HLAinteger64Time")
    rti = federate.rti
    assert rti.query_logical_time() == HLAinteger64Time(0)
    rti.enable_time_regulation(2)
    assert federate.wait_for(callbacks.TimeRegulationEnabled).time == HLAinteger64Time(0)
    assert rti.query_lookahead() == HLAinteger64Interval(2)
    rti.time_advance_request(7)
    assert federate.wait_for(callbacks.TimeAdvanceGrant).time == HLAinteger64Time(7)
    with pytest.raises(TypeError, match="HLAinteger64Time"):
        rti.time_advance_request(8.5)
    with pytest.raises(microrti.InvalidLogicalTime):
        rti.time_advance_request(HLAfloat64Time(9.0))
    rti.modify_lookahead(HLAinteger64Interval(3))
    assert rti.query_lookahead() == HLAinteger64Interval(3)


# ---- Clause 4: synchronization points, save and restore ----


@pytest.mark.parametrize("model", MODELS)
def test_synchronization_point(federation: Federation, model: CallbackModel) -> None:
    first = federation.join("first", model)
    second = federation.join("second", model)
    with pytest.raises(microrti.SynchronizationPointLabelNotAnnounced):
        first.rti.synchronization_point_achieved("ReadyToRun", True)
    first.rti.register_federation_synchronization_point("ReadyToRun", b"go?")
    succeeded = first.wait_for(callbacks.SynchronizationPointRegistrationSucceeded)
    assert succeeded.synchronization_point_label == "ReadyToRun"
    for federate in (first, second):
        announced = federate.wait_for(callbacks.AnnounceSynchronizationPoint)
        assert announced == callbacks.AnnounceSynchronizationPoint("ReadyToRun", b"go?")
    second.rti.register_federation_synchronization_point("ReadyToRun", b"")
    failed = second.wait_for(callbacks.SynchronizationPointRegistrationFailed)
    assert failed.reason is microrti.SynchronizationPointFailureReason.SYNCHRONIZATION_POINT_LABEL_NOT_UNIQUE
    first.rti.synchronization_point_achieved("ReadyToRun", True)
    first.pump(0.02)
    assert first.recorder.of(callbacks.FederationSynchronized) == []
    second.rti.synchronization_point_achieved("ReadyToRun", False)
    for federate in (first, second):
        synchronized = federate.wait_for(callbacks.FederationSynchronized)
        assert synchronized.synchronization_point_label == "ReadyToRun"
        assert synchronized.failed_to_sync_set == {second.handle}

    # A point for a set of federates is announced to that set only.
    first.rti.register_federation_synchronization_point_with_set("OnlyFirst", b"", {first.handle})
    first.wait_for(
        callbacks.AnnounceSynchronizationPoint, lambda c: c.synchronization_point_label == "OnlyFirst"
    )
    first.rti.synchronization_point_achieved("OnlyFirst", True)
    first.wait_for(callbacks.FederationSynchronized, lambda c: c.synchronization_point_label == "OnlyFirst")
    second.settle()
    assert [
        c.synchronization_point_label for c in second.recorder.of(callbacks.AnnounceSynchronizationPoint)
    ] == ["ReadyToRun"]


@pytest.mark.parametrize("model", MODELS)
def test_save_and_restore(federation: Federation, model: CallbackModel) -> None:
    first = federation.join("first", model)
    second = federation.join("second", model)
    fleet = Fleet(first)
    first.rti.publish_object_class_attributes(fleet.vehicle, {fleet.name})
    kept = first.rti.register_object_instance(fleet.vehicle)
    kept_name = first.rti.get_object_instance_name(kept)

    with pytest.raises(microrti.SaveNotInitiated):
        first.rti.federate_save_begun()
    with pytest.raises(microrti.SaveNotInProgress):
        first.rti.abort_federation_save()
    first.rti.request_federation_save("snapshot")
    for federate in (first, second):
        assert federate.wait_for(callbacks.InitiateFederateSave).label == "snapshot"
    with pytest.raises(microrti.SaveInProgress):
        first.rti.register_object_instance(fleet.vehicle)
    with pytest.raises(microrti.SaveInProgress):
        first.rti.enable_callbacks()
    with pytest.raises(microrti.FederateHasNotBegunSave):
        first.rti.federate_save_complete()
    first.rti.federate_save_begun()
    first.rti.query_federation_save_status()
    status = first.wait_for(callbacks.FederationSaveStatusResponse)
    assert {(pair.federate, pair.save_status) for pair in status.response} == {
        (first.handle, microrti.SaveStatus.FEDERATE_SAVING),
        (second.handle, microrti.SaveStatus.FEDERATE_INSTRUCTED_TO_SAVE),
    }
    first.rti.federate_save_complete()
    second.rti.federate_save_begun()
    second.rti.federate_save_complete()
    for federate in (first, second):
        federate.wait_for(callbacks.FederationSaved)

    # Change the state after the save, then go back.
    first.rti.delete_object_instance(kept)
    with pytest.raises(microrti.ObjectInstanceNotKnown):
        first.rti.get_object_instance_name(kept)

    second.rti.request_federation_restore("no such save")
    assert second.wait_for(callbacks.RequestFederationRestoreFailed).label == "no such save"
    with pytest.raises(microrti.RestoreNotRequested):
        first.rti.federate_restore_complete()
    second.rti.request_federation_restore("snapshot")
    assert second.wait_for(callbacks.RequestFederationRestoreSucceeded).label == "snapshot"
    for federate, name in ((first, "first"), (second, "second")):
        federate.wait_for(callbacks.FederationRestoreBegun)
        initiate = federate.wait_for(callbacks.InitiateFederateRestore)
        assert (initiate.label, initiate.federate_name) == ("snapshot", name)
        assert initiate.post_restore_federate_handle == federate.handle
    with pytest.raises(microrti.RestoreInProgress):
        first.rti.register_object_instance(fleet.vehicle)
    second.rti.query_federation_restore_status()
    restore = second.wait_for(callbacks.FederationRestoreStatusResponse)
    assert {entry.pre_restore_handle for entry in restore.response} == {first.handle, second.handle}
    assert all(type(entry.restore_status) is microrti.RestoreStatus for entry in restore.response)
    first.rti.federate_restore_complete()
    second.rti.federate_restore_complete()
    for federate in (first, second):
        federate.wait_for(callbacks.FederationRestored)
    assert first.rti.get_object_instance_name(kept) == kept_name
    first.rti.enable_callbacks()


def test_a_failed_save_reports_its_reason(federation: Federation) -> None:
    first = federation.join("first")
    first.rti.request_federation_save("doomed")
    first.wait_for(callbacks.InitiateFederateSave)
    first.rti.federate_save_begun()
    first.rti.federate_save_not_complete()
    failed = first.wait_for(callbacks.FederationNotSaved)
    assert failed.reason is microrti.SaveFailureReason.FEDERATE_REPORTED_FAILURE_DURING_SAVE


# ---- Clause 9: data distribution management ----


@pytest.mark.parametrize("model", MODELS)
def test_regions_filter_interactions(federation: Federation, model: CallbackModel) -> None:
    sender = federation.join("sender", model)
    receiver = federation.join("receiver", model)
    fleet = Fleet(sender)

    def region(federate: Federate, lower: int, upper: int) -> microrti.RegionHandle:
        handle = federate.rti.create_region({fleet.sector})
        federate.rti.set_range_bounds(handle, fleet.sector, RangeBounds(lower, upper))
        federate.rti.commit_region_modifications({handle})
        return handle

    near = region(receiver, 10, 20)
    assert receiver.rti.get_range_bounds(near, fleet.sector) == RangeBounds(10, 20)
    assert receiver.rti.get_dimension_handle_set(near) == {fleet.sector}
    receiver.rti.subscribe_interaction_class_with_regions(fleet.hail, True, {near})
    sender.rti.publish_interaction_class(fleet.hail)
    far, inside = region(sender, 50, 60), region(sender, 15, 16)
    sender.rti.send_interaction_with_regions(fleet.hail, {fleet.text: text("far")}, {far}, b"")
    sender.rti.send_interaction_with_regions(fleet.hail, {fleet.text: text("inside")}, {inside}, b"")
    received = receiver.wait_for(callbacks.ReceiveInteraction)
    # Only the interaction sent in an overlapping region arrived, although the other was sent first.
    assert received.parameter_values == {fleet.text: text("inside")}
    assert len(receiver.recorder.of(callbacks.ReceiveInteraction)) == 1

    # The receiver moves its region: now the far interactions arrive.
    receiver.rti.set_range_bounds(near, fleet.sector, (55, 56))
    receiver.rti.commit_region_modifications([near])
    sender.rti.send_interaction_with_regions(fleet.hail, {fleet.text: text("far again")}, {far}, b"")
    receiver.wait_for(
        callbacks.ReceiveInteraction, lambda c: c.parameter_values == {fleet.text: text("far again")}
    )

    with pytest.raises(microrti.InvalidRangeBound):
        receiver.rti.set_range_bounds(near, fleet.sector, (0, 1000))
    with pytest.raises(microrti.RegionNotCreatedByThisFederate):
        sender.rti.set_range_bounds(near, fleet.sector, (1, 2))
    with pytest.raises(microrti.RegionInUseForUpdateOrSubscription):
        receiver.rti.delete_region(near)
    sender.rti.delete_region(inside)
    with pytest.raises(microrti.InvalidRegion):
        sender.rti.delete_region(inside)
    with pytest.raises(microrti.InvalidDimensionHandle):
        sender.rti.create_region({microrti.DimensionHandle(b"\xff\xff\xff\xff")})


def test_regions_on_object_attributes(federation: Federation) -> None:
    owner = federation.join("owner")
    watcher = federation.join("watcher")
    fleet = Fleet(owner)
    here = owner.rti.create_region({fleet.sector})
    owner.rti.set_range_bounds(here, fleet.sector, (10, 20))
    owner.rti.commit_region_modifications({here})
    there = watcher.rti.create_region({fleet.sector})
    watcher.rti.set_range_bounds(there, fleet.sector, (15, 30))
    watcher.rti.commit_region_modifications({there})
    owner.rti.publish_object_class_attributes(fleet.vehicle, {fleet.name})
    watcher.rti.subscribe_object_class_attributes_with_regions(fleet.vehicle, [({fleet.name}, {there})], True)
    car = owner.rti.register_object_instance_with_regions(fleet.vehicle, [({fleet.name}, {here})])
    assert watcher.wait_for(callbacks.DiscoverObjectInstance).object_instance == car
    owner.rti.update_attribute_values(car, {fleet.name: text("in range")})
    assert watcher.wait_for(callbacks.ReflectAttributeValues).attribute_values == {
        fleet.name: text("in range")
    }
    assert owner.rti.get_available_dimensions_for_object_class(fleet.vehicle) == {fleet.sector}
    assert owner.rti.get_available_dimensions_for_interaction_class(fleet.tick) == set()


# ---- Clause 10: support services ----


def test_support_services(federation: Federation) -> None:
    federate = federation.join("solo")
    rti = federate.rti
    fleet = Fleet(federate)
    assert rti.get_object_class_name(fleet.vehicle) == "HLAobjectRoot.Vehicle"
    assert rti.get_object_class_name(fleet.truck) == "HLAobjectRoot.Vehicle.Truck"
    assert rti.get_attribute_name(fleet.vehicle, fleet.name) == "Name"
    assert rti.get_attribute_handle(fleet.truck, "Name") == fleet.name
    assert rti.get_interaction_class_name(fleet.hail) == "HLAinteractionRoot.Hail"
    assert rti.get_parameter_name(fleet.hail, fleet.text) == "Text"
    assert rti.get_dimension_name(fleet.sector) == "Sector"
    assert rti.get_dimension_upper_bound(fleet.sector) == 100
    assert rti.get_federate_handle("solo") == federate.handle
    assert rti.get_federate_name(federate.handle) == "solo"
    reliable = rti.get_transportation_type_handle("HLAreliable")
    assert rti.get_transportation_type_name(reliable) == "HLAreliable"
    assert rti.get_order_type("TimeStamp") is OrderType.TIMESTAMP
    assert rti.get_order_name(OrderType.RECEIVE) == "Receive"
    assert type(rti.normalize_federate_handle(federate.handle)) is int
    assert type(rti.normalize_object_class_handle(fleet.vehicle)) is int
    assert [rti.normalize_service_group(group) for group in microrti.ServiceGroup] == list(range(7))
    with pytest.raises(microrti.InvalidOrderName):
        rti.get_order_type("Alphabetical")
    with pytest.raises(microrti.InvalidTransportationName):
        rti.get_transportation_type_handle("HLAcarrierPigeon")
    with pytest.raises(microrti.NameNotFound):
        rti.get_dimension_handle("Altitude")
    with pytest.raises(microrti.InvalidFederateHandle) as unknown:
        rti.get_federate_name(microrti.FederateHandle(b"\x00\x00\xff\xff"))
    assert unknown.value.exception_name == "InvalidFederateHandle"

    # The advisory switches read back what was set.
    for name in (
        "object_class_relevance_advisory",
        "attribute_relevance_advisory",
        "attribute_scope_advisory",
        "interaction_relevance_advisory",
    ):
        setter, getter = getattr(rti, f"set_{name}_switch"), getattr(rti, f"get_{name}_switch")
        setter(True)
        assert getter() is True
        setter(False)
        assert getter() is False
    assert rti.get_automatic_resign_directive() in ResignAction
    rti.set_automatic_resign_directive(ResignAction.DELETE_OBJECTS)
    assert rti.get_automatic_resign_directive() is ResignAction.DELETE_OBJECTS


def test_the_embedded_rti_is_the_version_of_microrti_the_package_depends_on(federation: Federation) -> None:
    """The RTI names its version in the MOM (clause 11, `HLARTIversion`): the one of the locked crates."""
    lock = tomllib.loads((Path(__file__).parents[1] / "Cargo.lock").read_text(encoding="utf-8"))
    locked = {package["name"]: package["version"] for package in lock["package"]}
    observer = federation.join("observer")
    execution = observer.rti.get_object_class_handle("HLAmanager.HLAfederation")
    version = observer.rti.get_attribute_handle(execution, "HLARTIversion")
    observer.rti.subscribe_object_class_attributes(execution, {version})
    discovered = observer.wait_for(callbacks.DiscoverObjectInstance)
    observer.rti.request_instance_attribute_value_update(discovered.object_instance, {version}, b"")
    reflected = observer.wait_for(
        callbacks.ReflectAttributeValues, lambda reflect: version in reflect.attribute_values
    )
    reported = decode("HLAunicodeString", reflected.attribute_values[version])
    assert reported == locked["microrti-engine"] == locked["microrti-client"]


def test_federation_listing(federation: Federation) -> None:
    federate = federation.join("solo")
    federate.rti.list_federation_executions()
    report = federate.wait_for(callbacks.ReportFederationExecutions)
    assert microrti.FederationExecutionInformation(federation.name, "HLAfloat64Time") in report.report
    federate.rti.list_federation_execution_members("NoSuchFederation")
    missing = federate.wait_for(callbacks.ReportFederationExecutionDoesNotExist)
    assert missing.federation_name == "NoSuchFederation"


def test_resigning_with_delete_objects_removes_them(federation: Federation) -> None:
    owner = federation.join("owner")
    watcher = federation.join("watcher")
    fleet = Fleet(owner)
    owner.rti.publish_object_class_attributes(fleet.vehicle, {fleet.name})
    watcher.rti.subscribe_object_class_attributes(fleet.vehicle, {fleet.name})
    car = owner.rti.register_object_instance(fleet.vehicle)
    watcher.wait_for(callbacks.DiscoverObjectInstance)
    owner.rti.resign_federation_execution(ResignAction.DELETE_OBJECTS)
    assert watcher.wait_for(callbacks.RemoveObjectInstance).object_instance == car
