"""Pinned FastWan transformer, Wan video decoder and multilingual text encoder.

These are data files. No third-party model repository code runs at setup or inference.
"""
MODEL_NAME = 'FastWan 2.2 5B'
ASSETS = (
    ('fastwan-2.2-5B.safetensors', 9_999_660_080,
     'a1cf4acd5d0242ca0cad68e115064f4ac7e748686c9cf0da050ce87decc6b9bf',
     'https://huggingface.co/FastVideo/FastWan2.2-TI2V-5B-FullAttn-Diffusers/resolve/'
     '3e187042a324f6f5fb68fd22110a78725253de8f/transformer/diffusion_pytorch_model.safetensors'),
    ('wan2.2_vae.safetensors', 1_409_400_960,
     'e40321bd36b9709991dae2530eb4ac303dd168276980d3e9bc4b6e2b75fed156',
     'https://huggingface.co/Comfy-Org/Wan-2.2/resolve/'
     '5df3a4a3ed0628002308022198249dbbbd045d09/split_files/vae/wan2.2_vae.safetensors'),
    ('umt5-xxl-encoder-Q8_0.gguf', 6_043_068_256,
     '2521d4de0bf9e1cc6549866463ceae85e4ec3239bc6063f7488810be39033bbc',
     'https://huggingface.co/city96/umt5-xxl-encoder-gguf/resolve/'
     'b535255bee98c2b0a59ea7c0ae2dcd0c6657b3b7/umt5-xxl-encoder-Q8_0.gguf'),
)

IMAGE_EDIT_NAME = 'FLUX.2 Klein 4B'
EDIT_ASSETS = (
    ('flux-2-klein-4b-Q8_0.gguf', 4_300_629_440,
     '0bba6951258ec8f92d51114a8fa13e66828297bfff58a738f52729b3ef66fa28',
     'https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF/resolve/'
     '3b1f5a9dc3abb32238b053aeb3d823c30afdacbd/flux-2-klein-4b-Q8_0.gguf'),
    ('flux2-vae.safetensors', 336_211_292,
     '868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3',
     'https://huggingface.co/Comfy-Org/Flux-2-Klein-4B/resolve/'
     '5b3abca5c0dc1ecd4eaf3340868d09063fc1c965/split_files/vae/flux2-vae.safetensors'),
    ('Qwen3-4B-Q8_0.gguf', 4_280_404_704,
     '8c2f07f26af9747e41988551106f149b03eb9b5cb6df636027b6bf6278473300',
     'https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/'
     'bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q8_0.gguf'),
)
