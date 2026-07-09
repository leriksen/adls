"""
sftpuser0 (push) SFTP permission tests.

Models a legacy system that drops files into the inbound container for
downstream processing.

Home:        ccr-stage01-inbound/dev01
Permissions: Create, Write, List on the ccr-stage01-inbound container only. No
             Read, no Delete. ACL authorization is enabled on the user, but no
             POSIX ACLs are granted to it — access comes solely from the
             container permission_scope.

Net effect: the push user can upload files/dirs and enumerate its directory to
confirm what it dropped, but cannot read file contents back or delete anything.
Isolation from the outbound flow is the container boundary itself.
"""
import io
from conftest import assert_sftp_denied, SFTP_PUSH_HOME, SFTP_INBOUND_CONTAINER


# ── ALLOW: create / write ────────────────────────────────────────────────────

def test_upload_file(sftp_push_client, sftp_push_artifacts, admin_client, container_cleanup):
    rel = f"{sftp_push_artifacts['scratch_dir']}/push-upload.txt"
    # confirm=False: paramiko's post-upload stat would need Read, which the push
    # user does not have. The write itself is allowed by the Create/Write scope.
    sftp_push_client.putfo(io.BytesIO(b"push data"), rel, confirm=False)
    container_cleanup.append(("file", f"{SFTP_PUSH_HOME}/{rel}", SFTP_INBOUND_CONTAINER))
    # Push cannot read back what it wrote — verify out-of-band via the admin.
    fs = admin_client.get_file_system_client(SFTP_INBOUND_CONTAINER)
    fc = fs.get_file_client(f"{SFTP_PUSH_HOME}/{rel}")
    assert fc.exists()
    assert fc.download_file().readall() == b"push data"


def test_create_subdir(sftp_push_client, sftp_push_artifacts, admin_client, container_cleanup):
    rel = f"{sftp_push_artifacts['scratch_dir']}/push-subdir"
    sftp_push_client.mkdir(rel)
    container_cleanup.append(("dir", f"{SFTP_PUSH_HOME}/{rel}", SFTP_INBOUND_CONTAINER))
    fs = admin_client.get_file_system_client(SFTP_INBOUND_CONTAINER)
    assert fs.get_directory_client(f"{SFTP_PUSH_HOME}/{rel}").exists()


# ── ALLOW: list / enumerate ──────────────────────────────────────────────────

def test_list_home_dir(sftp_push_client):
    entries = sftp_push_client.listdir(".")
    assert isinstance(entries, list)


def test_list_scratch_dir(sftp_push_client, sftp_push_artifacts):
    entries = sftp_push_client.listdir(sftp_push_artifacts["scratch_dir"])
    assert "seed.txt" in entries


# ── DENY: read content ───────────────────────────────────────────────────────

def test_cannot_read_own_file(sftp_push_client, sftp_push_artifacts):
    buf = io.BytesIO()
    assert_sftp_denied(lambda: sftp_push_client.getfo(sftp_push_artifacts["seed_file"], buf))


# ── DENY: delete ─────────────────────────────────────────────────────────────

def test_cannot_delete_file(sftp_push_client, sftp_push_artifacts):
    assert_sftp_denied(lambda: sftp_push_client.remove(sftp_push_artifacts["seed_file"]))


def test_cannot_delete_dir(sftp_push_client, sftp_push_artifacts):
    assert_sftp_denied(lambda: sftp_push_client.rmdir(sftp_push_artifacts["scratch_dir"]))
