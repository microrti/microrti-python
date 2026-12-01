//! HLA data encoding for Python: the FOM-driven codec of `microrti-encoding`, which encodes and decodes
//! a value of any data type of a FOM by the name of the data type.
//!
//! The values are plain Python objects, see `python/microrti/encoding.py` for the mapping.

use microrti_client as client;
use microrti_client::RtiError;
use microrti_encoding::fom::{CodecError, Enumerator, FomCodec as Codec, Value, VariantValue};
use microrti_fom::{Fdd, parse_mim, parse_module};
use pyo3::exceptions::{PyKeyError, PyOSError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};

use crate::convert::{Cx, FromPy, bytes_like, python_class, type_error};
use crate::errors::rti_err;
use crate::handles::handle_bytes;
use crate::time::time_bytes;

const MODULE: &str = "microrti.encoding";

/// Values may nest as deep as data types may (64 levels), with some room for the wrappers.
const MAX_DEPTH: usize = 80;

fn codec_err(py: Python<'_>, error: CodecError) -> PyErr {
    match error {
        CodecError::UnknownDataType { name } => PyKeyError::new_err(name),
        error => rti_err(py, RtiError::from(error)),
    }
}

/// Name and content of a module given as a `FomModule` or a path.
fn read_module(value: &Bound<'_, PyAny>) -> PyResult<(String, Vec<u8>)> {
    match client::FomModule::from_py(value, &Cx::default())? {
        client::FomModule::File(path) => {
            let content = std::fs::read(&path)
                .map_err(|error| PyOSError::new_err(format!("{}: {error}", path.display())))?;
            let name = path
                .file_name()
                .map_or_else(|| path.display().to_string(), |name| name.to_string_lossy().into_owned());
            Ok((name, content))
        }
        client::FomModule::Content { name, content } => Ok((name, content.to_vec())),
        client::FomModule::Compressed(_) | client::FomModule::Url(_) => Err(PyValueError::new_err(
            "a FomCodec needs the content of its modules: a file or FomModule.content",
        )),
    }
}

fn integer(value: &Bound<'_, PyAny>) -> PyResult<i128> {
    value.extract::<i128>().map_err(|_| PyValueError::new_err("the integer does not fit any data type"))
}

fn enumerator_from_py(value: &Bound<'_, PyAny>) -> PyResult<Enumerator> {
    let name = value.getattr("name")?;
    let number = value.getattr("value")?;
    Ok(Enumerator {
        name: if name.is_none() { None } else { Some(String::from_py(&name, &Cx::default())?) },
        value: if number.is_none() { None } else { Some(integer(&number)?) },
    })
}

/// Builds the value tree of the codec from a Python object.
fn value_from_py(value: &Bound<'_, PyAny>, depth: usize) -> PyResult<Value> {
    if depth > MAX_DEPTH {
        return Err(PyValueError::new_err("the value nests too deep"));
    }
    let py = value.py();
    if let Ok(flag) = value.cast::<PyBool>() {
        return Ok(Value::Bool(flag.is_true()));
    }
    if value.is_instance_of::<PyInt>() {
        return Ok(Value::Integer(integer(value)?));
    }
    if value.is_instance_of::<PyFloat>() {
        return Ok(Value::Float(value.extract::<f64>()?));
    }
    if let Ok(text) = value.cast::<PyString>() {
        return Ok(Value::String(text.to_str()?.to_owned()));
    }
    if let Ok(octets) = bytes_like(value) {
        return Ok(Value::Bytes(octets));
    }
    if let Some(octets) = handle_bytes(value) {
        return Ok(Value::Handle(octets));
    }
    if let Some(octets) = time_bytes(value) {
        return Ok(Value::Bytes(octets.to_vec()));
    }
    if value.is_instance(&python_class(py, MODULE, "Enumerator")?)? {
        return Ok(Value::Enum(Box::new(enumerator_from_py(value)?)));
    }
    if value.is_instance(&python_class(py, MODULE, "Variant")?)? {
        let alternative = value.getattr("alternative")?;
        let content = value.getattr("value")?;
        let discriminant = value.getattr("discriminant")?;
        let discriminant = match value_from_py(&discriminant, depth + 1)? {
            Value::Enum(enumerator) => *enumerator,
            Value::String(name) => Enumerator::named(name),
            Value::Integer(number) => Enumerator::numbered(number),
            _ => return Err(type_error("an Enumerator, a name or a number as discriminant", &discriminant)),
        };
        return Ok(Value::Variant(Box::new(VariantValue {
            discriminant,
            alternative: if alternative.is_none() {
                None
            } else {
                Some(String::from_py(&alternative, &Cx::default())?)
            },
            value: if content.is_none() { None } else { Some(value_from_py(&content, depth + 1)?) },
        })));
    }
    if value.is_instance(&python_class(py, "enum", "Enum")?)? {
        return Ok(Value::enumerator(String::from_py(&value.getattr("name")?, &Cx::default())?));
    }
    if let Ok(record) = value.cast::<PyDict>() {
        let mut fields = Vec::with_capacity(record.len());
        for (name, field) in record.iter() {
            fields.push((String::from_py(&name, &Cx::default())?, value_from_py(&field, depth + 1)?));
        }
        return Ok(Value::Record(fields));
    }
    if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
        let mut items = Vec::new();
        for item in value.try_iter()? {
            items.push(value_from_py(&item?, depth + 1)?);
        }
        return Ok(Value::Array(items));
    }
    Err(PyTypeError::new_err(format!(
        "a value of type {} cannot be encoded",
        value.get_type().qualname().map_or_else(|_| "?".to_owned(), |name| name.to_string())
    )))
}

