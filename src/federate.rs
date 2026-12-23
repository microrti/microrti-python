//! The bridge from the Rust client's federate ambassador to Python code.
//!
//! [`PyFederate`] is the `RawFederateAmbassador` the Rust client owns. For every callback it decodes the
//! request message, attaches to the interpreter, builds the callback value and calls the Python target. A
//! Python exception becomes the `FederateInternalError` the Rust client reports to the RTI; nothing here
//! panics.

use std::sync::{Arc, Condvar, Mutex, PoisonError};
use std::time::Duration;

use microrti_client::{
    Callback, CallbackResult, ExceptionKind, FederateInternalError, RawFederateAmbassador, WeakRtiAmbassador,
    proto,
};
use pyo3::exceptions::{PyException, PyTypeError};
use pyo3::gc::{PyTraverseError, PyVisit};
use pyo3::prelude::*;
use pyo3::types::PyDict;

use crate::errors::is_kind;
use crate::generated_callbacks::callback_to_py;
use crate::raw::{self, Times};

/// What one connection shares between the Python `RtiAmbassador` and the federate ambassador given to
/// the Rust client.
pub struct Slot {
    /// The Python callable that takes a callback value; `None` when callbacks are ignored. The Python
    /// `RtiAmbassador` shows it to the garbage collector, which may clear it to break a cycle.
    target: Mutex<Option<Py<PyAny>>>,
    /// An exception that is no `Exception` (`KeyboardInterrupt`, `SystemExit`) raised by a callback, to
    /// be raised again by the Evoke Callback invocation that delivered it.
    interrupt: Mutex<Option<PyErr>>,
}

impl Slot {
    /// A slot for the given target.
    pub fn new(target: Option<Py<PyAny>>) -> Arc<Self> {
        Arc::new(Slot { target: Mutex::new(target), interrupt: Mutex::new(None) })
    }

    fn target(&self, py: Python<'_>) -> Option<Py<PyAny>> {
        self.target.lock().unwrap_or_else(PoisonError::into_inner).as_ref().map(|target| target.clone_ref(py))
    }

    /// Forgets the target.
    pub fn clear(&self) -> Option<Py<PyAny>> {
        self.target.lock().unwrap_or_else(PoisonError::into_inner).take()
    }

    /// Shows the target to the garbage collector. Never blocks: a target that is in use at this very
    /// moment is simply not shown this time.
    pub fn traverse(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        if let Ok(target) = self.target.try_lock()
            && let Some(target) = target.as_ref()
        {
            visit.call(target)?;
        }
        Ok(())
    }

    /// Takes the pending `KeyboardInterrupt` or `SystemExit`, if a callback raised one.
    pub fn take_interrupt(&self) -> Option<PyErr> {
        self.interrupt.lock().unwrap_or_else(PoisonError::into_inner).take()
    }
}

/// The callable for the object given to Connect: its `handle_callback` method, the object itself if it
/// is callable, nothing for `None`.
pub fn callback_target(federate_ambassador: &Bound<'_, PyAny>) -> PyResult<Option<Py<PyAny>>> {
    if federate_ambassador.is_none() {
        return Ok(None);
    }
    if let Ok(method) = federate_ambassador.getattr("handle_callback")
        && method.is_callable()
    {
        return Ok(Some(method.unbind()));
    }
    if federate_ambassador.is_callable() {
        return Ok(Some(federate_ambassador.clone().unbind()));
    }
    Err(PyTypeError::new_err(
        "argument 'federate_ambassador': expected a FederateAmbassador, a callable taking a callback, or None",
    ))
}

/// The federate ambassador given to the Rust client.
pub struct PyFederate {
    slot: Arc<Slot>,
    /// The ambassador of the connection, which knows the logical time implementation of a callback; weak,
    /// since it owns this federate ambassador.
    rti: Option<WeakRtiAmbassador>,
}

impl PyFederate {
    /// The federate ambassador that delivers to `slot` the callbacks of a connection of `rti`.
    pub fn new(slot: Arc<Slot>, rti: Option<WeakRtiAmbassador>) -> Self {
        PyFederate { slot, rti }
    }

