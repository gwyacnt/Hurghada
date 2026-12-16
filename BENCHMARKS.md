# Performance on one AMD desktop

Measured on Debian 13, Ryzen 5 7600X, 32 GB RAM and a Radeon RX 9070 XT with 16 GB of VRAM. All local profiles used a 16,384-token context and one request at a time. The optional Qwen3.6 backend was llama.cpp Vulkan. The other local profiles used Strata AMD HIP. No hosted service is required to run the desktop.

## Matched evaluation

| Profile | GSM8K | HumanEval | Practical | Long follow-up | All | Median | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT-6.1 Sol medium | 8/8 | 8/8 | 8/8 | 9/9 | 33/33 | 6.86 s | 241.5 s |
| Qwen4 35B A3B, high | 8/8 | 8/8 | 8/8 | 8/9 | 32/33 | 3.18 s | 136.8 s |
| Qwen4 35B A3B, low | 7/8 | 8/8 | 8/8 | 9/9 | 32/33 | 2.29 s | 103.4 s |
| Qwen4 35B A3B, off | 3/8 | 7/8 | 8/8 | 3/9 | 21/33 | 1.43 s | 68.3 s |
| Qwen3.8 Flash Next Gyro-S | 5/8 | 8/8 | 5/8 | 5/9 | 23/33 | 2.99 s | 117.1 s |
| Qwen3.6 27B Q4_K_M | 5/8 | 8/8 | 6/8 | 4/9 | 23/33 | 10.59 s | 480.9 s |

