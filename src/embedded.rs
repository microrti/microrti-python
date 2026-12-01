//! The embedded RTI: an RTI inside the federate's process, for scripts and tests that need no server.

use std::time::Duration;

use microrti_client::embedded::{self, RtiConfig};
use pyo3::prelude::*;

use crate::ambassador::RtiAmbassador;
use crate::convert::{Cx, FromPy};

/// An RTI in this process, shared by any number of RTI ambassadors.
///
/// No network is involved: a service invocation is a function call. The federates of one process share
/// federation executions through it exactly as they would through a server. The RTI ends when the last
/// reference to it and to its ambassadors is gone.
///
/// `password` makes the RTI require the credentials `Credentials.plain_text_password(password)` at
/// Connect (12.6). `tick_period` is the period, in seconds, of the wall-clock driven work of the RTI.
#[pyclass(frozen, module = "microrti")]
pub struct EmbeddedRti(embedded::EmbeddedRti);

#[pymethods]
impl EmbeddedRti {
    #[new]
    #[pyo3(signature = (*, password = None, tick_period = None))]
    fn new(password: Option<&str>, tick_period: Option<&Bound<'_, PyAny>>) -> PyResult<Self> {
        let config = match password {
            Some(password) => RtiConfig::with_password(password),
            None => RtiConfig::default(),
        };
        let period = match tick_period {
            Some(period) => Duration::from_py(period, &Cx::default())?,
            None => embedded::DEFAULT_TICK_PERIOD,
        };
        Ok(Self(embedded::EmbeddedRti::with_tick_period(config, period)))
    }

    /// A new RTI ambassador whose Connect reaches this RTI, whatever RTI address it is given.
    fn ambassador(&self) -> RtiAmbassador {
        RtiAmbassador::wrap(self.0.ambassador())
    }

    /// Registers this RTI for an address scheme, process-wide: afterwards `RtiAmbassador()` reaches it
    /// with an RTI address such as `embedded:` when `scheme` is `embedded`. The registration keeps the
    /// RTI alive.
    fn register(&self, scheme: &str) {
        self.0.register(scheme);
    }

    fn __repr__(&self) -> &'static str {
        "EmbeddedRti()"
    }
}

/// Adds the class to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<EmbeddedRti>()
}
