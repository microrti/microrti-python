# Changelog

All notable changes to this project are documented in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.4] - 2026-12-30

On top of the MicroRTI Rust crates 0.8.4 (they were 0.8.3). A federate needs no change.

### Fixed

In the Rust client this package is built on:

- No callback begins any more once `close` or `disconnect` has returned. Since 0.7.2 one could, in the rare
  circle that the notes of 0.7.3 describe as a known limit.
- No deadlock any more when a callback evokes another `RtiAmbassador` while a thread connects that one again
  after a loss, and the federate ambassador of the lost connection is being dropped and closes the
  `RtiAmbassador` of that callback, or evokes its own.
- `connect` no longer fails with `RTIinternalError` because the federate ambassador of an older connection than
  the last one is still being dropped: it does not wait for that.
- `disconnect` ends the connection it was called on and no other. When another thread ended that one and
  connected again before the RTI had answered, the new connection was ended as well.

## [0.7.3] - 2026-12-29

On top of the MicroRTI Rust crates 0.8.3 (they were 0.8.2). A federate needs no change.

### Fixed

- `close` and `disconnect` no longer wait for an Evoke that another thread began at the same moment and that
  finds no connection. They lasted as long as its minimum time: a federate with a thread that evokes in a loop
  met it now and then. Nor do they wait for the callback or the Evoke in progress of the next connection, when
  another thread connects again before they have returned.
- A callback that evokes another `RtiAmbassador`, while that one connects again after a loss and waits for a
  callback which in turn waits for the first, no longer waits until the end of the minimum time of the Evoke.
- Over the network on Windows, `connect` and the reconnection after a lost connection try again when the system
  answers that it has no local port (error 10055), which it does now and then with thousands of ports free.

### Known limit

- Since 0.7.2, `close` and `disconnect` can return just before a callback begins, in one rare circle: it goes
  through the drop of the federate ambassador of an earlier connection, while the `RtiAmbassador` is connected
  again and receives callbacks.

## [0.7.2] - 2026-12-29

On top of the MicroRTI Rust crates 0.8.2 (they were 0.8.1). A federate needs no change, unless it evokes with a
minimum time of zero in a loop: see below.

### Fixed

- Over the network, `evoke_callback`, `evoke_multiple_callbacks` and their `_counted` forms no longer wait a
  millisecond or two more than asked, which limited a federate of the `EVOKED` model to less than a thousand
  callbacks a second. A minimum time of zero now returns at once when nothing is there: a loop that relied on
  that wait to leave the processor alone has to give a minimum time.
- Callbacks in progress on several threads that close, disconnect or drop the `RtiAmbassador` of each other,
  disable or evoke each other's callbacks no longer wait for each other for ever, nor panic on macOS. The call
  that would close the circle does not wait; what it asks for is done all the same. In that one place
  `connect`, after a lost connection, raises `RTIinternalError` instead of blocking.
- `close` on one thread no longer takes away the federate ambassador of a `connect` that succeeds on another
  thread at the same moment, which left a connection whose callbacks reached nobody.
- In the `EVOKED` model, `close` and `disconnect` return after the federate ambassador is dropped also when the
  thread that evoked the last callback drops it.
- An RTI inside the process (`EmbeddedRti`): registering, updating and deleting object instances no longer
  takes a time proportional to the number of instances of the federation execution, and the memory kept about
  a federate no longer grows with the instances that were deleted.

## [0.7.1] - 2026-12-24

On top of the MicroRTI Rust crates 0.8.1 (they were 0.8.0). A federate needs no change.

### Fixed

- A thread that evoked the callbacks of an `RtiAmbassador` in a loop could keep every other thread that evoked
  the same one, or disconnected it, waiting for as long as the loop lasted. They now take turns.
- The errors about logical times of another implementation no longer name methods of the Rust client.

## [0.7.0] - 2026-12-23

On top of the MicroRTI Rust crates 0.8.0 (they were 0.7.3), whose changelog says more: what changes there is
in the server, which this package does not have. A federate needs no change.

### Added

- `RtiAmbassador.join_raw(federate_type, federation_name, *, federate_name=None,
  additional_fom_modules=None)`: Join Federation Execution (4.11) whatever the logical time implementation
  of the federation execution, also one that the federates provide (4.1.5). It returns a `RawJoinResult`,
  whose `time_kind` is `None` for such an implementation. The logical times and intervals are then
  `bytes`, in the thirteen services that take one, the four queries that return one and the nine callbacks
  that carry one. The four Joins of the standard raise `CouldNotCreateLogicalTimeFactory` as before. An
  extension of MicroRTI, as in the Rust client.
