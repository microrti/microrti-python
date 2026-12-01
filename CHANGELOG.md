# Changelog

All notable changes to this project are documented in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
