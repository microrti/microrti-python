//! Python bindings for the MicroRTI federate client (HLA 4, IEEE Std 1516.1-2025).
//!
//! This crate is the native module `microrti._native` of the Python package `microrti`. It wraps the
//! Rust crate `microrti-client` with PyO3:
//!
//! * `ambassador.rs`: the Python `RtiAmbassador` and the services written by hand;
//! * `federate.rs`: the federate ambassador that carries callbacks from the Rust client into Python;
//! * `convert.rs`, `handles.rs`, `time.rs`, `types.rs`, `errors.rs`: values, handles, logical times,
//!   argument classes and exceptions;
//! * `raw.rs`: logical times as bytes, for a logical time implementation of the federate's own;
//! * `embedded.rs`: the in-process RTI; `encoding.rs`: HLA data encoding;
//! * `generated_*.rs`: written by `tools/gen_python.py` from the protobuf files in `proto/`.

mod ambassador;
mod convert;
mod embedded;
mod encoding;
mod errors;
mod federate;
mod generated_callbacks;
mod generated_enums;
mod generated_services;
mod handles;
mod mock;
mod raw;
mod sample;
mod time;
mod types;

use pyo3::prelude::*;

/// The native part of the `microrti` package. Use the package, not this module.
#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add_class::<ambassador::RtiAmbassador>()?;
    errors::register(module)?;
    module.add_function(wrap_pyfunction!(errors::_exception_names, module)?)?;
    module.add_function(wrap_pyfunction!(errors::is_call_timeout, module)?)?;
    module.add_function(wrap_pyfunction!(federate::_shutdown, module)?)?;
    handles::register(module)?;
    time::register(module)?;
    types::register(module)?;
    embedded::register(module)?;
    encoding::register(module)?;
    mock::register(module)?;
    // The public names; the test support and the hooks of the package start with an underscore.
    let mut public = Vec::new();
    for name in module.dir()?.iter() {
        let name: String = name.extract()?;
        if !name.starts_with('_') || name == "__version__" {
            public.push(name);
        }
    }
    module.setattr("__all__", public)?;
    Ok(())
}