- `RtiAmbassador.callback_time_implementation_name()`: the name of the logical time implementation the
  times of a callback are in, also after a resignation. An extension of MicroRTI.

### Changed

- The type stubs give the logical times of results and callbacks as `LogicalTime | Any`, and accept
  `bytes` as a logical time argument. Annotations written for `LogicalTime` stay valid.
- `bytes` given as a logical time by a federate that is not joined go to the RTI, which raises
  `FederateNotExecutionMember` (`NotConnected` without a connection), where they were a `TypeError`. In a
  federation execution of a standardized implementation they still are one.

## [0.6.2] - 2026-12-23

On top of the MicroRTI Rust crates 0.7.3 (they were 0.7.2), whose changelog says more: the fixes are in
the listeners of the RTI on Windows and in its administration API, which this package does not have. The
Python API does not change, and a federate needs no change.

## [0.6.1] - 2026-12-22

On top of the MicroRTI Rust crates 0.7.2 (they were 0.7.1), whose changelog says more: among others,
a logical time or lookahead of another representation than the federation execution's now goes to the RTI
as no time at all, and the RTI raises the exception that applies (1.6), instead of a refusal by the library.

### Changed

- The release runs the test suite on each of the four Linux wheels too, in its PyPA image, with Python
  3.11 and the newest Python, as it did on macOS and Windows; they were only tried with the examples. On
  Linux every test runs, the network tests against the server of the MicroRTI release of the crates
  included, and a skipped test stops the release.

## [0.6.0] - 2026-12-21

On top of the MicroRTI Rust crates 0.7.1 (they were 0.7.0), whose changelog says more. The Python API
only grows, and a federate needs no change.

### Added

- `RtiAmbassador.is_joined()`: whether the federate is joined to a federation execution, from a successful
  Join Federation Execution (4.11) until Resign Federation Execution (4.12) succeeds, the Federate Resigned
  callback (4.13) is delivered or the connection ends. `time_kind()` told it by raising
  `FederateNotExecutionMember`. An extension of MicroRTI.
- `RtiAmbassador.is_within_callback()`: whether the calling thread is executing a callback of this
  ambassador, `connection_lost` included, where the six services of 12.8 raise
  `CallNotAllowedFromWithinCallback`. An extension of MicroRTI.
- `EmbeddedRti.unregister(scheme)` removes the process-wide registration that `register` made for this
  RTI, and with it the reference that kept the RTI alive; a scheme registered since for another RTI stays.
  `EmbeddedRti.registered_schemes()` lists the schemes that still lead to this RTI.

### Changed

- Depends on `microrti-client`, `microrti-encoding` and `microrti-fom` 0.7.1. The network tests of the CI
  run against the `microrti` and `chat` binaries of MicroRTI v0.7.1.
- `EmbeddedRti` is the RTI of MicroRTI 0.7.1; `HLARTIversion` in the Management Object Model says so.
- `FomUrlPolicy.directory_path()`, `repr` and `str` take the Windows form of the directory, without the
  `\\?\` prefix, from `microrti-fom`, which gives it since 0.7.1; the package no longer depends on `dunce`.
  The values do not change.

### Fixed

- A Connect invoked while another thread waited in `evoke_callback` or `evoke_multiple_callbacks` on the
  same ambassador without a connection could be held back by that wait. Connect now ends it, and an evoke
  invoked during a Connect waits for it, no longer than its minimum time, then delivers the callbacks of
  the new connection (fixed in `microrti-client` 0.7.1).

## [0.5.0] - 2026-12-11

On top of the MicroRTI Rust crates 0.7.0 (they were 0.6.0), whose changelog says more. The Python API does
not change, and a federate needs no change.

### Changed

- Depends on `microrti-client`, `microrti-encoding` and `microrti-fom` 0.7.0. The network tests of the CI
  run against the `microrti` and `chat` binaries of MicroRTI v0.7.0.
- `EmbeddedRti` is the RTI of MicroRTI 0.7.0; `HLARTIversion` in the Management Object Model says so. The
  administration page and the token that 0.7.0 brings are those of the `microrti` server: an `EmbeddedRti`
  has no administration API.

## [0.4.0] - 2026-12-10

On top of the MicroRTI Rust crates 0.6.0 (they were 0.5.0), whose changelog says more. The Python API does
not change, and a federate needs no change.

### Changed

- Depends on `microrti-client`, `microrti-encoding` and `microrti-fom` 0.6.0. The network tests of the CI
  run against the `microrti` and `chat` binaries of MicroRTI v0.6.0.
- `EmbeddedRti` is the RTI of MicroRTI 0.6.0; `HLARTIversion` in the Management Object Model says so. The
  administration API that 0.6.0 adds belongs to the `microrti` server: an `EmbeddedRti` has none, and
  `microrti-cli` does not see it.
- A `microrti` server 0.6 refuses the WebSocket handshakes of web pages whose origin is not allowed. This
  client sends no `Origin` and connects over `ws://` and `wss://` as before.

