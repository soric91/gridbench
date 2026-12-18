"""Errors shared by the plant services."""

from __future__ import annotations


class PlantError(Exception):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status
