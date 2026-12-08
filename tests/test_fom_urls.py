"""FOM modules and MIMs named by URL on the embedded RTI (4.5, 4.11, 12.13.3.3 a)): `FomUrlPolicy` and
`FomUrlReader`. The standard leaves open which URLs an RTI reads; these tests follow the choices of MicroRTI.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import microrti
import pytest
from microrti import CallbackModel, EmbeddedRti, FomModule, FomUrlPolicy, FomUrlReader, ResignAction

from .conftest import FOM, WAIT


def classes_of(embedded: EmbeddedRti, module: FomModule) -> str:
    """Creates a federation execution from `module` alone, joins it naming the module again, and returns
    the name of its class `Vehicle`; an exception of Create or Join is raised as it is."""
    rti = embedded.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    try:
        rti.create_federation_execution("ByUrl", module)
        try:
            rti.join_federation_execution_with_modules("reader", "ByUrl", [module])
            name = rti.get_object_class_name(rti.get_object_class_handle("Vehicle"))
            rti.resign_federation_execution(ResignAction.NO_ACTION)
            return name
        finally:
            rti.destroy_federation_execution("ByUrl")
    finally:
        rti.disconnect()


def refused(embedded: EmbeddedRti, module: FomModule) -> None:
    """Create Federation Execution raises `CouldNotOpenFOM` for `module` and `CouldNotOpenMIM` for the
    same designator given as the MIM; the federation execution does not exist afterwards."""
    rti = embedded.ambassador()
    rti.connect(None, CallbackModel.EVOKED)
    try:
        with pytest.raises(microrti.CouldNotOpenFOM):
            rti.create_federation_execution("ByUrl", module)
        with pytest.raises(microrti.CouldNotOpenMIM):
            rti.create_federation_execution_with_mim("ByUrl", [FomModule.file(FOM)], module)
        with pytest.raises(microrti.FederationExecutionDoesNotExist):
            rti.destroy_federation_execution("ByUrl")
    finally:
        rti.disconnect()


@contextlib.contextmanager
def http_server(directory: Path) -> Iterator[str]:
    """An HTTP server of the files of `directory` on a free port of the loopback; yields its base URL."""

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(directory))
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(WAIT)


def test_the_embedded_rti_reads_file_urls_by_default(embedded: EmbeddedRti) -> None:
    assert embedded.fom_url_reader().policy() == FomUrlPolicy.unrestricted()
    assert classes_of(embedded, FomModule.url(FOM.resolve().as_uri())) == "HLAobjectRoot.Vehicle"
    # `localhost` is the host of the RTI, the scheme is read in any letter case.
    url = "FILE://localhost" + FOM.resolve().as_uri().removeprefix("file://")
    assert classes_of(embedded, FomModule.url(url)) == "HLAobjectRoot.Vehicle"


def test_a_path_without_a_scheme_is_not_a_url(embedded: EmbeddedRti) -> None:
    # The same file is read by its `file:` URL (above) and sent by content, never by its bare path.
    assert classes_of(embedded, FomModule.file(FOM)) == "HLAobjectRoot.Vehicle"
    refused(embedded, FomModule.url(str(FOM.resolve())))
    refused(embedded, FomModule.url("Fleet.xml"))
    # Without a directory, a `file:` URL names an absolute path, and a file of another host is not read.
    refused(embedded, FomModule.url("file:Fleet.xml"))
    refused(embedded, FomModule.url(FOM.resolve().as_uri().replace("file://", "file://elsewhere")))


def test_the_refused_policy_reads_no_url(embedded: EmbeddedRti, tmp_path: Path) -> None:
    url = FomModule.url(FOM.resolve().as_uri())
    embedded.set_fom_url_policy(FomUrlPolicy.refused())
    assert embedded.fom_url_reader().policy().is_refused()
    refused(embedded, url)
    with http_server(FOM.parent) as base:
        refused(embedded, FomModule.url(f"{base}/Fleet.xml"))
    # A module sent by content is not concerned, and the policy applies to the invocations that follow.
    assert classes_of(embedded, FomModule.file(FOM)) == "HLAobjectRoot.Vehicle"
    embedded.set_fom_url_policy(FomUrlPolicy.unrestricted())
    assert classes_of(embedded, url) == "HLAobjectRoot.Vehicle"


def test_the_directory_policy_reads_only_inside_its_directory(embedded: EmbeddedRti, tmp_path: Path) -> None:
    modules = tmp_path / "modules"
    outside = tmp_path / "outside"
    for directory in (modules, outside):
        directory.mkdir()
        shutil.copy(FOM, directory / "Fleet.xml")
    (modules / "Link.xml").symlink_to(outside / "Fleet.xml")
    (modules / "Sub").mkdir()
    policy = FomUrlPolicy.directory(modules)
    assert policy.directory_path() == modules.resolve()
    embedded.set_fom_url_policy(policy)
    # Inside: relative to the directory, or by its absolute path.
    assert classes_of(embedded, FomModule.url("file:Fleet.xml")) == "HLAobjectRoot.Vehicle"
    assert classes_of(embedded, FomModule.url((modules / "Fleet.xml").as_uri())) == "HLAobjectRoot.Vehicle"
    # Outside, or not a regular file of the directory.
    refused(embedded, FomModule.url((outside / "Fleet.xml").as_uri()))
    refused(embedded, FomModule.url("file:../outside/Fleet.xml"))
    refused(embedded, FomModule.url("file:Link.xml"))
    refused(embedded, FomModule.url("file:Sub"))
    refused(embedded, FomModule.url("file:Missing.xml"))
    # A path without a scheme is not a URL there either; http: and https: are refused.
    refused(embedded, FomModule.url("Fleet.xml"))
    with http_server(modules) as base:
        refused(embedded, FomModule.url(f"{base}/Fleet.xml"))


def test_http_urls_are_read_by_default(embedded: EmbeddedRti) -> None:
    with http_server(FOM.parent) as base:
        assert classes_of(embedded, FomModule.url(f"{base}/Fleet.xml")) == "HLAobjectRoot.Vehicle"
        # An error status: the module cannot be opened.
        refused(embedded, FomModule.url(f"{base}/Missing.xml"))


def test_the_time_limit_of_the_reader(embedded: EmbeddedRti) -> None:
    # A server that accepts connections (the backlog of the socket) and never answers.
    with socket.create_server(("127.0.0.1", 0), backlog=8) as silent:
        url = FomModule.url(f"http://127.0.0.1:{silent.getsockname()[1]}/Fleet.xml")
        embedded.set_fom_url_reader(FomUrlReader().with_timeout(0.2))
        assert embedded.fom_url_reader().timeout() == pytest.approx(0.2)
        # Setting the policy keeps the time limit.
        embedded.set_fom_url_policy(FomUrlPolicy.unrestricted())
        assert embedded.fom_url_reader().timeout() == pytest.approx(0.2)
        start = time.monotonic()
        rti = embedded.ambassador()
        rti.connect(None, CallbackModel.EVOKED)
        with pytest.raises(microrti.CouldNotOpenFOM):
            rti.create_federation_execution("Silent", url)
        rti.disconnect()
        # The default limit, DEFAULT_TIMEOUT, is three times longer than WAIT.
        assert time.monotonic() - start < WAIT < FomUrlReader.DEFAULT_TIMEOUT


def test_policy_and_reader_values(tmp_path: Path) -> None:
    unrestricted, closed = FomUrlPolicy.unrestricted(), FomUrlPolicy.refused()
    inside = FomUrlPolicy.directory(tmp_path)
    assert unrestricted.is_unrestricted() and not unrestricted.is_refused()
    assert closed.is_refused() and not closed.is_unrestricted()
    assert not inside.is_refused() and not inside.is_unrestricted()
    assert unrestricted.directory_path() is None and closed.directory_path() is None
    assert inside.directory_path() == tmp_path.resolve()
    assert inside == FomUrlPolicy.directory(str(tmp_path)) and inside != closed != unrestricted
    assert repr(unrestricted) == "FomUrlPolicy.unrestricted()" and str(unrestricted) == "unrestricted"
    assert repr(closed) == "FomUrlPolicy.refused()" and str(closed) == "refused"
    # A string literal of Python: the backslashes of a Windows path are doubled.
    literal = str(tmp_path.resolve()).replace("\\", "\\\\")
    assert repr(inside) == f'FomUrlPolicy.directory("{literal}")'
    assert eval(repr(inside), {"FomUrlPolicy": FomUrlPolicy}) == inside
    assert str(inside) == f"directory {tmp_path.resolve()}"
    with pytest.raises(FileNotFoundError):
        FomUrlPolicy.directory(tmp_path / "missing")
    (tmp_path / "file.xml").write_text("<objectModel/>")
    with pytest.raises(NotADirectoryError):
        FomUrlPolicy.directory(tmp_path / "file.xml")

    reader = FomUrlReader()
    assert reader.policy() == unrestricted and reader.timeout() == FomUrlReader.DEFAULT_TIMEOUT == 30.0
    assert FomUrlReader(closed).policy() == closed
    changed = reader.with_policy(inside).with_timeout(5)
    assert (changed.policy(), changed.timeout()) == (inside, 5.0)
    assert (reader.policy(), reader.timeout()) == (unrestricted, 30.0)  # unchanged
    assert reader.with_timeout(0).timeout() == 0.001
    assert reader.with_timeout(10 * FomUrlReader.MAX_TIMEOUT).timeout() == FomUrlReader.MAX_TIMEOUT == 3600.0
    assert repr(changed) == f"FomUrlReader({inside!r}).with_timeout(5.0)"
    with pytest.raises(ValueError):
        reader.with_timeout(-1)
    with pytest.raises(ValueError):
        reader.with_timeout(float("nan"))
    with pytest.raises(TypeError):
        FomUrlReader("refused")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        EmbeddedRti().set_fom_url_policy("refused")  # type: ignore[arg-type]
