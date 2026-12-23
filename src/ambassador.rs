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
use microrti_client::{CallbackModel, EvokeOutcome, ExceptionKind};
use pyo3::gc::{PyTraverseError, PyVisit};
use pyo3::prelude::*;

use crate::convert::{Cx, ToPy, arg, types_class};
use crate::errors::rti_err;
use crate::federate::{PyFederate, Slot, callback_target};

/// Longest time an Evoke Callback invocation stays in the Rust client before it looks for a pending
/// signal (Ctrl-C).
const SLICE: Duration = Duration::from_millis(100);

/// What an evocation did, summed over the slices of its wait.
struct Evoked {
    delivered: usize,
    pending: bool,
}

impl ToPy for Evoked {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(types_class(py, "EvokeOutcome")?.call1((self.delivered, self.pending))?.unbind())
    }
}

/// The time left until `deadline`; without end for `None`, a deadline too far to be represented.
fn left(deadline: Option<Instant>, now: Instant) -> Duration {
    deadline.map_or(Duration::MAX, |deadline| deadline.saturating_duration_since(now))
}

/// The arguments of Join Federation Execution: federate name, federate type, federation name, modules.
type JoinArguments = (Option<String>, String, String, Option<Vec<client::FomModule>>);

/// Reads the arguments of Join Federation Execution.
fn join_arguments(
    federate_name: Option<&Bound<'_, PyAny>>,
    federate_type: &Bound<'_, PyAny>,
    federation_name: &Bound<'_, PyAny>,
    additional_fom_modules: Option<&Bound<'_, PyAny>>,
) -> PyResult<JoinArguments> {
    let cx = Cx::default();
    Ok((
        federate_name.map(|value| arg(value, "federate_name", &cx)).transpose()?,
        arg(federate_type, "federate_type", &cx)?,
        arg(federation_name, "federation_name", &cx)?,
        additional_fom_modules.map(|value| arg(value, "additional_fom_modules", &cx)).transpose()?,
    ))
}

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
///
/// `with_call_timeout` gives another handle of the same ambassador. The handle made by the constructor
/// (the origin) keeps the slot of the connection; the other handles keep their origin, so that the
/// garbage collector sees every reference exactly once.
#[pyclass(frozen, module = "microrti")]
pub struct RtiAmbassador {
    inner: Inner,
    /// The slot of the current connection, shown to the garbage collector; always `None` in a handle
    /// that has an origin.
    current: Mutex<Option<Arc<Slot>>>,
    /// The handle this one was made from by `with_call_timeout`, shown to the garbage collector.
    origin: Mutex<Option<Py<RtiAmbassador>>>,
}

impl RtiAmbassador {
    /// Wraps an ambassador of the Rust client.
    pub fn wrap(rti: client::RtiAmbassador) -> Self {
        RtiAmbassador { inner: Inner(rti), current: Mutex::new(None), origin: Mutex::new(None) }
    }

    /// The ambassador of the Rust client.
    pub fn rti(&self) -> &client::RtiAmbassador {
        &self.inner.0
    }

    /// The context of argument conversions: the time representation of the joined federation execution.
    pub fn cx(&self) -> Cx {
        match self.rti().time_kind() {
            Ok(kind) => Cx { time: Some(kind), foreign_time: false },
            Err(error) => {
                Cx { time: None, foreign_time: error.kind == ExceptionKind::CouldNotCreateLogicalTimeFactory }
            }
        }
    }

    fn origin(&self, py: Python<'_>) -> Option<Py<RtiAmbassador>> {
        self.origin.lock().unwrap_or_else(PoisonError::into_inner).as_ref().map(|origin| origin.clone_ref(py))
    }

    /// The slot of the current connection, kept by the origin.
    fn slot(&self, py: Python<'_>) -> Option<Arc<Slot>> {
        match self.origin(py) {
            Some(origin) => origin.get().slot(py),
            None => self.current.lock().unwrap_or_else(PoisonError::into_inner).clone(),
        }
    }

    /// Keeps the slot of a new connection in the origin.
    fn set_slot(&self, py: Python<'_>, slot: Arc<Slot>) {
        match self.origin(py) {
            Some(origin) => origin.get().set_slot(py, slot),
            None => {
                let previous = self.current.lock().unwrap_or_else(PoisonError::into_inner).replace(slot);
                drop(previous);
            }
        }
    }

