"""Local Qwen2.5-0.5B-Instruct, 4-bit NF4 for both training and evaluation."""
import json
import os
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'


def load(path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    if not Path(path).is_dir() or not torch.cuda.is_available():
        raise RuntimeError('Provide a local model directory and a CUDA GPU')
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4',
                               bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    model = AutoModelForCausalLM.from_pretrained(path, local_files_only=True, torch_dtype=dtype,
                                                 device_map={'': 0}, quantization_config=quant)
    return tokenizer, model


def prompt(tokenizer, payload, limit):
    # Keep JSON and path arrays intact when a traceback exceeds the budget.
    value = payload.copy()
    while True:
        messages = [{'role': 'user', 'content': json.dumps(value, ensure_ascii=False)}]
        ids = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True)
        if len(ids) <= limit:
            return ids
        key = max(('issue', 'log'), key=lambda k: len(value[k]))
        size = len(value[key]) * 3 // 4
        if not size:
            raise ValueError('path arrays exceed prompt budget; increase --prompt-tokens')
        value[key] = value[key][-size:] if key == 'log' else value[key][:size]


def encode(tokenizer, case, limit, answer_limit):
    if not set(case['output']['suspect_files']).issubset(case['input']['candidates']):
        raise ValueError('training gold files must be present in retrieved candidates')
    prefix = prompt(tokenizer, case['input'], limit)
    answer = tokenizer.encode(json.dumps(case['output'], ensure_ascii=False), add_special_tokens=False)
    answer.append(tokenizer.eos_token_id)
    if len(answer) > answer_limit:
        raise ValueError('target exceeds --answer-tokens; refusing to truncate JSON')
    tokens = prefix + answer
    return {'input_ids': tokens, 'attention_mask': [1] * len(tokens),
            'labels': [-100] * len(prefix) + answer}


def arguments(parser):
    parser.add_argument('model', help='local Qwen2.5-0.5B-Instruct directory')
    parser.add_argument('data', type=Path)
    parser.add_argument('adapter', type=Path)
    parser.add_argument('--prompt-tokens', type=int, default=1536)
    parser.add_argument('--answer-tokens', type=int, default=350)
    return parser.parse_args()
