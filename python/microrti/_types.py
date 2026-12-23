"""The small records services return and callbacks carry, and the logical time aliases."""

from __future__ import annotations

import enum
from typing import NamedTuple, TypeAlias

from ._enums import AdditionalSettingsResultCode, RestoreStatus, SaveStatus
from ._native import (
    FederateHandle,
    HLAfloat64Interval,
    HLAfloat64Time,
    HLAinteger64Interval,
    HLAinteger64Time,
)

__all__ = [
    "ConfigurationResult",
    "EvokeOutcome",
    "FederateHandleSaveStatusPair",
    "FederateRestoreStatus",
    "FederationExecutionInformation",
    "FederationExecutionMemberInformation",
    "JoinResult",
    "LogicalTime",
    "LogicalTimeInterval",
    "RangeBounds",
    "RawJoinResult",
    "TimeKind",
]

LogicalTime: TypeAlias = HLAinteger64Time | HLAfloat64Time
"""A logical time of one of the two standardized representations (12.4). In a federation execution of
another logical time implementation, joined with `RtiAmbassador.join_raw`, a logical time is `bytes`."""

LogicalTimeInterval: TypeAlias = HLAinteger64Interval | HLAfloat64Interval
"""A logical time interval of one of the two standardized representations (12.4); `bytes` where a logical
time is."""


class TimeKind(enum.Enum):
    """One of the standardized time representations; the value is its name in the standard."""

    INTEGER64 = "HLAinteger64Time"
    FLOAT64 = "HLAfloat64Time"

    def time(self, value: float) -> LogicalTime:
        """A logical time of this representation."""
        return HLAinteger64Time(_integer(value)) if self is TimeKind.INTEGER64 else HLAfloat64Time(value)

    def interval(self, value: float) -> LogicalTimeInterval:
        """A logical time interval of this representation."""
        if self is TimeKind.INTEGER64:
            return HLAinteger64Interval(_integer(value))
        return HLAfloat64Interval(value)


def _integer(value: float) -> int:
    if isinstance(value, int):
        return value
    raise TypeError("HLAinteger64Time takes an int")


class RangeBounds(NamedTuple):
    """Lower and upper bound of a range on one dimension (9.1)."""

    lower: int
    upper: int


class ConfigurationResult(NamedTuple):
    """What the RTI did with the configuration passed to Connect (4.2).

    Seen from the federate, the link to the RTI is part of the RTI: the answer of the RTI is completed with
    what the link did on the federate side. The Federate Protocol link uses the RTI address and the
    `FED_*` and `TLS_*` additional settings itself; the link to an `EmbeddedRti` uses none of them.
    """

    configuration_used: bool
    """The named configuration was found and used."""
    address_used: bool
    """The RTI address was used: the link reached the RTI at the address given (not at the default
    address), or the scheme of the address chose the connector (`embedded.register`)."""
    additional_settings_result_code: AdditionalSettingsResultCode
    """What happened to the additional settings: `SETTINGS_FAILED_TO_PARSE` when the federate side or the
    RTI could not use a line (the connection is made all the same), else `SETTINGS_APPLIED` when either
    applied one, else the code of the RTI."""
    message: str
    """Human readable details, possibly empty: the settings the federate side applied, could not use (with
    the line and the reason) or has no use for, then the message of the RTI."""


class EvokeOutcome(NamedTuple):
    """What `evoke_callback_counted` or `evoke_multiple_callbacks_counted` did (10.57, 10.58). An extension of
    the library: the services of the standard return the pending callback indicator alone."""

    delivered: int
    """The callbacks the invocation delivered: at most one for Evoke Callback, none in the IMMEDIATE
    callback model."""
    pending: bool
    """Whether more callbacks are pending: what `evoke_callback` and `evoke_multiple_callbacks` return."""


class JoinResult(NamedTuple):
    """Result of Join Federation Execution (4.11)."""

    federate_handle: FederateHandle
    """Handle of the joined federate."""
    logical_time_implementation_name: str
    """Name of the logical time implementation of the federation execution."""
    time_kind: TimeKind
    """The same information as a `TimeKind`."""


class RawJoinResult(NamedTuple):
    """Result of Join Federation Execution (4.11) by `RtiAmbassador.join_raw`. An extension of the library."""

    federate_handle: FederateHandle
    """Handle of the joined federate."""
    logical_time_implementation_name: str
    """Name of the logical time implementation of the federation execution, as the RTI gave it;
    `HLAfloat64Time` for the empty name (4.5.1)."""
    time_kind: TimeKind | None
    """The implementation as a `TimeKind` when it is one of the two standardized ones; `None` for another
    one, whose logical times are `bytes` for the federate to encode and decode."""


class FederationExecutionInformation(NamedTuple):
    """One entry of the Report Federation Executions callback (4.8)."""

    federation_execution_name: str
    """Name of the federation execution."""
    logical_time_implementation_name: str
    """Name of its logical time implementation, for example `HLAfloat64Time`."""


class FederationExecutionMemberInformation(NamedTuple):
    """One entry of the Report Federation Execution Members callback (4.10)."""

    federate_name: str
    """Name of the joined federate."""
    federate_type: str
    """Type of the joined federate."""


class FederateHandleSaveStatusPair(NamedTuple):
    """Save status of one federate, from the Federation Save Status Response callback (4.26)."""

    federate: FederateHandle
    """The federate."""
    save_status: SaveStatus
    """Its progress in the save."""


class FederateRestoreStatus(NamedTuple):
    """Restore status of one federate, from the Federation Restore Status Response callback (4.35)."""

    pre_restore_handle: FederateHandle
    """Handle of the federate before the restore."""
    post_restore_handle: FederateHandle | None
    """Handle of the federate after the restore; `None` for a federate that takes no part in a restore."""
    restore_status: RestoreStatus
    """Its progress in the restore."""