The evaluation used eight public [GSM8K test items](https://github.com/openai/grade-school-math) and eight [HumanEval](https://github.com/openai/human-eval) functions selected with Python 3.13 and seed 61216. It also used eight original short tasks and nine synthetic follow-ups at different context lengths. The tasks cover scheduling, arithmetic, revision handling, JSON, tabular data and coding. No private prompts or archived conversations are required. The sample is too small to represent the complete standard benchmarks.

Each prompt was submitted once per reported configuration. The same text was compared by SHA-256. GSM8K required the final number. The Python cases had to pass their assertions inside the same offline worker. Other cases required the requested JSON data and shape. A fenced Python or JSON block was accepted even if the answer introduced it with prose. A correct number wrapped in an unexpected object is a failure. Tools were disabled for answering. No score-based retries were used.

Local engines were already running, with temperature zero. The initial local trials used thinking off and a 1,200-token limit. The separate Qwen4 low- and high-reasoning trials used a 4,096-token limit including reasoning. These are configuration comparisons, with different output allowances. The Qwen4 trials in this table use the same UD-IQ3_XXS weights. The comparison used a separate ephemeral Codex CLI process at medium effort for each hosted request, without the user's configuration. Its elapsed time includes client startup and network delay. Some background downloads continued. Small differences should not be read as a reliable ranking.

## Token accounting

| Profile | Shared prompts | Visible output | Native input | Native output | Cached input | Reasoning output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT-6.1 Sol medium | 29,654 | 952 | 538,452 | 1,900 | 376,960 | 778 |
| Qwen4 35B A3B, high | 29,654 | 3,080 | 39,446 | 9,566 | n/a | 6,136 |
| Qwen4 35B A3B, low | 29,654 | 2,589 | 39,446 | 6,421 | n/a | 3,560 |
| Qwen4 35B A3B, off | 29,654 | 2,916 | 39,479 | 3,333 | n/a | n/a |
| Qwen3.8 Flash Next Gyro-S | 29,654 | 2,462 | 39,108 | 2,791 | n/a | n/a |
| Qwen3.6 27B Q4_K_M | 29,654 | 2,048 | 39,108 | 2,280 | n/a | n/a |

The first two numeric columns use the same [o200k_base tokenizer](https://github.com/openai/tiktoken) over submitted text and visible answers. Engine-native counters use different tokenizations. The hosted client's native input includes internal instructions, wrappers and cached input. Do not sum cached tokens or reasoning into the totals a second time. These numbers cannot directly establish API cost or subscription value.

## Additional model trials

Two additional profiles ran on the same computer, one engine at a time, with the same 33 prompt hashes and the same grading code. All original and trial verdicts were checked again against the saved outputs. The two profiles below are experiments outside the desktop installer. The earlier Qwen4 rows use IQ3. The 16,384-token trial profiles both used temperature zero and a 4,096-token output cap.

| Experimental profile | GSM8K | HumanEval | Practical | Long follow-up | All | Median | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Thinking Machines Inkling 2 Mini SQ-15 | 7/8 | 8/8 | 7/8 | 9/9 | 31/33 | 10.72 s | 443.0 s |
| Qwen4 35B A3B UD-IQ4_XS | 7/8 | 7/8 | 7/8 | 7/9 | 28/33 | 3.17 s | 160.4 s |

[Inkling 2 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) used the [Strata SQ-15 build](https://huggingface.co/strata-engine/Inkling-2-Mini-Strata/tree/main), FP16 KV cache, medium effort and a requested reasoning budget of 2,048 tokens. One practical response hit the output limit. The [Qwen4 IQ4 build](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) used high effort and INT8 KV cache. Both passed a separate function call, tool-result handling and two-color image check. The sample is too small to infer a universal quality ordering from these scores. The test did not require web research.

| Experimental profile | Shared prompts | Visible output | Native input | Native output | Reasoning output |
| --- | ---: | ---: | ---: | ---: | ---: |
| Inkling 2 Mini SQ-15 | 29,654 | 1,065 | 32,183 | 18,722 | 17,219 |
| Qwen4 UD-IQ4_XS | 29,654 | 3,145 | 39,446 | 11,468 | 7,951 |

## Separate local integration check

| Local profile | First text | Tokens | Full time | Output tokens/s | Tool call | Vision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen4 35B A3B, off | 0.51 s | 73 | 1.68 s | 43.4 | yes | yes |
| Qwen3.8 Flash Next Gyro-S | 0.60 s | 66 | 2.44 s | 27.1 | yes | yes |
| Qwen3.6 27B Q4_K_M | 1.14 s | 74 | 9.93 s | 7.5 | yes | yes |

The streaming check asked for a short explanation of rain. Output tokens per second divides the engine's completion count by the entire request duration, including input processing. The units vary by tokenizer. Tool and image columns refer to separate functional checks. The throughput checks used reasoning off. Two separate 512 x 512 SD Turbo checks took 3.04 and 4.14 seconds. The chat model stopped before image generation and was restored afterward.

## Supplemental local work check

| Profile | Unaided Work | With Python | Used Python | Median | Native input | Native output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen4 35B A3B, high | 5/6 | 4/6 | 6/6 | 8.66 s | 20,063 | 3,672 |
| Qwen4 35B A3B, low | 6/6 | 5/6 | 6/6 | 6.86 s | 17,595 | 2,779 |
| Qwen4 35B A3B, off | 4/6 | 3/6 | 5/6 | 5.51 s | n/a | n/a |
| Qwen3.8 Flash Next Gyro-S | 1/6 | 5/6 | 6/6 | 8.96 s | 23,517 | 1,600 |
| Qwen3.6 27B Q4_K_M | 1/6 | 6/6 | 6/6 | 66.22 s | 23,019 | 2,725 |

Six synthetic Work tasks were repeated in the desktop app's Data analysis mode with the sandboxed Python tool available. Each ran in a separate temporary conversation with no access to real chat records, desktop commands or project files. Total native input and output counts include tool exchanges and repeated prompts. The Qwen4 run without reasoning had one application error, scored as a miss. Its token totals are unavailable. These trials have different instructions from the unaided set. They illustrate the complete data-analysis path. They do not isolate the effect of tools alone and do not change the main scores.

The original Gyro-S configuration reserved 2 GiB for the desktop and passed 22/33 in 101.6 seconds. A separate tuning pass left 3 GiB reserved to reduce GPU memory pressure. The table above uses a full fresh run with that final setting. During focused copy checks the model sometimes dropped the end of a synthetic reference even when the API indicated a normal stop. Check identifiers and numeric results against the source.

## Reproduce

Start the chosen model from the GNOME app. From the installation directory, run the following. Substitute the current profile ID for `qwen4`. Available desktop profile IDs are `gyro`, `qwen4` and `llama`. With Qwen4 selected, use `qwen4-low` or `qwen4-high` for the separate reasoning trials. The bare `qwen4` trial turns reasoning off, regardless of desktop preference. Use a new private work directory for a new run. The runner resumes completed cases in an existing one.

```sh
cd "$HOME/.local/share/qwen-desk-kit"
umask 077
bench="$PWD/data/bench"
python3 engine/bench.py
python3 smoke.py
python3 benchmarks/compare.py qwen4 --work "$bench"
python3 benchmarks/assisted.py qwen4 --work "$bench"
```

The first run downloads pinned public datasets. The optional hosted trial needs a signed-in Codex CLI with access to the named model and consumes account usage. It transmits the public and synthetic cases to that service. Skip this command for a local-only run.

```sh
python3 benchmarks/compare.py sol --codex /path/to/codex --work "$bench"
```

For normalized counts, install the optional tokenizer separately. Its first use downloads the encoding table. List only completed profiles on the final line.

```sh
python3 -m venv "$bench/token-env"
"$bench/token-env/bin/python" -m pip install tiktoken==0.14.0
"$bench/token-env/bin/python" benchmarks/tokens.py --work "$bench" qwen4 sol
```

Keep trial answers outside your source checkout. The aggregate tables above are sufficient for comparison.

## Separate long-history check

| Case | Transcript | Local input | Sol input | Excerpts | Local | Sol | Local s | Sol s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| chat-trip | 453 | 637 | 16,261 | no | pass | pass | 2.56 | 4.27 |
| chat-date | 3,848 | 4,452 | 19,656 | no | pass | pass | 4.11 | 4.48 |
| work-credit | 514 | 707 | 16,322 | no | pass | pass | 4.21 | 4.25 |
| work-table | 2,802 | 3,278 | 18,610 | no | pass | pass | 7.07 | 5.38 |
| code-sort | 7,050 | 6,481 | 22,858 | yes | pass | pass | 10.92 | 4.70 |
| code-table | 19,693 | 6,618 | 35,501 | yes | miss | pass | 11.03 | 4.67 |
| code-range | 46,215 | 6,603 | 62,023 | yes | pass | pass | 10.52 | 6.52 |

These seven additional tasks use original synthetic conversation branches. The desktop saves each branch in a temporary SQLite database, with Qwen4 Low at the normal desktop temperature of 0.35 and tools off. Its prompt builder selects recent messages and may retrieve matching text from older turns. The optional Sol medium comparison receives the full serialized transcript and a separate instruction to answer the last message without tools. The source transcripts match by SHA-256. The system instructions, wrappers, context selection and engine tokenization differ. Compare these as two workflows. The scores do not change the main 33-case result.

Transcript is the o200k_base count of each complete serialized history including the last request. The input columns show native counts, including the hosted CLI overhead. Excerpts indicates that the desktop included selected older passages. The checks use exact JSON or synthetic Python unit tests. Qwen4 Low passed 6/7 at a median of 7.07 seconds, with 28,776 native input and 2,603 output tokens. Sol passed 7/7 at a median of 4.67 seconds, with 191,231 input and 379 output tokens. The prompts use recurring names and distinct revisions. Unrelated excerpts, missing messages and ambiguous references can make real projects harder.

With Qwen4 ready and the benchmark environment above, use a fresh work directory or the same one as the main suite. The final command is optional and consumes hosted usage.

```sh
python3 benchmarks/continuity.py qwen4-low --work "$bench"
"$bench/token-env/bin/python" benchmarks/continuity.py count --work "$bench"
python3 benchmarks/continuity.py sol --codex /path/to/codex --work "$bench"
```

## Two-mode comparison

The opt-in TrevorJS Gemma 4 12B BF16 profile ran at 16,384 tokens on llama.cpp Vulkan with 25 offloaded layers and the remaining work on the CPU. The model and projector retained all 11,959,730,224 source values. The test identified both halves of a two-color picture, issued a lookup tool call, and used its result. These are basic integration checks.

| Profile | GSM8K | HumanEval | Practical | Long follow-up | Total | Median per task |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT-6.1 Sol medium | 8/8 | 8/8 | 8/8 | 9/9 | 33/33 | 6.86 s |
| Qwen4 35B A3B IQ3 High | 8/8 | 8/8 | 8/8 | 8/9 | 32/33 | 3.18 s |
| TrevorJS Gemma 4 12B BF16 | 5/8 | 8/8 | 5/8 | 5/9 | 23/33 | 17.76 s |

These are the same 33 input texts and scoring checks as above. Gemma used native non-thinking mode, temperature zero and a 4,096-token limit. Its native counters recorded 39,208 input and 10,476 output tokens. Visible answers totaled 8,340 tokens with o200k_base. The run took 2562.7 seconds. The older Qwen and hosted comparison results were reused after checking input hashes. The different reasoning settings, tokenizers and serving stacks make this a comparison of installed profiles. The small samples cannot establish general superiority or predict image or video quality.