fn enumerator_to_py(py: Python<'_>, enumerator: Enumerator) -> PyResult<Py<PyAny>> {
    Ok(python_class(py, MODULE, "Enumerator")?.call1((enumerator.name, enumerator.value))?.unbind())
}

/// Builds the Python object of a decoded value.
fn value_to_py(py: Python<'_>, value: Value) -> PyResult<Py<PyAny>> {
    Ok(match value {
        Value::Bool(flag) => PyBool::new(py, flag).to_owned().into_any().unbind(),
        Value::Integer(number) => number.into_pyobject(py)?.into_any().unbind(),
        Value::Float(number) => PyFloat::new(py, number).into_any().unbind(),
        Value::Octet(octet) => octet.into_pyobject(py)?.into_any().unbind(),
        Value::Char(character) => PyString::new(py, character.encode_utf8(&mut [0; 4])).into_any().unbind(),
        Value::String(text) => PyString::new(py, &text).into_any().unbind(),
        Value::Bytes(octets) | Value::Handle(octets) | Value::Raw(octets) => {
            PyBytes::new(py, &octets).into_any().unbind()
        }
        Value::Enum(enumerator) => enumerator_to_py(py, *enumerator)?,
        Value::Array(items) => {
            let list = PyList::empty(py);
            for item in items {
                list.append(value_to_py(py, item)?)?;
            }
            list.into_any().unbind()
        }
        Value::Record(fields) => {
            let record = PyDict::new(py);
            for (name, field) in fields {
                record.set_item(name, value_to_py(py, field)?)?;
            }
            record.into_any().unbind()
        }
        Value::Variant(variant) => {
            let variant = *variant;
            let content = match variant.value {
                Some(content) => value_to_py(py, content)?,
                None => py.None(),
            };
            let arguments = (enumerator_to_py(py, variant.discriminant)?, content, variant.alternative);
            python_class(py, MODULE, "Variant")?.call1(arguments)?.unbind()
        }
    })
}

/// Encodes and decodes values of the data types of a FOM, by the name of the data type.
///
/// `FomCodec()` knows the data types of the HLA standard MIM: the basic representations
/// (`HLAinteger32BE`, `HLAfloat64LE`...), `HLAunicodeString`, `HLAASCIIstring`, `HLAopaqueData`,
/// `HLAboolean` and the data types of the Management Object Model. `FomCodec([module, ...])` adds the
/// data types of FOM modules, each a path or a `FomModule`; `mim` replaces the standard MIM.
///
/// See the module `microrti.encoding` for how data types map to Python values.
#[pyclass(frozen, module = "microrti.encoding")]
pub struct FomCodec {
    codec: Codec,
    fdd: Fdd,
}

