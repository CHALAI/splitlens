"""Fetch or verify the same pinned PAWS-Wiki files without redistributing them."""

from __future__ import annotations
import hashlib
from pathlib import Path
from urllib.request import urlopen

REVISION = "161ece9501cf0a11f3e48bd356eaa82de46d6a09"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REV = "c9745ed1d9f207416be6d2e6f8de32d1f16199bf"
SHA256 = {
    "train": "8dc9ad3e5f30ad9a86b290fe236d528ef23a5751fec9a35d99cbacf68ba277cf",
    "validation": "7760d829453764ba342a6f562809a8ed21c2c3eec3fd9ffa544089f145d42f6d",
    "test": "ae342ff12bb84b84b95f468abf5db6cb7c7bd578271299fe9c99be75b8132f4d",
}


def rows(folder: Path, split: str):
    import pyarrow.parquet as pq

    path = folder / (split + ".parquet")
    if not path.exists():
        url = (f"https://huggingface.co/datasets/google-research-datasets/paws/resolve/{REVISION}/"
               f"labeled_final/{split}-00000-of-00001.parquet")
        with urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SHA256[split]:
            raise ValueError("Unexpected PAWS file digest.")
        folder.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as dst:
            dst.write(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256[split]:
        raise ValueError("Wrong dataset revision in cache.")
    table = pq.read_table(path, columns=["sentence1", "sentence2", "label"])
    if len(table) != (49401 if split == "train" else 8000):
        raise ValueError("Unexpected split length.")
    return table.to_pylist()
