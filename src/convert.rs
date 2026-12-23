//! Conversions between Python values and the types of the Rust client.
//!
//! [`FromPy`] reads a service argument, [`ToPy`] builds a returned value or a callback argument. Sets
//! and dictionaries are the built-in Python ones, values are `bytes`, the small records and the
//! enumerations are the classes of `microrti._types` and `microrti._enums`.

use std::collections::{BTreeMap, BTreeSet};
use std::time::Duration;

use microrti_client::{
    AttributeSetRegionSetPair, Bytes, ConfigurationResult, ConveyedRegion, DimensionHandle,
    FederateHandleSaveStatusPair, FederateRestoreStatus, FederationExecutionInformation,
    FederationExecutionMemberInformation, JoinResult, MessageRetractionReturn, RangeBounds, RawJoinResult,
    TimeKind, TimeQueryReturn,
};
use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{
    PyBool, PyByteArray, PyBytes, PyDict, PyFloat, PyInt, PyList, PyMemoryView, PySet, PyString,
};

/// What a conversion needs to know about the federate's situation.
#[derive(Clone, Copy, Debug, Default)]
pub struct Cx {
    /// Time representation of the joined federation execution; `None` while not joined, and while joined
    /// to one whose logical time implementation is the federate's own.
    pub time: Option<TimeKind>,
    /// True while joined to a federation execution whose logical time implementation is the federate's
    /// own: its logical times are bytes.
    pub foreign_time: bool,
}

/// Reads a service argument.
pub trait FromPy: Sized {
    /// Converts `value`, or fails with `TypeError` / `ValueError`.
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self>;
}

/// Builds the Python form of a returned value or of a callback argument.
pub trait ToPy {
    /// Converts `self`.
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>>;
}

/// Marks the types whose Python form is hashable and can therefore be an element of a `set`.
pub trait PyHashable {}

/// The `TypeError` for an argument of the wrong type.
pub fn type_error(expected: &str, value: &Bound<'_, PyAny>) -> PyErr {
    let actual = value.get_type().qualname().map_or_else(|_| "?".to_owned(), |name| name.to_string());
    PyTypeError::new_err(format!("expected {expected}, got {actual}"))
}

/// Reads the argument called `name`; a conversion error names the argument.
pub fn arg<T: FromPy>(value: &Bound<'_, PyAny>, name: &str, cx: &Cx) -> PyResult<T> {
    T::from_py(value, cx).map_err(|error| {
        let py = value.py();
        let message = format!("argument '{name}': {}", error.value(py));
        if error.is_instance_of::<PyTypeError>(py) {
            PyTypeError::new_err(message)
        } else if error.is_instance_of::<PyValueError>(py) {
            PyValueError::new_err(message)
        } else {
            error
        }
    })
}

/// A class of one of the pure Python modules of the package.
pub fn python_class<'py>(py: Python<'py>, module: &str, name: &str) -> PyResult<Bound<'py, PyAny>> {
    static MODULES: PyOnceLock<std::sync::Mutex<BTreeMap<String, Py<PyAny>>>> = PyOnceLock::new();
    let key = format!("{module}.{name}");
    let cache = MODULES.get_or_init(py, Default::default);
    if let Ok(cache) = cache.lock()
        && let Some(class) = cache.get(&key)
    {
        return Ok(class.bind(py).clone());
    }
    let class = py.import(module)?.getattr(name)?;
    if let Ok(mut cache) = cache.lock() {
        cache.insert(key, class.clone().unbind());
    }
    Ok(class)
}

/// A class of `microrti._types`.
pub fn types_class<'py>(py: Python<'py>, name: &str) -> PyResult<Bound<'py, PyAny>> {
    python_class(py, "microrti._types", name)
}

/// Reads `bytes`, `bytearray` or `memoryview`.
pub fn bytes_like(value: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    if let Ok(bytes) = value.cast::<PyBytes>() {
        Ok(bytes.as_bytes().to_vec())
    } else if let Ok(array) = value.cast::<PyByteArray>() {
        Ok(array.to_vec())
    } else if value.is_instance_of::<PyMemoryView>() {
        Ok(value.call_method0("tobytes")?.cast::<PyBytes>().map_err(PyErr::from)?.as_bytes().to_vec())
    } else {
        Err(type_error("bytes", value))
    }
}

/// Iterates over a collection argument; a string is not a collection here.
fn items<'py>(value: &Bound<'py, PyAny>, expected: &str) -> PyResult<Bound<'py, pyo3::types::PyIterator>> {
    if value.is_instance_of::<PyString>() || value.is_instance_of::<PyBytes>() {
        return Err(type_error(expected, value));
    }
    value.try_iter().map_err(|_| type_error(expected, value))
}

impl FromPy for String {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        match value.cast::<PyString>() {
            Ok(text) => Ok(text.to_str()?.to_owned()),
            Err(_) => Err(type_error("str", value)),
        }
    }
}

