"""Revision-scoped chat downloads; no caller-supplied paths or project-directory archives."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile


_REVISION = re.compile(r"[0-9a-f]{12}")
_VARIANT = re.compile(r"[0-9a-f]{24}")
_FIXED = {
    "scene-json": ("scene.json", "application/json"),
    "viewer-html": ("scene.html", "text/html"),
    "revision-json": ("revision.json", "application/json"),
    "preview-png": ("preview/preview.png", "image/png"),
    "video-mp4": ("video/scene.mp4", "video/mp4"),
    "video-preview-png": ("video/preview.png", "image/png"),
    "prompt-txt": ("prompt.txt", "text/plain"),
    "video-prompt-txt": ("video/prompt.txt", "text/plain"),
}
_DEPTH = {
    "depth-preview": ("depth.png", "image/png"),
    "depth-16": ("depth-16.png", "image/png"),
    "depth-metadata": ("depth.json", "application/json"),
    "depth-video": ("depth.mp4", "video/mp4"),
}


def _root(path: Path) -> Path:
    path = Path(path).absolute()
    if path != path.resolve() or not path.is_dir():
        raise ValueError("A revisão precisa existir sem vínculos simbólicos no caminho.")
    if path.parent.name != "revisions" or not _REVISION.fullmatch(path.name):
        raise ValueError("Informe a pasta de uma revisão identificada, não uma pasta arbitrária.")
    return path


def _plain(path: Path) -> Path:
    if path != path.resolve():
        raise ValueError("Downloads não aceitam vínculos simbólicos.")
    return path


def _open_directory(path: Path) -> int:
    """Walk every directory without following links, including an exchanged ancestor."""
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:]:
            following = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = following
        return descriptor
    except OSError as exc:
        os.close(descriptor)
        raise ValueError("Não foi possível abrir o caminho de download sem vínculos simbólicos.") from exc


@contextmanager
def _source(root: Path, relative: Path):
    if relative.is_absolute() or not relative.parts or any(part in {".", ".."} for part in relative.parts):
        raise ValueError("Arquivo fora do escopo da revisão.")
    directory = _open_directory(root)
    descriptor = None
    try:
        for part in relative.parts[:-1]:
            following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = following
        descriptor = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("O download precisa ser um arquivo regular.")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = None
            yield handle
    except OSError as exc:
        raise ValueError("Não foi possível ler o download sem vínculos simbólicos.") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(directory)


def _entry(root: Path, relative: str, mime: str) -> dict | None:
    path = _plain(root / relative)
    if not path.exists():
        return None
    with _source(root, Path(relative)) as handle:
        size = os.fstat(handle.fileno()).st_size
    return {"path": path, "mimeType": mime, "name": path.name, "size": size}


def _variants(root: Path, folder: str):
    parent = _plain(root / folder)
    if not parent.exists():
        return
    if not parent.is_dir():
        raise ValueError("A pasta de exportações precisa ser um diretório regular.")
    for child in sorted(parent.iterdir()):
        if _VARIANT.fullmatch(child.name):
            _plain(child)
            if child.is_dir():
                yield child.name


def collect_artifacts(revision_path: Path) -> dict[str, dict]:
    """List only known generated artifacts. This never creates or exposes arbitrary files."""
    root = _root(revision_path)
    local_vehicles = False
    if (root / 'scene.json').is_file():
        with _source(root, Path('scene.json')) as source:
            spec = json.load(source)
        local_vehicles = any(item.get('kind') == 'library_vehicle' for item in spec.get('objects', []))
    entries = {}
    for key, (relative, mime) in _FIXED.items():
        if local_vehicles and key == 'viewer-html':
            continue  # The local viewer embeds licensed GLBs; only baked outputs may be downloaded.
        if entry := _entry(root, relative, mime):
            entries[key] = entry
    for variant in _variants(root, "depth"):
        for key, (name, mime) in _DEPTH.items():
            if entry := _entry(root, f"depth/{variant}/{name}", mime):
                entries[f"{key}-{variant}"] = entry
    for variant in _variants(root, "chat-preview"):
        for key, name, mime in (("chat-preview", "preview.png", "image/png"),
                                ("chat-video", "scene.mp4", "video/mp4"),
                                ("chat-prompt", "prompt.txt", "text/plain")):
            if entry := _entry(root, f"chat-preview/{variant}/{name}", mime):
                entries[f"{key}-{variant}"] = entry
    return entries


def _digest(handle) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def _manifest(root: Path, entries: dict[str, dict]) -> dict:
    files = []
    for key, entry in sorted(entries.items()):
        relative = entry["path"].relative_to(root)
        with _source(root, relative) as handle:
            size = os.fstat(handle.fileno()).st_size
            digest = _digest(handle)
        files.append({"id": key, "path": relative.as_posix(), "mimeType": entry["mimeType"], "size": size, "sha256": digest})
    return {"version": "low-poly-project/1", "revision": root.name, "files": files}


def _manifest_digest(manifest: dict) -> str:
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _cached(root: Path, manifest: dict) -> bool:
    archive = _plain(root / "downloads" / "project.zip")
    metadata = _plain(root / "downloads" / "project.zip.json")
    if not archive.is_file() or not metadata.is_file():
        return False
    try:
        with _source(root, metadata.relative_to(root)) as handle:
            saved = json.load(handle)
        if saved["source_sha256"] != _manifest_digest(manifest):
            return False
        with _source(root, archive.relative_to(root)) as handle:
            if saved["archive_sha256"] != _digest(handle):
                return False
            handle.seek(0)
            with zipfile.ZipFile(handle) as zipped:
                names = [item["path"] for item in manifest["files"]] + ["LOW_POLY_DOWNLOAD.json"]
                if sorted(zipped.namelist()) != sorted(names) or zipped.testzip() is not None:
                    return False
                if json.loads(zipped.read("LOW_POLY_DOWNLOAD.json")) != manifest:
                    return False
        return True
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
        return False


def archive_revision(revision_path: Path) -> dict:
    """Create a portable ZIP of the selected revision, excluding neighboring scenes and runtime data."""
    root = _root(revision_path)
    destination = _plain(root / "downloads")
    destination.mkdir(exist_ok=True)
    lock = _open_directory(destination)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for attempt in range(3):
            entries = collect_artifacts(root)
            if "scene-json" not in entries or "revision-json" not in entries:
                raise ValueError("A revisão precisa conter scene.json e revision.json para ser arquivada.")
            manifest = _manifest(root, entries)
            if _cached(root, manifest):
                break
            with tempfile.TemporaryDirectory(prefix=".archive-", dir=destination) as temporary:
                stage = Path(temporary)
                archive = stage / "project.zip"
                changed = False
                with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
                    for item in manifest["files"]:
                        relative = Path(item["path"])
                        info = zipfile.ZipInfo(relative.as_posix())
                        info.compress_type = zipfile.ZIP_STORED if relative.suffix in {".png", ".mp4"} else zipfile.ZIP_DEFLATED
                        info.external_attr = (stat.S_IFREG | 0o644) << 16
                        with _source(root, relative) as source, zipped.open(info, "w", force_zip64=True) as output:
                            digest = hashlib.sha256()
                            for block in iter(lambda: source.read(1024 * 1024), b""):
                                digest.update(block)
                                output.write(block)
                            changed |= digest.hexdigest() != item["sha256"]
                    zipped.writestr("LOW_POLY_DOWNLOAD.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
                # Render outputs can be published while the archive is being built. Never cache a mixed snapshot.
                if changed or _manifest(root, collect_artifacts(root)) != manifest:
                    continue
                with archive.open("rb") as handle:
                    metadata = {"source_sha256": _manifest_digest(manifest), "archive_sha256": _digest(handle)}
                (stage / "project.zip.json").write_text(json.dumps(metadata), encoding="utf-8")
                _plain(destination / "project.zip")
                _plain(destination / "project.zip.json")
                archive.replace(destination / "project.zip")
                (stage / "project.zip.json").replace(destination / "project.zip.json")
                break
        else:
            raise RuntimeError("As exportações mudaram durante o arquivamento. Solicite o ZIP novamente após o render terminar.")
    finally:
        os.close(lock)
    entry = _entry(root, "downloads/project.zip", "application/zip")
    return {**entry, "name": f"project-{root.name}.zip"}


def get_artifact(revision_path: Path, artifact_id: str) -> dict:
    """Resolve an exact advertised ID; a pathname, URI, or unknown ID never becomes a file lookup."""
    if not isinstance(artifact_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", artifact_id):
        raise ValueError("Identificador de arquivo inválido.")
    if artifact_id == "project-zip":
        return archive_revision(revision_path)
    entry = collect_artifacts(revision_path).get(artifact_id)
    if entry is None:
        raise ValueError("Este arquivo ainda não está disponível nesta revisão.")
    return entry


def read_artifact(revision_path: Path, artifact_id: str) -> bytes:
    """Read the exact scoped file without following an exchanged file or parent-directory symlink."""
    root = _root(revision_path)
    entry = get_artifact(root, artifact_id)
    with _source(root, entry["path"].relative_to(root)) as handle:
        return handle.read()
