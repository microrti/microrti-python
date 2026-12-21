//! The embedded RTI: an RTI inside the federate's process, for scripts and tests that need no server, and
//! the settings of the FOM modules its federates name by URL.

use std::path::PathBuf;
use std::time::Duration;

use microrti_client::embedded::{self, RtiConfig};
use pyo3::prelude::*;

use crate::ambassador::RtiAmbassador;
use crate::convert::{Cx, FromPy};

/// Which FOM modules and MIMs named by URL (`FomModule.url`) an `EmbeddedRti` reads.
///
/// * `FomUrlPolicy.unrestricted()`, the default: every `file:` URL that names an absolute path the
///   process can read, and every `http:` and `https:` URL. A federate of the RTI then has it read any file
///   the process may read and any address its host may reach.
/// * `FomUrlPolicy.refused()`: none; every URL raises `CouldNotOpenFOM` (`CouldNotOpenMIM` for a MIM).
/// * `FomUrlPolicy.directory(path)`: only the regular files inside one directory, named by `file:` URLs;
///   a relative `file:` URL (`file:Fleet.xml`) is relative to the directory, and `http:` and `https:`
///   URLs are refused. Nothing outside the directory is read, also through `..` or a symbolic link.
///
/// Modules sent by content (`FomModule.file`, `FomModule.content`, `FomModule.compressed`) are not
/// concerned.
#[pyclass(frozen, eq, module = "microrti")]
#[derive(PartialEq)]
pub struct FomUrlPolicy(embedded::FomUrlPolicy);

#[pymethods]
impl FomUrlPolicy {
    /// Every `file:`, `http:` and `https:` URL is read: the default.
    #[staticmethod]
    fn unrestricted() -> Self {
        Self(embedded::FomUrlPolicy::unrestricted())
    }

    /// No URL is read.
    #[staticmethod]
    fn refused() -> Self {
        Self(embedded::FomUrlPolicy::refused())
    }

    /// Only the regular files inside `directory`, named by `file:` URLs, are read.
    ///
    /// The directory is resolved now, a relative one against the working directory. Raises `OSError`
    /// (`FileNotFoundError`, `NotADirectoryError`...) when it does not exist, cannot be resolved or is
    /// not a directory.
    #[staticmethod]
    fn directory(directory: PathBuf) -> PyResult<Self> {
        Ok(Self(embedded::FomUrlPolicy::directory(directory)?))
    }

    /// True for `FomUrlPolicy.unrestricted()`.
    fn is_unrestricted(&self) -> bool {
        self.0.is_unrestricted()
    }

    /// True for `FomUrlPolicy.refused()`.
    fn is_refused(&self) -> bool {
        self.0.is_refused()
    }

    /// The directory of `FomUrlPolicy.directory`, every symbolic link resolved, as `Path.resolve()`
    /// writes it (on Windows without the prefix `\\?\` when the path means the same without it); `None`
    /// for the other policies.
    fn directory_path(&self) -> Option<PathBuf> {
        self.0.directory_path().map(PathBuf::from)
    }

    fn __repr__(&self) -> String {
        match self.0.directory_path() {
            Some(directory) => format!("FomUrlPolicy.directory({:?})", directory.display().to_string()),
            None if self.0.is_refused() => "FomUrlPolicy.refused()".to_owned(),
            None => "FomUrlPolicy.unrestricted()".to_owned(),
        }
    }

    /// `unrestricted`, `refused` or `directory <path>`, as the RTI writes it in a log.
    fn __str__(&self) -> String {
        self.0.to_string()
    }
}

/// How an `EmbeddedRti` reads the FOM modules and MIMs that federates name by URL: its `FomUrlPolicy` and
/// one time limit for all the modules of a service invocation.
///
/// `FomUrlReader()` has the policy `FomUrlPolicy.unrestricted()` and the time limit `DEFAULT_TIMEOUT`;
/// `FomUrlReader(policy)` another policy. The methods `with_policy` and `with_timeout` give a new reader
/// that shares the reading threads of this one. A module read by URL is at most 8 MiB, and one service
/// invocation reads at most 64 URLs and 16 MiB; `http:` and `https:` URLs are downloaded directly,
/// without the proxy settings of the environment, and an `https:` server is verified against the trust
/// store of the system.
#[pyclass(frozen, module = "microrti")]
pub struct FomUrlReader(embedded::FomUrlReader);

#[pymethods]
impl FomUrlReader {
    /// The time limit of a reader by default, in seconds.
    #[classattr]
    const DEFAULT_TIMEOUT: f64 = embedded::FomUrlReader::DEFAULT_TIMEOUT.as_secs_f64();

