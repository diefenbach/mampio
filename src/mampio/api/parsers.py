"""The parser of the JSON bodies the REST API receives."""

from typing import Any

from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser

from mampio.validation import check_json_depth


class SafeJSONParser(JSONParser):
    """DRF's JSON parser, except that JSON nested too deeply answers 400 like other unreadable JSON."""

    def parse(self, stream, media_type=None, parser_context=None) -> Any:
        """Return the parsed body; raises ParseError when it cannot be read."""
        try:
            value = super().parse(stream, media_type, parser_context)
            check_json_depth(value)
        except (RecursionError, ValueError):
            raise ParseError("The JSON is nested too deeply.") from None
        return value
