//! Test support (not part of the public API): an ambassador on the scripted link of the Rust client, and
//! the delivery of one sample of every callback. The completeness tests of this package use both.

use std::sync::Arc;

use microrti_client as client;
use microrti_client::proto;
use microrti_client::proto::call_request::CallRequest as Call;
use microrti_client::proto::call_response::CallResponse as Reply;
use microrti_client::proto::callback_request::CallbackRequest as WireCallback;
use microrti_client::proto::callback_response::CallbackResponse as CallbackReply;
use microrti_client::testing::{MockLink, default_reply};
use microrti_client::{Bytes, request_name};
use pyo3::prelude::*;

use crate::ambassador::RtiAmbassador;
use crate::federate::{PyFederate, Slot, callback_target};
use crate::generated_callbacks::{callback_to_py, logical_times, sample_callbacks};
use crate::raw::Times;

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

    /// Removes and returns the requests received so far, printed with every field.
    fn take_printed_requests(&self) -> Vec<String> {
        self.0.take_requests().iter().map(|request| format!("{request:?}")).collect()
    }

    /// From now on, every Join names `logical_time_implementation_name`, the queries of a logical time or
    /// lookahead answer `time` (`None`: not defined, or missing where that is not allowed) and the timed
    /// messages have the retraction handle `00 07`, or none for `None`.
    fn use_time(&self, logical_time_implementation_name: String, time: Option<Vec<u8>>) {
        let time = time.map(Bytes::from);
        self.0.set_responder(move |request| {
            Some(reply_in_time(request, &logical_time_implementation_name, time.as_ref()))
        });
    }

    /// Queues one sample of every callback with a logical time as if the RTI had sent it, and returns
    /// their names. The logical times are `time` followed by 1, for a second one of the same callback by 2.
    fn push_timed_callbacks(&self, time: Vec<u8>) -> Vec<&'static str> {
        let mut pushed = Vec::new();
        for callback in sample_callbacks() {
            let mut request = callback.encode();
            let times = logical_times(&mut request);
            if times.is_empty() {
                continue;
            }
            for (field, number) in times.into_iter().zip(1..) {
                field.data = time.iter().copied().chain([number]).collect();
            }
            pushed.push(callback.name());
            self.0.push_raw_callback(request);
        }
        pushed
    }

    /// Queues a Time Advance Grant without its logical time, which Annex D does not allow.
    fn push_grant_without_time(&self) {
        self.0.push_callback(WireCallback::TimeAdvanceGrant(proto::TimeAdvanceGrant { time: None }));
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

/// The default response of the scripted link, its logical times and their implementation replaced.
fn reply_in_time(request: &Call, implementation: &str, time: Option<&Bytes>) -> Reply {
    let mut reply = default_reply(request);
    let retraction = || proto::MessageRetractionReturn {
        retraction_handle_is_valid: time.is_some(),
        message_retraction_handle: time
            .map(|_| proto::MessageRetractionHandle { data: Bytes::from_static(&[0, 7]) }),
    };
    let logical_time = || time.map(|data| proto::LogicalTime { data: data.clone() });
    let query =
        || proto::TimeQueryReturn { logical_time_is_valid: time.is_some(), logical_time: logical_time() };
    macro_rules! name_implementation {
        ($response:expr) => {
            if let Some(result) = $response.result.as_mut() {
                result.logical_time_implementation_name = implementation.to_owned();
            }
        };
    }
    match &mut reply {
        Reply::JoinFederationExecutionResponse(response) => name_implementation!(response),
        Reply::JoinFederationExecutionWithModulesResponse(response) => name_implementation!(response),
        Reply::JoinFederationExecutionWithNameResponse(response) => name_implementation!(response),
        Reply::JoinFederationExecutionWithNameAndModulesResponse(response) => name_implementation!(response),
        Reply::QueryGaltResponse(response) => response.result = Some(query()),
        Reply::QueryLitsResponse(response) => response.result = Some(query()),
        Reply::QueryLogicalTimeResponse(response) => response.result = logical_time(),
        Reply::QueryLookaheadResponse(response) => {
            response.result = time.map(|data| proto::LogicalTimeInterval { data: data.clone() });
        }
        Reply::UpdateAttributeValuesWithTimeResponse(response) => response.result = Some(retraction()),
        Reply::SendInteractionWithTimeResponse(response) => response.result = Some(retraction()),
        Reply::SendDirectedInteractionWithTimeResponse(response) => response.result = Some(retraction()),
        Reply::DeleteObjectInstanceWithTimeResponse(response) => response.result = Some(retraction()),
        Reply::SendInteractionWithRegionsAndTimeResponse(response) => response.result = Some(retraction()),
        _ => {}
    }
    reply
}

/// One Python value of every callback, in the order of the `CallbackRequest` alternatives.
#[pyfunction]
fn _sample_callbacks(py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
    sample_callbacks().into_iter().map(|callback| callback_to_py(py, callback, Times::default())).collect()
}

/// Delivers one sample of every callback to `federate_ambassador` the way the Rust client does, from a
/// thread of its own, and returns the outcome of each: `None` or the failure message.
#[pyfunction]
fn _deliver_sample_callbacks(
    py: Python<'_>,
    federate_ambassador: &Bound<'_, PyAny>,
) -> PyResult<Vec<Option<String>>> {
    let federate = PyFederate::new(Slot::new(callback_target(federate_ambassador)?), None);
    let outcomes = py.detach(move || {
        std::thread::spawn(move || {
            sample_callbacks()
                .into_iter()
                .map(|callback| federate.handle(callback, Times::default()).err().map(|error| error.message))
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
