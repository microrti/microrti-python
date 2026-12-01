//! Sample values for `generated_callbacks::sample_callbacks`, used by the completeness tests.

use std::collections::{BTreeMap, BTreeSet};

use microrti_client as client;
use microrti_client::Bytes;

/// A handle type that can be built from sample bytes.
pub trait SampleHandle: Ord {
    /// The handle with the given encoded bytes.
    fn from_sample(encoded: &'static [u8]) -> Self;
}

macro_rules! sample_handles {
    ($($name:ident),+) => {$(
        impl SampleHandle for client::$name {
            fn from_sample(encoded: &'static [u8]) -> Self {
                client::$name::from_encoded(Bytes::from_static(encoded))
            }
        }
    )+};
}

sample_handles!(
    FederateHandle,
    ObjectClassHandle,
    AttributeHandle,
    InteractionClassHandle,
    ParameterHandle,
    ObjectInstanceHandle,
    DimensionHandle,
    RegionHandle,
    TransportationTypeHandle,
    MessageRetractionHandle
);

/// One handle.
pub fn handle<H: SampleHandle>() -> H {
    H::from_sample(&[0, 0, 0, 7])
}

/// Two handles.
pub fn handles<H: SampleHandle>() -> BTreeSet<H> {
    BTreeSet::from([H::from_sample(&[0, 0, 0, 1]), H::from_sample(&[0, 0, 0, 2])])
}

/// Two values by handle.
pub fn values<H: SampleHandle>() -> BTreeMap<H, Bytes> {
    BTreeMap::from([
        (H::from_sample(&[0, 0, 0, 1]), Bytes::from_static(b"one")),
        (H::from_sample(&[0, 0, 0, 2]), Bytes::from_static(b"")),
    ])
}

/// Two names.
pub fn names() -> BTreeSet<String> {
    BTreeSet::from(["first".to_owned(), "second".to_owned()])
}

/// One region with one range.
pub fn conveyed_regions() -> client::ConveyedRegionSet {
    let region: client::ConveyedRegion = BTreeMap::from([(handle(), client::RangeBounds::new(3, 9))]);
    BTreeSet::from([region])
}

/// One federation execution.
pub fn federation_executions() -> BTreeSet<client::FederationExecutionInformation> {
    BTreeSet::from([client::FederationExecutionInformation {
        federation_execution_name: "Lunch".to_owned(),
        logical_time_implementation_name: "HLAfloat64Time".to_owned(),
    }])
}

/// One member.
pub fn federation_execution_members() -> BTreeSet<client::FederationExecutionMemberInformation> {
    BTreeSet::from([client::FederationExecutionMemberInformation {
        federate_name: "Chef".to_owned(),
        federate_type: "Cook".to_owned(),
    }])
}

/// The save status of one federate.
pub fn save_status() -> Vec<client::FederateHandleSaveStatusPair> {
    vec![client::FederateHandleSaveStatusPair {
        federate: handle(),
        save_status: client::SaveStatus::FederateSaving,
    }]
}

/// The restore status of two federates, one of them without a handle after the restore.
pub fn restore_status() -> Vec<client::FederateRestoreStatus> {
    vec![
        client::FederateRestoreStatus {
            pre_restore_handle: handle(),
            post_restore_handle: Some(handle()),
            restore_status: client::RestoreStatus::FederateRestoring,
        },
        client::FederateRestoreStatus {
            pre_restore_handle: handle(),
            post_restore_handle: None,
            restore_status: client::RestoreStatus::NoRestoreInProgress,
        },
    ]
}