    /// The longest time limit a reader accepts, in seconds.
    #[classattr]
    const MAX_TIMEOUT: f64 = embedded::FomUrlReader::MAX_TIMEOUT.as_secs_f64();

    #[new]
    #[pyo3(signature = (policy = None))]
    fn new(policy: Option<&FomUrlPolicy>) -> Self {
        Self(policy.map_or_else(embedded::FomUrlReader::default, |policy| {
            embedded::FomUrlReader::new(policy.0.clone())
        }))
    }

    /// The same reader with another policy.
    fn with_policy(&self, policy: &FomUrlPolicy) -> Self {
        Self(self.0.clone().with_policy(policy.0.clone()))
    }

    /// The same reader with another time limit, in seconds, for the modules named by URL of one service
    /// invocation, all of them together: the wait for a reading thread, the files, the connections and
    /// the downloads. A limit under a millisecond is taken as one millisecond, one beyond `MAX_TIMEOUT`
    /// as that.
    fn with_timeout(&self, timeout: &Bound<'_, PyAny>) -> PyResult<Self> {
        let timeout = Duration::from_py(timeout, &Cx::default())?;
        Ok(Self(self.0.clone().with_timeout(timeout)))
    }

    /// The policy of the reader.
    fn policy(&self) -> FomUrlPolicy {
        FomUrlPolicy(self.0.policy().clone())
    }

    /// The time limit of the reader, in seconds.
    fn timeout(&self) -> f64 {
        self.0.timeout().as_secs_f64()
    }

    fn __repr__(&self) -> String {
        format!("FomUrlReader({}).with_timeout({:?})", self.policy().__repr__(), self.timeout())
    }
}

/// An RTI in this process, shared by any number of RTI ambassadors.
///
/// No network is involved: a service invocation is a function call. The federates of one process share
/// federation executions through it exactly as they would through a server. The RTI ends when the last
/// reference to it and to its ambassadors is gone.
///
/// `password` makes the RTI require the credentials `Credentials.plain_text_password(password)` at
/// Connect (12.6). `tick_period` is the period, in seconds, of the wall-clock driven work of the RTI.
///
/// The FOM modules and MIMs that federates name by URL (`FomModule.url`) are read as the `microrti`
/// server reads them: by default every `file:`, `http:` and `https:` URL; `set_fom_url_policy` restricts
/// it to none or to the files of one directory.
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
    /// with an RTI address such as `embedded:` when `scheme` is `embedded`. The scheme is case
    /// insensitive, and its registration replaces the one it had. The registration keeps the RTI alive
    /// until `unregister` removes it.
    fn register(&self, py: Python<'_>, scheme: &str) {
        // The registration it replaces is released here, possibly the last reference to another RTI.
        py.detach(|| self.0.register(scheme));
    }

    /// Removes the process-wide registration of an address scheme if `register` made it for this RTI;
    /// returns whether it did. A scheme registered since for another RTI stays as it is.
    ///
    /// An RTI address of that scheme no longer reaches this RTI, and the registration no longer keeps
    /// it alive: once nothing else refers to it, the RTI ends, and an ambassador still connected through
    /// the scheme keeps its connection without the wall-clock driven work of the RTI.
    fn unregister(&self, py: Python<'_>, scheme: &str) -> bool {
        py.detach(|| self.0.unregister(scheme))
    }

    /// The process-wide address schemes that `register` made lead to this RTI and that no other RTI took
    /// since, in lower case and sorted.
    fn registered_schemes(&self, py: Python<'_>) -> Vec<String> {
        py.detach(|| self.0.registered_schemes())
    }

    /// Sets which FOM modules and MIMs that federates name by URL the RTI reads, keeping the time limit
    /// of its reader. Applies to the service invocations that begin afterwards.
    fn set_fom_url_policy(&self, py: Python<'_>, policy: &FomUrlPolicy) {
        let policy = policy.0.clone();
        py.detach(|| self.0.set_fom_url_policy(policy));
    }

    /// Replaces the reader of the FOM modules and MIMs that federates name by URL: its policy and its
    /// time limit. Applies to the service invocations that begin afterwards.
    fn set_fom_url_reader(&self, py: Python<'_>, reader: &FomUrlReader) {
        let reader = reader.0.clone();
        py.detach(|| self.0.set_fom_url_reader(reader));
    }

    /// The reader of the FOM modules and MIMs that federates name by URL.
    fn fom_url_reader(&self, py: Python<'_>) -> FomUrlReader {
        FomUrlReader(py.detach(|| self.0.fom_url_reader()))
    }

    fn __repr__(&self) -> &'static str {
        "EmbeddedRti()"
    }
}

/// Adds the classes to the module.
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<EmbeddedRti>()?;
    module.add_class::<FomUrlPolicy>()?;
    module.add_class::<FomUrlReader>()
}
