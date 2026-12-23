"""Compute paired similarities only. No test labels are used to fit a model."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .data import MODEL, MODEL_REV, REVISION, rows


def main():
    import torch
    import transformers
    from transformers import AutoModel, AutoTokenizer

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    cli.add_argument("--offline", action="store_true")
    args = cli.parse_args()
    torch.manual_seed(73129)
    torch.set_num_threads(2)
    options = dict(revision=MODEL_REV, local_files_only=args.offline, trust_remote_code=False)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, **options)
    encoder = AutoModel.from_pretrained(MODEL, use_safetensors=True, **options)
    encoder.to(args.device).eval()
    device = torch.cuda.get_device_name() if args.device == "cuda" else "CPU"
    result = dict(model=MODEL, revision=MODEL_REV, data=REVISION, torch=torch.__version__,
                  transformers=transformers.__version__, device=device, scores={})
    with torch.inference_mode():
        for split in ["validation", "test"]:
            samples = rows(args.cache, split)
            scores = []
            for i in range(0, len(samples), 64):
                texts = [item[k] for item in samples[i:i+64] for k in ("sentence1", "sentence2")]
                batch = tokenizer(texts, padding=True, truncation=True, max_length=256,
                                  return_tensors="pt").to(args.device)
                states = encoder(**batch).last_hidden_state.float()
                mask = batch.attention_mask.unsqueeze(-1)
                mean = (states * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1)
                unit = torch.nn.functional.normalize(mean, p=2, dim=1)
                scores.extend((unit[::2] * unit[1::2]).sum(dim=1).cpu().tolist())
            result["scores"][split] = scores
    print(json.dumps(result))


if __name__ == "__main__":
    main()
