"""Shared text/JSON access for the local Codex CLI."""
import json
import re

from .. import codex_cli


def request_text(prompt, *, reference_images=None):
    return codex_cli.request(prompt, references=codex_cli.text_references(reference_images))


def extract_json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(text).strip())
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("Không tìm thấy JSON trong kết quả.")
    return json.loads(text[start:end + 1])


def configured():
    return codex_cli.enabled()
