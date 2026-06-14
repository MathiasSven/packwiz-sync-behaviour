# Thanks to:
# 1. https://github.com/mitmproxy/mitmproxy/discussions/5255#discussioncomment-2665643
#    For showing how to start mitmproxy from a python script
# 2. https://gist.github.com/dmfigol/3e7d5b84a16d076df02baa9f53271058
#    For showing how to run async loop inside a thread

import asyncio
import json
import os
import time
from pathlib import Path
from threading import Thread
from typing import Final

import lxml.etree as ET
from dnslib import RR, A
from dnslib.server import BaseResolver, DNSLogger, DNSServer
from lxml.builder import E
from mitmproxy import http
from mitmproxy.options import Options
from mitmproxy.tools.dump import DumpMaster

PACKWIZ_INSTALLER_BOOTSTRAP_JAR: Final[Path] = Path(
    "/srv/packwiz-installer-bootstrap.jar"
)
PACKWIZ_INSTALLER_JAR: Final[Path] = Path("/srv/packwiz-installer.jar")


class DNSSinkhole(BaseResolver):
    def resolve(self, request, handler):
        reply = request.reply()
        reply.add_answer(RR(request.q.qname, rdata=A("127.0.0.1")))
        return reply


def json_response(data: dict) -> http.Response:
    return http.Response.make(
        200, json.dumps(data).encode("utf-8"), {"Content-Type": "application/json"}
    )


def xml_response(root) -> http.Response:
    return http.Response.make(
        200, ET.tostring(root), {"Content-Type": "application/xml"}
    )


class HTTPHandler:
    def request(self, flow: http.HTTPFlow):
        host = flow.request.pretty_host
        path = flow.request.path

        match (host, path):
            case ("launchermeta.mojang.com", "/mc/game/version_manifest.json"):
                flow.response = json_response({"versions": [{"id": "26.1.2"}]})
            case (
                "maven.fabricmc.net",
                "/net/fabricmc/fabric-loader/maven-metadata.xml",
            ):
                flow.response = xml_response(
                    E.metadata(
                        E.versioning(
                            E.versions(
                                E.version("0.19.2"),
                            )
                        )
                    )
                )
            case ("api.github.com", "/repos/comp500/packwiz-installer/releases/latest"):
                flow.response = json_response(
                    {
                        "tag_name": "v0.5.14",
                        "assets": [
                            {
                                "name": "packwiz-installer.jar",
                                "url": PACKWIZ_INSTALLER_JAR.as_uri(),
                                "browser_download_url": PACKWIZ_INSTALLER_JAR.as_uri(),
                            }
                        ],
                    }
                )
            case _:
                flow.response = http.Response.make(404, b"Not handled")


async def start_proxy():
    opts = Options(listen_host="127.0.0.1", listen_port=443, confdir="/etc/ssl/certs")
    master = DumpMaster(opts, with_termlog=False, with_dumper=False)
    master.addons.add(HTTPHandler())
    await master.run()
    return master


def start_proxy_thread():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    thread = Thread(target=loop.run_forever, daemon=True)
    thread.start()

    future = asyncio.run_coroutine_threadsafe(start_proxy(), loop)
    future.add_done_callback(lambda f: f.result())
    return thread


def start_dns_thread():
    dns_logger = DNSLogger(logf=lambda _: None)
    resolver = DNSServer(DNSSinkhole(), port=53, logger=dns_logger)
    thread = Thread(target=resolver.start, daemon=True)
    thread.start()
    return thread


import socket
import subprocess
import sys

import pytest
from tomlkit import dumps, parse


def get_port() -> int:
    """Gets a free port, thread-safe but not 'reservation-safe'"""
    with socket.socket() as sock:
        sock.bind(("", 0))
        return sock.getsockname()[1]


class Workspace:
    def __init__(self, root: Path):
        self.root = root

    def read(self, rel_path: str | Path) -> str:
        path = self.root / rel_path
        return path.read_text()

    def write(self, rel_path: str | Path, contents: str) -> Path:
        path = self.root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        return path

    def delete(self, rel_path: str | Path) -> None:
        path = self.root / rel_path
        path.unlink()


