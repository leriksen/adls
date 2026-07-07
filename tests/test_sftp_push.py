"""
sftpuser0 (push) SFTP permission tests.

Models a legacy system that drops files into inbound for downstream processing.

Home:        ccr-stage01/dev01/inbound
Permissions: Create, Write on ccr-stage01 container (no Read, List, Delete)
             + ACL authorization enabled; read/list access in inbound via POSIX ACL other:r-x

Note: push user is the POSIX owning user of directories/files they create.
The default ACL (user:rwx) propagates write permission to owned dirs, so they
can also delete files from directories they own — POSIX does not separate
"create here" from "delete here".
"""
import io
from conftest import assert_sftp_denied, SFTP_PUSH_HOME


# ── ALLOW: list and navigate down ────────────────────────────────────────────

def test_list_home_dir(sftp_push_client):
    entries = sftp_push_client.listdir(".")
    assert isinstance(entries, list)


def test_list_scratch_dir(sftp_push_client, sftp_push_artifacts):
    entries = sftp_push_client.listdir(sftp_push_artifacts["scratch_dir"])
    assert isinstance(entries, list)


def test_create_subdir_and_traverse(sftp_push_client, sftp_push_artifacts, container_cleanup):
    rel = f"{sftp_push_artifacts['scratch_dir']}/push-nested"
    sftp_push_client.mkdir(rel)
    container_cleanup.append(("dir", f"{SFTP_PUSH_HOME}/{rel}"))
    entries = sftp_push_client.listdir(rel)
    assert isinstance(entries, list)


# ── ALLOW: read ──────────────────────────────────────────────────────────────

def test_read_seed_file(sftp_push_client, sftp_push_artifacts):
    buf = io.BytesIO()
    sftp_push_client.getfo(sftp_push_artifacts["seed_file"], buf)
    assert buf.getvalue() == b"hello from sftp push"


# ── ALLOW: write ─────────────────────────────────────────────────────────────

def test_upload_file(sftp_push_client, sftp_push_artifacts, container_cleanup):
    rel = f"{sftp_push_artifacts['scratch_dir']}/push-upload.txt"
    sftp_push_client.putfo(io.BytesIO(b"push data"), rel)
    container_cleanup.append(("file", f"{SFTP_PUSH_HOME}/{rel}"))
    buf = io.BytesIO()
    sftp_push_client.getfo(rel, buf)
    assert buf.getvalue() == b"push data"


def test_create_subdir(sftp_push_client, sftp_push_artifacts, container_cleanup):
    rel = f"{sftp_push_artifacts['scratch_dir']}/push-subdir"
    sftp_push_client.mkdir(rel)
    container_cleanup.append(("dir", f"{SFTP_PUSH_HOME}/{rel}"))
    assert sftp_push_client.stat(rel) is not None


# ── DENY: navigate up out of inbound ─────────────────────────────────────────

def test_cannot_navigate_up(sftp_push_client):
    # No Read container permission → stat("..") falls back to ACL (dev01 other:--x has no r) → denied
    assert_sftp_denied(lambda: sftp_push_client.chdir(".."))


# ── DENY: cross into the pull user's outbound (directory isolation) ───────────
# Symmetric to the pull-side breach: the push user is homed in inbound and must
# not reach the sibling outbound directory. chdir("..") being denied is NOT
# sufficient containment — the sibling is reachable by name, so assert against
# it directly. The container-wide Create/Write scope also must not let push
# write into outbound.

def test_cannot_list_outbound(sftp_push_client):
    assert_sftp_denied(lambda: sftp_push_client.listdir("../outbound"))


def test_cannot_enter_outbound(sftp_push_client):
    assert_sftp_denied(lambda: sftp_push_client.chdir("../outbound"))


def test_cannot_read_outbound_file(sftp_push_client, foreign_outbound_file):
    assert_sftp_denied(
        lambda: sftp_push_client.getfo(f"../outbound/{foreign_outbound_file}", io.BytesIO())
    )


def test_cannot_write_outbound(sftp_push_client):
    assert_sftp_denied(
        lambda: sftp_push_client.putfo(io.BytesIO(b"x"), "../outbound/push-evil.txt")
    )


# ── ALLOW: delete own files ───────────────────────────────────────────────────

def test_can_delete_own_file(sftp_push_client, sftp_push_artifacts):
    # POSIX owning user inherits write on dirs they create → can delete from those dirs
    path = f"{sftp_push_artifacts['scratch_dir']}/push-delete-test.txt"
    sftp_push_client.putfo(io.BytesIO(b"delete me"), path)
    sftp_push_client.remove(path)


# ── DENY: delete dir ─────────────────────────────────────────────────────────

def test_cannot_delete_dir(sftp_push_client, sftp_push_artifacts):
    assert_sftp_denied(lambda: sftp_push_client.rmdir(sftp_push_artifacts["scratch_dir"]))
