# Upstream projects and credits

The original work here is the desktop shell, orchestration, import adapters, tool wrappers, mobile pairing and wake protocol, integration tests and setup scripts. Work began with an incomplete local HTML shell. The published package contains no original user data, third-party model weights, bundled repositories or proprietary fonts. It uses upstream tools in place or downloads them from their publishers.

| Source | Contribution |
| --- | --- |
| [Niko1221 and Strata contributors](https://github.com/Niko1221/Strata) | Signed [v0.2.32 distribution](https://github.com/Niko1221/Strata/releases/tag/v0.2.32), Terminal 0.1.82 and engine 0.1.81. See [models](https://github.com/Niko1221/Strata/blob/main/docs/MODELS.md) and [AMD HIP](https://github.com/Niko1221/Strata/blob/main/docs/AMD_HIP.md). |
| [Qwen team](https://huggingface.co/Qwen), [AgentionAI](https://huggingface.co/agentionai/Qwen3.8-Flash-Next-Gyro-GGUF) and [Unsloth](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) | Base models, Gyro-S and Qwen4 GGUF quantizations and matching vision components. |
| [Georgi Gerganov and ggml-org](https://github.com/ggml-org/llama.cpp), [LM Studio](https://lmstudio.ai/) and [LM Studio Community](https://huggingface.co/lmstudio-community) | Optional existing llama.cpp Vulkan runtime and Qwen3.6 fallback. No LM Studio binary is distributed. |
| [Georgi Gerganov and whisper.cpp contributors](https://github.com/ggml-org/whisper.cpp), [OpenAI Whisper](https://github.com/openai/whisper) and [GGML weights](https://huggingface.co/ggerganov/whisper.cpp) | Local speech recognition. [eSpeak NG](https://github.com/espeak-ng/espeak-ng) provides read-aloud. |
| [Leejet and stable-diffusion.cpp contributors](https://github.com/leejet/stable-diffusion.cpp) and [Stability AI](https://huggingface.co/stabilityai/sd-turbo) | Vulkan image generation and SD Turbo. Review the [model card and usage restrictions](https://huggingface.co/stabilityai/sd-turbo) before downloading, especially for commercial use. |
| [GNOME GTK](https://www.gtk.org/), [WebKitGTK](https://webkitgtk.org/), [Debian](https://www.debian.org/) and [systemd](https://systemd.io/) | Desktop window, rendering, packages and service integration. The theme uses platform fonts. |
| [Bubblewrap](https://github.com/containers/bubblewrap), [libseccomp](https://github.com/seccomp/libseccomp), [Tesseract](https://github.com/tesseract-ocr/tesseract) and [Poppler](https://poppler.freedesktop.org/) | Disposable workers, syscall filtering, OCR and PDF extraction. |
| [Python](https://www.python.org/) and the maintainers of [these pinned packages](packaging/requirements.txt) | Analysis and documents, including pandas, NumPy, Pillow, openpyxl, python-docx, python-pptx, pypdf and ReportLab. The host application also uses Requests, Beautiful Soup, cryptography and markdown-it-py. |
| [Tailscale](https://tailscale.com/), [Android Open Source Project](https://source.android.com/) and [Android SDK](https://developer.android.com/tools) | Private network connectivity, Android framework and build tools. |
| [Open WebUI](https://github.com/open-webui/open-webui), [OpenAI](https://openai.com/) | Compatible history sources. Their hosted tools, accounts and interfaces are not included. |
| [OpenAI GSM8K](https://github.com/openai/grade-school-math), [HumanEval](https://github.com/openai/human-eval) and [tiktoken](https://github.com/openai/tiktoken) | Public evaluation inputs, tests and common token counting. Downloaded separately when running the benchmark. |

Upstream authors retain their rights. Each dependency, package, model, dataset and service is subject to its own terms. A project's inclusion here does not imply affiliation, endorsement or a change to its license.
