"""Type stubs of the native module `microrti._native`. Import from `microrti`, not from here."""

import enum
import os
import pathlib
import types
from collections.abc import Callable, Iterable, Mapping
from typing import Any, ClassVar, Self, TypeAlias, final

from ._enums import CallbackModel, OrderType, ResignAction, ServiceGroup
from ._federate import FederateAmbassador
from ._types import (
    ConfigurationResult,
    EvokeOutcome,
    JoinResult,
    LogicalTime,
    LogicalTimeInterval,
    RangeBounds,
    RawJoinResult,
    TimeKind,
)
from .callbacks import Callback

__version__: str

BytesLike: TypeAlias = bytes | bytearray | memoryview

class _Handle:
    def __init__(self, encoded: BytesLike) -> None: ...
    @property
    def encoded(self) -> bytes:
        """The encoded bytes of the handle."""
    def __bytes__(self) -> bytes: ...
    def __hash__(self) -> int: ...
    def __eq__(self, other: object) -> bool: ...
    def __lt__(self, other: Self) -> bool: ...
    def __le__(self, other: Self) -> bool: ...
    def __gt__(self, other: Self) -> bool: ...
    def __ge__(self, other: Self) -> bool: ...

@final
class FederateHandle(_Handle):
    """Handle of a joined federate."""

@final
class ObjectClassHandle(_Handle):
    """Handle of an object class of the FDD."""

@final
class AttributeHandle(_Handle):
    """Handle of a class attribute of the FDD."""

@final
class InteractionClassHandle(_Handle):
    """Handle of an interaction class of the FDD."""

@final
class ParameterHandle(_Handle):
    """Handle of an interaction parameter of the FDD."""

@final
class ObjectInstanceHandle(_Handle):
    """Handle of an object instance."""

@final
class DimensionHandle(_Handle):
    """Handle of a dimension of the FDD."""

@final
class RegionHandle(_Handle):
    """Handle of a region created with Create Region."""

@final
class TransportationTypeHandle(_Handle):
    """Handle of a transportation type."""

@final
class MessageRetractionHandle(_Handle):
    """Handle of a sent message that may still be retracted."""

@final
class HLAinteger64Interval:
    """A logical time interval of the representation `HLAinteger64Time`."""

    def __init__(self, value: int = 0) -> None: ...
    @property
    def value(self) -> int:
        """The value as a number."""
    def encode(self) -> bytes:
        """The 8-byte big-endian encoded form."""
    @staticmethod
    def decode(encoded: BytesLike) -> HLAinteger64Interval:
        """Decodes the 8-byte big-endian encoded form."""
    @staticmethod
    def zero() -> HLAinteger64Interval:
        """The zero interval."""
    @staticmethod
    def epsilon() -> HLAinteger64Interval:
        """The epsilon interval: the smallest positive interval of this representation."""
    def is_zero(self) -> bool:
        """True for the zero interval."""
    def is_epsilon(self) -> bool:
        """True for the epsilon interval."""
    def __add__(self, other: HLAinteger64Interval) -> HLAinteger64Interval: ...
    def __sub__(self, other: HLAinteger64Interval) -> HLAinteger64Interval: ...
    def __int__(self) -> int: ...
    def __float__(self) -> float: ...
    def __hash__(self) -> int: ...
    def __eq__(self, other: object) -> bool: ...
    def __lt__(self, other: HLAinteger64Interval) -> bool: ...
    def __le__(self, other: HLAinteger64Interval) -> bool: ...
    def __gt__(self, other: HLAinteger64Interval) -> bool: ...
    def __ge__(self, other: HLAinteger64Interval) -> bool: ...

@final
class HLAfloat64Interval:
    """A logical time interval of the representation `HLAfloat64Time`."""

    def __init__(self, value: float = 0.0) -> None: ...
    @property
    def value(self) -> float:
        """The value as a number."""
    def encode(self) -> bytes:
        """The 8-byte big-endian encoded form."""
    @staticmethod
    def decode(encoded: BytesLike) -> HLAfloat64Interval:
        """Decodes the 8-byte big-endian encoded form."""
    @staticmethod
    def zero() -> HLAfloat64Interval:
        """The zero interval."""
    @staticmethod
    def epsilon() -> HLAfloat64Interval:
        """The epsilon interval: the smallest positive interval of this representation."""
    def is_zero(self) -> bool:
        """True for the zero interval."""
    def is_epsilon(self) -> bool:
        """True for the epsilon interval."""
    def __add__(self, other: HLAfloat64Interval) -> HLAfloat64Interval: ...
    def __sub__(self, other: HLAfloat64Interval) -> HLAfloat64Interval: ...
    def __float__(self) -> float: ...
    def __hash__(self) -> int: ...
    def __eq__(self, other: object) -> bool: ...
    def __lt__(self, other: HLAfloat64Interval) -> bool: ...
    def __le__(self, other: HLAfloat64Interval) -> bool: ...
    def __gt__(self, other: HLAfloat64Interval) -> bool: ...
    def __ge__(self, other: HLAfloat64Interval) -> bool: ...

