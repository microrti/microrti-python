//! Logical times as bytes, for a federation execution whose logical time implementation is the federate's
//! own (4.1.5): the typed services and callbacks of the Rust client carry only the two standardized
//! implementations.
//!
//! The services that take or return a logical time exchange their Federate Protocol message through
//! `call_raw` then; the generated methods build it with [`ToWire`] and read the answer with [`FromWire`].
//! The federate ambassador takes the times out of a callback request with [`Times`] and lets the Rust
//! client decode the rest.

use std::collections::BTreeSet;

use microrti_client::proto::{self, call_request::CallRequest as Call, call_response::CallResponse as Reply};
use microrti_client::{
    AttributeHandle, AttributeHandleValueMap, Bytes, Callback, InteractionClassHandle, LogicalTime,
    MessageRetractionHandle, MessageRetractionReturn, ObjectInstanceHandle, ParameterHandle,
    ParameterHandleValueMap, RegionHandle, RtiAmbassador, RtiError, RtiResult, TimeKind,
};
use pyo3::prelude::*;

use crate::convert::{Cx, FromPy, ToPy, bytes_like};
use crate::generated_callbacks::logical_times;

/// A logical time or interval argument.
pub enum Time<T> {
    /// One of the two standardized implementations, for the typed service.
    Typed(T),
    /// The bytes the federate encoded, for the message of the service.
    Raw(Bytes),
}

/// Bytes are a logical time unless the federation execution uses a standardized implementation. Those of a
/// federate that is not joined go to the RTI, which raises the exception that applies.
impl<T: FromPy> FromPy for Time<T> {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        if cx.time.is_none()
            && let Ok(encoded) = bytes_like(value)
        {
            return Ok(Time::Raw(encoded.into()));
        }
        T::from_py(value, cx).map(Time::Typed)
    }
}

/// The error for an answer that does not have the shape Annex D requires.
fn malformed(what: &str) -> RtiError {
    RtiError::internal(format!("malformed message from the RTI: {what}"))
}

/// Exchanges the message of a service; `read` takes the result out of the answer, or returns `None` for
/// the answer of another service.
pub fn call<T>(
    rti: &RtiAmbassador,
    request: Call,
    read: impl FnOnce(Reply) -> Option<RtiResult<T>>,
) -> RtiResult<T> {
    match rti.call_raw(proto::CallRequest { call_request: Some(request) })?.call_response {
        Some(Reply::ExceptionData(raised)) => Err(RtiError::from_exception_data(&raised)),
        Some(reply) => read(reply).unwrap_or_else(|| Err(malformed("the response of another service"))),
        None => Err(malformed("call response without a known alternative")),
    }
}

/// Converts an argument into the type of a request field.
pub trait ToWire<W> {
    /// Converts `self`.
    fn to_wire(&self) -> W;
}

/// Converts a response field into the result of the service.
pub trait FromWire<W>: Sized {
    /// Converts `wire`; fails with `RTIinternalError` on what no conforming RTI sends.
    fn from_wire(wire: W) -> RtiResult<Self>;
}

impl ToWire<String> for String {
    fn to_wire(&self) -> String {
        self.clone()
    }
}

impl ToWire<Bytes> for Vec<u8> {
    fn to_wire(&self) -> Bytes {
        Bytes::copy_from_slice(self)
    }
}

macro_rules! handles {
    ($($handle:ident),+) => {$(
        impl ToWire<Option<proto::$handle>> for $handle {
            fn to_wire(&self) -> Option<proto::$handle> {
                Some(proto::$handle { data: self.encode() })
            }
        }
    )+};
}

handles!(AttributeHandle, InteractionClassHandle, ObjectInstanceHandle, ParameterHandle, RegionHandle);

impl ToWire<Option<proto::RegionHandleSet>> for BTreeSet<RegionHandle> {
    fn to_wire(&self) -> Option<proto::RegionHandleSet> {
        let region_handle = self.iter().filter_map(ToWire::to_wire).collect();
        Some(proto::RegionHandleSet { region_handle })
    }
}

impl ToWire<Option<proto::AttributeHandleValueMap>> for AttributeHandleValueMap {
    fn to_wire(&self) -> Option<proto::AttributeHandleValueMap> {
        let entry = |(handle, value): (&AttributeHandle, &Bytes)| proto::AttributeHandleValue {
            attribute_handle: handle.to_wire(),
            value: value.clone(),
        };
        Some(proto::AttributeHandleValueMap { attribute_handle_value: self.iter().map(entry).collect() })
    }
}

