import hashlib
import os
import stat
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Never, Self

import pytest

from clashroyalebuildabot import install
from clashroyalebuildabot.install import extract_zip


def test_extract_zip_keeps_executable_bit(tmp_path: Path) -> None:
    zip_path = tmp_path / "tools.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        exe = zipfile.ZipInfo("platform-tools/adb")
        exe.external_attr = (stat.S_IFREG | 0o755) << 16
        zf.writestr(exe, "binary")
        zf.writestr("platform-tools/NOTICE.txt", "text")

    extract_zip(zip_path, tmp_path / "out")

    assert os.access(tmp_path / "out/platform-tools/adb", os.X_OK)
    notice = tmp_path / "out/platform-tools/NOTICE.txt"
    assert notice.read_text() == "text"


def _fake_platform_tools(
    path: Path, version: str = install.ADB_VERSION
) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        exe = zipfile.ZipInfo("platform-tools/adb")
        exe.external_attr = (stat.S_IFREG | 0o755) << 16
        zf.writestr(exe, "binary")
        zf.writestr(
            "platform-tools/source.properties",
            f"Pkg.UserSrc=false\nPkg.Revision={version}\n",
        )


class _FakeResponse:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.headers = {"content-length": str(len(data))}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def raise_for_status(self) -> None:
        pass

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        for i in range(0, len(self.data), chunk_size):
            yield self.data[i : i + chunk_size]


