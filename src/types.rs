//! The argument classes written in Rust: FOM module designators, the RTI configuration and credentials.

use std::path::PathBuf;

use microrti_client as client;
use pyo3::basic::CompareOp;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyString};

use crate::convert::{Cx, FromPy, bytes_like, type_error};

/// Designator of a FOM module or MIM for Create and Join Federation Execution (4.5, 4.11).
///
/// Build one with `FomModule.file`, `FomModule.content`, `FomModule.compressed` or `FomModule.url`.
/// Wherever a module is expected, a `str` or `os.PathLike` is taken as the path of a local file.
#[pyclass(frozen, module = "microrti")]
pub struct FomModule(pub client::FomModule);

#[pymethods]
impl FomModule {
    /// A module read from a local file when the service is invoked; its name and content are sent.
    #[staticmethod]
    fn file(path: PathBuf) -> Self {
        Self(client::FomModule::file(path))
    }

    /// A module given by file name and full content (`bytes`, or `str` encoded as UTF-8).
    #[staticmethod]
    fn content(name: String, content: &Bound<'_, PyAny>) -> PyResult<Self> {
        let content = match content.cast::<PyString>() {
            Ok(text) => text.to_str()?.as_bytes().to_vec(),
            Err(_) => bytes_like(content)?,
        };
        Ok(Self(client::FomModule::content(name, content)))
    }

    /// A module compressed as a ZIP archive.
    #[staticmethod]
    fn compressed(archive: &Bound<'_, PyAny>) -> PyResult<Self> {
        Ok(Self(client::FomModule::compressed(bytes_like(archive)?)))
    }

    /// A module the RTI reads from a URL, on its own host; the designator of the module is the URL as
    /// given.
    ///
    /// The `microrti` server and `EmbeddedRti` read `file:` URLs (a file of the host of the RTI,
    /// `file:///srv/fom/Fleet.xml`), and `http:` and `https:` URLs (downloaded by the RTI), unless their
    /// operator restricts it (`fom_urls = "none"` or `fom_url_directory` for the server,
    /// `EmbeddedRti.set_fom_url_policy`). A path without a scheme is not a URL and is refused with
    /// `CouldNotOpenFOM` (`CouldNotOpenMIM` for a MIM). Another RTI may read other URLs, or none.
    /// `FomModule.file` sends the content of a local file instead, which every RTI accepts.
    #[staticmethod]
    fn url(url: String) -> Self {
        Self(client::FomModule::url(url))
    }

    fn __repr__(&self) -> String {
        match &self.0 {
            client::FomModule::File(path) => format!("FomModule.file({:?})", path.display().to_string()),
            client::FomModule::Content { name, content } => {
                format!("FomModule.content({name:?}, <{} bytes>)", content.len())
            }
            client::FomModule::Compressed(archive) => {
                format!("FomModule.compressed(<{} bytes>)", archive.len())
            }
            client::FomModule::Url(url) => format!("FomModule.url({url:?})"),
        }
    }

    fn __richcmp__(&self, other: &Bound<'_, PyAny>, op: CompareOp) -> Py<PyAny> {
        let py = other.py();
        match (other.cast::<Self>(), op) {
            (Ok(other), CompareOp::Eq) => (self.0 == other.get().0)
                .into_pyobject(py)
                .map_or_else(|_| py.NotImplemented(), |flag| flag.to_owned().into_any().unbind()),
            (Ok(other), CompareOp::Ne) => (self.0 != other.get().0)
                .into_pyobject(py)
                .map_or_else(|_| py.NotImplemented(), |flag| flag.to_owned().into_any().unbind()),
            _ => py.NotImplemented(),
        }
    }
}

impl FromPy for client::FomModule {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        if let Ok(module) = value.cast::<FomModule>() {
            return Ok(module.get().0.clone());
        }
        if value.is_instance_of::<PyBytes>() {
            return Err(type_error("FomModule or a path", value));
        }
        match value.extract::<PathBuf>() {
            Ok(path) => Ok(client::FomModule::file(path)),
            Err(_) => Err(type_error("FomModule or a path", value)),
        }
    }
}

/// A list of modules; a single module is accepted as a list of one.
impl FromPy for Vec<client::FomModule> {
    fn from_py(value: &Bound<'_, PyAny>, cx: &Cx) -> PyResult<Self> {
        if let Ok(module) = client::FomModule::from_py(value, cx) {
            return Ok(vec![module]);
        }
        let expected = "a list of FomModule or paths";
        let modules = value.try_iter().map_err(|_| type_error(expected, value))?;
        modules.map(|module| client::FomModule::from_py(&module?, cx)).collect()
    }
}

