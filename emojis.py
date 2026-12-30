"""Takes emojis out of what Nova says, shows and puts on the clipboard.

The model is told not to use them, but small models forget. Accents, punctuation and signs
like the degree, euro, trademark and music signs stay. The emojis here are written as codes.
"""
import re

# Always an emoji: smileys, objects, flags, skin colours, hearts, weather, zodiac, tick boxes...
# Not the music signs (266x), plain ticks and crosses, or other signs that belong in normal text.
_ALWAYS = ("\U0001F000-\U0001FAFF\u231A\u231B\u23E9-\u23F3\u23F8-\u23FA\u25FD\u25FE"
           "\u2600-\u2668\u2670-\u2712\u2714\u2716\u271D\u2721\u2728\u2733\u2734\u2744\u2747"
           "\u274C\u274E\u2753-\u2755\u2757\u2763\u2764\u2795-\u2797\u27A1\u27B0\u27BF"
           "\u2B1B\u2B1C\u2B50\u2B55"
           "\uD800-\uDFFF")              # half of an emoji, if the model stopped in the middle of one
# Arrows and shapes: normal text, unless the code for "show this as an emoji" (FE0F) comes after them
_SOMETIMES = ("\u2194-\u2199\u21A9\u21AA\u23CF\u24C2\u25AA\u25AB\u25B6\u25C0\u25FB\u25FC"
              "\u2934\u2935\u2B05-\u2B07\u3030\u303D\u3297\u3299")
# What can come after an emoji and belongs to it: how to show it, "joined to the next one", regions
_TAIL = "\uFE0E\uFE0F\u200D\u20E3\U000E0020-\U000E007F"

_EMOJI = f"(?:[{_ALWAYS}]|[{_SOMETIMES}]\uFE0F|(?<=\u200D)[{_SOMETIMES}])[{_TAIL}]*"
EMOJIS = f"(?:{_EMOJI})+"
_WITH_SPACES = re.compile(rf"(\s*){EMOJIS}(?:\s*{EMOJIS})*(\s*)")
_KEYCAP = re.compile("([0-9#*])\uFE0F?\u20E3(\\w)?")      # a number in a box: keep the number


# In code, a sign like a star, a tick or a playing card stays, because the program may need it. Only what
# is always shown as a coloured picture goes (Unicode calls that Emoji_Presentation), or has the code for it
_PICTURES = ("\u231A\u231B\u23E9-\u23EC\u23F0\u23F3\u25FD\u25FE\u2614\u2615\u2648-\u2653\u267F\u2693\u26A1"
             "\u26AA\u26AB\u26BD\u26BE\u26C4\u26C5\u26CE\u26D4\u26EA\u26F2\u26F3\u26F5\u26FA\u26FD\u2705"
             "\u270A\u270B\u2728\u274C\u274E\u2753-\u2755\u2757\u2795-\u2797\u27B0\u27BF\u2B1B\u2B1C\u2B50\u2B55"
             "\U0001F004\U0001F0CF\U0001F18E\U0001F191-\U0001F19A\U0001F1E6-\U0001F1FF\U0001F201\U0001F21A"
             "\U0001F22F\U0001F232-\U0001F236\U0001F238-\U0001F23A\U0001F250\U0001F251\U0001F300-\U0001F64F"
             "\U0001F680-\U0001F6FF\U0001F7E0-\U0001F7EB\U0001F7F0\U0001F90C-\U0001F9FF\U0001FA70-\U0001FAFF"
             "\uD800-\uDFFF")
_SIGN = f"[{_ALWAYS}{_SOMETIMES}]"
_IN_CODE = re.compile(f"(?:[{_PICTURES}](?!\uFE0E)|{_SIGN}\uFE0F)[{_TAIL}]*(?:(?<=\u200D){_SIGN}[{_TAIL}]*)*"
                      "|(?<=[0-9#*])\uFE0F?\u20E3")


def from_code(code):
    """The code without emojis. Everything else stays exactly as it is: spaces and brackets matter there."""
    return _IN_CODE.sub("", code)


def _gap(match):
    """What stays where the emojis were: nothing, or the space or new line that was next to them."""
    text, (before, after) = match.string, match.groups()
    left, right = text[:match.start()][-1:], text[match.end():]
    if not left or not right or left in "([{\u201C":
        return ""
    if before and re.match(r"[.,)\]}\u2026](?!\w)", right):
        return ""
    if before and not after and right[0] in "!?;:\"'\u201D\u00BB":
        return ""
    if not before and not after:
        return " " if left.isalnum() and right[0].isalnum() else ""
    return next((space for space in re.findall(r"\s+", match[0]) if "\n" in space), " ")


def strip(text):
    """The text without emojis. "" if there was nothing else in it."""
    clean = _KEYCAP.sub(lambda m: m[1] + (" " + m[2] if m[2] else ""), text)
    clean = _WITH_SPACES.sub(_gap, clean).replace("\uFE0F", "")
    return clean if clean == text or re.search(r"\w", clean) else ""
