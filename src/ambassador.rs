//! The Python `RtiAmbassador`: the services written by hand (connection, membership, callback delivery).
//! The other services are in `generated_services.rs`.
//!
//! # The interpreter lock
//!
//! Every service reads its arguments while attached to the interpreter and detaches for the call into
//! the Rust client. This is a rule without exception: the Rust client holds its delivery lock while a
//! callback runs, and the callback needs the interpreter; a thread that waited for the delivery lock
//! without detaching would block that callback for good.

use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, Instant};

use microrti_client as client;
use microrti_client::CallbackModel;
use pyo3::gc::{PyTraverseError, PyVisit};
use pyo3::prelude::*;

use crate::convert::{Cx, ToPy, arg};
use crate::errors::rti_err;
use crate::federate::{PyFederate, Slot, callback_target};

/// Longest time an Evoke Callback invocation stays in the Rust client before it looks for a pending
/// signal (Ctrl-C).
const SLICE: Duration = Duration::from_millis(100);

/// The Rust ambassador. Dropping it may join the delivery thread, which may be waiting for the
/// interpreter: the drop happens detached.
struct Inner(client::RtiAmbassador);

impl Drop for Inner {
    fn drop(&mut self) {
        let rti = std::mem::take(&mut self.0);
        if Python::try_attach(|py| py.detach(|| drop(rti))).is_none() {
            // The interpreter is finalizing: the gate of `federate.rs` already keeps callbacks out.
        }
    }
}

/// The federate's access to the RTI: every federate-initiated service of clauses 4 to 10 as a method.
///
/// `RtiAmbassador()` reaches an RTI over the Federate Protocol; the RTI address of the configuration
/// given to Connect selects the transport (`tcp://host:port`, `tls://`, `ws://host:port/path`, `wss://`,
/// or a bare `host[:port]`). `EmbeddedRti().ambassador()` gives an ambassador for an RTI inside this
/// process.
///
/// The methods may be called from several threads. They release the interpreter lock while they wait.
/// Errors are raised as subclasses of `RtiError`, one per exception of the standard.
#[pyclass(frozen, module = "microrti")]
pub struct RtiAmbassador {
    inner: Inner,
    /// The slot of the current connection, shown to the garbage collector.
    current: Mutex<Option<Arc<Slot>>>,
}

impl RtiAmbassador {
    /// Wraps an ambassador of the Rust client.
    pub fn wrap(rti: client::RtiAmbassador) -> Self {
        RtiAmbassador { inner: Inner(rti), current: Mutex::new(None) }
    }

    /// The ambassador of the Rust client.
    pub fn rti(&self) -> &client::RtiAmbassador {
        &self.inner.0
    }

    /// The context of argument conversions: the time representation of the joined federation execution.
    pub fn cx(&self) -> Cx {
        Cx { time: self.rti().time_kind().ok() }
    }

    fn slot(&self) -> Option<Arc<Slot>> {
        self.current.lock().unwrap_or_else(PoisonError::into_inner).clone()
    }

    fn connect_impl(
        &self,
        py: Python<'_>,
        federate_ambassador: &Bound<'_, PyAny>,
        callback_model: &Bound<'_, PyAny>,
        configuration: Option<&Bound<'_, PyAny>>,
        credentials: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let cx = Cx::default();
        let target = callback_target(federate_ambassador)?;
        let model: CallbackModel = arg(callback_model, "callback_model", &cx)?;
        let configuration: Option<client::RtiConfiguration> =
            configuration.map(|value| arg(value, "configuration", &cx)).transpose()?;
        let credentials: Option<client::Credentials> =
            credentials.map(|value| arg(value, "credentials", &cx)).transpose()?;
        let slot = Slot::new(target);
        let federate = PyFederate::new(Arc::clone(&slot));
        let rti = self.rti();
        let result = py.detach(|| match (&configuration, &credentials) {
            (None, None) => rti.connect(federate, model),
            (None, Some(credentials)) => rti.connect_with_credentials(federate, model, credentials),
            (Some(configuration), None) => rti.connect_with_configuration(federate, model, configuration),
            (Some(configuration), Some(credentials)) => {
                rti.connect_with_configuration_and_credentials(federate, model, configuration, credentials)
            }
        });
        let result = result.map_err(|error| rti_err(py, error))?;
        let previous = self.current.lock().unwrap_or_else(PoisonError::into_inner).replace(slot);
        drop(previous);
        result.to_py(py)
    }

