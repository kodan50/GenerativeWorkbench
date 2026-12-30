"""Documented triggers and metadata-derived candidates, with their evidence."""

import json
import re
from pathlib import Path

from .metadata import COMMAS, datasets, load_json

# The whole last segment of a key must name a trigger, so that settings such
# as "keyword_dropout_rate" are not mistaken for one.
_TRIGGER_KEY = re.compile(
    r"(?:^|[._ ])(?:ss_)?(?:trigger(?:[_ ]?(?:word|phrase)s?)?"
    r"|activation[_ ]?(?:text|tag|word|phrase)s?"
    r"|trained[_ ]?words?)$", re.IGNORECASE)

# Sidecar files written by common model managers, next to the model.
_SIDECARS = (".civitai.info", ".cm-info.json", ".json", ".info",
             ".preview.json", ".txt")
_MAX_TEXT = 16 * 1024
_MAX_PHRASE = 80
_MAX_SIDECAR = 8 * 1024 * 1024
_REPEATS = re.compile(r"^\d+_(.+)$")


def split_phrases(value):
    """Turn a metadata value (string, list or JSON list) into phrases."""
    value = load_json(value)
    if isinstance(value, list):
        # Each list entry may itself be a comma-separated prompt fragment.
        return _unique(p for item in value if isinstance(item, str)
                       for p in split_phrases(item))
    if not isinstance(value, str):
        return []
    items = (item.strip() for item in COMMAS.split(value.replace("\n", ",")))
    return _unique(i for i in items if i and i.lower() != "none")


def _unique(items):
    return list(dict.fromkeys(items))


def documented_in_metadata(metadata):
    found = []
    for key, value in metadata.items():
        if _TRIGGER_KEY.search(key):
            found += [{"phrase": p, "source": f"metadata {key}"}
                      for p in split_phrases(value)]
    return found


def _json_triggers(data, depth=0):
    """(key, phrase) for trigger fields at any depth."""
    if depth > 6:
        return
    if isinstance(data, dict):
        for key, value in data.items():
            if _TRIGGER_KEY.search(str(key)):
                for phrase in split_phrases(value):
                    yield key, phrase
            else:
                yield from _json_triggers(value, depth + 1)
    elif isinstance(data, list):
        for value in data:
            yield from _json_triggers(value, depth + 1)


def documented_in_sidecars(model_path):
    """
    Return (triggers, warnings) from files named after the model.

    A .txt file is read as a list of trigger phrases, one per line or comma
    separated. Files that look like prose are skipped.
    """
    found, warnings = [], []
    model_path = Path(model_path)
    for suffix in _SIDECARS:
        path = model_path.with_name(model_path.stem + suffix)
        if not path.is_file():
            continue
        is_text = suffix == ".txt"
        try:
            if path.stat().st_size > (_MAX_TEXT if is_text else _MAX_SIDECAR):
                raise ValueError("file is too large")
            text = path.read_text(encoding="utf-8-sig")
            data = None if is_text else json.loads(text)
        except (OSError, ValueError, RecursionError) as exc:
            warnings.append(f"Could not read {path.name}: {exc}")
            continue
        if is_text:
            phrases = split_phrases(text)
            if any(len(p) > _MAX_PHRASE for p in phrases):
                warnings.append(f"{path.name} looks like notes, not a list of "
                                "trigger phrases; not used.")
                continue
            found += [{"phrase": p, "source": path.name} for p in phrases]
        else:
            found += [{"phrase": p, "source": f"{path.name} ({key})"}
                      for key, p in _json_triggers(data)]
    unique = {}
    for item in found:
        unique.setdefault(item["phrase"], item)
    return list(unique.values()), warnings


def candidates_from_datasets(metadata, known=()):
    """
    Kohya names dataset folders "<repeats>_<instance> <class>". A phrase from
    that name is worth testing; it is never treated as confirmed.
    """
    result = {}
    skip = {phrase.lower() for phrase in known}
    for dataset in datasets(metadata):
        match = _REPEATS.match(dataset["name"])
        if not match:
            continue
        name = match.group(1).strip()
        words = name.split()
        tagged = [t for t in dataset["tags"]
                  if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", name)]
        # Prefer tags that occur in the folder name; else its first word.
        for phrase in tagged or words[:1]:
            if phrase.lower() in skip or phrase.lower() in result:
                continue
            evidence = [f"appears in dataset folder name '{dataset['name']}'"]
            count = dataset["tags"].get(phrase)
            if count and dataset["images"]:
                evidence.append(
                    f"tagged {count:g} times across {dataset['images']} images")
            result[phrase.lower()] = {"phrase": phrase, "evidence": evidence}
    return list(result.values())
