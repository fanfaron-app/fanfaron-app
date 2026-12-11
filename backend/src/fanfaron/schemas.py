"""Base models for what the API sends and receives.

Deliberately free of dependencies: any import from `fanfaron.routers.<module>`
also runs `routers/__init__.py`, which imports every router — so a service that
reached in there for a base class closed a loop back onto itself and left the
worker unable to start. The base classes live here instead, where the services
that declare their own response models can reach them without touching the
router package.
"""

from pydantic import BaseModel, ConfigDict


class DocModel(BaseModel):
    """Base model with attribute docstrings enabled."""

    model_config = ConfigDict(use_attribute_docstrings=True)
