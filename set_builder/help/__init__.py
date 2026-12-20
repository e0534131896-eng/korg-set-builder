"""In-app offline Hebrew Help system and About dialog."""

from .catalog import HELP_TOPICS, find_topic, render_topic_html, search_topics
from .help_dialog import AboutDialog, HelpDialog

__all__ = [
    "AboutDialog",
    "HELP_TOPICS",
    "HelpDialog",
    "find_topic",
    "render_topic_html",
    "search_topics",
]
