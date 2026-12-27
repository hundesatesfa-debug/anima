"""AI orchestration for story-to-video production.

This package owns planning, provider abstraction, and job state. It delegates
scene validation and rendering to the existing AnimateMe engine.
"""

from .production import ProductionManager
from .providers import ProviderConfig, ProviderStore
from .schemas import StoryRequest

__all__ = ["ProductionManager", "ProviderConfig", "ProviderStore", "StoryRequest"]