class Remote(Workspace):
    def __init__(self, root: Path, serve_port: int = 8080):
        subprocess.run(
            [
                # fmt: off
                "packwiz", "init",
                "--name", "TestPack",
                "--author", "test-user",
                "--version", "1.0.0",
                "--mc-version", "26.1.2",
                "--modloader", "fabric",
                "--fabric-version", "0.19.2",
                # fmt: on
            ],
            cwd=root,
        )

        self.root: Final[Path] = root
        self.serve_port: int = serve_port
        self.serve_proc: subprocess.Popen[str] = subprocess.Popen(
            ["packwiz", "serve", "-p", str(self.serve_port)],
            cwd=root,
            stdout=subprocess.PIPE,
            bufsize=1,
            text=True,
        )

        assert self.serve_proc.stdout, "Subprocess was called with redirection"

        for line in self.serve_proc.stdout:
            if f"Running on port {serve_port}" in line:
                break

    def refresh(self):
        subprocess.run(["packwiz", "refresh"], cwd=self.root)

    def set_preserve(self, rel_path: str | Path, state: bool = True) -> None:
        with open(self.root / "index.toml", "r+", encoding="utf-8") as f:
            data = parse(f.read())

            for entry in data.get("files", []):
                if entry.get("file") == str(rel_path):
                    if state:
                        entry["preserve"] = True
                    else:
                        entry.pop("preserve", None)
                    break
            else:
                raise ValueError("Could not find file to preserve")

            f.seek(0)
            f.write(dumps(data))
            f.truncate()


class Client(Workspace):
    def __init__(self, root: Path, remote_port: int = 8080):
        self.root = root
        self.remote_port = remote_port

    def pull(self) -> None:
        # This will also refresh Remote
        subprocess.run(
            [
                "java",
                "-Djavax.net.ssl.trustStore=/etc/ssl/certs/cacerts",
                "-jar",
                "/srv/packwiz-installer-bootstrap.jar",
                "--no-gui",
                f"http://localhost:{self.remote_port}/pack.toml",
            ],
            cwd=self.root,
        )


def fix_certificates():
    # This is enough for most cases
    os.symlink("/etc/ssl/certs/mitmproxy-ca.pem", "/etc/ssl/certs/ca-certificates.crt")

    # Java requires special handling...
    # See: https://discourse.nixos.org/t/custom-ssl-certificates-for-jdk/18297/7
    subprocess.run(
        [
            "trust",
            "extract",
            "--format=java-cacerts",
            "--purpose=server-auth",
            "/etc/ssl/certs/cacerts",
        ]
    )
    os.environ["JAVAX_NET_SSL_TRUSTSTORE"] = "/etc/ssl/certs/cacerts"


@pytest.fixture(scope="session", autouse=True)
def setup_networking(tmp_path_factory, worker_id):
    import shelve

    from filelock import FileLock

    root_tmp = tmp_path_factory.getbasetemp().parent
    state_file = root_tmp / "networking.state"
    lock_file = root_tmp / "networking.lock"

    with FileLock(lock_file), shelve.open(state_file) as state:
        if state.get("master") is None:
            start_dns_thread()
            start_proxy_thread()
            time.sleep(0.5)
            fix_certificates()
            print("[Main] DNS Sinkhole & Mitmproxy are up!")
            state["master"] = worker_id
        state["workers"] = state.get("workers", 0) + 1

    yield
    # There is no need to keep the worker that started networking alive
    # as it seems workers only exit when all workers are done.

    # If that is no longer the case, use `state` to remedy that.


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    remote_dir = tmp_path / "remote"
    remote_dir.mkdir()
    return Remote(remote_dir, get_port())


@pytest.fixture
def client(tmp_path: Path, remote: Remote) -> Client:
    client_dir = tmp_path / "client"
    client_dir.mkdir()
    return Client(client_dir, remote.serve_port)


def test_mod_remote(client: Client, remote: Remote):
    """
    Changes made on the remote are propagated to the client on pull.
    """
    remote.write("A", "FooA")
    client.pull()
    assert client.read("A") == remote.read("A") == "FooA"
    remote.write("A", "FooB")
    client.pull()
    assert client.read("A") == remote.read("A") == "FooB"


