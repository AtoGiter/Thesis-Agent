"""Errors shared by every layer."""


class ConfigError(Exception):
    """A configuration file is missing or wrong. The message is plain English for the owner."""
