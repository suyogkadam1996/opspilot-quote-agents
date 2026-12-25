"""The one place that talks to an AI. Every worker uses it.

OpsPilot never calls Groq or Gemini itself. It asks Sentinel, our AI gateway, which
picks the model, switches to a backup, hides email addresses and phone numbers, and
refuses attacks: https://github.com/suyogkadam1996/sentinel-llm-gateway

An AI answers in free text, but our code needs exact fields. So we
  1. ask for JSON (data in a fixed shape),
  2. check it with a Pydantic model,
  3. if it is wrong, say what was wrong and ask ONE more time,
  4. if it is still wrong, stop with a clear error. We never continue with a guess.
"""

import json
import os
from typing import TypeVar

import openai
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

Shape = TypeVar("Shape", bound=BaseModel)


class AIUnavailable(Exception):
    """No usable answer: Sentinel is off, every AI failed, or the answer had the wrong shape."""


class MessageRefused(Exception):
    """Sentinel thinks the text is an attack. Never ask again: a person must look at it."""


def connect() -> openai.OpenAI:
    """Open the connection to Sentinel. The address and key come from .env."""
    load_dotenv()
    url, key = os.environ.get("SENTINEL_URL"), os.environ.get("SENTINEL_API_KEY")
    if not url or not key:
        raise AIUnavailable("Sentinel is not set up. Run:  bash scripts/start_sentinel.sh")
    # max_retries=0: Sentinel already tries the backup models.
    return openai.OpenAI(base_url=url, api_key=key, timeout=60, max_retries=0)


def ask_for_data(client, instructions: str, text: str, shape: type[Shape],
                 already_checked: bool = False) -> Shape:
    """Ask the AI to turn text into data. Returns a checked object of the given shape.

    already_checked: this text passed Sentinel's attack detector in an earlier call, so one more
    check would only use up our free limit. Sentinel's fixed rules always run.
    """
    messages = [
        {"role": "system", "content": instructions},
        # The email stays in its own message, apart from our instructions, so Sentinel's
        # attack check reads exactly what the stranger wrote.
        {"role": "user", "content": text},
    ]
    problem = ""
    for attempt in (1, 2):
        # The second message is only our own correction; the email was checked the first time.
        skip = already_checked or (attempt == 2 and len(messages) > 2)
        headers = {"x-sentinel-attack-check": "skip"} if skip else {}
        try:
            response = client.chat.completions.create(
                model="auto",
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0,  # reading should give the same result every time
                extra_headers=headers,
            )
        except openai.BadRequestError as error:
            if error.code == "attack_blocked":
                raise MessageRefused("Sentinel refused this text as a possible attack.") from error
            problem = "the AI could not write valid JSON"
            continue
        except openai.AuthenticationError as error:
            raise AIUnavailable("Sentinel does not know our key. Check .env.") from error
        except openai.APIConnectionError as error:  # also covers "took too long"
            raise AIUnavailable("Can't reach Sentinel. Is it running?") from error
        except openai.APIStatusError as error:
            raise AIUnavailable(f"Sentinel could not answer: {error.message}") from error

        answer = response.choices[0].message.content or ""
        try:
            return shape.model_validate(json.loads(answer))
        except json.JSONDecodeError:
            problem = "it was not valid JSON"
        except ValidationError as error:
            # Only the field names and reasons, not the values: those came from a stranger.
            problem = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['type']}" for e in error.errors()
            )
        messages += [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": f"Problem with your answer: {problem}. Send the corrected JSON only."},
        ]
    raise AIUnavailable(f"The AI's answer was not usable twice ({problem}).")