def _patch_install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, data: bytes, sha256: str
) -> Path:
    adb_dir = tmp_path / "platform-tools"
    monkeypatch.setattr(install, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(install, "ADB_DIR", str(adb_dir))
    monkeypatch.setattr(install, "ADB_PATH", str(adb_dir / "adb"))
    monkeypatch.setattr(install, "ADB_SHA256", sha256)
    monkeypatch.setattr(
        install.requests, "get", lambda *a, **k: _FakeResponse(data)
    )
    return adb_dir


def test_install_adb_moves_platform_tools_into_place(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    src = tmp_path / "src.zip"
    _fake_platform_tools(src)
    data = src.read_bytes()
    adb_dir = _patch_install(
        monkeypatch, tmp_path, data, hashlib.sha256(data).hexdigest()
    )
    # Left over from an interrupted install by an earlier version.
    adb_dir.mkdir()
    (adb_dir / "NOTICE.txt").write_text("partial")

    install.install_adb()

    assert install.adb_installed()
    assert not (adb_dir / "NOTICE.txt").exists()
    # Only the source zip and the installed folder are left.
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "platform-tools",
        "src.zip",
    ]


def test_install_adb_rejects_wrong_checksum(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    src = tmp_path / "src.zip"
    _fake_platform_tools(src)
    adb_dir = _patch_install(monkeypatch, tmp_path, src.read_bytes(), "0")

    with pytest.raises(ValueError, match="SHA-256"):
        install.install_adb()

    assert not adb_dir.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.zip"]


def test_emulator_installs_missing_adb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from clashroyalebuildabot import emulator
    from clashroyalebuildabot.utils.error_handling import WikifiedError

    calls = []
    monkeypatch.setattr(emulator, "adb_up_to_date", lambda: False)
    monkeypatch.setattr(emulator, "adb_installed", lambda: False)
    monkeypatch.setattr(emulator, "install_adb", lambda: calls.append(1))
    emulator.Emulator.__new__(emulator.Emulator)._check_adb()
    assert calls == [1]

    def fail() -> Never:
        raise OSError("no internet")

    monkeypatch.setattr(emulator, "install_adb", fail)
    with pytest.raises(WikifiedError, match="no internet"):
        emulator.Emulator.__new__(emulator.Emulator)._check_adb()


def test_install_adb_replaces_other_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    src = tmp_path / "src.zip"
    _fake_platform_tools(src)
    data = src.read_bytes()
    adb_dir = _patch_install(
        monkeypatch, tmp_path, data, hashlib.sha256(data).hexdigest()
    )
    extract_zip(_old_zip(tmp_path), tmp_path)
    assert install.installed_adb_version() == "1.0.0"
    assert not install.adb_up_to_date()

    install.install_adb()

    assert install.installed_adb_version() == install.ADB_VERSION
    assert install.adb_up_to_date()
    assert (adb_dir / "adb").read_text() == "binary"


def test_install_adb_keeps_current_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    src = tmp_path / "src.zip"
    _fake_platform_tools(src)
    _patch_install(monkeypatch, tmp_path, b"", "0")
    extract_zip(src, tmp_path)

    def no_download(*args: object, **kwargs: object) -> Never:
        raise AssertionError("downloaded an installed version")

    monkeypatch.setattr(install.requests, "get", no_download)
    install.install_adb()
    assert install.adb_up_to_date()


def test_emulator_keeps_old_adb_if_update_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from clashroyalebuildabot import emulator

    def fail() -> Never:
        raise OSError("no internet")

    monkeypatch.setattr(emulator, "adb_up_to_date", lambda: False)
    monkeypatch.setattr(emulator, "adb_installed", lambda: True)
    monkeypatch.setattr(emulator, "install_adb", fail)
    emulator.Emulator.__new__(emulator.Emulator)._check_adb()


def _old_zip(tmp_path: Path) -> Path:
    path = tmp_path / "old" / "old.zip"
    path.parent.mkdir()
    with zipfile.ZipFile(path, "w") as zf:
        exe = zipfile.ZipInfo("platform-tools/adb")
        exe.external_attr = (stat.S_IFREG | 0o755) << 16
        zf.writestr(exe, "old binary")
        zf.writestr("platform-tools/source.properties", "Pkg.Revision=1.0.0\n")
    return path


def _patch_models(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    payloads: dict[str, bytes],
    sha_overrides: dict[str, str] | None = None,
) -> tuple[Path, list[str]]:
    models_dir = tmp_path / "models"
    manifest = {
        name: (sha_overrides or {}).get(name, hashlib.sha256(data).hexdigest())
        for name, data in payloads.items()
    }
    requested: list[str] = []

    def fake_get(url: str, *args: object, **kwargs: object) -> _FakeResponse:
        requested.append(url)
        name = url.rsplit("/", 1)[-1]
        return _FakeResponse(payloads[name])

    monkeypatch.setattr(install, "MODELS_DIR", str(models_dir))
    monkeypatch.setattr(install, "MODEL_FILES", manifest)
    monkeypatch.setattr(install.requests, "get", fake_get)
    return models_dir, requested


def test_install_models_downloads_and_verifies_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payloads = {"a.onnx": b"model-a", "b.npz": b"embed-b"}
    models_dir, requested = _patch_models(monkeypatch, tmp_path, payloads)

    assert not install.models_installed()
    assert not install.models_up_to_date()

    install.install_models("https://example.test/models")

    assert install.models_installed()
    assert install.models_up_to_date()
    assert (models_dir / "a.onnx").read_bytes() == b"model-a"
    assert (models_dir / "b.npz").read_bytes() == b"embed-b"
    assert requested == [
        "https://example.test/models/a.onnx",
        "https://example.test/models/b.npz",
    ]


def test_install_models_skips_up_to_date_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payloads = {"a.onnx": b"model-a", "b.npz": b"embed-b"}
    models_dir, requested = _patch_models(monkeypatch, tmp_path, payloads)
    models_dir.mkdir()
    (models_dir / "a.onnx").write_bytes(b"model-a")

    install.install_models("https://example.test/models")

    assert requested == ["https://example.test/models/b.npz"]
    assert install.models_up_to_date()


def test_install_models_rejects_wrong_checksum(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payloads = {"a.onnx": b"model-a"}
    models_dir, _ = _patch_models(
        monkeypatch, tmp_path, payloads, sha_overrides={"a.onnx": "0" * 64}
    )

    with pytest.raises(ValueError, match="SHA-256"):
        install.install_models("https://example.test/models")

    assert not (models_dir / "a.onnx").exists()
    assert list(models_dir.iterdir()) == []


def test_ensure_models_keeps_local_copy_when_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payloads = {"a.onnx": b"new-model"}
    models_dir, _ = _patch_models(monkeypatch, tmp_path, payloads)
    models_dir.mkdir()
    (models_dir / "a.onnx").write_bytes(b"old-model")

    def fail(*args: object, **kwargs: object) -> Never:
        raise OSError("no internet")

    monkeypatch.setattr(install, "install_models", fail)
    install.ensure_models()
    assert (models_dir / "a.onnx").read_bytes() == b"old-model"


def test_ensure_models_raises_when_missing_and_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_models(monkeypatch, tmp_path, {"a.onnx": b"model-a"})

    def fail(*args: object, **kwargs: object) -> Never:
        raise OSError("no internet")

    monkeypatch.setattr(install, "install_models", fail)
    with pytest.raises(RuntimeError, match="no internet"):
        install.ensure_models()


def test_install_models_prunes_obsolete_weights_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payloads = {"a.xml": b"xml", "a.bin": b"bin"}
    models_dir, _ = _patch_models(monkeypatch, tmp_path, payloads)
    models_dir.mkdir()
    (models_dir / "legacy.onnx").write_bytes(b"old-onnx")
    (models_dir / "notes.txt").write_text("keep me", encoding="utf-8")

    install.install_models("https://example.test/models")

    assert not (models_dir / "legacy.onnx").exists()
    assert (models_dir / "notes.txt").read_text(encoding="utf-8") == "keep me"
    assert (models_dir / "a.xml").read_bytes() == b"xml"
    assert (models_dir / "a.bin").read_bytes() == b"bin"
