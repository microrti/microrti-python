//! The standardized logical time classes (12.4): `HLAinteger64Time`, `HLAfloat64Time` and their intervals.
//!
//! In a service argument a plain `int` or `float` is accepted as well and is converted to the
//! representation of the joined federation execution. The logical times of any other implementation are
//! `bytes`, see `raw.rs`.

use microrti_client::{ExceptionKind, LogicalTime, LogicalTimeInterval, TimeKind};
use pyo3::basic::CompareOp;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyFloat, PyInt};

use crate::convert::{Cx, FromPy, ToPy, bytes_like, type_error};
use crate::errors::{raise, rti_err};

fn integer(value: &Bound<'_, PyAny>) -> PyResult<i64> {
    if value.is_instance_of::<PyBool>() || !value.is_instance_of::<PyInt>() {
        return Err(type_error("int", value));
    }
    value.extract::<i64>().map_err(|_| PyValueError::new_err("the value does not fit in 64 bits"))
}

fn float(value: &Bound<'_, PyAny>) -> PyResult<f64> {
    if value.is_instance_of::<PyBool>()
        || !(value.is_instance_of::<PyFloat>() || value.is_instance_of::<PyInt>())
    {
        return Err(type_error("float", value));
    }
    let number = value.extract::<f64>()?;
    if number.is_nan() { Err(PyValueError::new_err("a logical time cannot be NaN")) } else { Ok(number) }
}

