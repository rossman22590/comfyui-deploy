"""External LoRA Stack: apply any number of LoRAs from one API input.

`lora_url` takes a comma-separated (or newline-separated) list. Each entry is
either an http(s) URL, downloaded once and cached by URL, or the name of a LoRA
already in the loras folder. They are applied in order to MODEL and CLIP.
An empty list passes MODEL and CLIP through unchanged, so the stack is optional.

Optional `lora_strengths` is a matching comma-separated list of numbers; missing
entries reuse the last strength given (default 1.0).
"""

import hashlib
import json
import os
import struct

import folder_paths

SEPARATORS = [",", "\n"]


def split_entries(value):
    """Turn the API value (string or list) into a clean list of entries."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value]
    else:
        text = str(value)
        for sep in SEPARATORS[1:]:
            text = text.replace(sep, SEPARATORS[0])
        items = text.split(SEPARATORS[0])
    return [item.strip() for item in items if item and item.strip()]


def parse_strengths(value, count):
    """Strength per entry; pad with the last value given, default 1.0."""
    strengths = []
    for item in split_entries(value):
        try:
            strengths.append(float(item))
        except ValueError:
            raise ValueError(f"LoRA strength '{item}' is not a number")
    if not strengths:
        strengths = [1.0]
    while len(strengths) < count:
        strengths.append(strengths[-1])
    return strengths[:count]


def cached_name(url):
    """Stable file name per URL, so a LoRA is downloaded once, not every run."""
    return "ext_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:20] + ".safetensors"


def looks_like_safetensors(path):
    """A .safetensors file starts with an 8-byte header length, then JSON."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) < 8:
                return False
            (header_len,) = struct.unpack("<Q", head)
            if header_len <= 0 or header_len > 100 * 1024 * 1024:
                return False
            json.loads(f.read(header_len))
            return True
    except Exception:
        return False


def download_lora(url, bearer_token=None):
    """Download `url` into the loras folder (once) and return its LoRA name."""
    import requests

    name = cached_name(url)
    folder = folder_paths.folder_names_and_paths["loras"][0][0]
    destination = os.path.join(folder, name)
    if os.path.exists(destination) and looks_like_safetensors(destination):
        print(f"[LoRA stack] cached: {name}")
        return name

    headers = {"User-Agent": "Mozilla/5.0"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"

    temp_path = destination + ".part"
    print(f"[LoRA stack] downloading to {name}")
    with requests.get(url, headers=headers, stream=True, allow_redirects=True, timeout=(15, 600)) as response:
        if response.status_code != 200:
            raise RuntimeError(f"LoRA download failed: HTTP {response.status_code} for entry {name}")
        content_type = response.headers.get("Content-Type", "")
        if "text/html" in content_type:
            raise RuntimeError(f"LoRA download returned a web page, not a file ({name}); check the link")
        with open(temp_path, "wb") as out:
            for chunk in response.iter_content(chunk_size=8 * 1024 * 1024):
                if chunk:
                    out.write(chunk)

    if not looks_like_safetensors(temp_path):
        os.remove(temp_path)
        raise RuntimeError(f"LoRA download is not a .safetensors file ({name}); check the link")
    os.replace(temp_path, destination)
    return name


class ComfyUIDeployExternalLoraStack:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "model": ("MODEL",),
                "clip": ("CLIP",),
                "input_id": (
                    "STRING",
                    {"multiline": False, "default": "lora_urls"},
                ),
            },
            "optional": {
                "lora_url": (
                    "STRING",
                    {"multiline": True, "default": ""},
                ),
                "lora_strengths": (
                    "STRING",
                    {"multiline": False, "default": "1.0"},
                ),
                "display_name": (
                    "STRING",
                    {"multiline": False, "default": ""},
                ),
                "description": (
                    "STRING",
                    {"multiline": True, "default": ""},
                ),
                "bearer_token": (
                    "STRING",
                    {"multiline": False, "default": ""},
                ),
            },
        }

    RETURN_TYPES = ("MODEL", "CLIP")
    RETURN_NAMES = ("MODEL", "CLIP")
    FUNCTION = "run"
    CATEGORY = "🔗ComfyDeploy"

    def run(
        self,
        model,
        clip,
        input_id,
        lora_url=None,
        lora_strengths=None,
        display_name=None,
        description=None,
        bearer_token=None,
    ):
        from nodes import LoraLoader

        entries = split_entries(lora_url)
        if not entries:
            print("[LoRA stack] no LoRAs given; passing model through")
            return (model, clip)

        strengths = parse_strengths(lora_strengths, len(entries))
        loader = LoraLoader()
        for entry, strength in zip(entries, strengths):
            if entry.startswith("http://") or entry.startswith("https://"):
                name = download_lora(entry, bearer_token)
            else:
                name = entry
                if name not in folder_paths.get_filename_list("loras"):
                    raise RuntimeError(f"LoRA '{name}' is not in the loras folder")
            print(f"[LoRA stack] applying {name} at {strength}")
            model, clip = loader.load_lora(model, clip, name, strength, strength)
        return (model, clip)


NODE_CLASS_MAPPINGS = {"ComfyUIDeployExternalLoraStack": ComfyUIDeployExternalLoraStack}
NODE_DISPLAY_NAME_MAPPINGS = {
    "ComfyUIDeployExternalLoraStack": "External LoRA Stack (ComfyUI Deploy)"
}
