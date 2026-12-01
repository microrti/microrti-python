"""Sample values by the type keys of `generated_meta`, and checks of returned values by the same keys."""

from __future__ import annotations

from typing import Any

import microrti
from microrti import FomModule, HLAfloat64Interval, HLAfloat64Time, RangeBounds

HANDLE_KEYS = {
    "federate_handle": microrti.FederateHandle,
    "object_class_handle": microrti.ObjectClassHandle,
    "attribute_handle": microrti.AttributeHandle,
    "interaction_class_handle": microrti.InteractionClassHandle,
    "parameter_handle": microrti.ParameterHandle,
    "object_instance_handle": microrti.ObjectInstanceHandle,
    "dimension_handle": microrti.DimensionHandle,
    "region_handle": microrti.RegionHandle,
    "transportation_type_handle": microrti.TransportationTypeHandle,
    "message_retraction_handle": microrti.MessageRetractionHandle,
}
SET_KEYS = {
    "federate_handle_set": microrti.FederateHandle,
    "attribute_handle_set": microrti.AttributeHandle,
    "interaction_class_handle_set": microrti.InteractionClassHandle,
    "dimension_handle_set": microrti.DimensionHandle,
    "region_handle_set": microrti.RegionHandle,
}
MAP_KEYS = {
    "attribute_handle_value_map": microrti.AttributeHandle,
    "parameter_handle_value_map": microrti.ParameterHandle,
}
ENUM_KEYS = {
    "order_type": microrti.OrderType,
    "resign_action": microrti.ResignAction,
    "service_group": microrti.ServiceGroup,
    "synchronization_point_failure_reason": microrti.SynchronizationPointFailureReason,
    "save_failure_reason": microrti.SaveFailureReason,
    "restore_failure_reason": microrti.RestoreFailureReason,
}


def argument(key: str) -> Any:
    """A valid argument of the type `key`, in the form a Python caller would naturally write."""
    if key in HANDLE_KEYS:
        return HANDLE_KEYS[key](b"\x00\x00\x00\x07")
    if key in SET_KEYS:
        return {SET_KEYS[key](b"\x00\x00\x00\x01"), SET_KEYS[key](b"\x00\x00\x00\x02")}
    if key in MAP_KEYS:
        return {
            MAP_KEYS[key](b"\x00\x00\x00\x01"): b"one",
            MAP_KEYS[key](b"\x00\x00\x00\x02"): bytearray(b""),
        }
    if key in ENUM_KEYS:
        return list(ENUM_KEYS[key])[-1]
    return {
        "string": "text",
        "strings": ["first", "second"],
        "bytes": b"tag",
        "bool": True,
        "uint32": 3,
        "double": 1.5,
        "logical_time": HLAfloat64Time(1.5),
        "logical_time_interval": HLAfloat64Interval(0.5),
        "range_bounds": RangeBounds(3, 9),
        "attribute_set_region_set_pair_list": [
            ({microrti.AttributeHandle(b"\x00\x00\x00\x01")}, [microrti.RegionHandle(b"\x00\x00\x00\x02")])
        ],
        "fom_module": FomModule.content("a.xml", "<objectModel/>"),
        "fom_module_set": [
            FomModule.content("a.xml", "<objectModel/>"),
            FomModule.url("https://example.org/b"),
        ],
    }[key]


def wrong_argument(key: str) -> Any:
    """A value no argument of the type `key` accepts."""
    return 7 if key not in ("uint32", "double", "logical_time", "logical_time_interval") else "seven"


def is_value(key: str | None, value: Any, optional: bool = False) -> bool:
    """True if `value` has the Python form of a returned value or callback argument of the type `key`."""
    if optional and value is None:
        return True
    if key is None:
        return value is None
    if key in HANDLE_KEYS:
        return type(value) is HANDLE_KEYS[key]
    if key in SET_KEYS:
        return type(value) is set and all(type(item) is SET_KEYS[key] for item in value)
    if key in MAP_KEYS:
        return type(value) is dict and all(
            type(handle) is MAP_KEYS[key] and type(octets) is bytes for handle, octets in value.items()
        )
    if key in ENUM_KEYS:
        return type(value) is ENUM_KEYS[key]
    if key == "message_retraction_return":
        return value is None or type(value) is microrti.MessageRetractionHandle
    if key == "time_query_return":
        return value is None or type(value) is HLAfloat64Time
    if key == "conveyed_region_set":
        return type(value) is list and all(
            type(region) is dict
            and all(type(d) is microrti.DimensionHandle and type(r) is RangeBounds for d, r in region.items())
            for region in value
        )
    if key == "federation_execution_information_set":
        return type(value) is set and all(type(i) is microrti.FederationExecutionInformation for i in value)
    if key == "federation_execution_member_information_set":
        return type(value) is set and all(
            type(i) is microrti.FederationExecutionMemberInformation for i in value
        )
    if key == "federate_handle_save_status_pair_array":
        return type(value) is list and all(
            type(i) is microrti.FederateHandleSaveStatusPair and type(i.save_status) is microrti.SaveStatus
            for i in value
        )
    if key == "federate_restore_status_array":
        return type(value) is list and all(
            type(i) is microrti.FederateRestoreStatus and type(i.restore_status) is microrti.RestoreStatus
            for i in value
        )
    expected = {
        "string": str,
        "strings": set,
        "bytes": bytes,
        "bool": bool,
        "uint32": int,
        "double": float,
        "logical_time": HLAfloat64Time,
        "logical_time_interval": HLAfloat64Interval,
        "range_bounds": RangeBounds,
    }[key]
    return type(value) is expected
