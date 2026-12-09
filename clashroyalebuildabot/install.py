"""Setup, run once the bot is installed:

    clashroyalebuildabot install

Downloads Google's ADB (Android platform-tools) and the pinned OpenVINO models
into the bot's data folder (``DATA_DIR``), so the bot talks to the device
with a known copy of ADB and loads verified model weights without keeping
large binary blobs in git. Safe to run again: files that already match their
pinned version or SHA-256 are kept, and any others are replaced.

The bot installs or updates ADB and the models itself when it starts, so this
only gets them out of the way up front.
"""

import contextlib
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

import requests
from loguru import logger
from tqdm import tqdm

from clashroyalebuildabot.constants.paths import (
    ADB_DIR,
    ADB_PATH,
    DATA_DIR,
    MODELS_DIR,
)

# Pinned, so every install gets the same ADB. To update, take the version
# from https://dl.google.com/android/repository/repository2-3.xml (which
# lists each zip's SHA-1) and record each zip's SHA-256 here.
ADB_VERSION = "37.0.3"
# Google's name for each platform in the zip's file name, and its SHA-256.
ADB_ZIPS = {
    "linux": (
        "linux",
        "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1",
    ),
    "win32": (
        "win",
        "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d",
    ),
}
_ADB_PLATFORM, ADB_SHA256 = ADB_ZIPS.get(sys.platform, ADB_ZIPS["linux"])
ADB_URL = (
    "https://dl.google.com/android/repository/"
    f"platform-tools_r{ADB_VERSION}-{_ADB_PLATFORM}.zip"
)

# Pinned model weights and card embeddings, hosted on Hugging Face rather than
# committed to git. To update after retraining, upload the new files to the
# Hugging Face repo and record each file's SHA-256 (and revision) here.
MODELS_REPO = "PBatch23888/clashroyale"
MODELS_REVISION = "main"
MODELS_BASE_URL = (
    f"https://huggingface.co/{MODELS_REPO}/resolve/{MODELS_REVISION}"
)
MODEL_FILES: dict[str, str] = {
    "buttons.xml": (
        "96ac2674c1a12da0c312bf886b13b472f279ec5765d5efbf22bb7c7cdb1840f6"
    ),
    "buttons.bin": (
        "ad4f6d3cd689be20f568d394ed2ffa3994fd0e0a5605ee4298158759ade565cf"
    ),
    "card_embedder.xml": (
        "8941c3d2ba3a6600fae137a060388cc90115de0635c0545271d9e2ad594487c3"
    ),
    "card_embedder.bin": (
        "2d5fca0e31f6774caec2e8dfe8e6a5cb02a39e0374ed95917e973453ff1f4e0d"
    ),
    "card_embeddings.npz": (
        "76e024955f247d96bc788cbe7541b898715b6e55d631e48f4f70d7b887088cfc"
    ),
    "elixir_digits.xml": (
        "a79ddb3f2f37fe132932cb57933c0073f3b3671b72de6e33e77eb057a9fdc8f2"
    ),
    "elixir_digits.bin": (
        "e223440c157d8ab16c6883366e0cf22dbf0428799016bf99c8bfdf4eb4d4612f"
    ),
    "timer_digits.xml": (
        "d1769445dddf3632ebd873602b20f74f275f4bcf7e0e88323c876adab221738a"
    ),
    "timer_digits.bin": (
        "23a19eef13e92531c44bad88f7eaa9805e64a4850d586038f0c09044eb64056a"
    ),
    "tower_hp_digits.xml": (
        "d705e2602257463875310a27c32abcd4dc49a757ab6dca2d6a04a611792d2e99"
    ),
    "tower_hp_digits.bin": (
        "2d1f59590d2f4dd9d32853d18399dd5adeec48d6f7b295d723247e9f42bca22d"
    ),
    "units_tiles.xml": (
        "32f7b77bad7483fad5e3dc0242e61367625bd796f5e1a425c191929e1b8d993a"
    ),
    "units_tiles.bin": (
        "a702ff38a020beabf9ae59b6d74cbebdd87a38eb54820425dd88d4e0b2d819c8"
    ),
}


def extract_zip(
    zip_path: str | os.PathLike[str], dest: str | os.PathLike[str]
) -> None:
    """Extract a zip, keeping Unix permissions such as the executable bit.

    zipfile.extractall drops them, which leaves adb unable to run.
    """
    with zipfile.ZipFile(zip_path, "r") as zip_ref:
        for info in zip_ref.infolist():
            path = zip_ref.extract(info, dest)
            mode = (info.external_attr >> 16) & 0o777
            if mode and not info.is_dir():
                os.chmod(path, mode)


def download(url: str, path: str | os.PathLike[str], sha256: str) -> None:
    """Download ``url`` to ``path``, failing if its SHA-256 isn't
    ``sha256``."""
    digest = hashlib.sha256()
    with requests.get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        total = int(response.headers.get("content-length", 0))
        with (
            open(path, "wb") as file,
            tqdm(
                desc=f"Downloading {os.path.basename(url)}",
                total=total or None,
                unit="B",
                unit_scale=True,
                unit_divisor=1024,
            ) as pbar,
        ):
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                file.write(chunk)
                digest.update(chunk)
                pbar.update(len(chunk))
    if digest.hexdigest() != sha256:
        raise ValueError(
            f"{url} has SHA-256 {digest.hexdigest()}, expected {sha256}"
        )