macro_rules! time_class {
    (
        $(#[$doc:meta])*
        $class:ident, $python:literal, $native:ty, $read:ident, $wrap:ident :: $variant:ident
    ) => {
        $(#[$doc])*
        #[pyclass(frozen, module = "microrti", name = $python)]
        pub struct $class(pub $wrap);

        impl $class {
            fn native(&self) -> $native {
                match self.0 {
                    $wrap::$variant(value) => value,
                    _ => <$native>::default(),
                }
            }
        }

        #[pymethods]
        impl $class {
            #[new]
            #[pyo3(signature = (value = None))]
            fn new(value: Option<&Bound<'_, PyAny>>) -> PyResult<Self> {
                Ok(Self($wrap::$variant(match value {
                    Some(value) => $read(value)?,
                    None => <$native>::default(),
                })))
            }

            /// The value as a number.
            #[getter]
            fn value(&self) -> $native {
                self.native()
            }

            /// The 8-byte big-endian encoded form.
            fn encode<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
                PyBytes::new(py, &self.0.encode())
            }

            fn __float__(&self) -> f64 {
                self.0.as_f64()
            }

            fn __hash__(&self) -> u64 {
                use std::hash::{Hash, Hasher};
                let mut hasher = std::collections::hash_map::DefaultHasher::new();
                $python.hash(&mut hasher);
                // -0.0 equals 0.0, so both must hash alike.
                let value = self.native();
                (if value == <$native>::default() { <$native>::default() } else { value })
                    .to_be_bytes()
                    .hash(&mut hasher);
                hasher.finish()
            }

            fn __richcmp__(&self, other: &Bound<'_, PyAny>, op: CompareOp) -> Py<PyAny> {
                let py = other.py();
                match other.cast::<Self>() {
                    Ok(other) => {
                        PyBool::new(py, op.matches(self.0.cmp(&other.get().0))).to_owned().into_any().unbind()
                    }
                    Err(_) => py.NotImplemented(),
                }
            }

            fn __repr__(&self) -> String {
                format!(concat!($python, "({:?})"), self.native())
            }

            fn __str__(&self) -> String {
                self.0.to_string()
            }

            fn __getnewargs__(&self) -> ($native,) {
                (self.native(),)
            }
        }
    };
}

macro_rules! time_methods {
    ($time:ident, $interval:ident, $kind:expr) => {
        #[pymethods]
        impl $time {
            /// Decodes the 8-byte big-endian encoded form.
            #[staticmethod]
            fn decode(py: Python<'_>, encoded: &Bound<'_, PyAny>) -> PyResult<Self> {
                $kind.decode_time(&bytes_like(encoded)?).map(Self).map_err(|error| rti_err(py, error))
            }

            /// The initial time of this representation.
            #[staticmethod]
            fn initial() -> Self {
                Self($kind.initial())
            }

            /// The final time of this representation.
            #[staticmethod]
            #[pyo3(name = "final")]
            fn final_time() -> Self {
                Self($kind.final_time())
            }

            /// True for the initial time.
            fn is_initial(&self) -> bool {
                self.0.is_initial()
            }

            /// True for the final time.
            fn is_final(&self) -> bool {
                self.0.is_final()
            }

            /// The distance to another time of the same representation, as an interval.
            fn distance(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> PyResult<$interval> {
                let other = other.cast::<Self>().map_err(|_| type_error(stringify!($time), other))?;
                self.0.distance(other.get().0).map($interval).map_err(|error| rti_err(py, error))
            }

            /// `time + interval`. Raises `IllegalTimeArithmetic` on overflow.
            fn __add__(&self, py: Python<'_>, interval: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
                match interval.cast::<$interval>() {
                    Ok(interval) => self
                        .0
                        .checked_add(interval.get().0)
                        .map_err(|error| rti_err(py, error))
                        .and_then(|time| Ok(Py::new(py, Self(time))?.into_any())),
                    Err(_) => Ok(py.NotImplemented()),
                }
            }

            /// `time - interval`. Raises `IllegalTimeArithmetic` on overflow.
            fn __sub__(&self, py: Python<'_>, interval: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
                match interval.cast::<$interval>() {
                    Ok(interval) => self
                        .0
                        .checked_sub(interval.get().0)
                        .map_err(|error| rti_err(py, error))
                        .and_then(|time| Ok(Py::new(py, Self(time))?.into_any())),
                    Err(_) => Ok(py.NotImplemented()),
                }
            }
        }

        #[pymethods]
        impl $interval {
            /// Decodes the 8-byte big-endian encoded form.
            #[staticmethod]
            fn decode(py: Python<'_>, encoded: &Bound<'_, PyAny>) -> PyResult<Self> {
                $kind.decode_interval(&bytes_like(encoded)?).map(Self).map_err(|error| rti_err(py, error))
            }

            /// The zero interval.
            #[staticmethod]
            fn zero() -> Self {
                Self($kind.zero())
            }

            /// The epsilon interval: the smallest positive interval of this representation.
            #[staticmethod]
            fn epsilon() -> Self {
                Self($kind.epsilon())
            }

            /// True for the zero interval.
            fn is_zero(&self) -> bool {
                self.0.is_zero()
            }

            /// True for the epsilon interval.
            fn is_epsilon(&self) -> bool {
                self.0.is_epsilon()
            }

            /// `interval + interval`. Raises `IllegalTimeArithmetic` on overflow.
            fn __add__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
                match other.cast::<Self>() {
                    Ok(other) => self
                        .0
                        .checked_add(other.get().0)
                        .map_err(|error| rti_err(py, error))
                        .and_then(|interval| Ok(Py::new(py, Self(interval))?.into_any())),
                    Err(_) => Ok(py.NotImplemented()),
                }
            }

            /// `interval - interval`. Raises `IllegalTimeArithmetic` on overflow.
            fn __sub__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
                match other.cast::<Self>() {
                    Ok(other) => self
                        .0
                        .checked_sub(other.get().0)
                        .map_err(|error| rti_err(py, error))
                        .and_then(|interval| Ok(Py::new(py, Self(interval))?.into_any())),
                    Err(_) => Ok(py.NotImplemented()),
                }
            }
        }
    };
}

time_class! {
    /// A logical time of the representation `HLAinteger64Time`: a 64-bit signed integer.
    Integer64Time, "HLAinteger64Time", i64, integer, LogicalTime::Integer64
}
time_class! {
    /// A logical time of the representation `HLAfloat64Time`: a double that is not NaN.
    Float64Time, "HLAfloat64Time", f64, float, LogicalTime::Float64
}
time_class! {
    /// A logical time interval of the representation `HLAinteger64Time`.
    Integer64Interval, "HLAinteger64Interval", i64, integer, LogicalTimeInterval::Integer64
}
time_class! {
    /// A logical time interval of the representation `HLAfloat64Time`.
    Float64Interval, "HLAfloat64Interval", f64, float, LogicalTimeInterval::Float64
}
time_methods!(Integer64Time, Integer64Interval, TimeKind::Integer64);
time_methods!(Float64Time, Float64Interval, TimeKind::Float64);