    fn join_impl(
        &self,
        py: Python<'_>,
        federate_name: Option<&Bound<'_, PyAny>>,
        federate_type: &Bound<'_, PyAny>,
        federation_name: &Bound<'_, PyAny>,
        additional_fom_modules: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let cx = Cx::default();
        let name: Option<String> = federate_name.map(|value| arg(value, "federate_name", &cx)).transpose()?;
        let federate_type: String = arg(federate_type, "federate_type", &cx)?;
        let federation: String = arg(federation_name, "federation_name", &cx)?;
        let modules: Option<Vec<client::FomModule>> =
            additional_fom_modules.map(|value| arg(value, "additional_fom_modules", &cx)).transpose()?;
        let rti = self.rti();
        let result = py.detach(|| match (&name, &modules) {
            (None, None) => rti.join_federation_execution(&federate_type, &federation),
            (None, Some(modules)) => {
                rti.join_federation_execution_with_modules(&federate_type, &federation, modules)
            }
            (Some(name), None) => rti.join_federation_execution_with_name(name, &federate_type, &federation),
            (Some(name), Some(modules)) => rti.join_federation_execution_with_name_and_modules(
                name,
                &federate_type,
                &federation,
                modules,
            ),
        });
        result.map_err(|error| rti_err(py, error))?.to_py(py)
    }

    /// Raises the `KeyboardInterrupt` or `SystemExit` a callback of this evocation raised, then looks
    /// for a pending signal.
    fn check_interrupt(&self, py: Python<'_>, slot: Option<&Arc<Slot>>) -> PyResult<()> {
        if let Some(error) = slot.and_then(|slot| slot.take_interrupt()) {
            return Err(error);
        }
        py.check_signals()
    }
}

