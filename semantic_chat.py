"""Offline question routing with the cached all-MiniLM-L6-v2 encoder."""
from pathlib import Path
import re

SNAPSHOT = (Path.home() / ".cache/huggingface/hub/models--sentence-transformers--all-MiniLM-L6-v2"
            / "snapshots/c9745ed1d9f207416be6d2e6f8de32d1f16199bf")
EXAMPLES = {
    "transfer": ("Who received this payment?", "What was the amount sent?", "Who is the customer and counterparty?",
                 "Where did the money go?", "What time was the wire sent?"),
    "trigger": ("Why was this flagged?", "What triggered this alert?", "What is the risk score?"),
    "history": ("What was the earlier account activity?", "Show prior credits and debits",
                "How much money came in before this?", "Who funded the transfer?", "Show the previous deposits"),
    "checks": ("What should I verify next?", "Which documents should I request?", "How should I investigate this?",
               "What should I look into next?"),
    "screen": ("What KYC information is missing?", "Are there any screening matches?", "Who owns the business?",
               "What do the news reports say?", "Explain the identity check", "Explain screening", "What is missing?"),
}


class Semantic:
    name = "all-MiniLM-L6-v2"

    def __init__(self, path=SNAPSHOT):
        import torch
        from safetensors.torch import load_file
        from tokenizers import Tokenizer

        torch.set_num_threads(min(4, torch.get_num_threads()))
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self.weights = load_file(str(path / "model.safetensors"), device="cpu")
        self.labels = [label for label, phrases in EXAMPLES.items() for _ in phrases]
        self.examples = self.encode([q for phrases in EXAMPLES.values() for q in phrases])

    def encode(self, texts):
        """BERT forward pass for the pinned six-layer, 12-head snapshot, then masked mean pooling."""
        import torch
        from torch.nn import functional as f

        tokens = self.tokenizer.encode_batch(texts)
        ids = torch.tensor([t.ids for t in tokens])
        mask = torch.tensor([t.attention_mask for t in tokens], dtype=torch.bool)
        w = self.weights

        def norm(x, key):
            return f.layer_norm(x, (384,), w[key+".weight"], w[key+".bias"], 1e-12)

        def linear(x, key):
            return f.linear(x, w[key+".weight"], w[key+".bias"])

        with torch.inference_mode():
            x = norm(w["embeddings.word_embeddings.weight"][ids]
                     + w["embeddings.position_embeddings.weight"][:ids.size(1)]
                     + w["embeddings.token_type_embeddings.weight"][0], "embeddings.LayerNorm")
            for i in range(6):
                layer = f"encoder.layer.{i}."
                qkv = [linear(x, layer+"attention.self."+key).unflatten(-1, (12,32)).transpose(1,2)
                       for key in ("query","key","value")]
                attention = f.scaled_dot_product_attention(*qkv, attn_mask=mask[:,None,None,:])
                x = norm(x + linear(attention.transpose(1,2).flatten(2), layer+"attention.output.dense"),
                         layer+"attention.output.LayerNorm")
                hidden = f.gelu(linear(x, layer+"intermediate.dense"))
                x = norm(x + linear(hidden, layer+"output.dense"), layer+"output.LayerNorm")
            return f.normalize((x * mask.unsqueeze(-1)).sum(1), dim=1)

    def select(self, question, previous, card, packet, facts):
        if re.search(r"\b(approve|submit|reject|freeze|block|close|send|file)\b", question, re.I):
            return []
        if previous and re.fullmatch(r"(more|tell me more|explain that|show details)[?.! ]*", question, re.I):
            question = previous
        scores = (self.encode([question]) @ self.examples.T)[0]
        index = int(scores.argmax())
        if scores[index].item() < 0.43:
            return []
        label = self.labels[index]
        checks = list(range(len(facts)-len(card["checks"]), len(facts)))
        if label == "checks":
            return checks
        if packet:
            return {"transfer":[0], "trigger":[1, *checks],
                    "history":list(range(2, 3 + min(5, len(packet["timeline"]))))}.get(label, [])
        if label in ("screen","trigger"):
            return list(range(min(6, len(card["evidence"]))))
        return []