def adb_installed() -> bool:
    return os.access(ADB_PATH, os.X_OK)


def installed_adb_version() -> str | None:
    """The version of the installed platform-tools, from the
    ``source.properties`` file Google ships in the zip."""
    try:
        with open(os.path.join(ADB_DIR, "source.properties")) as file:
            for line in file:
                key, _, value = line.partition("=")
                if key.strip() == "Pkg.Revision":
                    return value.strip()
    except OSError:
        pass
    return None


def adb_up_to_date() -> bool:
    return adb_installed() and installed_adb_version() == ADB_VERSION


def install_adb() -> None:
    """Install the pinned ADB, replacing any other version."""
    if os.path.isfile(ADB_PATH):
        version = installed_adb_version()
        if version == ADB_VERSION:
            # Earlier versions lost the executable bit when extracting.
            if not adb_installed():
                os.chmod(ADB_PATH, os.stat(ADB_PATH).st_mode | 0o111)
            logger.info(f"ADB {ADB_VERSION} is already installed")
            return
        logger.info(
            f"Updating ADB from {version or 'an unknown version'} "
            f"to {ADB_VERSION}"
        )
        # Stop the old server first: on Windows its running adb.exe can't
        # be deleted. A new client would restart it anyway, since the
        # versions differ.
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                [ADB_PATH, "kill-server"],
                check=False,
                capture_output=True,
                timeout=10,
            )

    # Download and extract in a temporary folder next to ADB_DIR, then move
    # the result into place in one step, so an interrupted install leaves
    # nothing behind that looks installed.
    os.makedirs(DATA_DIR, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA_DIR) as tmp:
        zip_path = os.path.join(tmp, os.path.basename(ADB_URL))
        download(ADB_URL, zip_path, ADB_SHA256)
        extract_zip(zip_path, tmp)
        # The old version, or what's left of an interrupted install.
        if os.path.exists(ADB_DIR):
            try:
                shutil.rmtree(ADB_DIR)
            except OSError as e:
                raise RuntimeError(
                    f"Couldn't remove existing ADB folder {ADB_DIR}: {e}. "
                    "Close any running adb processes and retry."
                ) from e
        # The zip holds a platform-tools folder.
        os.replace(os.path.join(tmp, "platform-tools"), ADB_DIR)
    logger.info(f"Installed ADB {ADB_VERSION} in {ADB_DIR}")


def _file_sha256(path: str | os.PathLike[str]) -> str | None:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as file:
            while chunk := file.read(1024 * 1024):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def models_installed() -> bool:
    return all(
        os.path.isfile(os.path.join(MODELS_DIR, name)) for name in MODEL_FILES
    )


def models_up_to_date() -> bool:
    return all(
        _file_sha256(os.path.join(MODELS_DIR, name)) == sha256
        for name, sha256 in MODEL_FILES.items()
    )


def install_models(base_url: str | None = None) -> None:
    """Download any missing or outdated model files into ``MODELS_DIR``."""
    url_base = (
        base_url or os.environ.get("CRBAB_MODELS_URL") or MODELS_BASE_URL
    ).rstrip("/")
    os.makedirs(MODELS_DIR, exist_ok=True)
    updated = 0
    for name, expected_sha256 in MODEL_FILES.items():
        dest = os.path.join(MODELS_DIR, name)
        if _file_sha256(dest) == expected_sha256:
            continue
        fd, tmp_path = tempfile.mkstemp(prefix=f".{name}.", dir=MODELS_DIR)
        os.close(fd)
        try:
            download(f"{url_base}/{name}", tmp_path, expected_sha256)
            os.replace(tmp_path, dest)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
            raise
        updated += 1
    pruned = _prune_stale_models()
    if updated:
        logger.info(
            f"Installed {updated} model file(s) from {MODELS_REPO} "
            f"({MODELS_REVISION}) in {MODELS_DIR}"
        )
    else:
        logger.info(
            f"Models ({MODELS_REPO}@{MODELS_REVISION}) are already up to date"
        )
    if pruned:
        logger.info(f"Removed {pruned} obsolete model file(s) in {MODELS_DIR}")


_MODEL_EXTENSIONS = (".onnx", ".xml", ".bin", ".npz")


def _prune_stale_models() -> int:
    """Remove obsolete model weight files in ``MODELS_DIR`` that are no
    longer in ``MODEL_FILES`` (e.g. legacy ``.onnx`` weights)."""
    removed = 0
    for entry in os.listdir(MODELS_DIR):
        if entry in MODEL_FILES or not entry.endswith(_MODEL_EXTENSIONS):
            continue
        path = os.path.join(MODELS_DIR, entry)
        if os.path.isfile(path):
            with contextlib.suppress(OSError):
                os.unlink(path)
                removed += 1
    return removed


def ensure_models() -> None:
    """Make sure the pinned models are in ``MODELS_DIR``, downloading them
    if needed. If an update fails while a local copy is already there, keep
    the local copy and warn."""
    if models_up_to_date():
        return
    try:
        install_models()
    except Exception as e:
        if models_installed():
            logger.warning(
                f"Couldn't update models from {MODELS_REPO} ({e}), "
                "using the installed ones"
            )
            return
        raise RuntimeError(
            f"Models aren't installed in {MODELS_DIR} and downloading them "
            f"failed: {e}. Run `clashroyalebuildabot install`."
        ) from e


def install_all() -> None:
    install_adb()
    install_models()


def main() -> None:
    install_all()


if __name__ == "__main__":
    main()