#[pymethods]
impl FomCodec {
    #[new]
    #[pyo3(signature = (modules = None, *, mim = None))]
    fn new(
        py: Python<'_>,
        modules: Option<&Bound<'_, PyAny>>,
        mim: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Self> {
        let fom_err = |error: microrti_fom::FomError| rti_err(py, RtiError::from(error));
        let mut fdd = match mim {
            Some(mim) => {
                let (name, content) = read_module(mim)?;
                Fdd::with_mim(parse_mim(&name, &content).map_err(fom_err)?).map_err(fom_err)?
            }
            None => Fdd::with_standard_mim(),
        };
        let mut parsed = Vec::new();
        if let Some(modules) = modules {
            if modules.is_instance_of::<PyString>() || modules.is_instance_of::<crate::types::FomModule>() {
                let (name, content) = read_module(modules)?;
                parsed.push(parse_module(&name, &content).map_err(fom_err)?);
            } else {
                for module in
                    modules.try_iter().map_err(|_| type_error("a list of FomModule or paths", modules))?
                {
                    let (name, content) = read_module(&module?)?;
                    parsed.push(parse_module(&name, &content).map_err(fom_err)?);
                }
            }
        }
        if !parsed.is_empty() {
            fdd.merge(&parsed).map_err(fom_err)?;
        }
        let codec = Codec::new(&fdd).map_err(|error| codec_err(py, error))?;
        Ok(FomCodec { codec, fdd })
    }

    /// Encodes `value` as the data type called `data_type`.
    ///
    /// Raises `KeyError` for an unknown data type and `CouldNotEncode` for a value that does not fit.
    fn encode<'py>(
        &self,
        py: Python<'py>,
        data_type: &str,
        value: &Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let value = value_from_py(value, 0)?;
        let encoded = self.codec.encode(data_type, &value).map_err(|error| codec_err(py, error))?;
        Ok(PyBytes::new(py, &encoded))
    }

    /// Decodes `data`, which must hold exactly one value of the data type called `data_type`.
    ///
    /// Raises `KeyError` for an unknown data type and `CouldNotDecode` for malformed data.
    fn decode(&self, py: Python<'_>, data_type: &str, data: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let data = bytes_like(data)?;
        let value = self.codec.decode(data_type, &data).map_err(|error| codec_err(py, error))?;
        value_to_py(py, value)
    }

    /// Decodes one value from the start of `data`; returns it with the number of bytes it used.
    fn decode_prefix(
        &self,
        py: Python<'_>,
        data_type: &str,
        data: &Bound<'_, PyAny>,
    ) -> PyResult<(Py<PyAny>, usize)> {
        let data = bytes_like(data)?;
        let (value, used) =
            self.codec.decode_prefix(data_type, &data).map_err(|error| codec_err(py, error))?;
        Ok((value_to_py(py, value)?, used))
    }

    /// Names of all data types, in alphabetical order.
    fn data_type_names(&self) -> Vec<String> {
        self.codec.data_type_names().map(str::to_owned).collect()
    }

    /// True if the FOM has a data type of this name.
    fn has_data_type(&self, data_type: &str) -> bool {
        self.codec.has_data_type(data_type)
    }

    /// Name of the data type of an attribute, given the name of its object class (qualified or not) and
    /// its own name; `None` when the class, the attribute or its data type is not defined.
    fn attribute_data_type(&self, object_class: &str, attribute: &str) -> Option<String> {
        let class = self.fdd.object_class_by_name(object_class)?;
        let attribute = self.fdd.attribute_by_name(class, attribute)?;
        self.codec.attribute_data_type(attribute).map(str::to_owned)
    }

    /// Name of the data type of a parameter, given the name of its interaction class (qualified or not)
    /// and its own name; `None` when the class, the parameter or its data type is not defined.
    fn parameter_data_type(&self, interaction_class: &str, parameter: &str) -> Option<String> {
        let class = self.fdd.interaction_class_by_name(interaction_class)?;
        let parameter = self.fdd.parameter_by_name(class, parameter)?;
        self.codec.parameter_data_type(parameter).map(str::to_owned)
    }

    fn __repr__(&self) -> String {
        format!("FomCodec(<{} data types>)", self.codec.data_type_names().count())
    }
}

/// Adds the class to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<FomCodec>()
}
