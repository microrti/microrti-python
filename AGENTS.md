# Guidance for coding agents

This repository is developed with the help of AI coding agents, under human direction and review. This
file tells an agent what it needs before changing anything. Human contributors: the same rules apply.

## What this is

MicroRTI for Python: the Python package `microrti`, a federate client for HLA 4 (IEEE Std 1516.1-2025).
It wraps the Rust crate `microrti-client` of [MicroRTI](https://github.com/microrti/microrti) with PyO3
and is built with maturin. The Rust client does the work; this repository converts values, carries
callbacks into Python and keeps the interpreter lock out of the way.

| Path | Role |
| --- | --- |
| `src/ambassador.rs` | the Python `RtiAmbassador`: Connect, Disconnect, Join, Resign, callback delivery |
| `src/federate.rs` | the federate ambassador given to the Rust client: calls Python, turns exceptions into failed callbacks |
| `src/convert.rs`, `handles.rs`, `time.rs`, `types.rs`, `errors.rs` | values, handles, logical times, argument classes, exceptions |
| `src/raw.rs` | logical times as `bytes`, for a logical time implementation of the federate's own (`join_raw`) |
| `src/embedded.rs`, `src/encoding.rs` | the in-process RTI, the FOM-driven codec |
| `src/mock.rs`, `src/sample.rs` | test support exported with a leading underscore, kept in the published wheels |
| `src/generated_*.rs`, `python/microrti/_enums.py`, `_federate.py`, `callbacks.py`, `_native.pyi`, `tests/generated_meta.py` | **generated** by `tools/gen_python.py` |
| `python/microrti/__init__.py`, `_types.py`, `encoding.py` | the hand-written Python part |
| `proto/`, `tools/hla4_clauses.json` | inputs of the generator, copied from the MicroRTI repository |
| `tools/stub_header.pyi` | the hand-written part of the type stubs |

## Commands

```sh
uv venv --python 3.11 .venv && uv pip install --python .venv maturin pytest ruff mypy
export PYO3_PYTHON=$PWD/.venv/bin/python     # cargo must find a Python 3.11 or newer

python3 tools/gen_python.py                  # regenerate; `--check` only compares
cargo fmt
cargo clippy --all-targets --locked -- -D warnings
.venv/bin/maturin develop                    # build the native module into python/microrti
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/python -m pytest
.venv/bin/python -m pytest tests/test_callback_model.py     # one file while iterating
```

All of them must pass before a change is proposed. Report the real pytest totals, for the oldest and the
newest supported Python; never state that a test passes without having run it.

## Rules that are easy to break

* **Every call into the Rust client detaches from the interpreter** (`py.detach`). The Rust client holds
  its delivery lock while a callback runs, and the callback needs the interpreter: a thread that waits
  for that lock while attached blocks the callback for good. This includes dropping the Rust ambassador.
* **Nothing panics, nothing is `unsafe`.** A Python exception in a callback becomes the
  `FederateInternalError` the Rust client reports to the RTI. No `unwrap`, `expect` or `panic!` on
  anything that comes from Python or from the network.
* **No callback enters a finalizing interpreter.** The gate in `src/federate.rs` is closed by `atexit`.
* **The federate ambassador is visible to the garbage collector** (`__traverse__` and `__clear__` of
  `RtiAmbassador`): a federate ambassador that holds its RTI ambassador is a cycle through native code.
* **Generated files are not edited by hand.** Change `tools/gen_python.py` (or `tools/stub_header.pyi`),
  run it, commit the result. `tests/test_generated.py` fails when a generated file is stale, when a
  service or a callback of the Federate Protocol has no Python equivalent, and when the stubs and the
  native module disagree.
* **Names follow the Rust client**: methods, arguments, callbacks and exceptions keep its names, which
  are those of the standard. Do not invent synonyms.
* **The standard's prose is licensed.** Cite clause numbers ("see 8.8"); never paste text of the standard
  into code, comments, docs or tests. The files in `proto/` are IEEE material under the licence stated in
  each of them (see `NOTICE`): do not edit them, replace them with the ones of the MicroRTI repository.
* **Third-party material stays out.** Do not add files from another RTI product, and do not describe the
  internal behaviour of one.
* **Tests prove behaviour.** Drive real behaviour through the public API; each service gets its normal
  case and the exceptions it can raise. A test must fail when the code is wrong: prefer a positive witness
  to a bare "nothing happened". Never weaken or delete a test to get a green run. No fixed ports (the
  RTI of the tests listens on port 0), no sleeps a loaded machine can stretch past a deadline.
* **The test support ships.** The release runs the tests on the very wheels it publishes, those that play
  the RTI on `_MockLink` included: do not move `test-util` or the test support of `src/mock.rs` behind a
  feature, which would leave those tests on a wheel that is not published (what it costs: `README.md`,
  *Development*).
* **The dependency on MicroRTI is a crates.io version** in `Cargo.toml`. A local checkout is used through
  `.cargo/config.toml`, which is ignored by git (see `README.md`); never commit a path dependency.

## Tests that need more than this repository

`tests/test_network.py` starts the real `microrti` binary and the Rust `chat` federate. It builds them
from a checkout of the MicroRTI repository next to this one (into this repository's `target/`), or takes
them from `MICRORTI_BIN` and `MICRORTI_CHAT_BIN`, and skips otherwise. Run it after any change to
`src/ambassador.rs`, `src/federate.rs` or `examples/chat.py`.

The release workflow runs the whole suite, none skipped, on each Linux wheel it publishes (README,
*Development*), against the MicroRTI release that `MICRORTI_REF` names in `.github/workflows/release.yml`.
That must be the version of `microrti-client` in `Cargo.lock` (the job `version` checks it): when the
crates move, move it, with the SHA-256 of the server archives for musl in the matrix of the job `build`
(from the `sha256.sum` of that release).
