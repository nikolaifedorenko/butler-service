"""Согласованность файлов медиа с транзакцией PostgreSQL."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

from app.core import media
from app.core.db import transaction

REF_ID = 893401
PNG = b"\x89PNG\r\n\x1a\n" + b"\x44" * 64


@pytest.fixture()
def media_dir(tmp_path, monkeypatch):
    root = tmp_path / "data" / "uploads"
    monkeypatch.setattr(media, "BASE_DIR", tmp_path)
    monkeypatch.setattr(media, "UPLOAD_ROOT", root)
    return root


def _save(db):
    return media.save_photo(db, kind="night_item", ref_id=REF_ID, filename="test.png",
                            blob=PNG, user_id=None, user_name="")


def test_rejected_stream_upload_leaves_no_file(db, tmp_path, media_dir):
    tmp = tmp_path / "streamed"
    tmp.write_bytes(PNG)
    ref = media.UploadRef("test.png", tmp, len(PNG), PNG)

    with pytest.raises(IntegrityError), transaction(db):
        media.save_photo_ref(db, kind="night_item", ref_id=REF_ID, ref=ref,
                             user_id=-1, user_name="")

    assert not tmp.exists()
    assert not list(media_dir.rglob("*.png"))


def test_upload_is_removed_when_commit_fails(db, media_dir):
    def fail_commit(session):
        raise RuntimeError("commit rejected")

    with pytest.raises(RuntimeError, match="commit rejected"), transaction(db):
        photo = _save(db)
        photo_id = photo.id
        assert (media.BASE_DIR / photo.path).read_bytes() == PNG
        event.listen(db, "before_commit", fail_commit, once=True)

    assert db.get(media.Photo, photo_id) is None
    assert not list(media_dir.rglob("*.png"))


def test_deleting_parent_media_waits_for_outer_commit(db, media_dir):
    with transaction(db):
        photo = _save(db)
    photo_id, path = photo.id, media.BASE_DIR / photo.path

    with pytest.raises(RuntimeError, match="outer rollback"), transaction(db):
        with transaction(db):
            media.delete_photo_files(db, "night_item", [REF_ID])
        raise RuntimeError("outer rollback")

    assert db.get(media.Photo, photo_id) is not None
    assert path.read_bytes() == PNG

    with transaction(db):
        media.delete_photo_files(db, "night_item", [REF_ID])
        assert path.read_bytes() == PNG

    assert db.get(media.Photo, photo_id) is None
    assert not path.exists()


def test_upload_savepoint_rollback_keeps_outer_upload(db, media_dir):
    with transaction(db):
        original = _save(db)
        original_id, original_path = original.id, media.BASE_DIR / original.path
        with pytest.raises(RuntimeError, match="savepoint rollback"), transaction(db):
            nested = _save(db)
            nested_id, nested_path = nested.id, media.BASE_DIR / nested.path
            raise RuntimeError("savepoint rollback")
        assert not nested_path.exists()

    assert db.get(media.Photo, original_id) is not None
    assert db.get(media.Photo, nested_id) is None
    assert original_path.read_bytes() == PNG



def test_retention_keeps_referenced_file_when_commit_fails(db, media_dir):
    with transaction(db):
        photo = _save(db)
        photo.created_at -= dt.timedelta(days=30)
    photo_id, old_path = photo.id, photo.path
    path = media.BASE_DIR / old_path

    def fail_commit(session):
        raise RuntimeError("retention commit rejected")

    event.listen(db, "before_commit", fail_commit, once=True)
    with pytest.raises(RuntimeError, match="retention commit rejected"):
        media.cleanup_photos(db, days=7)
    db.rollback()

    assert db.get(media.Photo, photo_id).path == old_path
    assert path.read_bytes() == PNG
    assert media.cleanup_photos(db, days=7) == 1
    assert db.get(media.Photo, photo_id).path == ""
    assert not path.exists()



def test_retention_reports_only_successful_unlinks(db, media_dir, monkeypatch, caplog):
    with transaction(db):
        photo = _save(db)
        photo.created_at -= dt.timedelta(days=30)
    path = media.BASE_DIR / photo.path
    unlink = Path.unlink

    def fail_unlink(target, *args, **kwargs):
        if target == path:
            raise OSError("unlink rejected")
        return unlink(target, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    assert media.cleanup_photos(db, days=7) == 0
    assert path.read_bytes() == PNG
    assert "unlink rejected" in caplog.text
