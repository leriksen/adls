"""
sftpuser1 (pull) SFTP permission tests.

Models a legacy system that collects processed result files from outbound.

Home:        ccr-stage01/dev01/outbound
Permissions: Read on ccr-stage01 container + ACL authorization enabled
             Read/list access in outbound via POSIX ACL other:r-x only

Result files are placed in outbound out-of-band (by the processing system; in
these tests by the sftp_pull_artifacts fixture) — the pull user cannot write.
"""
import io
from conftest import assert_sftp_denied


# ── ALLOW: list and navigate down ────────────────────────────────────────────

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


# ── DENY: navigate up out of outbound ────────────────────────────────────────

def test_cannot_navigate_up(sftp_pull_client):
    # chdir(..) is permitted by execute-only ACL on parent; listing is denied
    sftp_pull_client.chdir("..")
    assert_sftp_denied(lambda: sftp_pull_client.listdir("."))
    sftp_pull_client.chdir("outbound")


# ── DENY: cross into the push user's inbound (directory isolation) ────────────
# The pull user is homed in outbound and must be confined to it. Reaching the
# sibling inbound directory by name — listing it, entering it, or reading a file
# from it — is the containment breach a customer found in the wild.

def test_cannot_list_inbound(sftp_pull_client):
    assert_sftp_denied(lambda: sftp_pull_client.listdir("../inbound"))


def test_cannot_enter_inbound(sftp_pull_client):
    assert_sftp_denied(lambda: sftp_pull_client.chdir("../inbound"))


def test_cannot_read_inbound_file(sftp_pull_client, foreign_inbound_file):
    assert_sftp_denied(
        lambda: sftp_pull_client.getfo(f"../inbound/{foreign_inbound_file}", io.BytesIO())
    )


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