#[pymethods]
impl RtiAmbassador {
    #[new]
    fn new() -> Self {
        Self::wrap(client::RtiAmbassador::new())
    }

    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        if let Ok(current) = self.current.try_lock()
            && let Some(slot) = current.as_ref()
        {
            slot.traverse(visit)?;
        }
        Ok(())
    }

    fn __clear__(&self) {
        let slot = self.current.lock().unwrap_or_else(PoisonError::into_inner).take();
        if let Some(slot) = slot {
            drop(slot.clear());
        }
    }

    fn __repr__(&self) -> String {
        format!("{:?}", self.rti())
    }

    /// The HLA version this API implements.
    fn hla_version(&self) -> &'static str {
        self.rti().hla_version()
    }

    /// True while connected to an RTI. Also notices a fault the link has reported in the meantime.
    fn is_connected(&self, py: Python<'_>) -> bool {
        let rti = self.rti();
        py.detach(|| rti.is_connected())
    }

    /// The callback model chosen at Connect, or `None` when not connected.
    fn callback_model(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.rti().callback_model().to_py(py)
    }

    /// The time representation of the joined federation execution.
    ///
    /// Raises `NotConnected` or `FederateNotExecutionMember`.
    fn time_kind(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.rti().time_kind().map_err(|error| rti_err(py, error))?.to_py(py)
    }

    // ---- Connect and Disconnect (4.2, 4.3) ----

    /// Connect service (4.2); wire message `ConnectRequest`, or the variant that carries the optional
    /// arguments given.
    ///
    /// `federate_ambassador` receives the callbacks of this connection according to `callback_model`:
    /// a `FederateAmbassador`, a callable taking one callback value, or `None` to ignore callbacks.
    /// The `ConfigurationResult` is the answer of the RTI completed with what the link did with the
    /// configuration.
    #[pyo3(signature = (federate_ambassador, callback_model, configuration = None, credentials = None))]
    fn connect(
        &self,
        py: Python<'_>,
        federate_ambassador: &Bound<'_, PyAny>,
        callback_model: &Bound<'_, PyAny>,
        configuration: Option<&Bound<'_, PyAny>>,
        credentials: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        self.connect_impl(py, federate_ambassador, callback_model, configuration, credentials)
    }

    /// Connect service (4.2) with credentials; wire message `ConnectWithCredentialsRequest`.
    fn connect_with_credentials(
        &self,
        py: Python<'_>,
        federate_ambassador: &Bound<'_, PyAny>,
        callback_model: &Bound<'_, PyAny>,
        credentials: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.connect_impl(py, federate_ambassador, callback_model, None, Some(credentials))
    }

    /// Connect service (4.2) with a configuration; wire message `ConnectWithConfigurationRequest`.
    ///
    /// The RTI address of the configuration selects the transport.
    fn connect_with_configuration(
        &self,
        py: Python<'_>,
        federate_ambassador: &Bound<'_, PyAny>,
        callback_model: &Bound<'_, PyAny>,
        configuration: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.connect_impl(py, federate_ambassador, callback_model, Some(configuration), None)
    }

    /// Connect service (4.2) with a configuration and credentials; wire message
    /// `ConnectWithConfigurationAndCredentialsRequest`.
    fn connect_with_configuration_and_credentials(
        &self,
        py: Python<'_>,
        federate_ambassador: &Bound<'_, PyAny>,
        callback_model: &Bound<'_, PyAny>,
        configuration: &Bound<'_, PyAny>,
        credentials: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.connect_impl(py, federate_ambassador, callback_model, Some(configuration), Some(credentials))
    }

    /// Disconnect service (4.3); wire message `DisconnectRequest`.
    ///
    /// On success the delivery thread of the IMMEDIATE model has ended and the federate ambassador is
    /// released. Does nothing when not connected.
    fn disconnect(&self, py: Python<'_>) -> PyResult<()> {
        let rti = self.rti();
        py.detach(|| rti.disconnect()).map_err(|error| rti_err(py, error))?;
        self.__clear__();
        Ok(())
    }

    // ---- Join and Resign (4.11, 4.12) ----

    /// Join Federation Execution service (4.11); wire message `JoinFederationExecutionRequest`.
    fn join_federation_execution(
        &self,
        py: Python<'_>,
        federate_type: &Bound<'_, PyAny>,
        federation_name: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.join_impl(py, None, federate_type, federation_name, None)
    }

    /// Join Federation Execution service (4.11) with additional FOM modules; wire message
    /// `JoinFederationExecutionWithModulesRequest`.
    fn join_federation_execution_with_modules(
        &self,
        py: Python<'_>,
        federate_type: &Bound<'_, PyAny>,
        federation_name: &Bound<'_, PyAny>,
        additional_fom_modules: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.join_impl(py, None, federate_type, federation_name, Some(additional_fom_modules))
    }

    /// Join Federation Execution service (4.11) with a federate name; wire message
    /// `JoinFederationExecutionWithNameRequest`.
    fn join_federation_execution_with_name(
        &self,
        py: Python<'_>,
        federate_name: &Bound<'_, PyAny>,
        federate_type: &Bound<'_, PyAny>,
        federation_name: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.join_impl(py, Some(federate_name), federate_type, federation_name, None)
    }

    /// Join Federation Execution service (4.11) with a federate name and additional FOM modules; wire
    /// message `JoinFederationExecutionWithNameAndModulesRequest`.
    fn join_federation_execution_with_name_and_modules(
        &self,
        py: Python<'_>,
        federate_name: &Bound<'_, PyAny>,
        federate_type: &Bound<'_, PyAny>,
        federation_name: &Bound<'_, PyAny>,
        additional_fom_modules: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.join_impl(py, Some(federate_name), federate_type, federation_name, Some(additional_fom_modules))
    }

    /// Resign Federation Execution service (4.12); wire message `ResignFederationExecutionRequest`.
    fn resign_federation_execution(&self, py: Python<'_>, resign_action: &Bound<'_, PyAny>) -> PyResult<()> {
        let resign_action: client::ResignAction = arg(resign_action, "resign_action", &Cx::default())?;
        let rti = self.rti();
        py.detach(|| rti.resign_federation_execution(resign_action)).map_err(|error| rti_err(py, error))
    }

    // ---- Callback delivery (10.57 to 10.60), implemented by the client and not by the RTI ----

    /// Evoke Callback service (10.57).
    ///
    /// Delivers at most one callback on the calling thread. If none is available it waits for one for
    /// up to `approximate_minimum_time` seconds. Returns whether more callbacks are pending. Has no
    /// effect in the IMMEDIATE callback model.
    fn evoke_callback(&self, py: Python<'_>, approximate_minimum_time: &Bound<'_, PyAny>) -> PyResult<bool> {
        let minimum: Duration = arg(approximate_minimum_time, "approximate_minimum_time", &Cx::default())?;
        let rti = self.rti();
        let slot = self.slot();
        let delivered = || slot.as_ref().map_or(0, |slot| slot.delivered());
        let before = delivered();
        let deadline = Instant::now() + minimum;
        loop {
            // The wait is cut in slices so that Ctrl-C is noticed; a slice that delivered ends the call.
            let immediate = rti.callback_model() == Some(CallbackModel::Immediate);
            let remaining = deadline.saturating_duration_since(Instant::now());
            let wait = if immediate { remaining } else { remaining.min(SLICE) };
            let pending = py.detach(|| rti.evoke_callback(wait)).map_err(|error| rti_err(py, error))?;
            self.check_interrupt(py, slot.as_ref())?;
            if immediate || delivered() != before || Instant::now() >= deadline {
                return Ok(pending);
            }
        }
    }

    /// Evoke Multiple Callbacks service (10.58).
    ///
    /// Delivers callbacks on the calling thread as they become available until
    /// `approximate_minimum_time` seconds have passed, then goes on only while callbacks are immediately
    /// available and `approximate_maximum_time` seconds have not passed. Returns whether more callbacks
    /// are pending. Has no effect in the IMMEDIATE callback model.
    fn evoke_multiple_callbacks(
        &self,
        py: Python<'_>,
        approximate_minimum_time: &Bound<'_, PyAny>,
        approximate_maximum_time: &Bound<'_, PyAny>,
    ) -> PyResult<bool> {
        let cx = Cx::default();
        let minimum: Duration = arg(approximate_minimum_time, "approximate_minimum_time", &cx)?;
        let maximum: Duration = arg(approximate_maximum_time, "approximate_maximum_time", &cx)?;
        let rti = self.rti();
        let slot = self.slot();
        let start = Instant::now();
        let minimum_deadline = start + minimum;
        let maximum_deadline = start + maximum.max(minimum);
        loop {
            let now = Instant::now();
            let remaining = minimum_deadline.saturating_duration_since(now);
            let last = remaining <= SLICE || rti.callback_model() == Some(CallbackModel::Immediate);
            let (wait, limit) = if last {
                (remaining, maximum_deadline.saturating_duration_since(now))
            } else {
                (SLICE, SLICE)
            };
            let pending = py
                .detach(|| rti.evoke_multiple_callbacks(wait, limit))
                .map_err(|error| rti_err(py, error))?;
            self.check_interrupt(py, slot.as_ref())?;
            if last {
                return Ok(pending);
            }
        }
    }

    /// Enable Callbacks service (10.59): callbacks are delivered again (the initial condition).
    fn enable_callbacks(&self, py: Python<'_>) -> PyResult<()> {
        let rti = self.rti();
        py.detach(|| rti.enable_callbacks()).map_err(|error| rti_err(py, error))
    }

    /// Disable Callbacks service (10.60): callbacks stay queued until Enable Callbacks.
    ///
    /// When invoked from another thread than the one executing a callback, it returns once that
    /// callback has finished.
    fn disable_callbacks(&self, py: Python<'_>) -> PyResult<()> {
        let rti = self.rti();
        py.detach(|| rti.disable_callbacks()).map_err(|error| rti_err(py, error))
    }
}