impl ToWire<Option<proto::ParameterHandleValueMap>> for ParameterHandleValueMap {
    fn to_wire(&self) -> Option<proto::ParameterHandleValueMap> {
        let entry = |(handle, value): (&ParameterHandle, &Bytes)| proto::ParameterHandleValue {
            parameter_handle: handle.to_wire(),
            value: value.clone(),
        };
        Some(proto::ParameterHandleValueMap { parameter_handle_value: self.iter().map(entry).collect() })
    }
}

impl ToWire<Option<proto::LogicalTime>> for Bytes {
    fn to_wire(&self) -> Option<proto::LogicalTime> {
        Some(proto::LogicalTime { data: self.clone() })
    }
}

impl ToWire<Option<proto::LogicalTimeInterval>> for Bytes {
    fn to_wire(&self) -> Option<proto::LogicalTimeInterval> {
        Some(proto::LogicalTimeInterval { data: self.clone() })
    }
}

impl FromWire<Option<proto::LogicalTime>> for Bytes {
    fn from_wire(wire: Option<proto::LogicalTime>) -> RtiResult<Self> {
        wire.map(|time| time.data).ok_or_else(|| malformed("missing logical time"))
    }
}

impl FromWire<Option<proto::LogicalTimeInterval>> for Bytes {
    fn from_wire(wire: Option<proto::LogicalTimeInterval>) -> RtiResult<Self> {
        wire.map(|interval| interval.data).ok_or_else(|| malformed("missing logical time interval"))
    }
}

/// `None` when the queried time is not defined.
impl FromWire<Option<proto::TimeQueryReturn>> for Option<Bytes> {
    fn from_wire(wire: Option<proto::TimeQueryReturn>) -> RtiResult<Self> {
        let wire = wire.ok_or_else(|| malformed("missing time query return"))?;
        if wire.logical_time_is_valid { Bytes::from_wire(wire.logical_time).map(Some) } else { Ok(None) }
    }
}

impl FromWire<Option<proto::MessageRetractionReturn>> for MessageRetractionReturn {
    fn from_wire(wire: Option<proto::MessageRetractionReturn>) -> RtiResult<Self> {
        let wire = wire.ok_or_else(|| malformed("missing message retraction return"))?;
        if !wire.retraction_handle_is_valid {
            return Ok(MessageRetractionReturn { handle: None });
        }
        let handle = wire.message_retraction_handle.ok_or_else(|| malformed("missing handle"))?;
        Ok(MessageRetractionReturn { handle: Some(MessageRetractionHandle::from_encoded(handle.data)) })
    }
}

/// The logical times of one callback that are bytes for the federate, in the order of its arguments;
/// empty when the callback has its times decoded.
#[derive(Default)]
pub struct Times(std::vec::IntoIter<Bytes>);

impl Times {
    /// The Python form of the next logical time argument, which the Rust client decoded as `decoded`.
    pub fn next(&mut self, py: Python<'_>, decoded: LogicalTime) -> PyResult<Py<PyAny>> {
        match self.0.next() {
            Some(encoded) => encoded.to_py(py),
            None => decoded.to_py(py),
        }
    }
}

/// Decodes a callback request. `implementation` tells the name of the logical time implementation of its
/// times; it is asked only when there is one.
pub fn decode(
    mut request: proto::CallbackRequest,
    implementation: impl FnOnce() -> Option<String>,
) -> RtiResult<(Callback, Times)> {
    let times = logical_times(&mut request);
    let implementation = if times.is_empty() { None } else { implementation() };
    let kind = implementation.as_deref().and_then(TimeKind::from_name);
    if implementation.is_none() || kind.is_some() {
        return Ok((Callback::decode(&request, kind)?, Times::default()));
    }
    // A time of the federate's own implementation: the Rust client decodes the callback with a time it
    // knows in its place.
    let placeholder = TimeKind::Integer64.initial().encode();
    let encoded: Vec<Bytes> = times
        .into_iter()
        .map(|time| std::mem::replace(&mut time.data, Bytes::copy_from_slice(&placeholder)))
        .collect();
    Ok((Callback::decode(&request, Some(TimeKind::Integer64))?, Times(encoded.into_iter())))
}