#[pymethods]
impl Integer64Time {
    fn __int__(&self) -> i64 {
        self.native()
    }
}

#[pymethods]
impl Integer64Interval {
    fn __int__(&self) -> i64 {
        self.native()
    }
}

/// A plain number, in the representation of the joined federation execution.
fn number<T>(
    value: &Bound<'_, PyAny>,
    cx: &Cx,
    expected: &str,
    integer64: impl Fn(i64) -> T,
    float64: impl Fn(f64) -> T,
) -> PyResult<T> {
    let py = value.py();
    if cx.foreign_time {
        let expected = "bytes, since the federation execution uses a logical time implementation of its own";
        return Err(type_error(expected, value));
    }
    if value.is_instance_of::<PyBool>()
        || !(value.is_instance_of::<PyInt>() || value.is_instance_of::<PyFloat>())
    {
        return Err(type_error(expected, value));
    }
    match cx.time {
        Some(TimeKind::Integer64) if value.is_instance_of::<PyInt>() => integer(value).map(integer64),
        Some(TimeKind::Integer64) => {
            Err(type_error("an int, since the federation execution uses HLAinteger64Time", value))
        }
        Some(TimeKind::Float64) => float(value).map(float64),
        None => Err(raise(
            py,
            ExceptionKind::FederateNotExecutionMember,
            "a plain number can only be used as a logical time while joined to a federation execution",
        )),
    }
}

impl FromPy for LogicalTime {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        if let Ok(time) = value.cast::<Integer64Time>() {
            Ok(time.get().0)
        } else if let Ok(time) = value.cast::<Float64Time>() {
            Ok(time.get().0)
        } else {
            let expected = "HLAinteger64Time, HLAfloat64Time or a number";
            number(value, cx, expected, LogicalTime::Integer64, LogicalTime::Float64)
        }
    }
}

impl FromPy for LogicalTimeInterval {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        if let Ok(interval) = value.cast::<Integer64Interval>() {
            Ok(interval.get().0)
        } else if let Ok(interval) = value.cast::<Float64Interval>() {
            Ok(interval.get().0)
        } else {
            let expected = "HLAinteger64Interval, HLAfloat64Interval or a number";
            number(value, cx, expected, LogicalTimeInterval::Integer64, LogicalTimeInterval::Float64)
        }
    }
}

impl ToPy for LogicalTime {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(match self {
            LogicalTime::Integer64(_) => Py::new(py, Integer64Time(self))?.into_any(),
            LogicalTime::Float64(_) => Py::new(py, Float64Time(self))?.into_any(),
        })
    }
}

impl ToPy for LogicalTimeInterval {
    fn to_py(self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(match self {
            LogicalTimeInterval::Integer64(_) => Py::new(py, Integer64Interval(self))?.into_any(),
            LogicalTimeInterval::Float64(_) => Py::new(py, Float64Interval(self))?.into_any(),
        })
    }
}

/// Adds the time classes to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Integer64Time>()?;
    module.add_class::<Float64Time>()?;
    module.add_class::<Integer64Interval>()?;
    module.add_class::<Float64Interval>()?;
    Ok(())
}

/// The 8-byte encoded form of `value` if it is one of the time classes.
pub fn time_bytes(value: &Bound<'_, PyAny>) -> Option<[u8; 8]> {
    if let Ok(time) = value.cast::<Integer64Time>() {
        Some(time.get().0.encode())
    } else if let Ok(time) = value.cast::<Float64Time>() {
        Some(time.get().0.encode())
    } else if let Ok(interval) = value.cast::<Integer64Interval>() {
        Some(interval.get().0.encode())
    } else if let Ok(interval) = value.cast::<Float64Interval>() {
        Some(interval.get().0.encode())
    } else {
        None
    }
}
