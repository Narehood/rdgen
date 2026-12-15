"""Restore packaging source while excluding generated SDK cache links."""

from pathlib import PurePosixPath
import sys
import tarfile

GENERATED = {'ephemeral', '.plugin_symlinks', '.dart_tool'}


def source_filter(member, destination):
    if GENERATED.intersection(PurePosixPath(member.name).parts):
        return None
    return tarfile.data_filter(member, destination)


def extract(source, destination):
    with tarfile.open(source) as archive:
        archive.extractall(destination, filter=source_filter)


if __name__ == '__main__':
    extract(sys.argv[1], sys.argv[2])
