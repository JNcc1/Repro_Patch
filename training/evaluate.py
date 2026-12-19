"""Greedy Base vs Adapter evaluation on identical held-out prompts."""
import argparse
import json
from data import diagnosis, rows
from runtime import arguments, load, prompt


def score(raw, gold, payload=None):
    result = dict(schema_valid=0, grounded=0, hit_at_1=0, hit_at_3=0, mrr=0, failure_type_accuracy=0)
    try:
        pred = diagnosis(json.loads(raw))
    except (ValueError, KeyError, TypeError):
        return result
    result['schema_valid'] = 1
    if payload is not None and (not pred['suspect_files'] or
            not set(pred['suspect_files']).issubset(payload['candidates']) or
            any(snippet not in payload['log'] for snippet in pred['evidence'])):
        return result
    result['grounded'] = 1
    result['failure_type_accuracy'] = int(pred['failure_type'] == gold['failure_type'])
    for rank, path in enumerate(pred['suspect_files'], 1):
        if path in gold['suspect_files']:
            result.update(hit_at_1=int(rank == 1), hit_at_3=int(rank <= 3), mrr=1 / rank)
            break
    return result


def evaluate(model, tokenizer, cases, args):
    import torch
    model.eval()
    totals = {}
    with torch.inference_mode():
        for case in cases:
            ids = prompt(tokenizer, case['input'], args.prompt_tokens)
            inputs = torch.tensor([ids], device=model.device)
            generated = model.generate(input_ids=inputs, attention_mask=torch.ones_like(inputs),
                                       do_sample=False, max_new_tokens=args.answer_tokens,
                                       pad_token_id=tokenizer.pad_token_id)
            raw = tokenizer.decode(generated[0, len(ids):], skip_special_tokens=True)
            for name, value in score(raw, case['output'], case['input']).items():
                totals[name] = totals.get(name, 0) + value
    return {name: total / len(cases) for name, total in totals.items()}


def main():
    args = arguments(argparse.ArgumentParser(description=__doc__))
    from peft import PeftModel
    cases = list(rows(args.data, lambda x: x))
    if not cases or not args.adapter.is_dir():
        raise ValueError('need nonempty test split and local adapter directory')
    tokenizer, model = load(args.model)
    base = evaluate(model, tokenizer, cases, args)
    tuned = PeftModel.from_pretrained(model, str(args.adapter), local_files_only=True)
    adapter = evaluate(tuned, tokenizer, cases, args)
    print(json.dumps({'cases': len(cases), 'base': base, 'adapter': adapter}, indent=2))


if __name__ == '__main__':
    main()
