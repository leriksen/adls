"""
sftpuser1 (pull) SFTP permission tests.

Models a legacy system that collects processed result files from the outbound
container.

Home:        ccr-stage01-outbound/dev01
Permissions: Read, List on the ccr-stage01-outbound container only. No Write, no
             Delete. ACL authorization is enabled on the user, but no POSIX ACLs
             are granted to it — access comes solely from the container
             permission_scope.

Net effect: the pull user can enumerate the outbound directory to discover
result files and download them, but cannot write or delete. Result files are
placed in outbound out-of-band (by the processing system; in these tests by the
sftp_pull_artifacts fixture).
"""
import io
from conftest import assert_sftp_denied


# ── ALLOW: list / enumerate / read ───────────────────────────────────────────

def test_list_home_dir(sftp_pull_client, sftp_pull_artifacts):
    entries = sftp_pull_client.listdir(".")
    assert isinstance(entries, list)


def test_can_see_scratch_dir(sftp_pull_client, sftp_pull_artifacts):
    entries = sftp_pull_client.listdir(".")
    scratch_name = sftp_pull_artifacts["scratch_dir"].split("/")[-1]
    assert scratch_name in entries


def test_can_list_scratch_dir(sftp_pull_client, sftp_pull_artifacts):
    entries = sftp_pull_client.listdir(sftp_pull_artifacts["scratch_dir"])
    assert "seed.txt" in entries


def test_can_download_seed_file(sftp_pull_client, sftp_pull_artifacts):
    buf = io.BytesIO()
    sftp_pull_client.getfo(sftp_pull_artifacts["seed_file"], buf)
    assert buf.getvalue() == b"hello from outbound"


# ── DENY: write ──────────────────────────────────────────────────────────────

def test_cannot_upload_file(sftp_pull_client, sftp_pull_artifacts):
    path = f"{sftp_pull_artifacts['scratch_dir']}/pull-denied.txt"
    assert_sftp_denied(lambda: sftp_pull_client.putfo(io.BytesIO(b"x"), path))


def test_cannot_create_dir(sftp_pull_client, sftp_pull_artifacts):
    path = f"{sftp_pull_artifacts['scratch_dir']}/pull-denied-dir"
    assert_sftp_denied(lambda: sftp_pull_client.mkdir(path))


# ── DENY: delete ─────────────────────────────────────────────────────────────

def test_cannot_delete_file(sftp_pull_client, sftp_pull_artifacts):
    assert_sftp_denied(lambda: sftp_pull_client.remove(sftp_pull_artifacts["seed_file"]))
