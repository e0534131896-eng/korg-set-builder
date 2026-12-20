"""English Help topics for Korg Pa600 Set Builder."""

from .topics_editing import TOPICS_EDITING
from .topics_getting_started import TOPICS_GETTING_STARTED
from .topics_reference import TOPICS_REFERENCE

TOPICS_EN = [
    *TOPICS_GETTING_STARTED,
    *TOPICS_EDITING,
    *TOPICS_REFERENCE,
]

__all__ = ["TOPICS_EN"]
