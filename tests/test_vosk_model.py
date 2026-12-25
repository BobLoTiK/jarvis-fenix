"""Загрузка модели Vosk: официальный сайт, зеркало и проверка SHA-256."""

import zipfile

import pytest

from jarvis import model


def _write_archive(path):
    with zipfile.ZipFile(path, "w") as archive:
        for name in model.REQUIRED_MODEL_FILES:
            archive.writestr(f"{model.MODEL_NAME}/{name}", "payload:" + name)


def _setup_target(tmp_path, monkeypatch):
    models = tmp_path / "program" / "models"
    models.mkdir(parents=True)
    monkeypatch.setattr(model.paths, "program_models_dir", lambda: models)
    return models


def test_model_sources_primary_is_official_and_mirror_is_pinned():
    assert model.MODEL_SOURCES[0] == (model.MODEL_URL, None)
    assert model.MODEL_URL.startswith("https://alphacephei.com/")
    url, digest = model.MODEL_SOURCES[1]
    assert url == model.MODEL_MIRROR_URL
    assert url != model.MODEL_URL and url.startswith("https://")
    assert len(digest) == 64
    int(digest, 16)
    assert digest == model.MODEL_MIRROR_SHA256


def test_ensure_model_falls_back_to_mirror_when_primary_fails(tmp_path, monkeypatch):
    models = _setup_target(tmp_path, monkeypatch)
    calls = []

    def urlretrieve(url, path, reporthook=None):
        calls.append(url)
        if url == "https://primary.invalid/model.zip":
            raise TimeoutError("primary timed out")
        _write_archive(path)

    monkeypatch.setattr(model.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(model, "MODEL_SOURCES", (
        ("https://primary.invalid/model.zip", None),
        ("https://mirror.invalid/model.zip", None),
    ))

    result = model.ensure_model()

    assert result == models / model.MODEL_NAME
    assert model.model_is_ready(result)
    assert calls == [
        "https://primary.invalid/model.zip",
        "https://mirror.invalid/model.zip",
    ]


def test_ensure_model_rejects_mirror_with_wrong_hash(tmp_path, monkeypatch):
    models = _setup_target(tmp_path, monkeypatch)
    calls = []

    def urlretrieve(url, path, reporthook=None):
        calls.append(url)
        _write_archive(path)

    monkeypatch.setattr(model.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(model, "MODEL_SOURCES", (
        ("https://bad-mirror.invalid/model.zip", "0" * 64),
        ("https://good-mirror.invalid/model.zip", None),
    ))

    result = model.ensure_model()

    assert result == models / model.MODEL_NAME
    assert model.model_is_ready(result)
    assert calls == [
        "https://bad-mirror.invalid/model.zip",
        "https://good-mirror.invalid/model.zip",
    ]


def test_ensure_model_reports_all_sources_failed(tmp_path, monkeypatch):
    models = _setup_target(tmp_path, monkeypatch)
    calls = []

    def urlretrieve(url, path, reporthook=None):
        calls.append(url)
        raise TimeoutError("no route")

    monkeypatch.setattr(model.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(model, "MODEL_SOURCES", (
        ("https://primary.invalid/model.zip", None),
        ("https://mirror.invalid/model.zip", None),
    ))

    with pytest.raises(RuntimeError, match="ни с одного адреса"):
        model.ensure_model()

    assert calls == [
        "https://primary.invalid/model.zip",
        "https://mirror.invalid/model.zip",
    ]
    assert not (models / model.MODEL_NAME).exists()
    assert list(models.iterdir()) == []
