"""Errors that carry a plain sentence for the person, shared by the converter and the Windows HEIC reader."""


class ConvertError(Exception):
    """An error whose message is a plain sentence that can be shown to the person as it is."""