impl FromPy for Vec<u8> {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        bytes_like(value)
    }
}

impl FromPy for Bytes {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        bytes_like(value).map(Bytes::from)
    }
}

impl FromPy for bool {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        match value.cast::<PyBool>() {
            Ok(flag) => Ok(flag.is_true()),
            Err(_) => Err(type_error("bool", value)),
        }
    }
}

impl FromPy for u32 {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        if value.is_instance_of::<PyBool>() || !value.is_instance_of::<PyInt>() {
            return Err(type_error("int", value));
        }
        value.extract::<u32>().map_err(|_| PyValueError::new_err("expected an integer from 0 to 4294967295"))
    }
}

impl FromPy for f64 {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        if value.is_instance_of::<PyBool>()
            || !(value.is_instance_of::<PyFloat>() || value.is_instance_of::<PyInt>())
        {
            return Err(type_error("float", value));
        }
        value.extract::<f64>()
    }
}

/// A duration in seconds.
impl FromPy for Duration {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        let seconds = f64::from_py(value, cx)?;
        Duration::try_from_secs_f64(seconds)
            .map_err(|_| PyValueError::new_err("expected a finite, non-negative number of seconds"))
    }
}

impl<T: FromPy + Ord> FromPy for BTreeSet<T> {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        items(value, "a set")?.map(|item| T::from_py(&item?, cx)).collect()
    }
}

impl<K: FromPy + Ord, V: FromPy> FromPy for BTreeMap<K, V> {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        let pairs = match value.cast::<PyDict>() {
            Ok(dict) => dict.items().into_any(),
            Err(_) => value.call_method0("items").map_err(|_| type_error("a dict", value))?,
        };
        let mut map = BTreeMap::new();
        for pair in pairs.try_iter()? {
            let (key, item) = pair?.extract::<(Bound<'_, PyAny>, Bound<'_, PyAny>)>()?;
            map.insert(K::from_py(&key, cx)?, V::from_py(&item, cx)?);
        }
        Ok(map)
    }
}

impl FromPy for RangeBounds {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        let (lower, upper) = value
            .extract::<(Bound<'_, PyAny>, Bound<'_, PyAny>)>()
            .map_err(|_| type_error("RangeBounds or a (lower, upper) pair", value))?;
        Ok(RangeBounds::new(u32::from_py(&lower, &Cx::default())?, u32::from_py(&upper, &Cx::default())?))
    }
}

/// A list of `(attributes, regions)` pairs.
impl FromPy for Vec<AttributeSetRegionSetPair> {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        let expected = "a list of (attributes, regions) pairs";
        let mut pairs = Vec::new();
        for pair in items(value, expected)? {
            let pair = pair?;
            let (attributes, regions) = pair
                .extract::<(Bound<'_, PyAny>, Bound<'_, PyAny>)>()
                .map_err(|_| type_error(expected, value))?;
            pairs.push(AttributeSetRegionSetPair::new(
                FromPy::from_py(&attributes, cx)?,
                FromPy::from_py(&regions, cx)?,
            ));
        }
        Ok(pairs)
    }
}

impl ToPy for () {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(py.None())
    }
}

impl ToPy for String {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(PyString::new(py, &self).into_any().unbind())
    }
}

impl PyHashable for String {}

impl ToPy for Bytes {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(PyBytes::new(py, &self).into_any().unbind())
    }
}

impl ToPy for bool {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(PyBool::new(py, self).to_owned().into_any().unbind())
    }
}

impl ToPy for u32 {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(self.into_pyobject(py)?.into_any().unbind())
    }
}

impl ToPy for f64 {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(PyFloat::new(py, self).into_any().unbind())
    }
}

impl<T: ToPy> ToPy for Option<T> {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        match self {
            Some(value) => value.to_py(py),
            None => Ok(py.None()),
        }
    }
}

impl<T: ToPy> ToPy for Vec<T> {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let list = PyList::empty(py);
        for item in self {
            list.append(item.to_py(py)?)?;
        }
        Ok(list.into_any().unbind())
    }
}

impl<T: ToPy + PyHashable> ToPy for BTreeSet<T> {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let set = PySet::empty(py)?;
        for item in self {
            set.add(item.to_py(py)?)?;
        }
        Ok(set.into_any().unbind())
    }
}

impl<K: ToPy + PyHashable, V: ToPy> ToPy for BTreeMap<K, V> {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let dict = PyDict::new(py);
        for (key, value) in self {
            dict.set_item(key.to_py(py)?, value.to_py(py)?)?;
        }
        Ok(dict.into_any().unbind())
    }
}

/// The conveyed regions: a list of dictionaries, since a dictionary cannot be an element of a set.
impl ToPy for BTreeSet<ConveyedRegion> {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.into_iter().collect::<Vec<BTreeMap<DimensionHandle, RangeBounds>>>().to_py(py)
    }
}