    /// Forgets the slot of the connection that ended, and its federate ambassador.
    fn release_slot(&self, py: Python<'_>) {
        match self.origin(py) {
            Some(origin) => origin.get().release_slot(py),
            None => {
                let slot = self.current.lock().unwrap_or_else(PoisonError::into_inner).take();
                if let Some(slot) = slot {
                    drop(slot.clear());
                }
            }
        }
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
        let rti = self.rti();
        // A raw federate ambassador, so that `join_raw` may join a federation execution whose logical time
        // implementation is the federate's own; `PyFederate` decodes the callbacks.
        let federate = PyFederate::new(Arc::clone(&slot), Some(rti.downgrade()));
        let result =
            py.detach(|| rti.connect_raw(federate, model, configuration.as_ref(), credentials.as_ref()));
        let result = result.map_err(|error| rti_err(py, error))?;
        self.set_slot(py, slot);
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
        let (name, federate_type, federation, modules) =
            join_arguments(federate_name, federate_type, federation_name, additional_fom_modules)?;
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

    /// Evoke Callback, its wait cut in slices so that Ctrl-C is noticed; a slice that delivered ends it.
    fn evoke_one(&self, py: Python<'_>, approximate_minimum_time: &Bound<'_, PyAny>) -> PyResult<Evoked> {
        let minimum: Duration = arg(approximate_minimum_time, "approximate_minimum_time", &Cx::default())?;
        let rti = self.rti();
        let slot = self.slot(py);
        let deadline = Instant::now().checked_add(minimum);
        loop {
            let immediate = rti.callback_model() == Some(CallbackModel::Immediate);
            let remaining = left(deadline, Instant::now());
            let wait = if immediate { remaining } else { remaining.min(SLICE) };
            let outcome: EvokeOutcome =
                py.detach(|| rti.evoke_callback_counted(wait)).map_err(|error| rti_err(py, error))?;
            self.check_interrupt(py, slot.as_ref())?;
            if immediate || outcome.delivered > 0 || left(deadline, Instant::now()).is_zero() {
                return Ok(Evoked { delivered: outcome.delivered, pending: outcome.pending });
            }
        }
    }

    /// Evoke Multiple Callbacks, its wait until the minimum time cut in slices so that Ctrl-C is noticed.
    fn evoke_many(
        &self,
        py: Python<'_>,
        approximate_minimum_time: &Bound<'_, PyAny>,
        approximate_maximum_time: &Bound<'_, PyAny>,
    ) -> PyResult<Evoked> {
        let cx = Cx::default();
        let minimum: Duration = arg(approximate_minimum_time, "approximate_minimum_time", &cx)?;
        let maximum: Duration = arg(approximate_maximum_time, "approximate_maximum_time", &cx)?;
        let rti = self.rti();
        let slot = self.slot(py);
        let start = Instant::now();
        let minimum_deadline = start.checked_add(minimum);
        let maximum_deadline = start.checked_add(maximum.max(minimum));
        let mut delivered = 0;
        loop {
            let now = Instant::now();
            let remaining = left(minimum_deadline, now);
            let last = remaining <= SLICE || rti.callback_model() == Some(CallbackModel::Immediate);
            let (wait, limit) = if last { (remaining, left(maximum_deadline, now)) } else { (SLICE, SLICE) };
            let outcome: EvokeOutcome = py
                .detach(|| rti.evoke_multiple_callbacks_counted(wait, limit))
                .map_err(|error| rti_err(py, error))?;
            delivered += outcome.delivered;
            self.check_interrupt(py, slot.as_ref())?;
            if last {
                return Ok(Evoked { delivered, pending: outcome.pending });
            }
        }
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
        if let Ok(origin) = self.origin.try_lock()
            && let Some(origin) = origin.as_ref()
        {
            visit.call(origin)?;
        }
        Ok(())
    }

    fn __clear__(&self) {
        let slot = self.current.lock().unwrap_or_else(PoisonError::into_inner).take();
        if let Some(slot) = slot {
            drop(slot.clear());
        }
        let origin = self.origin.lock().unwrap_or_else(PoisonError::into_inner).take();
        drop(origin);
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

    /// True while joined to a federation execution: from a successful Join Federation Execution (4.11)
    /// until Resign Federation Execution (4.12) succeeds, the Federate Resigned callback (4.13) is
    /// delivered, or the connection ends. Like `is_connected`, it notices a fault the link has reported in
    /// the meantime. An extension of the library, not a service of the standard.
    ///
    /// `time_kind` tells the same by raising `NotConnected` or `FederateNotExecutionMember`. After Join or
    /// Resign Federation Execution given up at the call timeout (see `with_call_timeout`), it keeps what
    /// the ambassador knew before.
    fn is_joined(&self, py: Python<'_>) -> bool {
        let rti = self.rti();
        py.detach(|| rti.is_joined())
    }

    /// True when the calling thread is executing a callback of this ambassador, in either callback model,
    /// `connection_lost` included; another thread gets `False` while a callback runs. An extension of the
    /// library, not a service of the standard.
    ///
    /// On such a thread, the six services that 12.8 refuses inside a callback (Connect, Disconnect, Join
    /// and Resign Federation Execution, Evoke Callback, Evoke Multiple Callbacks) raise
    /// `CallNotAllowedFromWithinCallback`.
    fn is_within_callback(&self, py: Python<'_>) -> bool {
        let rti = self.rti();
        py.detach(|| rti.is_within_callback())
    }

    /// The callback model chosen at Connect, or `None` when not connected.
    fn callback_model(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.rti().callback_model().to_py(py)
    }

    /// The time representation of the joined federation execution.
    ///
    /// Raises `NotConnected` or `FederateNotExecutionMember`, and `CouldNotCreateLogicalTimeFactory` when
    /// `join_raw` joined a federation execution whose logical time implementation is none of the two
    /// standardized ones: its logical times are `bytes`.
    fn time_kind(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.rti().time_kind().map_err(|error| rti_err(py, error))?.to_py(py)
    }

    /// The name of the logical time implementation (4.1.5) the logical times of a callback are in. An
    /// extension of the library, not a service of the standard.
    ///
    /// Invoked by a callback, on the thread executing it, it names the implementation of that callback,
    /// also when it was sent before Resign Federation Execution and arrives after it, or when another
    /// thread joins meanwhile. Elsewhere it names the implementation of the latest successful Join of the
    /// connection; `None` before the first one and without a connection. With a name other than
    /// `HLAinteger64Time` and `HLAfloat64Time`, the times of the callback are `bytes` (see `join_raw`).
    fn callback_time_implementation_name(&self, py: Python<'_>) -> Option<String> {
        let rti = self.rti();
        py.detach(|| rti.callback_time_implementation_name())
    }

    /// Another handle of the same ambassador (same connection, same federate) whose services wait at
    /// most `timeout` seconds for the RTI; `None` for no time limit. An extension of the library.
    ///
    /// When the time limit passes, the service raises `RTIinternalError`, which `is_call_timeout`
    /// recognizes. The request was sent and the RTI may still carry the service out; its response, when
    /// it arrives, is dropped and never taken for the response of another invocation. The connection
    /// stays: after Join or Resign Federation Execution given up, whether the federate is joined is
    /// unknown (Resign Federation Execution or `close` settles it); after Disconnect given up, `close`
    /// ends the connection. Connect given up raises `ConnectionFailed`. Never invoke a service given up
    /// again blindly: the RTI may have carried it out. Evoke Callback, Evoke Multiple Callbacks, Enable
    /// and Disable Callbacks have no time limit, and an `EmbeddedRti` answers within the call.
    fn with_call_timeout(slf: &Bound<'_, Self>, timeout: Option<&Bound<'_, PyAny>>) -> PyResult<Self> {
        let py = slf.py();
        let timeout: Option<Duration> =
            timeout.map(|value| arg(value, "timeout", &Cx::default())).transpose()?;
        let this = slf.get();
        let origin = this.origin(py).unwrap_or_else(|| slf.clone().unbind());
        Ok(RtiAmbassador {
            inner: Inner(this.rti().with_call_timeout(timeout)),
            current: Mutex::new(None),
            origin: Mutex::new(Some(origin)),
        })
    }

    /// The time limit of the services of this handle in seconds, `None` without one (see
    /// `with_call_timeout`). An extension of the library.
    fn call_timeout(&self) -> Option<f64> {
        self.rti().call_timeout().map(|timeout| timeout.as_secs_f64())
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
        self.release_slot(py);
        Ok(())
    }

    /// Ends the connection without the Disconnect service, whatever the state of the federate. An
    /// extension of the library, not a service of the standard.
    ///
    /// The connection ends at once (over the Federate Protocol the session is terminated). The RTI sees
    /// it end as it would see it lost: a federate still joined is a lost federate (4.1.6), which the RTI
    /// resigns with its Automatic Resign Directive (4.12). The federate ambassador does not receive
    /// `connection_lost` and is released; the ambassador is not connected any more and may connect again.
    ///
    /// Never fails, and does nothing when not connected. Unlike Disconnect it may be invoked inside a
    /// callback: services the callback invokes afterwards raise `NotConnected` and no other callback is
    /// delivered. Invoked on another thread while a callback runs, it returns once that callback has
    /// returned. A `with` block closes the ambassador at its end: `with RtiAmbassador() as rti:`.
    fn close(&self, py: Python<'_>) {
        let rti = self.rti();
        py.detach(|| rti.close());
        self.release_slot(py);
    }

    fn __enter__(slf: Py<Self>) -> Py<Self> {
        slf
    }

    /// Closes the ambassador (see `close`); an exception of the block goes on.
    fn __exit__(
        &self,
        py: Python<'_>,
        _exc_type: &Bound<'_, PyAny>,
        _exc_value: &Bound<'_, PyAny>,
        _traceback: &Bound<'_, PyAny>,
    ) -> bool {
        self.close(py);
        false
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

    /// Join Federation Execution service (4.11) whatever the logical time implementation of the federation
    /// execution: it may be one of the federate's own (4.1.5). An extension of the library, not a service
    /// of the standard; the wire message is the alternative of Join that carries the arguments given.
    ///
    /// The `RawJoinResult` names the implementation. When it is one of the two standardized ones,
    /// `time_kind` is set and everything is as after `join_federation_execution`. Otherwise `time_kind` is
    /// `None`, and the logical times and intervals of this federation execution are `bytes` encoded as the
    /// implementation defines (12.13.3.3 f), carried without being read: in the arguments and results of
    /// the services and in the arguments of the callbacks. The federate encodes and decodes them. Every
    /// other service works as usual. A plain number is a `TypeError` then; a time of a standardized
    /// implementation goes to the RTI as no time at all, for it to raise `InvalidLogicalTime` or
    /// `InvalidLookahead`.
    ///
    /// The exceptions are those of `join_federation_execution`, except that no implementation raises
    /// `CouldNotCreateLogicalTimeFactory`: a federate that cannot use the one it got resigns.
    #[pyo3(signature = (
        federate_type, federation_name, *, federate_name = None, additional_fom_modules = None
    ))]
    fn join_raw(
        &self,
        py: Python<'_>,
        federate_type: &Bound<'_, PyAny>,
        federation_name: &Bound<'_, PyAny>,
        federate_name: Option<&Bound<'_, PyAny>>,
        additional_fom_modules: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let (name, federate_type, federation, modules) =
            join_arguments(federate_name, federate_type, federation_name, additional_fom_modules)?;
        let rti = self.rti();
        let result =
            py.detach(|| rti.join_raw(name.as_deref(), &federate_type, &federation, modules.as_deref()));
        result.map_err(|error| rti_err(py, error))?.to_py(py)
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
        Ok(self.evoke_one(py, approximate_minimum_time)?.pending)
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
        Ok(self.evoke_many(py, approximate_minimum_time, approximate_maximum_time)?.pending)
    }

    /// `evoke_callback` that also tells whether it delivered a callback: an `EvokeOutcome`. An extension
    /// of the library, not a service of the standard; the same service, with the same effect and the
    /// same exceptions.
    ///
    /// Since Evoke Callback delivers at most one callback, a federate can split a long wait into short
    /// ones, to look at something else in between, without ever taking two callbacks.
    fn evoke_callback_counted(
        &self,
        py: Python<'_>,
        approximate_minimum_time: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.evoke_one(py, approximate_minimum_time)?.to_py(py)
    }

    /// `evoke_multiple_callbacks` that also tells how many callbacks it delivered: an `EvokeOutcome`. An
    /// extension of the library, not a service of the standard; the same service, with the same effect
    /// and the same exceptions.
    fn evoke_multiple_callbacks_counted(
        &self,
        py: Python<'_>,
        approximate_minimum_time: &Bound<'_, PyAny>,
        approximate_maximum_time: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        self.evoke_many(py, approximate_minimum_time, approximate_maximum_time)?.to_py(py)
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
