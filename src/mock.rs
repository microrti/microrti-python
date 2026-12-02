//! Test support (not part of the public API): an ambassador on the scripted link of the Rust client, and
//! the delivery of one sample of every callback. The completeness tests of this package use both.

use std::sync::Arc;

use microrti_client as client;
use microrti_client::proto;
use microrti_client::proto::callback_request::CallbackRequest as WireCallback;
use microrti_client::proto::callback_response::CallbackResponse as CallbackReply;
use microrti_client::testing::MockLink;
use microrti_client::{FederateAmbassador, request_name};
use pyo3::prelude::*;

use crate::ambassador::RtiAmbassador;
use crate::federate::{PyFederate, Slot, callback_target};
use crate::generated_callbacks::{callback_to_py, sample_callbacks};

/// A scripted link that answers every call with an empty success response and records the requests.
#[pyclass(frozen, module = "microrti._native")]
pub struct _MockLink(Arc<MockLink>);

#[pymethods]
impl _MockLink {
    #[new]
    fn new() -> Self {
        Self(MockLink::new())
    }

    /// An ambassador whose Connect uses this link.
    fn ambassador(&self) -> RtiAmbassador {
        RtiAmbassador::wrap(client::RtiAmbassador::with_link(self.0.clone()))
    }

    /// Removes and returns the names of the wire messages of the requests received so far.
    fn take_requests(&self) -> Vec<&'static str> {
        self.0.take_requests().iter().map(request_name).collect()
    }

    /// Scripts an exception as the response to the next call.
    fn push_exception(&self, exception_name: &str, details: &str) {
        self.0.push_exception(exception_name, details);
    }

    /// Scripts no response at all to the next call: it waits until its call timeout or the end of the link.
    fn push_no_reply(&self) {
        self.0.push_no_reply();
    }

    /// Queues the callback Synchronization Point Registration Succeeded as if the RTI had sent it.
    fn push_callback(&self, label: &str) -> u64 {
        self.0.push_callback(WireCallback::SynchronizationPointRegistrationSucceeded(
            proto::SynchronizationPointRegistrationSucceeded {
                synchronization_point_label: label.to_owned(),
            },
        ))
    }

    /// Simulates a fault of the connection.
    fn lose_connection(&self, fault_description: &str) {
        self.0.lose_connection(fault_description);
    }

    /// The callback responses received so far: `None` for a success, otherwise the exception name and
    /// the details of the failure.
    fn callback_responses(&self) -> Vec<Option<(String, String)>> {
        self.0
            .callback_responses()
            .into_iter()
            .map(|(_, response)| match response {
                CallbackReply::CallbackSucceeded(_) => None,
                CallbackReply::CallbackFailed(data) => Some((data.exception_name, data.details)),
            })
            .collect()
    }
}

/// One Python value of every callback, in the order of the `CallbackRequest` alternatives.
#[pyfunction]
fn _sample_callbacks(py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
    sample_callbacks().into_iter().map(|callback| callback_to_py(py, callback)).collect()
}

/// Delivers one sample of every callback to `federate_ambassador` the way the Rust client does, from a
/// thread of its own, and returns the outcome of each: `None` or the failure message.
#[pyfunction]
fn _deliver_sample_callbacks(
    py: Python<'_>,
    federate_ambassador: &Bound<'_, PyAny>,
) -> PyResult<Vec<Option<String>>> {
    let mut federate = PyFederate::new(Slot::new(callback_target(federate_ambassador)?));
    let outcomes = py.detach(move || {
        std::thread::spawn(move || {
            sample_callbacks()
                .into_iter()
                .map(|callback| federate.handle_callback(callback).err().map(|error| error.message))
                .collect::<Vec<_>>()
        })
        .join()
    });
    outcomes.map_err(|_| pyo3::exceptions::PyRuntimeError::new_err("the delivery thread panicked"))
}

/// Converts a member of an enumeration of `microrti` to the Rust client and back: the numbers of both
/// sides agree when every member comes back as itself.
#[pyfunction]
fn _enum_round_trip(member: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    crate::generated_enums::round_trip(member)
}

/// Adds the test support to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<_MockLink>()?;
    module.add_function(wrap_pyfunction!(_enum_round_trip, module)?)?;
    module.add_function(wrap_pyfunction!(_sample_callbacks, module)?)?;
    module.add_function(wrap_pyfunction!(_deliver_sample_callbacks, module)?)?;
    Ok(())
}
