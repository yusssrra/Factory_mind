"""Answer-quality (faithfulness) evaluation of the assistant - beyond retrieval hit-rate.

    python -m scripts.evaluate_answers                 # uses data/eval/answers.jsonl
    python -m scripts.evaluate_answers --judge         # + LLM-as-judge groundedness score (needs a generative LLM)

Metrics
  fact_recall        share of expected facts (numbers, part numbers, key phrases) present in the answer
  citation_coverage  share of answer sentences/bullets that carry at least one [n] citation
  citation_support   share of cited sentences whose cited passage(s) contain most of the sentence's content words
                     (a lexical groundedness check that needs no LLM)
  refusal_accuracy   out-of-scope questions answered with "not in the knowledge base" and no citations
  judge_groundedness optional: an LLM rates 1-5 whether every claim is supported by the cited passages
"""
from __future__ import annotations

import argparse
import json
import re

from app.config import settings
from app.llm import Message, get_llm
from app.rag.embeddings import normalise
from app.rag.pipeline import get_rag

JUDGE = """Rate from 1 (unsupported) to 5 (fully supported) whether EVERY factual claim in the ANSWER is supported by the
numbered PASSAGES it cites. Reply with JSON {"score": n, "reason": "..."}.

PASSAGES:
{passages}

ANSWER:
{answer}"""


def _units(text: str) -> list[str]:
    """Answer lines/bullets (citations sit at the end of a bullet). Numbered steps under a cited
    "Procedure ... [n]:" header inherit the header's citation."""
    out, inherit = [], ""
    for line in text.splitlines():
        line = line.strip(" -*")
        if len(line) < 15 or line.startswith("("):
            continue
        cites = " ".join(re.findall(r"\[\d+\]", line))
        if line.rstrip().endswith(":") or line.lower().startswith("procedure"):
            inherit = cites
            continue
        if re.match(r"^\d+[.)]\s", line) and not cites and inherit:
            line += " " + inherit
        out.append(line)
    return out


def evaluate(judge: bool = False, file: str = "answers.jsonl") -> dict:
    items = [json.loads(l) for l in (settings.data_dir / "eval" / file).read_text(encoding="utf-8").splitlines() if l.strip()]
    rag, llm = get_rag(), get_llm()
    recall, coverage, support, refusals, judged = [], [], [], [], []
    for it in items:
        from sqlmodel import Session

        from app.db.models import Asset
        from app.db.session import engine

        asset_type = None
        if it.get("asset_id"):
            with Session(engine) as s:
                a = s.get(Asset, it["asset_id"])
                asset_type = a.asset_type if a else None
        ans = rag.answer(it["question"], asset_type=asset_type, asset_id=it.get("asset_id"))
        if it.get("out_of_scope"):
            ok = ans.confidence == "none" and not ans.citations
            refusals.append(ok)
            print(f"{'OK ' if ok else 'BAD'} refusal  {it['question']}")
            continue
        found = [f for f in it["expected"] if f.lower() in ans.answer.lower()]
        recall.append(len(found) / len(it["expected"]))
        sents = _units(ans.answer)
        cited = [s for s in sents if re.search(r"\[\d+\]", s)]
        coverage.append(len(cited) / len(sents) if sents else 0)
        passages = {c.n: c for c in ans.citations}
        sup = []
        for s in cited:
            nums = [int(n) for n in re.findall(r"\[(\d+)\]", s) if int(n) in passages]
            words = set(normalise(re.sub(r"\[\d+\]", "", s)))
            if not words or not nums:
                continue
            hits = _hits_cache(rag, it, asset_type)
            text = " ".join(hits[n - 1].chunk.text if n <= len(hits) else passages[n].snippet for n in nums)
            ptoks = set(normalise(text))
            sup.append(len(words & ptoks) / len(words) >= 0.6)
        support.append(sum(sup) / len(sup) if sup else 0)
        if judge and llm.is_generative:
            ctx = "\n\n".join(f"[{c.n}] {c.snippet}" for c in ans.citations)
            r = llm.chat_json([Message("user", JUDGE.format(passages=ctx, answer=ans.answer))])
            if r and "score" in r:
                judged.append(float(r["score"]))
        print(f"recall {recall[-1]:.0%}  coverage {coverage[-1]:.0%}  support {support[-1]:.0%}  {it['question']}")
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731
    out = {"provider": llm.primary.name, "fact_recall": mean(recall), "citation_coverage": mean(coverage),
           "citation_support": mean(support), "refusal_accuracy": mean([1.0 if r else 0.0 for r in refusals]),
           "judge_groundedness_1to5": mean(judged), "n": len(items)}
    print(json.dumps(out, indent=2))
    return out


_cache: dict = {}


def _hits_cache(rag, it, asset_type):
    key = (it["question"], asset_type)
    if key not in _cache:
        _cache[key] = rag.prepare(it["question"], asset_type=asset_type, asset_id=it.get("asset_id")).hits
    return _cache[key]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", action="store_true")
    evaluate(judge=ap.parse_args().judge)
