"""Generate a recipe photo with Google's Gemini image model over plain HTTPS.

The API key comes from the GEMINI_API_KEY setting and is only ever sent in the request header; it
never appears in an error message.
"""

import base64
import http.client
import json
import urllib.error
import urllib.request
from typing import Any

from django.conf import settings

from .models import Recipe

MODEL = "gemini-3.1-flash-image"
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
# Below gunicorn's 30 s worker timeout: the web request must end with an error message, not a killed worker.
TIMEOUT = 25.0


class ImageGenerationError(Exception):
    """The image could not be generated; the message is safe to show (it never holds the key)."""


def recipe_image_prompt(recipe: Recipe, extra: str = "") -> str:
    """Build the image prompt from the recipe's title and ingredient names plus optional extra hints."""
    ingredients = ", ".join(ingredient.name for ingredient in recipe.ingredients.all())
    sentences = [
        f'An appetising, realistic food photograph of the finished dish "{recipe.title}".',
        f"Ingredients: {ingredients}." if ingredients else "",
        "Served on a plate or in a bowl as it would be eaten, shot from a slight angle,",
        "soft natural daylight, shallow depth of field, home kitchen or rustic table setting.",
        "No text, no labels, no watermark, no people, no hands.",
        extra,
    ]
    return " ".join(sentence for sentence in sentences if sentence)


def _error_message(error: urllib.error.HTTPError) -> str:
    """Return Google's error message from an error response, or the HTTP reason."""
    try:
        message = json.load(error).get("error", {}).get("message", "")
    except (ValueError, AttributeError, OSError):
        message = ""
    return str(message or error.reason).strip()


def _first_image(answer: dict[str, Any]) -> bytes | None:
    """Return the bytes of the first inline image in a generateContent answer, if any."""
    for candidate in answer.get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data") or {}
            if inline.get("data"):
                return base64.b64decode(inline["data"])
    return None


def generate_image(prompt: str) -> bytes:
    """Send the prompt to Gemini and return the raw bytes of the generated image.

    Raises ImageGenerationError when GEMINI_API_KEY is empty, on HTTP errors (with the status and
    Google's message, e.g. 429 when the quota is used up), when Google cannot be reached, or when
    the answer holds no image.
    """
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise ImageGenerationError("GEMINI_API_KEY is not set.")
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "4:3"}},
    }
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        raise ImageGenerationError(f"Gemini API error {error.code}: {_error_message(error)}") from None
    except (OSError, http.client.HTTPException, ValueError) as error:
        reason = getattr(error, "reason", error)
        raise ImageGenerationError(f"Gemini API not reachable or answer unreadable: {reason}") from None
    image = _first_image(answer)
    if image is None:
        reasons = [candidate.get("finishReason") for candidate in answer.get("candidates", [])]
        raise ImageGenerationError(f"Gemini returned no image (finish reasons: {reasons}).")
    return image