## [0.3.2] - 2026-12-08

### Added

- Wheels for macOS (Apple silicon from macOS 11, Intel from macOS 10.12) and Windows (x86-64 and ARM64),
  each built and tested on a machine of its platform: pip no longer needs Rust there. The MicroRTI crates
  are the same as in 0.3.1 (0.5.0).

### Fixed

- On Windows, `FomUrlPolicy.directory_path()`, `repr` and `str` give the directory as `Path.resolve()`
  does, without the `\\?\` prefix that resolving it in Rust adds.

## [0.3.1] - 2026-12-07

### Fixed

- Shortened a project link label to meet the package metadata limit for the first PyPI release.
  The Python client and its Rust dependencies are the same as in 0.3.0.

## [0.3.0] - 2026-12-02

On top of the MicroRTI Rust crates 0.5.0 (they were 0.4.1), whose changelog says more. Two changes may
break a federate: FOM modules named by URL, and the federation saves of a `microrti` server 0.4.

### Added

- `FomUrlPolicy`, `FomUrlReader` and the methods `set_fom_url_policy`, `set_fom_url_reader` and
  `fom_url_reader` of `EmbeddedRti`, with the names of the Rust library: which FOM modules and MIMs named
  by URL an `EmbeddedRti` reads (`FomUrlPolicy.unrestricted()`, the default, `.refused()`,
  `.directory(path)`) and the time limit for all the modules of one Create or Join Federation Execution
  (`FomUrlReader().with_timeout(seconds)`, 30 seconds by default).
- `RtiAmbassador.close()`, and the `with` block that invokes it at its end: the connection ends without
  Disconnect, whatever the state of the federate; a federate still joined is resigned by the RTI with its
  automatic resign directive, as a lost federate (IEEE 1516.1-2025, 4.1.6). It never fails, does nothing
  when not connected and, unlike Disconnect, may be invoked inside a callback. An extension of MicroRTI.
- `RtiAmbassador.with_call_timeout(seconds)`, another handle of the same ambassador whose services wait at
  most that long for the RTI, then raise `RTIinternalError`, recognized by the new function
  `microrti.is_call_timeout`; `call_timeout()` reads the limit. The RTI may still carry out a service
  given up. An extension of MicroRTI.
- `RtiAmbassador.evoke_callback_counted` and `evoke_multiple_callbacks_counted`, Evoke Callback and Evoke
  Multiple Callbacks (10.57, 10.58) that return an `EvokeOutcome`: the number of callbacks delivered and
  the pending callback indicator. An extension of MicroRTI.

### Changed

- Depends on `microrti-client`, `microrti-encoding` and `microrti-fom` 0.5.0. The network tests of the CI
  run against the `microrti` and `chat` binaries of MicroRTI v0.5.0. The enumerations are converted by
  their numbers in the Rust client (`to_i32`, `TryFrom<i32>`); the Python classes do not change.
- **Incompatible**: FOM modules and MIMs named by URL (`FomModule.url`). The `microrti` server 0.5 reads by
  default every `file:`, `http:` and `https:` URL a federate names, wherever it leads; it read none unless
  its operator set `fom_url_directory`. Its operator restricts it with `fom_urls = "none"` or
  `fom_url_directory`. `EmbeddedRti` reads the same URLs, `http:` and `https:` included, and now refuses a
  designator without a scheme (`Fleet.xml`, `/srv/fom/Fleet.xml`) with `CouldNotOpenFOM`
  (`CouldNotOpenMIM` for a MIM): write `file:///srv/fom/Fleet.xml` (`pathlib.Path.as_uri()`), or send the
  content with `FomModule.file`, which every RTI accepts. A relative `file:` URL is read only under
  `FomUrlPolicy.directory`, relative to the directory.