@final
class HLAinteger64Time:
    """A logical time of the representation `HLAinteger64Time`: a 64-bit signed integer."""

    def __init__(self, value: int = 0) -> None: ...
    @property
    def value(self) -> int:
        """The value as a number."""
    def encode(self) -> bytes:
        """The 8-byte big-endian encoded form."""
    @staticmethod
    def decode(encoded: BytesLike) -> HLAinteger64Time:
        """Decodes the 8-byte big-endian encoded form."""
    @staticmethod
    def initial() -> HLAinteger64Time:
        """The initial time of this representation."""
    @staticmethod
    def final() -> HLAinteger64Time:
        """The final time of this representation."""
    def is_initial(self) -> bool:
        """True for the initial time."""
    def is_final(self) -> bool:
        """True for the final time."""
    def distance(self, other: HLAinteger64Time) -> HLAinteger64Interval:
        """The distance to another time of the same representation, as an interval."""
    def __add__(self, interval: HLAinteger64Interval) -> HLAinteger64Time: ...
    def __sub__(self, interval: HLAinteger64Interval) -> HLAinteger64Time: ...
    def __int__(self) -> int: ...
    def __float__(self) -> float: ...
    def __hash__(self) -> int: ...
    def __eq__(self, other: object) -> bool: ...
    def __lt__(self, other: HLAinteger64Time) -> bool: ...
    def __le__(self, other: HLAinteger64Time) -> bool: ...
    def __gt__(self, other: HLAinteger64Time) -> bool: ...
    def __ge__(self, other: HLAinteger64Time) -> bool: ...

@final
class HLAfloat64Time:
    """A logical time of the representation `HLAfloat64Time`: a double that is not NaN."""

    def __init__(self, value: float = 0.0) -> None: ...
    @property
    def value(self) -> float:
        """The value as a number."""
    def encode(self) -> bytes:
        """The 8-byte big-endian encoded form."""
    @staticmethod
    def decode(encoded: BytesLike) -> HLAfloat64Time:
        """Decodes the 8-byte big-endian encoded form."""
    @staticmethod
    def initial() -> HLAfloat64Time:
        """The initial time of this representation."""
    @staticmethod
    def final() -> HLAfloat64Time:
        """The final time of this representation."""
    def is_initial(self) -> bool:
        """True for the initial time."""
    def is_final(self) -> bool:
        """True for the final time."""
    def distance(self, other: HLAfloat64Time) -> HLAfloat64Interval:
        """The distance to another time of the same representation, as an interval."""
    def __add__(self, interval: HLAfloat64Interval) -> HLAfloat64Time: ...
    def __sub__(self, interval: HLAfloat64Interval) -> HLAfloat64Time: ...
    def __float__(self) -> float: ...
    def __hash__(self) -> int: ...
    def __eq__(self, other: object) -> bool: ...
    def __lt__(self, other: HLAfloat64Time) -> bool: ...
    def __le__(self, other: HLAfloat64Time) -> bool: ...
    def __gt__(self, other: HLAfloat64Time) -> bool: ...
    def __ge__(self, other: HLAfloat64Time) -> bool: ...

