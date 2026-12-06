"""Ветви ядра медиа: сигнатуры картинок, файловые хвосты транзакций, пути вне хранилища,
сроки хранения, права отдачи и удаления. Файлы не создаются — пути синтетические."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core import media
from app.core.auth import Principal
from app.core.errors import Forbidden, Gone, NotFound
from app.core.identity import User


def test_sniff_image_signatures():
    assert media.sniff_image(b"GIF89a" + b"\x00" * 30) == "gif"
    assert media.sniff_image(b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 20) == "webp"
    assert media.sniff_image(b"BM" + b"\x00" * 30) == "bmp"
    assert media.sniff_image(b"*\x00" + b"\x00" * 30) == ""       # «42» little-endian — TIFF-подобное
    assert media.sniff_image(b"") == ""                            # короче сигнатуры — struct.error


def test_commit_media_files_without_pending_transaction(db):
    db.info[media._MEDIA_FILES] = {object(): SimpleNamespace(on_commit=[], on_rollback=[])}
    try:
        media._commit_media_files(db)                              # транзакции нет в реестре — выход
    finally:
        db.info.pop(media._MEDIA_FILES, None)


def test_delete_photo_files_without_ids(db):
    assert media.delete_photo_files(db, "night_item", []) is None


def _photo(db, **kw) -> media.Photo:
    p = media.Photo(kind=kw.pop("kind", "night_item"), ref_id=kw.pop("ref_id", 1),
                    filename="фото.jpg", path=kw.pop("path", ""), **kw)
    db.add(p)
    db.commit()
    return p


def _drop(db, *photos) -> None:
    db.rollback()
    for p in photos:
        db.execute(delete(media.Photo).where(media.Photo.id == p.id))
    db.commit()


def test_photo_target_outside_root_and_oserror(db, monkeypatch):
    outside = _photo(db, path="app/main.py")                       # существует, но вне хранилища
    broken = _photo(db, path="data/uploads/фото.jpg")
    try:
        assert media._photo_target(outside) is None
        monkeypatch.setattr(media.Path, "is_file",
                            lambda self: (_ for _ in ()).throw(OSError("диск отвалился")))
        assert media._photo_target(broken) is None                 # OSError — в лог, наружу None
    finally:
        _drop(db, outside, broken)


def test_delete_photo_row_without_file(db):
    p = _photo(db, path="")
    media._delete_photo_row(db, p)                                 # файла нет — только строка
    db.rollback()


def test_get_photo_file_outside_root(db):
    p = _photo(db, path="app/main.py")
    try:
        got, path, mime = media.get_photo_file(db, p.id)
        assert got.id == p.id and path is None and mime == ""
    finally:
        _drop(db, p)


def test_cleanup_photos_retention_branches(db, monkeypatch):
    monkeypatch.setattr(media, "cleanup_photos", lambda db, days=None: 0)
    assert media.media_cleanup_job(db, {}) == 0                    # нечего удалять — тихо
    monkeypatch.undo()
    monkeypatch.setattr(media, "media_limits",
                        lambda db: {"photo_retention_days": 0, "video_retention_days": 0})
    assert media.cleanup_photos(db) == 0                           # всё бессрочно
    monkeypatch.setattr(media, "media_limits",
                        lambda db: {"photo_retention_days": 1, "video_retention_days": 100})
    old_video = _photo(db, path="data/uploads/нет.jpg", media_type="video",
                       created_at=media.local_now() - dt.timedelta(days=10))
    try:
        assert media.cleanup_photos(db) == 0                       # видео ещё не доросло до 100 дней
        assert db.get(media.Photo, old_video.id).path != ""
    finally:
        _drop(db, old_video)


def test_resolve_photo_file_gone(db, admin_user):
    p = _photo(db, path="")                                        # файл удалён по сроку хранения
    try:
        with pytest.raises(Gone, match="по сроку хранения"):
            media.resolve_photo_file(db, p.id, admin_user)
    finally:
        _drop(db, p)


@pytest.fixture()
def admin_user(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


@pytest.fixture()
def employee_user(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "ivanov")), None)


def test_delete_photo_guards(db, admin_user, employee_user):
    with pytest.raises(NotFound, match="Фото не найдено"):
        media.delete_photo(db, admin_user, 10 ** 9)
    foreign = _photo(db, path="", uploaded_by=admin_user.user.id)
    try:
        with pytest.raises(Forbidden, match="только свои фото"):
            media.delete_photo(db, employee_user, foreign.id)
    finally:
        _drop(db, foreign)
