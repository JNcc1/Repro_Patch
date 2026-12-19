"""Train a local QLoRA adapter on the training split only."""
import argparse
from data import rows
from runtime import arguments, encode, load


def main():
    args = arguments(argparse.ArgumentParser(description=__doc__))
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import DataCollatorForSeq2Seq, Trainer, TrainingArguments, set_seed

    set_seed(42)
    tokenizer, model = load(args.model)
    samples = list(rows(args.data, lambda case: encode(tokenizer, case, args.prompt_tokens,
                                                       args.answer_tokens)))
    if not samples:
        raise ValueError('empty training split')
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model)
    config = LoraConfig(task_type='CAUSAL_LM', r=8, lora_alpha=16, lora_dropout=0.05,
                        target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj'])
    model = get_peft_model(model, config)
    bf16 = torch.cuda.is_bf16_supported()
    options = TrainingArguments(output_dir=str(args.adapter), report_to='none', save_strategy='no',
                                per_device_train_batch_size=1, gradient_accumulation_steps=8,
                                learning_rate=2e-4, num_train_epochs=3, logging_steps=1,
                                bf16=bf16, fp16=not bf16, optim='adamw_torch')
    trainer = Trainer(model=model, args=options, train_dataset=samples,
                      data_collator=DataCollatorForSeq2Seq(tokenizer, label_pad_token_id=-100))
    trainer.train()
    model.save_pretrained(args.adapter, safe_serialization=True)


if __name__ == '__main__':
    main()