- **Incompatible** (`microrti` server): the saves written by a `microrti` server 0.4 in its
  `save_directory` cannot be restored by a server 0.5, which writes a new save format with a checksum:
  Request Federation Restore is answered with `request_federation_restore_failed` (4.28), and the server
  logs the reason. A save damaged after it was written is refused the same way. Nothing changes for a
  federate otherwise; an `EmbeddedRti` keeps its saves in memory, within the process.
- `EmbeddedRti` is the RTI of MicroRTI 0.5.0. A module named by URL is read without holding the RTI, the
  other federates go on: at most 64 URLs, 8 MiB each and 16 MiB in all for one Create or Join Federation
  Execution, within its time limit. A FOM module or MIM with more than 1 048 576 `<` or `=` raises
  `ErrorReadingFOM` (`ErrorReadingMIM`) before it is parsed.

### Fixed

- `evoke_callback` and `evoke_multiple_callbacks` given a number of seconds too large to be added to the
  current instant (`1.8e19`) raised `PanicException`; they wait without end, until a callback comes (or
  Ctrl-C).
- Create Federation Execution with a MIM and a FOM module that both cannot be read raises
  `CouldNotOpenMIM`, which IEEE 1516.1-2025 4.5.5 ranks above `CouldNotOpenFOM`; it raised
  `CouldNotOpenFOM`.

## [0.2.1] - 2026-12-02

On top of the MicroRTI Rust crates 0.4.1 (they were 0.3.0). The Python API is the same; what changes
comes from the crates, whose changelog says more.

### Changed

- Depends on `microrti-client`, `microrti-encoding` and `microrti-fom` 0.4.1. The network tests of the CI
  run against the `microrti` and `chat` binaries of MicroRTI v0.4.1.
- The `microrti` server, from 0.4.0 on, no longer reads a FOM module or MIM named by URL or path on its
  host unless its operator sets `fom_url_directory`: `FomModule.url` then raises `CouldNotOpenFOM` (or
  `CouldNotOpenMIM`). `FomModule.file` and a plain path send the content of a local file and are not
  affected. An `EmbeddedRti` still reads every URL it is given.

### Fixed

- A service invoked while not connected raises `NotConnected` without reading its FOM module or MIM files
  (a file that could not be read raised `CouldNotOpenFOM` or `CouldNotOpenMIM` first), and Join
  Federation Execution invoked from a callback raises `CallNotAllowedFromWithinCallback` before reading
  them (IEEE 1516.1-2025, 1.6, 4.11, 12.8).
- Over the network, a call made at the very moment the session ends now always returns, with the reason
  the session ended; it could wait for ever.
- Connect over the network fails when the RTI grants the session with an invalid sequence number in the
  header of `CTRL_NEW_SESSION_STATUS` (IEEE 1516.1-2025, 12.13.4.6); it was accepted.
- `EmbeddedRti` is the RTI of MicroRTI 0.4.1: a pending Enable Time Regulation is honoured as soon as the
  time-constrained federate that held it back invokes Disable Time Constrained (8.2); an update due when
  its time-regulating sender resigns is delivered before Initiate Federate Save (4.19); a FOM module named
  by a path to a named pipe or a device raises `ErrorReadingFOM` instead of blocking the RTI; a damaged
  save whose FDD differs from the one of the federation execution is not restored; with Delay
  Subscription Evaluation enabled, the MOM interactions and updates are evaluated when they are
  delivered (8.1.8); a federate that becomes time-regulating after a time-constrained federate was
  instructed to save at a time cannot send it anything up to that time (4.19).

## [0.2.0] - 2026-12-01

On top of the MicroRTI Rust crates 0.3.0 (they were 0.1.1). The Python API is the same; what changes
comes from the crates, whose changelog says more.

### Added

- The first release on GitHub: wheels for Linux (`manylinux_2_28` and `musllinux_1_2`, x86_64 and
  aarch64) and the source distribution, with their SHA-256. Nothing is published on PyPI; the README says
  how to install from the release.

