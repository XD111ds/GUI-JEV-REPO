import base64
import hashlib
import io
from collections import OrderedDict

from PIL import Image

IMAGE_SIZE = {"shortest_edge": 65536, "longest_edge": 2097152}


class ImageCache:
    def __init__(self, max_bytes=128 * 1024**2):
        self.max_bytes = max_bytes
        self.bytes = 0
        self.items = OrderedDict()

    def decode(self, values):
        if not isinstance(values, list) or not 1 <= len(values) <= 5:
            raise ValueError("Expected current screenshot plus at most four past screenshots")
        images, identifiers = [], []
        hits = 0
        for value in values:
            if value.startswith("data:"):
                value = value.split(",", 1)[1]
            raw = base64.b64decode(value, validate=True)
            key = hashlib.sha256(raw).hexdigest()
            image = self.items.pop(key, None)
            if image is None:
                with Image.open(io.BytesIO(raw)) as source:
                    image = source.convert("RGB")
                size = image.width * image.height * 3
                if size <= self.max_bytes:
                    while self.items and self.bytes + size > self.max_bytes:
                        _, old = self.items.popitem(last=False)
                        self.bytes -= old.width * old.height * 3
                    self.items[key] = image
                    self.bytes += size
            else:
                self.items[key] = image
                hits += 1
            images.append(image)
            identifiers.append("gui-jev-image-sha256:" + key)
        return images, identifiers, hits


def image_grids(images, processor):
    from transformers.models.qwen2_vl.image_processing_qwen2_vl import smart_resize

    if not processor.do_resize:
        raise ValueError("Native pointer image geometry requires do_resize=True")
    grids = []
    for image in images:
        h, w = smart_resize(
            image.height,
            image.width,
            factor=processor.patch_size * processor.merge_size,
            min_pixels=IMAGE_SIZE["shortest_edge"],
            max_pixels=IMAGE_SIZE["longest_edge"],
        )
        grids.append([1, h // processor.patch_size, w // processor.patch_size])
    return grids
