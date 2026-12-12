from __future__ import annotations

from .hosted_contract import gallery_names_args
from .manifest import LaunchManifest


def kinos_library_args(m: LaunchManifest) -> list[str]:
    args = []
    if m.media.main_funestra_library_sources:
        args += ["--kino-folders", m.media.main_funestra_library_sources]
    metadata_folder = m.regen.metadata_folder
    if metadata_folder is not None:
        args += ["--metadata-dir", str(metadata_folder)]
    return args + gallery_names_args(m.runtime.origenerator_dir)
