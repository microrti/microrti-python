//! The Python exception classes: `RtiError` and one subclass per exception of the standard.
//!
//! The classes are created at import time from `ExceptionKind::ALL`, so the set is complete by construction.

use std::collections::BTreeMap;
use std::ffi::CString;

use microrti_client::{ExceptionKind, RtiError};
use pyo3::exceptions::{PyException, PyRuntimeError};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::PyType;

static CLASSES: PyOnceLock<BTreeMap<&'static str, Py<PyType>>> = PyOnceLock::new();

fn c_string(text: String) -> PyResult<CString> {
    CString::new(text).map_err(|error| PyRuntimeError::new_err(error.to_string()))
}

/// Creates the exception classes and adds them to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    let py = module.py();
    let base = PyErr::new_type(
        py,
        c"microrti.RtiError",
        Some(
            c"Base class of the exceptions of IEEE 1516.1-2025.\n\n\
              ``str(error)`` is the detail message; the class attribute ``exception_name`` is the name of \
              the exception in the standard.",
        ),
        Some(&py.get_type::<PyException>()),
        None,
    )?;
    base.bind(py).setattr("exception_name", "RtiError")?;
    module.add("RtiError", base.bind(py))?;
    let mut classes = BTreeMap::new();
    for kind in ExceptionKind::ALL {
        let name = kind.name();
        let class = PyErr::new_type(
            py,
            &c_string(format!("microrti.{name}"))?,
            Some(&c_string(format!("The exception ``{name}`` of IEEE 1516.1-2025."))?),
            Some(base.bind(py)),
            None,
        )?;
        class.bind(py).setattr("exception_name", name)?;
        module.add(name, class.bind(py))?;
        classes.insert(name, class);
    }
    let _ = CLASSES.set(py, classes);
    Ok(())
}

/// The Python exception for an exception of the Rust client.
pub fn rti_err(py: Python<'_>, error: RtiError) -> PyErr {
    match CLASSES.get(py).and_then(|classes| classes.get(error.kind.name())) {
        Some(class) => PyErr::from_type(class.bind(py).clone(), (error.message,)),
        None => PyRuntimeError::new_err(error.to_string()),
    }
}

/// An exception of the given kind, raised by this binding itself.
pub fn raise(py: Python<'_>, kind: ExceptionKind, message: impl Into<String>) -> PyErr {
    rti_err(py, RtiError::new(kind, message))
}

/// True if `error` is the Python class of `kind`.
pub fn is_kind(py: Python<'_>, error: &PyErr, kind: ExceptionKind) -> bool {
    CLASSES
        .get(py)
        .and_then(|classes| classes.get(kind.name()))
        .is_some_and(|class| error.is_instance(py, class.bind(py)))
}

/// True for the exception of a service given up at the call timeout of its RTI ambassador (see
/// `RtiAmbassador.with_call_timeout`): an `RTIinternalError` whose message says so. An extension of the
/// library. The test reads the message: an `RTIinternalError` the RTI itself raised with that text would
/// pass it.
#[pyfunction]
pub fn is_call_timeout(error: &Bound<'_, PyAny>) -> PyResult<bool> {
    let py = error.py();
    let kind = ExceptionKind::RTIinternalError;
    let Some(class) = CLASSES.get(py).and_then(|classes| classes.get(kind.name())) else {
        return Ok(false);
    };
    if !error.is_instance(class.bind(py))? {
        return Ok(false);
    }
    let message = error.str()?.to_string();
    Ok(microrti_client::is_call_timeout(&RtiError::new(kind, message)))
}

/// Names of the exceptions, in the order of `ExceptionKind::ALL` (used by the completeness test).
#[pyfunction]
pub fn _exception_names() -> Vec<&'static str> {
    ExceptionKind::ALL.iter().map(|kind| kind.name()).collect()
}
