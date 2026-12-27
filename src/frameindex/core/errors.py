"""Exceptions raised by the public API."""


class FrameIndexError(Exception):
    """Base class for FrameIndex failures that are not plain filesystem errors."""


class UnsupportedFormatError(FrameIndexError):
    """The file type is not one FrameIndex can decode."""


class MissingCodecError(UnsupportedFormatError):
    """The file type is supported, but its optional decoder is not installed."""


class DecodeError(FrameIndexError):
    """The file was read but could not be decoded."""


class SourceChangedError(OSError):
    """A source file changed while it was being read."""