@final
class FomModule:
    """Designator of a FOM module or MIM for Create and Join Federation Execution (4.5, 4.11).

    Wherever a module is expected, a `str` or `os.PathLike` is taken as the path of a local file.
    """

    @staticmethod
    def file(path: str | os.PathLike[str]) -> FomModule:
        """A module read from a local file when the service is invoked; its name and content are sent."""
    @staticmethod
    def content(name: str, content: BytesLike | str) -> FomModule:
        """A module given by file name and full content (`bytes`, or `str` encoded as UTF-8)."""
    @staticmethod
    def compressed(archive: BytesLike) -> FomModule:
        """A module compressed as a ZIP archive."""
    @staticmethod
    def url(url: str) -> FomModule:
        """A module the RTI reads from a URL, on its own host; the designator of the module is the URL as given.

        The `microrti` server and `EmbeddedRti` read `file:` URLs (a file of the host of the RTI,
        `file:///srv/fom/Fleet.xml`), and `http:` and `https:` URLs (downloaded by the RTI), unless their
        operator restricts it (`fom_urls = "none"` or `fom_url_directory` for the server,
        `EmbeddedRti.set_fom_url_policy`). A path without a scheme is not a URL and is refused with
        `CouldNotOpenFOM` (`CouldNotOpenMIM` for a MIM). Another RTI may read other URLs, or none.
        `FomModule.file` sends the content of a local file instead, which every RTI accepts.
        """

@final
class RtiConfiguration:
    """The optional arguments of Connect that select and tune the RTI (4.2).

    Wherever a configuration is expected, a `str` is taken as the RTI address.
    """

    def __init__(
        self, rti_address: str = "", *, configuration_name: str = "", additional_settings: str = ""
    ) -> None: ...
    @property
    def rti_address(self) -> str:
        """Address of the RTI, empty for the default. Its scheme selects the transport."""
    @property
    def configuration_name(self) -> str:
        """Name of a configuration known to the RTI, empty for the default."""
    @property
    def additional_settings(self) -> str:
        """Implementation specific settings, one `KEY=VALUE` per line."""

@final
class Credentials:
    """Credentials presented to the authorization service of the RTI by Connect (12.5)."""

    def __init__(self, credentials_type: str, data: BytesLike) -> None: ...
    @staticmethod
    def no_credentials() -> Credentials:
        """The predefined `HLAnoCredentials`."""
    @staticmethod
    def plain_text_password(password: str) -> Credentials:
        """The predefined `HLAplainTextPassword` (12.6)."""
    @property
    def credentials_type(self) -> str:
        """Name of the credentials type."""
    @property
    def data(self) -> bytes:
        """The credentials data."""

def encode_hla_unicode_string(text: str) -> bytes:
    """Encodes text as an `HLAunicodeString`."""

def decode_hla_unicode_string(encoded: BytesLike) -> str:
    """Decodes an `HLAunicodeString`. Raises `CouldNotDecode` on malformed input."""

@final
class FomCodec:
    """Encodes and decodes values of the data types of a FOM, by the name of the data type.

    `FomCodec()` knows the data types of the HLA standard MIM; `FomCodec([module, ...])` adds the data
    types of FOM modules, each a path or a `FomModule`; `mim` replaces the standard MIM.
    """

    def __init__(
        self,
        modules: Iterable[FomModule | str | os.PathLike[str]] | FomModule | str | os.PathLike[str] | None = None,
        *,
        mim: FomModule | str | os.PathLike[str] | None = None,
    ) -> None: ...
    def encode(self, data_type: str, value: Any) -> bytes:
        """Encodes `value` as the data type called `data_type`.

        Raises `KeyError` for an unknown data type and `CouldNotEncode` for a value that does not fit.
        """
    def decode(self, data_type: str, data: BytesLike) -> Any:
        """Decodes `data`, which must hold exactly one value of the data type called `data_type`.

        Raises `KeyError` for an unknown data type and `CouldNotDecode` for malformed data.
        """
    def decode_prefix(self, data_type: str, data: BytesLike) -> tuple[Any, int]:
        """Decodes one value from the start of `data`; returns it with the number of bytes it used."""
    def data_type_names(self) -> list[str]:
        """Names of all data types, in alphabetical order."""
    def has_data_type(self, data_type: str) -> bool:
        """True if the FOM has a data type of this name."""
    def attribute_data_type(self, object_class: str, attribute: str) -> str | None:
        """Name of the data type of an attribute, by the names of its object class and of the attribute."""
    def parameter_data_type(self, interaction_class: str, parameter: str) -> str | None:
        """Name of the data type of a parameter, by the names of its interaction class and of the parameter."""

