# MicroRTI for Python

A federate client for HLA 4 in Python: the federate interface of IEEE Std 1516.1-2025 and the data
encoding of IEEE Std 1516.2-2025. It is a thin layer over the Rust client of
[MicroRTI](https://github.com/microrti/microrti), an implementation of HLA 4 (IEEE Std 1516-2025,
1516.1-2025 and 1516.2-2025), built with PyO3:

* **every service** of the RTI ambassador (clauses 4 to 10) as a blocking method, and every callback of
  the federate ambassador, generated from the Federate Protocol definition files of the standard;
* **any HLA 4 RTI** that speaks the Federate Protocol (12.13), over TCP, TLS, WebSocket or secure
  WebSocket;
* **an RTI inside the process** for scripts, notebooks and tests: two federates can talk to each other
  without any server;
* both **callback models**, `EVOKED` and `IMMEDIATE`, with the interpreter lock released while a call
  waits;
* native Python values: `set`, `dict`, `bytes`, `enum.Enum`, one exception class per exception of the
  standard, type stubs for everything;
* **HLA data encoding** for the data types of the standard MIM and of your FOM modules.

The documentation is at [microrti.org](https://microrti.org/docs/clients/python/), with a
[tutorial](https://microrti.org/docs/start/first-federate-python/) for a first federate.

## Installation

MicroRTI for Python needs Python 3.11 or newer. Install it from [PyPI](https://pypi.org/project/microrti/).

```sh
python -m pip install microrti
```

PyPI provides wheels for Linux on x86-64 and ARM64 (glibc 2.28 or newer, or musl 1.2 or newer), for
macOS on Apple silicon (macOS 11 or newer) and Intel (macOS 10.12 or newer), and for Windows on x86-64
and ARM64. On other systems, pip builds from the source distribution with [Rust](https://rustup.rs/) 1.88
or newer.

The [GitHub releases](https://github.com/microrti/microrti-python/releases) include the distributions
with their SHA-256 checksums. See [Development](#development) to build from a clone.

## A first federation

This runs as it is. Two federates share a federation execution on an RTI embedded in the process; one
sends an interaction, the other receives it.

```python
import microrti
from microrti import CallbackModel, EmbeddedRti, FederateAmbassador, FomModule, ResignAction
from microrti.encoding import decode, encode

FOM = FomModule.content(
    "Hello.xml",
    """<?xml version="1.0"?>
<objectModel xmlns="http://standards.ieee.org/IEEE1516-2025">
  <interactions><interactionClass><name>HLAinteractionRoot</name>
    <interactionClass><name>Greeting</name><sharing>PublishSubscribe</sharing>
      <transportation>HLAreliable</transportation><order>Receive</order>
      <parameter><name>Text</name><dataType>HLAunicodeString</dataType></parameter>
    </interactionClass>
  </interactionClass></interactions>
</objectModel>""",
)


class Listener(FederateAmbassador):
    """Override the callbacks you care about; the others do nothing."""

    def __init__(self):
        self.heard = []

    def receive_interaction(
        self,
        interaction_class,
        parameter_values,
        user_supplied_tag,
        transportation_type,
        producing_federate,
        sent_regions,
    ):
        self.heard += [decode("HLAunicodeString", value) for value in parameter_values.values()]


embedded = EmbeddedRti()

speaker = embedded.ambassador()
speaker.connect(None, CallbackModel.EVOKED)  # None: this federate ignores callbacks
speaker.create_federation_execution("Hello", FOM)
speaker.join_federation_execution("speaker", "Hello")

listener_ambassador = Listener()
listener = embedded.ambassador()
listener.connect(listener_ambassador, CallbackModel.EVOKED)
listener.join_federation_execution("listener", "Hello")

greeting = speaker.get_interaction_class_handle("Greeting")
text = speaker.get_parameter_handle(greeting, "Text")
speaker.publish_interaction_class(greeting)
listener.subscribe_interaction_class(greeting)

speaker.send_interaction(greeting, {text: encode("HLAunicodeString", "hello, world")})
while not listener_ambassador.heard:  # EVOKED: callbacks run when the federate asks
    listener.evoke_multiple_callbacks(0.01, 0.1)
print(listener_ambassador.heard)  # ['hello, world']

for rti in (speaker, listener):
    rti.resign_federation_execution(ResignAction.NO_ACTION)
speaker.destroy_federation_execution("Hello")
for rti in (speaker, listener):
    rti.disconnect()
```

## Connecting to an RTI

`RtiAmbassador()` reaches an RTI over the Federate Protocol. The RTI address of the configuration given to
Connect selects the transport:

| Address | Transport | Default port |
| --- | --- | --- |
| `tcp://host[:port]`, bare `host[:port]` | TCP | 15164 |
| `tls://host[:port]` | TLS 1.3 | 15165 |
| `ws://host[:port][/path]` | WebSocket | 80 |
| `wss://host[:port][/path]` | secure WebSocket | 443 |

```py
from microrti import CallbackModel, Credentials, RtiAmbassador, RtiConfiguration

rti = RtiAmbassador()
rti.connect_with_configuration(my_federate_ambassador, CallbackModel.IMMEDIATE, "tcp://rti.example:15164")

# The settings of the Federate Protocol and of TLS go into the additional settings, one KEY=VALUE per line.
configuration = RtiConfiguration(
    "tls://rti.example",
    additional_settings="TLS_TRUST_ANCHORS=/etc/rti/ca.pem\nFED_TIMEOUT_RECONNECT=30",
)
rti.connect(
    my_federate_ambassador, CallbackModel.IMMEDIATE, configuration, Credentials.plain_text_password("secret")
)
```

The keys are those of the Rust client: `FED_INT_HEART`, `FED_TIMEOUT_HEART`, `FED_TIMEOUT_RECONNECT`,
`FED_INT_RECONNECT`, `FED_TIMEOUT_CONNECT`, `TLS_TRUST_ANCHORS` (without it TLS encrypts but does not
authenticate the RTI) and `TLS_SERVER_NAME`. A broken connection is resumed by the session layer without
the federate noticing; when that fails, services raise `NotConnected` and the federate ambassador receives
`connection_lost`.

Connect returns a `ConfigurationResult`: the answer of the RTI, completed with what the federate side did
with the configuration (4.2). Over the network, `address_used` is `True` when the link reached the RTI at
the address given (an empty address means the default one), and the settings applied on the federate side
give `SETTINGS_APPLIED` and are named in `message`. With `FED_INT_HEART=5` and `color=blue`, against
MicroRTI:

```text
ConfigurationResult(configuration_used=False, address_used=True,
    additional_settings_result_code=<AdditionalSettingsResultCode.SETTINGS_APPLIED: 2>,
    message='applied on the federate side: FED_INT_HEART; additional settings ignored by the RTI: color')
```

An unknown key or a value that cannot be read does not prevent the connection: the result is
`SETTINGS_FAILED_TO_PARSE` and `message` gives the line and the reason
(``not usable on the federate side: line 1: FED_INT_HEART: `soon` is not a number of seconds``). One
exception: over `tls://` and `wss://`, a `TLS_*` line the federate side cannot use (a misspelt key such
as `TLS_TRUST_ANCHOR`, an empty value, a line without `=`) fails Connect with `ConnectionFailed` naming the
line, since it may be the trust anchors written wrong and the certificate of the RTI would go unchecked.

`EmbeddedRti()` is an RTI in the process; `EmbeddedRti(password="...")` requires credentials.
`embedded.ambassador()` gives an ambassador for it, and `embedded.register("embedded")` makes
`RtiAmbassador()` reach it with the RTI address `embedded:` (`address_used` is then `True`), until
`embedded.unregister("embedded")`; `embedded.registered_schemes()` lists them. Its link has no use for the
`FED_*` and `TLS_*` settings: the result names them as without effect on the federate side.

## Services

A service is a method of `RtiAmbassador` with the name the Rust client gives it, which is the name of its
Federate Protocol message in snake case: `update_attribute_values_with_time`, `query_galt`,
`register_federation_synchronization_point_with_set`. The docstring of each method names the service and
its clause in the standard. Arguments and results:

| HLA | Python |
| --- | --- |
| handles | `ObjectClassHandle`, `AttributeHandle`... : immutable, hashable, ordered; `bytes(handle)` is the encoded form, `ObjectClassHandle(encoded)` takes it back |
| handle sets | any iterable in, `set` out |
| attribute and parameter values | `dict` of handle to `bytes` |
| user-supplied tag | `bytes`; may be left out when it is the last argument |
| logical time | `HLAinteger64Time`, `HLAfloat64Time`, `HLAinteger64Interval`, `HLAfloat64Interval`; a plain `int` or `float` is accepted in arguments and takes the representation of the joined federation execution; `bytes` for another logical time implementation (see [below](#other-logical-time-implementations)) |
| enumerations | `enum.Enum` classes: `ResignAction.DELETE_OBJECTS`, `OrderType.TIMESTAMP`... |
| FOM modules | `FomModule.file(path)`, `.content(name, text)`, `.compressed(zip)`, `.url(url)`; a path alone means a file, whose content is sent; a `.url` is read by the RTI on its own host (see [below](#fom-modules-named-by-url)) |
| optional results | `None` when the RTI has no value (`query_galt`, the retraction handle of a sent message) |
| exceptions | one class per exception of the standard (`microrti.ObjectInstanceNotKnown`...), all subclasses of `microrti.RtiError`; `str(error)` is the detail message |

An argument of the wrong type is a `TypeError` that names the argument.

### Other logical time implementations

A federation execution may use a logical time implementation other than `HLAinteger64Time` and
`HLAfloat64Time`, one that its federates provide (4.1.5), when its RTI allows it. The `microrti` server and
`EmbeddedRti` do not: they create federation executions of the two standardized ones only. `join_raw`
joins one, where the four Joins of the standard raise `CouldNotCreateLogicalTimeFactory`. Its logical
times and intervals are then `bytes`, which your code encodes and decodes as the implementation defines;
the services and the callbacks stay the same:

```py
import struct

from microrti import CallbackModel, FederateAmbassador, RtiAmbassador


def encode_time(seconds: int, nanoseconds: int = 0) -> bytes:  # as "ExampleSecondsTime" defines it
    return struct.pack(">qI", seconds, nanoseconds)


class Clock(FederateAmbassador):
    def time_advance_grant(self, time):
        print("granted", struct.unpack(">qI", time))


rti = RtiAmbassador()
rti.connect(Clock(), CallbackModel.EVOKED, "tcp://rti.example")
joined = rti.join_raw("clock", "Calendar", federate_name="clock-1")
if joined.logical_time_implementation_name != "ExampleSecondsTime":
    raise SystemExit(f"unexpected logical times: {joined.logical_time_implementation_name}")
rti.enable_time_regulation(encode_time(0, 500))  # an interval is bytes too
rti.time_advance_request(encode_time(10))
```

With one of the two standardized implementations, `joined.time_kind` is set and everything is as after a
Join of the standard. Otherwise it is `None`, a plain number is a `TypeError`, and `time_kind()` raises
`CouldNotCreateLogicalTimeFactory`. Within a callback, `callback_time_implementation_name()` names the
implementation of its times, also when the callback arrives after the resignation. For a type checker, a
logical time received is `LogicalTime | Any`: a method that overrides a callback may declare
`time: LogicalTime | bytes`.

### FOM modules named by URL

`FomModule.url(url)` sends the URL alone: the RTI reads the module on its own host, and the URL is the
designator of the module. The `microrti` server and `EmbeddedRti` read `file:` URLs
(`file:///srv/fom/Fleet.xml`; `pathlib.Path.as_uri()` writes one) and download `http:` and `https:` URLs,
unless their operator restricts it. A path without a scheme is not a URL: it raises `CouldNotOpenFOM`
(`CouldNotOpenMIM` for a MIM). Another RTI may read other URLs, or none: prefer sending the content
(`FomModule.file`, a plain path, `FomModule.content`), which every RTI accepts.

Reading every URL suits an RTI that only trusted federates reach: any federate that reaches it can have
it read the files its process may read and request any address its host reaches. The operator of a
`microrti` server restricts it with `fom_urls = "none"` or `fom_url_directory` (see its documentation);
an `EmbeddedRti` with the names of the Rust library:

```py
from microrti import EmbeddedRti, FomUrlPolicy, FomUrlReader

embedded = EmbeddedRti()
embedded.set_fom_url_policy(FomUrlPolicy.refused())  # no URL: every one raises CouldNotOpenFOM
# file: URLs of the files inside one directory only, `file:Fleet.xml` relative to it; no http: or https:
embedded.set_fom_url_policy(FomUrlPolicy.directory("/srv/fom"))
# every URL again, within 5 seconds for all the modules of one Create or Join (30 by default)
embedded.set_fom_url_reader(FomUrlReader(FomUrlPolicy.unrestricted()).with_timeout(5))
```

## Callbacks

Give Connect a `FederateAmbassador` and override the methods you need, as above; there is one method per
callback, with the name and the arguments of the Rust client. Or give it any function: it then receives
each callback as a value, an instance of a dataclass of `microrti.callbacks`, which works well with
`match`:

```python
import queue

from microrti import CallbackModel, EmbeddedRti, callbacks

events = queue.Queue()
rti = EmbeddedRti().ambassador()
rti.connect(events.put, CallbackModel.IMMEDIATE)  # callbacks arrive on a thread of the ambassador
rti.list_federation_executions()

match events.get(timeout=10):
    case callbacks.ReportFederationExecutions(report=report):
        print(f"{len(report)} federation executions")
    case other:
        print(f"unexpected: {other}")
rti.disconnect()
```

The two callback models of the standard:

* `CallbackModel.EVOKED`: callbacks wait until the federate calls `evoke_callback(seconds)` or
  `evoke_multiple_callbacks(minimum, maximum)`, and run on the thread that called.
* `CallbackModel.IMMEDIATE`: callbacks run as they arrive, on a thread the ambassador owns. Your
  callbacks then run concurrently with your main thread: protect what they share.

In both models:

* the callbacks of one federate never run concurrently, and they arrive in the order of the RTI;
* a callback may invoke any service except Connect, Disconnect, Join Federation Execution, Resign
  Federation Execution, Evoke Callback and Evoke Multiple Callbacks, which raise
  `CallNotAllowedFromWithinCallback` (12.8);
* an exception raised by a callback does not stop delivery: it is logged with its traceback on the logger
  `microrti` and reported to the RTI as a failed callback (`FederateInternalError`). It does not come out
  of `evoke_callback`. `KeyboardInterrupt` and `SystemExit` are the exception to this: in the `EVOKED`
  model they are raised again by the evoke call;
* every service releases the interpreter lock while it waits, so other Python threads run, and several
  threads may use one ambassador.

## Extensions of the library

A few methods of `RtiAmbassador` are not services of the standard; they have the names of the Rust client.

* `close()` ends the connection without Disconnect, whatever the state of the federate. The RTI sees the
  connection end as it would see it lost: a federate still joined is resigned with its automatic resign
  directive (4.1.6). It never fails, does nothing when not connected, and may be invoked inside a
  callback. A `with` block closes the ambassador at its end:

  ```py
  with RtiAmbassador() as rti:
      rti.connect(my_federate_ambassador, CallbackModel.EVOKED, "tcp://rti.example")
      ...
  ```

* `with_call_timeout(seconds)` gives another handle of the same ambassador (same connection, same
  federate) whose services wait at most that long for the RTI. A service given up raises
  `RTIinternalError`, which `microrti.is_call_timeout(error)` recognizes. The RTI may still carry it out:
  never invoke it again blindly. `call_timeout()` reads the limit; an `EmbeddedRti` answers within the
  call and is not concerned.
* `evoke_callback_counted` and `evoke_multiple_callbacks_counted` are Evoke Callback and Evoke Multiple
  Callbacks that return an `EvokeOutcome`: the number of callbacks `delivered` as well as the `pending`
  indicator of the standard.
* `is_joined()` tells whether the federate is joined to a federation execution, and
  `is_within_callback()` whether the calling thread is executing one of its callbacks, where the six
  services of 12.8 (Connect, Disconnect, Join, Resign and the two Evoke services) raise
  `CallNotAllowedFromWithinCallback`.

* `join_raw(federate_type, federation_name, *, federate_name=None, additional_fom_modules=None)` joins a
  federation execution whatever its logical time implementation, and
  `callback_time_implementation_name()` names the one of a callback (see
  [Other logical time implementations](#other-logical-time-implementations)).

## Encoding values

Attribute and parameter values are `bytes`. `microrti.encoding` converts them by the name of the data
type:

```python
from microrti import FomModule
from microrti.encoding import Enumerator, FomCodec, decode, encode

assert encode("HLAinteger32BE", 42) == b"\x00\x00\x00\x2a"
assert decode("HLAunicodeString", encode("HLAunicodeString", "été")) == "été"
assert decode("HLAboolean", b"\x00\x00\x00\x01") is True

# The data types of a FOM: records are dicts, arrays are lists, enumerators have a name and a number.
codec = FomCodec(
    [
        FomModule.content(
            "Types.xml",
            """<?xml version="1.0"?>
<objectModel xmlns="http://standards.ieee.org/IEEE1516-2025">
  <dataTypes>
    <enumeratedDataTypes><enumeratedData><name>Color</name><representation>HLAinteger32BE</representation>
      <enumerator><name>Red</name><value>1</value></enumerator>
      <enumerator><name>Green</name><value>2</value></enumerator>
    </enumeratedData></enumeratedDataTypes>
    <fixedRecordDataTypes><fixedRecordData><name>Pixel</name><encoding>HLAfixedRecord</encoding>
      <field><name>X</name><dataType>HLAinteger16BE</dataType></field>
      <field><name>Y</name><dataType>HLAinteger16BE</dataType></field>
      <field><name>Color</name><dataType>Color</dataType></field>
    </fixedRecordData></fixedRecordDataTypes>
  </dataTypes>
</objectModel>""",
        )
    ]
)
encoded = codec.encode("Pixel", {"X": 3, "Y": 4, "Color": "Green"})
assert encoded == b"\x00\x03\x00\x04\x00\x00\x00\x02"
assert codec.decode("Pixel", encoded) == {"X": 3, "Y": 4, "Color": Enumerator("Green", 2)}
```

`FomCodec([paths or FomModule...])` reads FOM modules; `codec.attribute_data_type("Vehicle", "Position")`
and `codec.parameter_data_type(...)` give the data type the FOM declares. The docstring of
`microrti.encoding` lists how every kind of data type maps to Python.

## Examples

| File | Shows |
| --- | --- |
| [`examples/two_federates.py`](examples/two_federates.py) | two federates on the embedded RTI in one script: object, attribute update, `FederateAmbassador` |
| [`examples/time_management.py`](examples/time_management.py) | a time-regulating and a time-constrained federate on two threads, `IMMEDIATE` callbacks |
| [`examples/chat.py`](examples/chat.py) | a chat room over the network, compatible with the `chat` example of MicroRTI written in Rust |

## Limits

* Services block. There is no `asyncio` interface; call them from a thread (`asyncio.to_thread`) if you
  need one.
* Ctrl-C interrupts `evoke_callback` and `evoke_multiple_callbacks` within a tenth of a second, but not a
  service that waits for the answer of an RTI that has gone silent: that call ends when the connection
  is declared lost (see `FED_TIMEOUT_RECONNECT`), or at the time limit of a handle made by
  `with_call_timeout`.
* The package has classes for the two standardized logical time implementations, `HLAinteger64Time` and
  `HLAfloat64Time`. The times of another one are `bytes`, in a federation execution joined with
  `join_raw`; this was tried against a test RTI only.
* The conveyed regions of a callback are a `list` of `dict` and not a set, because a `dict` cannot be an
  element of a `set`.
* The wheels use the stable ABI of CPython 3.11; they do not load in a free-threaded build of Python.
* An ambassador that is still connected when the interpreter exits is not disconnected for you. It is
  closed if Python deletes it, which Python does not promise at exit; otherwise the RTI sees the
  connection drop. Call `resign_federation_execution` and `disconnect`, or `close()`, or use a `with`
  block.

## Development

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv maturin pytest ruff mypy
.venv/bin/maturin develop            # builds the native module into python/microrti
.venv/bin/python -m pytest
```

`Cargo.toml` depends on the crates of MicroRTI published on crates.io. To build against a checkout of the
MicroRTI repository next to this one, create `.cargo/config.toml` (it is ignored by git):

```toml
[patch.crates-io]
microrti-client = { path = "../microrti/crates/microrti-client" }
microrti-encoding = { path = "../microrti/crates/microrti-encoding" }
microrti-engine = { path = "../microrti/crates/microrti-engine" }
microrti-fedpro = { path = "../microrti/crates/microrti-fedpro" }
microrti-fom = { path = "../microrti/crates/microrti-fom" }
microrti-core = { path = "../microrti/crates/microrti-core" }
microrti-proto = { path = "../microrti/crates/microrti-proto" }
```

The service methods, the callbacks, the enumerations and the type stubs are generated by
`tools/gen_python.py` from the protobuf files in `proto/`; see [`AGENTS.md`](AGENTS.md) for the layout
and the rules. The tests that go over the network need the `microrti` and `chat` binaries: they are built
from the MicroRTI repository when it is checked out next to this one, taken from `MICRORTI_BIN` and
`MICRORTI_CHAT_BIN` otherwise, and skipped when there is neither.

The release workflow (`.github/workflows/release.yml`) builds each wheel on its platform, those of Linux in
the PyPA images `manylinux_2_28` and `musllinux_1_2`, and runs the examples and the test suite on the very
wheel it publishes, with Python 3.11 and the newest Python of the machine or the image. On Linux, in the
image, every test runs and none may be skipped: the network tests use the `microrti` server of the
MicroRTI release whose crates `Cargo.lock` takes (its archive for musl, linked statically, in both images)
and the `chat` federate built from the sources of that release, and the sources of that release, mounted
next to this repository, let the tests compare the generated files with the Rust client. On macOS and
Windows, those 16 tests are skipped, and on Windows also the 2 that need POSIX signals.

The native module also holds the support of these tests, under names that start with an underscore and
are outside `__all__`, no part of the API: a scripted link on which the tests play the RTI (`_MockLink`,
from the feature `test-util` of `microrti-client`), one sample of every callback, a round trip of the
enumerations. The tests of every service with each of its exceptions and of every callback need it, and
the release runs the tests on the very wheels it publishes, on every platform: the support stays in
every wheel, one build for all. It costs about 2 % of the module (on macOS ARM64, 0.18 MB of 9.8 MB,
71 kB of the 3.9 MB wheel).

## Licence

Apache-2.0, see [`LICENSE`](LICENSE). The protobuf files in `proto/` are IEEE material under the licence
stated in each of them, see [`NOTICE`](NOTICE).
