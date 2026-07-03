import io
import os
import uuid
import paramiko
import pytest
from azure.core.exceptions import HttpResponseError
from azure.identity import ClientSecretCredential
from azure.storage.filedatalake import DataLakeServiceClient

TENANT_ID       = os.environ["AZURE_TENANT_ID"]
STORAGE_ACCOUNT = os.environ.get("ADLS_STORAGE_ACCOUNT", "adlsargdl01")
ACCOUNT_URL     = f"https://{STORAGE_ACCOUNT}.dfs.core.windows.net"
SFTP_HOST       = f"{STORAGE_ACCOUNT}.blob.core.windows.net"

# SFTP users are homed here; paths used over SFTP are relative to this landing
# sub-path, so prefix with SFTP_HOME to get a landing-container-relative path.
SFTP_HOME       = "dev01/inbound/sterling"


def _client(client_id, client_secret):
    cred = ClientSecretCredential(
        tenant_id=TENANT_ID,
        client_id=client_id,
        client_secret=client_secret,
    )
    return DataLakeServiceClient(account_url=ACCOUNT_URL, credential=cred)


@pytest.fixture(scope="session")
def writer_client():
    return _client(
        os.environ["ADLS_WRITER_CLIENT_ID"],
        os.environ["ADLS_WRITER_CLIENT_SECRET"],
    )


@pytest.fixture(scope="session")
def reader_client():
    return _client(
        os.environ["ADLS_READER_CLIENT_ID"],
        os.environ["ADLS_READER_CLIENT_SECRET"],
    )


@pytest.fixture(scope="session")
def admin_client():
    return _client(
        os.environ["ARM_CLIENT_ID"],
        os.environ["ARM_CLIENT_SECRET"],
    )


@pytest.fixture
def landing_cleanup(admin_client):
    """Per-test cleanup of exactly the artifacts a test creates.

    A test appends ("file"|"dir", landing_relative_path) for each artifact it
    creates. After the test the admin removes exactly those, in reverse creation
    order (children before parents). Cleanup is not swallowed: a failure surfaces.
    """
    created = []
    yield created
    landing = admin_client.get_file_system_client("landing")
    for kind, path in reversed(created):
        if kind == "file":
            landing.get_file_client(path).delete_file()
        else:
            landing.get_directory_client(path).delete_directory()


@pytest.fixture(scope="session")
def writer_artifacts(writer_client, admin_client):
    """Writer creates the scratch dir and seed file; admin removes exactly those."""
    run_id  = uuid.uuid4().hex[:8]
    scratch = f"{SFTP_HOME}/test-scratch-{run_id}"
    seed    = f"{scratch}/seed.txt"

    landing_writer = writer_client.get_file_system_client("landing")
    landing_writer.get_directory_client(scratch).create_directory()
    landing_writer.get_file_client(seed).upload_data(b"hello from writer", overwrite=True)

    yield {"scratch_dir": scratch, "seed_file": seed}

    # Clean up exactly what this fixture created, in reverse order.
    landing_admin = admin_client.get_file_system_client("landing")
    landing_admin.get_file_client(seed).delete_file()
    landing_admin.get_directory_client(scratch).delete_directory()


def assert_denied(fn):
    with pytest.raises(HttpResponseError) as exc_info:
        fn()
    assert exc_info.value.status_code == 403, (
        f"Expected 403, got {exc_info.value.status_code}"
    )


def assert_sftp_denied(fn):
    with pytest.raises(OSError):
        fn()


def _sftp_connect(username, key_file):
    key = paramiko.RSAKey.from_private_key_file(key_file)
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(hostname=SFTP_HOST, port=22, username=username, pkey=key)
    return ssh.open_sftp(), ssh


@pytest.fixture(scope="session")
def sftp_push_client():
    sftp, ssh = _sftp_connect(
        f"{STORAGE_ACCOUNT}.sftpuser0",
        os.environ["SFTP_PUSH_KEY_FILE"],
    )
    yield sftp
    sftp.close()
    ssh.close()


@pytest.fixture(scope="session")
def sftp_pull_client():
    sftp, ssh = _sftp_connect(
        f"{STORAGE_ACCOUNT}.sftpuser1",
        os.environ["SFTP_PULL_KEY_FILE"],
    )
    yield sftp
    sftp.close()
    ssh.close()


@pytest.fixture(scope="session")
def sftp_push_artifacts(sftp_push_client, admin_client):
    """Push user creates scratch dir and seed file via SFTP; admin removes exactly those."""
    run_id  = uuid.uuid4().hex[:8]
    scratch = f"test-sftp-{run_id}"
    seed    = f"{scratch}/seed.txt"

    sftp_push_client.mkdir(scratch)
    with sftp_push_client.open(seed, "w") as f:
        f.write(b"hello from sftp push")

    yield {"scratch_dir": scratch, "seed_file": seed}

    # Clean up exactly what this fixture created, in reverse order (via DataLake).
    landing = admin_client.get_file_system_client("landing")
    landing.get_file_client(f"{SFTP_HOME}/{seed}").delete_file()
    landing.get_directory_client(f"{SFTP_HOME}/{scratch}").delete_directory()


def pytest_collection_modifyitems(items):
    def sort_key(item):
        if "test_adls_writer" in item.nodeid:
            return 0
        if "test_adls_reader" in item.nodeid:
            return 1
        if "test_sftp_push" in item.nodeid:
            return 2
        if "test_sftp_pull" in item.nodeid:
            return 3
        return 4
    items.sort(key=sort_key)