@final
class FomUrlPolicy:
    """Which FOM modules and MIMs named by URL (`FomModule.url`) an `EmbeddedRti` reads.

    `unrestricted()`, the default: every `file:` URL of an absolute path and every `http:` and `https:`
    URL. `refused()`: none (`CouldNotOpenFOM`, `CouldNotOpenMIM`). `directory(path)`: only the regular
    files inside one directory, named by `file:` URLs, a relative one (`file:Fleet.xml`) relative to it.
    """

    @staticmethod
    def unrestricted() -> FomUrlPolicy:
        """Every `file:`, `http:` and `https:` URL is read: the default."""
    @staticmethod
    def refused() -> FomUrlPolicy:
        """No URL is read."""
    @staticmethod
    def directory(directory: str | os.PathLike[str]) -> FomUrlPolicy:
        """Only the regular files inside `directory`, named by `file:` URLs, are read.

        Raises `OSError` when the directory does not exist or is not a directory.
        """
    def is_unrestricted(self) -> bool:
        """True for `FomUrlPolicy.unrestricted()`."""
    def is_refused(self) -> bool:
        """True for `FomUrlPolicy.refused()`."""
    def directory_path(self) -> pathlib.Path | None:
        """The directory of `FomUrlPolicy.directory`, every symbolic link resolved; `None` otherwise."""
    def __eq__(self, other: object) -> bool: ...

@final
class FomUrlReader:
    """How an `EmbeddedRti` reads the FOM modules and MIMs named by URL: a policy and a time limit.

    `FomUrlReader()` has the policy `FomUrlPolicy.unrestricted()` and the time limit `DEFAULT_TIMEOUT`.
    """

    DEFAULT_TIMEOUT: ClassVar[float]
    """The time limit of a reader by default, in seconds."""
    MAX_TIMEOUT: ClassVar[float]
    """The longest time limit a reader accepts, in seconds."""

    def __init__(self, policy: FomUrlPolicy | None = None) -> None: ...
    def with_policy(self, policy: FomUrlPolicy) -> FomUrlReader:
        """The same reader with another policy."""
    def with_timeout(self, timeout: float) -> FomUrlReader:
        """The same reader with another time limit, in seconds, for all the modules of one invocation.

        A limit under a millisecond is taken as one millisecond, one beyond `MAX_TIMEOUT` as that.
        """
    def policy(self) -> FomUrlPolicy:
        """The policy of the reader."""
    def timeout(self) -> float:
        """The time limit of the reader, in seconds."""

@final
class EmbeddedRti:
    """An RTI in this process, shared by any number of RTI ambassadors.

    `password` makes the RTI require `Credentials.plain_text_password(password)` at Connect (12.6).
    `tick_period` is the period, in seconds, of the wall-clock driven work of the RTI. The FOM modules
    named by URL are read as the `microrti` server reads them: every `file:`, `http:` and `https:` URL
    unless `set_fom_url_policy` restricts it.
    """

    def __init__(self, *, password: str | None = None, tick_period: float | None = None) -> None: ...
    def ambassador(self) -> RtiAmbassador:
        """A new RTI ambassador whose Connect reaches this RTI, whatever RTI address it is given."""
    def register(self, scheme: str) -> None:
        """Registers this RTI for an address scheme, process-wide; `RtiAmbassador()` then reaches it.

        The scheme is case insensitive; this registration replaces any earlier one of the scheme, and keeps
        the RTI alive until `unregister` removes it.
        """
    def unregister(self, scheme: str) -> bool:
        """Removes the registration of an address scheme if `register` made it for this RTI.

        Returns whether it did; a scheme registered since for another RTI stays as it is. The registration
        no longer keeps the RTI alive.
        """
    def registered_schemes(self) -> list[str]:
        """The address schemes `register` made lead to this RTI and no other took since, lower case, sorted."""
    def set_fom_url_policy(self, policy: FomUrlPolicy) -> None:
        """Sets which FOM modules and MIMs named by URL the RTI reads, for the invocations to come."""
    def set_fom_url_reader(self, reader: FomUrlReader) -> None:
        """Replaces the reader of the FOM modules and MIMs named by URL, for the invocations to come."""
    def fom_url_reader(self) -> FomUrlReader:
        """The reader of the FOM modules and MIMs named by URL."""

@final
class _MockLink:
    def __init__(self) -> None: ...
    def ambassador(self) -> RtiAmbassador: ...
    def take_requests(self) -> list[str]: ...
    def take_printed_requests(self) -> list[str]: ...
    def use_time(self, logical_time_implementation_name: str, time: bytes | None) -> None: ...
    def push_timed_callbacks(self, time: bytes) -> list[str]: ...
    def push_grant_without_time(self) -> None: ...
    def push_exception(self, exception_name: str, details: str) -> None: ...
    def push_no_reply(self) -> None: ...
    def push_callback(self, label: str) -> int: ...
    def lose_connection(self, fault_description: str) -> None: ...
    def callback_responses(self) -> list[tuple[str, str] | None]: ...