def test_mod_client_then_remote(client: Client, remote: Remote):
    """
    Client-side modifications survive a pull while the remote file is
    unchanged, but are overwritten once the remote version changes.
    """
    remote.write("A", "FooA")
    client.pull()
    client.write("A", "FooB")
    client.pull()
    assert client.read("A") == "FooB" != remote.read("A")
    remote.write("A", "NewFooA")
    client.pull()
    assert client.read("A") == remote.read("A")


def test_mod_client_then_remote_preserve(client: Client, remote: Remote):
    """
    With `preserve = true` on the remote, later remote modifications do not
    overwrite client-side changes. If later remote changes it back to
    `preserve = false`, client-side changes are overwritten.
    """
    remote.write("A", "FooA")
    client.pull()
    client.write("A", "FooB")
    client.pull()
    assert client.read("A") == "FooB" != remote.read("A")
    remote.write("A", "NewFooA")
    remote.set_preserve("A")
    client.pull()
    assert client.read("A") == "FooB" != remote.read("A")
    remote.set_preserve("A", False)
    client.pull()
    assert client.read("A") == remote.read("A")


def test_exists_client_before(client: Client, remote: Remote):
    """
    If the client already has a file at a path that becomes tracked by the
    remote, the client's file is overwritten on pull.
    """
    remote.write("A", "FooA")
    client.write("A", "FooB")
    client.pull()
    assert client.read("A") == remote.read("A")


def test_exists_client_before_preserve(client: Client, remote: Remote):
    """
    If `preserve = true` is set on the remote, an existing client file is not
    overwritten when tracking begins.
    """
    remote.write("A", "FooA")
    remote.refresh()
    remote.set_preserve("A")
    client.write("A", "FooB")
    client.pull()
    assert client.read("A") == "FooB" != remote.read("A")


def test_delete_on_remote(client: Client, remote: Remote):
    """
    Files deleted on the remote are deleted on the client after a pull.
    """
    remote.write("A", "FooA")
    client.pull()
    remote.delete("A")
    client.pull()
    with pytest.raises(FileNotFoundError):
        client.read("A")


def test_delete_on_remote_after_client_mod(client: Client, remote: Remote):
    """
    Remote deletions propagate to the client even if the client has modified
    the file locally.
    """
    remote.write("A", "FooA")
    client.pull()
    remote.delete("A")
    client.write("A", "FooB")
    client.pull()
    with pytest.raises(FileNotFoundError):
        client.read("A")


def test_delete_preserved_and_changed(client: Client, remote: Remote):
    """
    `preserve = true` does not protect a file from deletion when it is removed
    on the remote.
    """
    remote.write("A", "FooA")
    remote.refresh()
    remote.set_preserve("A")
    client.pull()
    remote.delete("A")
    client.write("A", "FooB")
    client.pull()
    with pytest.raises(FileNotFoundError):
        client.read("A")


def test_delete_and_then_recreate(client: Client, remote: Remote):
    """
    Remote deletions propagate to the client even if the client has modified
    the file locally. After the first deletion, the client is free to
    re-create deleted files without having it being re-deleted.
    """
    remote.write("A", "FooA")
    client.pull()
    remote.delete("A")
    client.write("A", "FooB")
    client.pull()
    client.write("A", "FooB")
    client.pull()
    assert client.read("A") == "FooB"


def test_delete_on_client(client: Client, remote: Remote):
    """
    A tracked file deleted locally is restored from the remote on the next pull.
    """
    remote.write("A", "FooA")
    client.pull()
    client.delete("A")
    client.pull()
    assert client.read("A") == remote.read("A")


def test_delete_on_client_preserve(client: Client, remote: Remote):
    """
    A locally deleted tracked file is restored on pull even when
    `preserve = true` is set.
    """
    remote.write("A", "FooA")
    remote.refresh()
    remote.set_preserve("A")
    client.pull()
    client.delete("A")
    client.pull()
    assert client.read("A") == remote.read("A")


if __name__ == "__main__":
    # For some reason, when `-n X` where X > 0, I get these warnings...
    ignore_pyparse_dep = [
        "-W",
        "ignore::pyparsing.exceptions.PyparsingDeprecationWarning",
    ]
    sys.exit(pytest.main(["-n", "auto", *ignore_pyparse_dep, __file__]))