impl ToPy for RangeBounds {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(types_class(py, "RangeBounds")?.call1((self.lower, self.upper))?.unbind())
    }
}

/// `None` when the message cannot be retracted.
impl ToPy for MessageRetractionReturn {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.handle.to_py(py)
    }
}

/// `None` when the queried time is not defined.
impl ToPy for TimeQueryReturn {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.time.to_py(py)
    }
}

impl ToPy for TimeKind {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(types_class(py, "TimeKind")?.call1((self.name(),))?.unbind())
    }
}

impl ToPy for ConfigurationResult {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (
            self.configuration_used,
            self.address_used,
            self.additional_settings_result_code.to_py(py)?,
            self.message,
        );
        Ok(types_class(py, "ConfigurationResult")?.call1(arguments)?.unbind())
    }
}

impl ToPy for JoinResult {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (
            self.federate_handle.to_py(py)?,
            self.logical_time_implementation_name,
            self.time_kind.to_py(py)?,
        );
        Ok(types_class(py, "JoinResult")?.call1(arguments)?.unbind())
    }
}

impl ToPy for RawJoinResult {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (
            self.federate_handle.to_py(py)?,
            self.logical_time_implementation_name,
            self.time_kind.to_py(py)?,
        );
        Ok(types_class(py, "RawJoinResult")?.call1(arguments)?.unbind())
    }
}

impl ToPy for FederationExecutionInformation {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (self.federation_execution_name, self.logical_time_implementation_name);
        Ok(types_class(py, "FederationExecutionInformation")?.call1(arguments)?.unbind())
    }
}

impl PyHashable for FederationExecutionInformation {}

impl ToPy for FederationExecutionMemberInformation {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (self.federate_name, self.federate_type);
        Ok(types_class(py, "FederationExecutionMemberInformation")?.call1(arguments)?.unbind())
    }
}

impl PyHashable for FederationExecutionMemberInformation {}

impl ToPy for FederateHandleSaveStatusPair {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (self.federate.to_py(py)?, self.save_status.to_py(py)?);
        Ok(types_class(py, "FederateHandleSaveStatusPair")?.call1(arguments)?.unbind())
    }
}

impl ToPy for FederateRestoreStatus {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let arguments = (
            self.pre_restore_handle.to_py(py)?,
            self.post_restore_handle.to_py(py)?,
            self.restore_status.to_py(py)?,
        );
        Ok(types_class(py, "FederateRestoreStatus")?.call1(arguments)?.unbind())
    }
}

/// Implements the conversions of enumerations of the Rust client to and from the `enum.Enum` classes of
/// the same names in `microrti._enums`, by their numbers in `datatypes.proto` (`to_i32`, `TryFrom<i32>`),
/// and `round_trip`, the test support that converts a member of any of them to the Rust client and back.
/// Used by the generated `generated_enums.rs`.
macro_rules! python_enum {
    ($($name:ident,)+) => {
        $(
            impl $crate::convert::FromPy for microrti_client::$name {
                fn from_py(
                    value: &pyo3::Bound<'_, pyo3::PyAny>,
                    _: &$crate::convert::Cx,
                ) -> pyo3::PyResult<Self> {
                    use pyo3::types::PyAnyMethods;
                    let class =
                        $crate::convert::python_class(value.py(), "microrti._enums", stringify!($name))?;
                    if !value.is_instance(&class)? {
                        return Err($crate::convert::type_error(stringify!($name), value));
                    }
                    let number = value.getattr("value")?.extract::<i32>()?;
                    microrti_client::$name::try_from(number)
                        .map_err(|_| $crate::convert::type_error(stringify!($name), value))
                }
            }

            impl $crate::convert::ToPy for microrti_client::$name {
                fn to_py(self, py: pyo3::Python<'_>) -> pyo3::PyResult<pyo3::Py<pyo3::PyAny>> {
                    use pyo3::types::PyAnyMethods;
                    let class = $crate::convert::python_class(py, "microrti._enums", stringify!($name))?;
                    Ok(class.call1((self.to_i32(),))?.unbind())
                }
            }
        )+

        /// Converts a member of an enumeration of `microrti._enums` to the Rust client and back.
        pub fn round_trip(value: &pyo3::Bound<'_, pyo3::PyAny>) -> pyo3::PyResult<pyo3::Py<pyo3::PyAny>> {
            use pyo3::types::{PyAnyMethods, PyTypeMethods};
            use $crate::convert::{FromPy, ToPy};
            let cx = $crate::convert::Cx::default();
            let name = value.get_type().name()?.to_string();
            match name.as_str() {
                $(stringify!($name) => microrti_client::$name::from_py(value, &cx)?.to_py(value.py()),)+
                _ => Err($crate::convert::type_error("an enumeration of microrti", value)),
            }
        }
    };
}
pub(crate) use python_enum;