### Changed

- Depends on `microrti-client`, `microrti-encoding` and `microrti-fom` 0.3.0. The network tests of the CI
  run against the `microrti` and `chat` binaries of MicroRTI v0.3.0.
- Connect: the `ConfigurationResult` is completed with what the federate side did with the configuration
  (IEEE 1516.1-2025 4.2). Over the Federate Protocol, `address_used` is `True` when the link reached the
  RTI at the address given, and the `FED_*` and `TLS_*` settings it applied give `SETTINGS_APPLIED` and
  are named in `message`. An ambassador of an `EmbeddedRti` names them as without effect, and
  `address_used` is `True` when the scheme registered with `EmbeddedRti.register` chose the RTI.
- Connect: an unknown `FED_*` or `TLS_*` key or a value that cannot be read no longer raises
  `ConnectionFailed`: the connection is made and the result is `SETTINGS_FAILED_TO_PARSE`, with the line
  and the reason in `message`. Over `tls://` and `wss://`, a `TLS_*` line the federate side cannot use
  still raises `ConnectionFailed`, naming the line: it may be the trust anchors written wrong (a
  deliberate deviation of MicroRTI from 4.2).
- Over the network, a response of the RTI larger than the federate's message size limit raises
  `RTIinternalError` and the session goes on; the `microrti` RTI 0.3.0 answers a request larger than its
  own limit (a Create Federation Execution with large FOM modules, for instance) the same way. Both ended
  the session before. A callback larger than the federate's limit still ends it.
- `EmbeddedRti` is the RTI of MicroRTI 0.3.0. When the FOM modules leave the automatic resign directive
  unspecified, it is now CancelThenDeleteThenDivest (IEEE 1516.2-2025 4.13.3; it was No Action): the
  object instances of a lost federate are deleted. FOM modules are checked against more rules of
  IEEE 1516.2-2025 and merged as its clause 7 requires (more InvalidFOM and InconsistentFOM). An empty
  logical time implementation name at Create Federation Execution means `HLAfloat64Time` (4.5.1). A
  time-constrained federate receives a message stamped with its GALT once no other federate can still
  send with that timestamp (8.8, 8.9), and the other corrections of time management of MicroRTI 0.1.2.
- `microrti.encoding`: the codec of a FOM resolves the basic data representations it defines of any size
  up to 1024 bits, with the octet boundary of IEEE 1516.2-2025 4.14.10: up to 64 bits they are an `int`
  (only 8, 16, 32 and 64 bits were; the others were `bytes` that took the rest of the input). A
  discriminant of an `HLAvariantRecord` that no alternative applies to is encoded and decoded alone
  (a `Variant` without value; it was refused). `HLAextendableVariantRecord` always writes the padding
  after its length (4.14.10.3), which changes the encoding of a record whose discriminant has more than
  four octets and that carries no alternative (16 octets, not 12), and its length is signed.

## [0.1.0]

First version: a Python client for HLA 4 (IEEE Std 1516.1-2025) on top of the MicroRTI Rust client
0.1.1.

### Added

- `RtiAmbassador` with every federate-initiated service of clauses 4 to 10 (178 Federate Protocol
  messages, and the four callback delivery services of 12.13.3.2), under the names of the Rust client.
- `FederateAmbassador` with one method per callback (62), and the callbacks as values: one frozen
  dataclass per callback in `microrti.callbacks`, for a function given to Connect or for `match`.
- Both callback models, `EVOKED` and `IMMEDIATE`. The interpreter lock is released while a service
  waits; an exception in a callback is logged and reported to the RTI as a failed callback.
- Links: the Federate Protocol over TCP, TLS, WebSocket and secure WebSocket, and `EmbeddedRti`, an RTI
  inside the process.
- Handles, the logical times `HLAinteger64Time` and `HLAfloat64Time` with their intervals, the
  enumerations as `enum.Enum`, one exception class per exception of the standard under `RtiError`.
- `microrti.encoding`: `FomCodec` for the data types of the standard MIM and of FOM modules.
- Type stubs for the whole API (`py.typed`), generated with the service layer by `tools/gen_python.py`
  from the protobuf files of the standard.
- Examples: a chat compatible with the `chat` example of MicroRTI, two federates on the embedded RTI, time
  management.
- Wheels for the stable ABI of CPython 3.11 and newer.
