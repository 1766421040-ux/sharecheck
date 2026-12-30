"""Local MLX worker. Outputs text records only, without database access."""
import json
from pathlib import Path
import sys
from time import perf_counter_ns


def send(row):
    print(json.dumps(row, ensure_ascii=False, allow_nan=False), flush=True)


def main():
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler

    started = perf_counter_ns()
    model, tokenizer = load(
        str(Path(sys.argv[1]).resolve(strict=True)),
        tokenizer_config={"local_files_only": True, "trust_remote_code": False},
    )
    send({"load_ms": (perf_counter_ns() - started) // 1_000_000})
    for line in sys.stdin:
        record = json.loads(line)
        options = record["decode"]
        mx.random.seed(options["seed"])
        prompt = tokenizer.apply_chat_template(
            record["messages"], tools=[], tokenize=False,
            add_generation_prompt=True, enable_thinking=options["enable_thinking"],
        )
        if not prompt.endswith("<think>\n\n</think>\n\n"):
            raise ValueError("Non-thinking template not found")
        encoded = tokenizer.encode(prompt, add_special_tokens=False)
        sampler = make_sampler(temp=options["temperature"])
        start = perf_counter_ns()
        parts = []
        response = None
        for response in stream_generate(
            model, tokenizer, prompt=encoded, sampler=sampler, max_tokens=options["max_tokens"],
        ):
            parts.append(response.text)
        elapsed = (perf_counter_ns() - start) // 1_000_000
        if response is None or response.prompt_tokens != len(encoded):
            raise ValueError("Missing or inconsistent MLX counters")
        send({
            "prompt": prompt, "raw": "".join(parts), "finish": response.finish_reason,
            "input_tokens": response.prompt_tokens, "output_tokens": response.generation_tokens,
            "inference_ms": elapsed,
        })


if __name__ == "__main__":
    main()
