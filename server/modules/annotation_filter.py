"""Send-time conversion of the author's emoji and v5 tags; stored text is never touched."""
from __future__ import annotations

import re

from server.modules.draft_validation import strip_draft_emojis
from server.modules.expression_vocabulary import FREE_TAG_PATTERN, SCOPE_TAGS

FREE_TAG_MARKUP = re.compile(r"\[" + FREE_TAG_PATTERN.pattern.removeprefix("^").removesuffix("$") + r"\]")
SCOPE_MARKUP = re.compile(r"</?(?:" + "|".join(SCOPE_TAGS) + r")>")


def strip_v5_markup(text: str) -> str:
    """Remove v5 free tags and scope markers; the enclosed words stay."""
    return SCOPE_MARKUP.sub("", FREE_TAG_MARKUP.sub("", text))


def text_for_model(text: str, expression_control: str) -> str:
    """Return a copy of text that the selected model understands.

    "tags" models cannot read emoji, so emoji are removed. Every other model
    (emoji models) cannot read v5 markup, so free tags and scope markers are
    removed while the enclosed words stay.
    """
    if expression_control == "tags":
        return strip_draft_emojis(text)
    return strip_v5_markup(text)
