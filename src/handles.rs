//! The handle classes: opaque, immutable, hashable and ordered wrappers of the encoded bytes (12.2).

use microrti_client as client;
use pyo3::basic::CompareOp;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::convert::{Cx, FromPy, PyHashable, ToPy, bytes_like};
use crate::errors::rti_err;

macro_rules! handles {
    ($($(#[$doc:meta])* $name:ident;)+) => {$(
        $(#[$doc])*
        ///
        /// Opaque: equality, ordering and hashing work on the encoded bytes. ``bytes(handle)`` and
        /// ``handle.encoded`` give the encoded form, ready to be sent as a value (12.2); the constructor
        /// takes it back.
        #[pyclass(frozen, module = "microrti")]
        pub struct $name(pub client::$name);

        #[pymethods]
        impl $name {
            #[new]
            fn new(py: Python<'_>, encoded: &Bound<'_, PyAny>) -> PyResult<Self> {
                let encoded = bytes_like(encoded)?;
                client::$name::decode(&encoded).map(Self).map_err(|error| rti_err(py, error))
            }

            /// The encoded bytes of the handle.
            #[getter]
            fn encoded<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
                PyBytes::new(py, self.0.as_bytes())
            }

            fn __bytes__<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
                PyBytes::new(py, self.0.as_bytes())
            }

            fn __getnewargs__<'py>(&self, py: Python<'py>) -> (Bound<'py, PyBytes>,) {
                (PyBytes::new(py, self.0.as_bytes()),)
            }

            fn __hash__(&self) -> u64 {
                use std::hash::{Hash, Hasher};
                let mut hasher = std::collections::hash_map::DefaultHasher::new();
                stringify!($name).hash(&mut hasher);
                self.0.hash(&mut hasher);
                hasher.finish()
            }

            fn __richcmp__(&self, other: &Bound<'_, PyAny>, op: CompareOp) -> Py<PyAny> {
                let py = other.py();
                match other.cast::<Self>() {
                    Ok(other) => op.matches(self.0.cmp(&other.get().0)).into_pyobject(py).map_or_else(
                        |_| py.NotImplemented(),
                        |flag| flag.to_owned().into_any().unbind(),
                    ),
                    Err(_) => py.NotImplemented(),
                }
            }

            fn __repr__(&self) -> String {
                format!("{:?}", self.0)
            }

            fn __str__(&self) -> String {
                self.0.to_string()
            }
        }

        impl FromPy for client::$name {
            fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
                match value.cast::<$name>() {
                    Ok(handle) => Ok(handle.get().0.clone()),
                    Err(_) => Err(crate::convert::type_error(stringify!($name), value)),
                }
            }
        }

        impl ToPy for client::$name {
            fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
                Ok(Py::new(py, $name(self))?.into_any())
            }
        }

        impl PyHashable for client::$name {}
    )+};
}

handles! {
    /// Handle of a joined federate.
    FederateHandle;
    /// Handle of an object class of the FDD.
    ObjectClassHandle;
    /// Handle of a class attribute of the FDD.
    AttributeHandle;
    /// Handle of an interaction class of the FDD.
    InteractionClassHandle;
    /// Handle of an interaction parameter of the FDD.
    ParameterHandle;
    /// Handle of an object instance.
    ObjectInstanceHandle;
    /// Handle of a dimension of the FDD.
    DimensionHandle;
    /// Handle of a region created with Create Region.
    RegionHandle;
    /// Handle of a transportation type.
    TransportationTypeHandle;
    /// Handle of a sent message that may still be retracted.
    MessageRetractionHandle;
}

/// Adds the handle classes to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<FederateHandle>()?;
    module.add_class::<ObjectClassHandle>()?;
    module.add_class::<AttributeHandle>()?;
    module.add_class::<InteractionClassHandle>()?;
    module.add_class::<ParameterHandle>()?;
    module.add_class::<ObjectInstanceHandle>()?;
    module.add_class::<DimensionHandle>()?;
    module.add_class::<RegionHandle>()?;
    module.add_class::<TransportationTypeHandle>()?;
    module.add_class::<MessageRetractionHandle>()?;
    Ok(())
}

/// The encoded bytes of `value` if it is one of the handle classes.
pub fn handle_bytes(value: &Bound<'_, PyAny>) -> Option<Vec<u8>> {
    macro_rules! try_handles {
        ($($name:ident),+) => {$(
            if let Ok(handle) = value.cast::<$name>() {
                return Some(handle.get().0.as_bytes().to_vec());
            }
        )+};
    }
    try_handles!(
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
    None
}