/// The optional arguments of Connect that select and tune the RTI (4.2).
///
/// Wherever a configuration is expected, a `str` is taken as the RTI address.
#[pyclass(frozen, module = "microrti")]
pub struct RtiConfiguration(pub client::RtiConfiguration);

#[pymethods]
impl RtiConfiguration {
    #[new]
    #[pyo3(signature = (rti_address = "", *, configuration_name = "", additional_settings = ""))]
    fn new(rti_address: &str, configuration_name: &str, additional_settings: &str) -> Self {
        Self(
            client::RtiConfiguration::new()
                .with_rti_address(rti_address)
                .with_configuration_name(configuration_name)
                .with_additional_settings(additional_settings),
        )
    }

    /// Address of the RTI, empty for the default. Its scheme selects the transport.
    #[getter]
    fn rti_address(&self) -> &str {
        self.0.rti_address()
    }

    /// Name of a configuration known to the RTI, empty for the default.
    #[getter]
    fn configuration_name(&self) -> &str {
        self.0.configuration_name()
    }

    /// Implementation specific settings, one `KEY=VALUE` per line.
    #[getter]
    fn additional_settings(&self) -> &str {
        self.0.additional_settings()
    }

    fn __repr__(&self) -> String {
        format!(
            "RtiConfiguration({:?}, configuration_name={:?}, additional_settings={:?})",
            self.0.rti_address(),
            self.0.configuration_name(),
            self.0.additional_settings()
        )
    }
}

impl FromPy for client::RtiConfiguration {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        if let Ok(configuration) = value.cast::<RtiConfiguration>() {
            Ok(configuration.get().0.clone())
        } else if let Ok(address) = value.cast::<PyString>() {
            Ok(client::RtiConfiguration::new().with_rti_address(address.to_str()?))
        } else {
            Err(type_error("RtiConfiguration or an RTI address", value))
        }
    }
}

/// Credentials presented to the authorization service of the RTI by Connect (12.5).
#[pyclass(frozen, module = "microrti")]
pub struct Credentials(pub client::Credentials);

#[pymethods]
impl Credentials {
    #[new]
    fn new(credentials_type: String, data: &Bound<'_, PyAny>) -> PyResult<Self> {
        Ok(Self(client::Credentials::new(credentials_type, bytes_like(data)?)))
    }

    /// The predefined `HLAnoCredentials`.
    #[staticmethod]
    fn no_credentials() -> Self {
        Self(client::Credentials::no_credentials())
    }

    /// The predefined `HLAplainTextPassword` (12.6).
    #[staticmethod]
    fn plain_text_password(password: &str) -> Self {
        Self(client::Credentials::plain_text_password(password))
    }

    /// Name of the credentials type.
    #[getter]
    fn credentials_type(&self) -> &str {
        self.0.credentials_type()
    }

    /// The credentials data.
    #[getter]
    fn data<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, self.0.data())
    }

    /// The data may be a secret: only its length is shown.
    fn __repr__(&self) -> String {
        format!("Credentials({:?}, <{} bytes>)", self.0.credentials_type(), self.0.data().len())
    }
}

impl FromPy for client::Credentials {
    fn from_py(value: &Bound<'_, PyAny>, _: &Cx) -> PyResult<Self> {
        match value.cast::<Credentials>() {
            Ok(credentials) => Ok(credentials.get().0.clone()),
            Err(_) => Err(type_error("Credentials", value)),
        }
    }
}

/// Encodes text as an `HLAunicodeString`.
#[pyfunction]
pub fn encode_hla_unicode_string<'py>(py: Python<'py>, text: &str) -> Bound<'py, PyBytes> {
    PyBytes::new(py, &client::encode_hla_unicode_string(text))
}

/// Decodes an `HLAunicodeString`. Raises `CouldNotDecode` on malformed input.
#[pyfunction]
pub fn decode_hla_unicode_string(py: Python<'_>, encoded: &Bound<'_, PyAny>) -> PyResult<String> {
    client::decode_hla_unicode_string(&bytes_like(encoded)?)
        .map_err(|error| crate::errors::rti_err(py, error))
}

/// Adds the classes and functions of this file to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<FomModule>()?;
    module.add_class::<RtiConfiguration>()?;
    module.add_class::<Credentials>()?;
    module.add_function(wrap_pyfunction!(encode_hla_unicode_string, module)?)?;
    module.add_function(wrap_pyfunction!(decode_hla_unicode_string, module)?)?;
    Ok(())
}