    /// Hands a decoded callback to Python, from a thread that is not attached to the interpreter.
    pub fn handle(&self, callback: Callback, times: Times) -> CallbackResult {
        let shutting_down = || FederateInternalError::new("the Python interpreter is shutting down");
        let Some(_pass) = Pass::enter() else {
            return Err(shutting_down());
        };
        match Python::try_attach(|py| self.deliver(py, callback, times)) {
            Some(result) => result,
            None => Err(shutting_down()),
        }
    }

    fn deliver(&self, py: Python<'_>, callback: Callback, times: Times) -> CallbackResult {
        let name = callback.name();
        let Some(target) = self.slot.target(py) else {
            return Ok(());
        };
        match callback_to_py(py, callback, times).and_then(|value| target.bind(py).call1((value,))) {
            Ok(_) => Ok(()),
            Err(error) => Err(self.failed(py, name, error)),
        }
    }

    /// Turns a Python exception into the failure reported to the RTI, and logs it.
    fn failed(&self, py: Python<'_>, name: &str, error: PyErr) -> FederateInternalError {
        let text = error.value(py).str().map_or_else(|_| String::new(), |text| text.to_string());
        let message = if is_kind(py, &error, ExceptionKind::FederateInternalError) {
            text
        } else {
            let class =
                error.get_type(py).qualname().map_or_else(|_| "?".to_owned(), |name| name.to_string());
            if text.is_empty() { class } else { format!("{class}: {text}") }
        };
        log_failure(py, name, &error);
        if !error.is_instance_of::<PyException>(py) {
            *self.slot.interrupt.lock().unwrap_or_else(PoisonError::into_inner) = Some(error);
        }
        FederateInternalError::new(message)
    }
}

/// Logs a failed callback with its traceback on the logger `microrti`. A failure to log is ignored.
fn log_failure(py: Python<'_>, name: &str, error: &PyErr) {
    let log = || -> PyResult<()> {
        let logger = py.import("logging")?.call_method1("getLogger", ("microrti",))?;
        let keywords = PyDict::new(py);
        keywords.set_item("exc_info", error.value(py))?;
        logger.call_method("error", ("the callback %s failed", name), Some(&keywords))?;
        Ok(())
    };
    let _ = log();
}

impl RawFederateAmbassador for PyFederate {
    fn handle_callback_request(&mut self, request: proto::CallbackRequest) -> CallbackResult {
        // Asked from within the callback, the ambassador names the implementation of this callback.
        let implementation = || self.rti.as_ref()?.upgrade()?.callback_time_implementation_name();
        let (callback, times) = raw::decode(request, implementation)
            .map_err(|error| FederateInternalError::new(format!("cannot decode the callback: {error}")))?;
        self.handle(callback, times)
    }
}

/// The gate between the delivery threads and the interpreter. Once it is closed (at interpreter exit) no
/// callback enters Python any more: a delivery thread that attached to a finalizing interpreter would
/// never return.
struct Gate {
    state: Mutex<GateState>,
    changed: Condvar,
}

struct GateState {
    closed: bool,
    inside: usize,
}

static GATE: Gate =
    Gate { state: Mutex::new(GateState { closed: false, inside: 0 }), changed: Condvar::new() };

/// Proof that a callback is inside Python; the gate waits for it.
struct Pass;

impl Pass {
    fn enter() -> Option<Pass> {
        let mut state = GATE.state.lock().unwrap_or_else(PoisonError::into_inner);
        if state.closed {
            return None;
        }
        state.inside += 1;
        Some(Pass)
    }
}

impl Drop for Pass {
    fn drop(&mut self) {
        let mut state = GATE.state.lock().unwrap_or_else(PoisonError::into_inner);
        state.inside = state.inside.saturating_sub(1);
        GATE.changed.notify_all();
    }
}

/// Closes the gate and waits (a few seconds at most) for the callbacks that are inside Python to return.
/// Registered with `atexit` by the package.
#[pyfunction]
pub fn _shutdown(py: Python<'_>) {
    py.detach(|| {
        let mut state = GATE.state.lock().unwrap_or_else(PoisonError::into_inner);
        state.closed = true;
        let _ = GATE
            .changed
            .wait_timeout_while(state, Duration::from_secs(5), |state| state.inside > 0)
            .unwrap_or_else(PoisonError::into_inner);
    });
}