def _sample_callbacks() -> list[Callback]: ...
def _deliver_sample_callbacks(federate_ambassador: _Federate) -> list[str | None]: ...
def _exception_names() -> list[str]: ...
def _enum_round_trip(member: enum.Enum) -> enum.Enum: ...
def is_call_timeout(error: BaseException) -> bool:
    """True for the exception of a service given up at the call timeout of its RTI ambassador.

    An `RTIinternalError` whose message says so (see `RtiAmbassador.with_call_timeout`); an extension.
    """
def _shutdown() -> None: ...

_Federate: TypeAlias = FederateAmbassador | Callable[[Callback], object] | None
_Configuration: TypeAlias = RtiConfiguration | str
_Module: TypeAlias = FomModule | str | os.PathLike[str]

@final
class RtiAmbassador:
    """The federate's access to the RTI: every federate-initiated service of clauses 4 to 10 as a method.

    `RtiAmbassador()` reaches an RTI over the Federate Protocol; the RTI address of the configuration given
    to Connect selects the transport (`tcp://host:port`, `tls://`, `ws://host:port/path`, `wss://`, or a
    bare `host[:port]`). `EmbeddedRti().ambassador()` gives an ambassador for an RTI inside this process.

    The methods may be called from several threads. They release the interpreter lock while they wait.
    Errors are raised as subclasses of `RtiError`, one per exception of the standard.
    """

    def __init__(self) -> None: ...
    def hla_version(self) -> str:
        """The HLA version this API implements."""
    def is_connected(self) -> bool:
        """True while connected to an RTI. Also notices a fault the link has reported in the meantime."""
    def is_joined(self) -> bool:
        """True while joined to a federation execution (an extension).

        From a successful Join Federation Execution (4.11) until Resign Federation Execution (4.12)
        succeeds, the Federate Resigned callback (4.13) is delivered, or the connection ends. `time_kind`
        tells the same by raising `NotConnected` or `FederateNotExecutionMember`.
        """
    def is_within_callback(self) -> bool:
        """True when the calling thread is executing a callback of this ambassador (an extension).

        In either callback model, `connection_lost` included; another thread gets `False` meanwhile. On
        such a thread the six services of 12.8 raise `CallNotAllowedFromWithinCallback`.
        """
    def callback_model(self) -> CallbackModel | None:
        """The callback model chosen at Connect, or `None` when not connected."""
    def time_kind(self) -> TimeKind:
        """The time representation of the joined federation execution.

        Raises `NotConnected` or `FederateNotExecutionMember`, and `CouldNotCreateLogicalTimeFactory` when
        `join_raw` joined a federation execution whose logical times are `bytes`.
        """
    def callback_time_implementation_name(self) -> str | None:
        """The name of the logical time implementation the times of a callback are in (an extension).

        Invoked by a callback, it names the implementation of that callback, also of one delivered after
        Resign Federation Execution. Elsewhere: of the latest successful Join of the connection, `None`
        before the first one and without a connection.
        """
    def with_call_timeout(self, timeout: float | None) -> RtiAmbassador:
        """Another handle of the same ambassador whose services wait at most `timeout` seconds for the RTI.

        A service given up raises `RTIinternalError`, recognized by `is_call_timeout`; the RTI may still
        carry it out, so never invoke it again blindly. `None`: no time limit. An extension of the library.
        """
    def call_timeout(self) -> float | None:
        """The time limit of the services of this handle in seconds, `None` without one (an extension)."""

    # ---- Written by hand: Connect, Disconnect, Join, Resign and callback delivery ----
    def connect(
        self,
        federate_ambassador: _Federate,
        callback_model: CallbackModel,
        configuration: _Configuration | None = None,
        credentials: Credentials | None = None,
    ) -> ConfigurationResult:
        """Connect service (4.2); wire message `ConnectRequest`, or the variant with the arguments given.

        `federate_ambassador` receives the callbacks of this connection according to `callback_model`: a
        `FederateAmbassador`, a callable taking one callback value, or `None` to ignore callbacks. The
        `ConfigurationResult` is the answer of the RTI completed with what the link did with the
        configuration.
        """
    def connect_with_credentials(
        self, federate_ambassador: _Federate, callback_model: CallbackModel, credentials: Credentials
    ) -> ConfigurationResult:
        """Connect service (4.2) with credentials; wire message `ConnectWithCredentialsRequest`."""
    def connect_with_configuration(
        self, federate_ambassador: _Federate, callback_model: CallbackModel, configuration: _Configuration
    ) -> ConfigurationResult:
        """Connect service (4.2) with a configuration; wire message `ConnectWithConfigurationRequest`."""
    def connect_with_configuration_and_credentials(
        self,
        federate_ambassador: _Federate,
        callback_model: CallbackModel,
        configuration: _Configuration,
        credentials: Credentials,
    ) -> ConfigurationResult:
        """Connect service (4.2); wire message `ConnectWithConfigurationAndCredentialsRequest`."""
    def disconnect(self) -> None:
        """Disconnect service (4.3); wire message `DisconnectRequest`. Does nothing when not connected."""
    def close(self) -> None:
        """Ends the connection without Disconnect, whatever the state of the federate (an extension).

        The RTI sees the connection end as it would see it lost: a federate still joined is resigned with
        its Automatic Resign Directive (4.1.6, 4.12). Never fails, does nothing when not connected, and may
        be invoked inside a callback. A `with` block closes the ambassador at its end.
        """
    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: types.TracebackType | None,
    ) -> bool: ...
    def join_federation_execution(self, federate_type: str, federation_name: str) -> JoinResult:
        """Join Federation Execution service (4.11); wire message `JoinFederationExecutionRequest`."""
    def join_federation_execution_with_modules(
        self, federate_type: str, federation_name: str, additional_fom_modules: Iterable[_Module] | _Module
    ) -> JoinResult:
        """Join Federation Execution service (4.11); wire message `JoinFederationExecutionWithModulesRequest`."""
    def join_federation_execution_with_name(
        self, federate_name: str, federate_type: str, federation_name: str
    ) -> JoinResult:
        """Join Federation Execution service (4.11); wire message `JoinFederationExecutionWithNameRequest`."""
    def join_federation_execution_with_name_and_modules(
        self,
        federate_name: str,
        federate_type: str,
        federation_name: str,
        additional_fom_modules: Iterable[_Module] | _Module,
    ) -> JoinResult:
        """Join Federation Execution service (4.11); wire message `JoinFederationExecutionWithNameAndModulesRequest`."""
    def join_raw(
        self,
        federate_type: str,
        federation_name: str,
        *,
        federate_name: str | None = None,
        additional_fom_modules: Iterable[_Module] | _Module | None = None,
    ) -> RawJoinResult:
        """Join Federation Execution service (4.11) whatever the logical time implementation (an extension).

        When it is none of the two standardized ones, `time_kind` of the result is `None` and the logical
        times and intervals of the federation execution are `bytes`, which the federate encodes and decodes
        as the implementation defines (4.1.5): in the arguments and results of the services and in the
        arguments of the callbacks. The other four Joins raise `CouldNotCreateLogicalTimeFactory` then.
        """
    def resign_federation_execution(self, resign_action: ResignAction) -> None:
        """Resign Federation Execution service (4.12); wire message `ResignFederationExecutionRequest`."""
    def evoke_callback(self, approximate_minimum_time: float) -> bool:
        """Evoke Callback service (10.57): delivers at most one callback on the calling thread.

        Waits up to `approximate_minimum_time` seconds for one. Returns whether more callbacks are
        pending. Has no effect in the IMMEDIATE callback model.
        """
    def evoke_multiple_callbacks(self, approximate_minimum_time: float, approximate_maximum_time: float) -> bool:
        """Evoke Multiple Callbacks service (10.58): delivers callbacks on the calling thread.

        Delivers for `approximate_minimum_time` seconds, then only while callbacks are immediately
        available and `approximate_maximum_time` seconds have not passed. Returns whether more callbacks
        are pending. Has no effect in the IMMEDIATE callback model.
        """
    def evoke_callback_counted(self, approximate_minimum_time: float) -> EvokeOutcome:
        """`evoke_callback` that also tells whether it delivered a callback (an extension)."""
    def evoke_multiple_callbacks_counted(
        self, approximate_minimum_time: float, approximate_maximum_time: float
    ) -> EvokeOutcome:
        """`evoke_multiple_callbacks` that also tells how many callbacks it delivered (an extension)."""
    def enable_callbacks(self) -> None:
        """Enable Callbacks service (10.59): callbacks are delivered again (the initial condition)."""
    def disable_callbacks(self) -> None:
        """Disable Callbacks service (10.60): callbacks stay queued until Enable Callbacks."""
