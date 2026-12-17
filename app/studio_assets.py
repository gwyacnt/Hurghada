"""Pinned per-profile media weights. These are data only. No repository code is loaded."""
WAN21_VAE = ('wan_2.1_vae.safetensors', 253_815_318,
         '2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b',
         'https://huggingface.co/Comfy-Org/Wan-2.1/resolve/'
         'd6258323e18f14c60d37899da97ca555f3118259/split_files/vae/wan_2.1_vae.safetensors')

# Wan A14B reuses the UMT5 encoder installed with FastWan.
SOURCE_ASSETS = {
    'wan14': (
        ('Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf', 9_651_728_896,
         'e2f98d834af009d035c6b0918268f2eba0aa8a63025ce942277e2384d40b0866',
         'https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/'
         '6c6717459277b9cd1f72579d78a0fd62a79e57dc/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf'),
        ('Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf', 9_651_728_896,
         '836250abfaa3411694e2c9cf3a0cc18265329d5156d81aa116d5366b0f8f02e7',
         'https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/'
         '6c6717459277b9cd1f72579d78a0fd62a79e57dc/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf'),
        WAN21_VAE,
    ),
}

ASSETS = {
    'omni8': (
        ('qwen-image-2.1-step90000-Q5_K_M.gguf', 5_212_543_776,
         '5f577a47d0c53f524e4bc379aa12dc7dc85c8746379e95e0b6b71bf18f09b62e',
         'https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized/resolve/'
         '79d823a994650dd1d9ba3222f2950a4cc088570a/qwen-image-2.1-step90000-Q5_K_M.gguf'),
        ('qwen_image_2.1_vae_bf16.safetensors', 675_509_688,
         'bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9',
         'https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/'
         'aacf31a6d48e707f352ecba714cee0680da3479b/vae/qwen_image_2.1_vae_bf16.safetensors'),
        ('Qwen3VL-8B-Instruct-Q4_K_M.gguf', 5_027_784_800,
         '67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2',
         'https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/'
         'f982a07559d4a2f6c8744d840bf6fccab30eea96/Qwen3VL-8B-Instruct-Q4_K_M.gguf'),
        ('mmproj-Qwen3VL-8B-Instruct-F16.gguf', 1_159_029_824,
         'ca524100ebf825c9a870db1c580d03879e0da0ab2541697e2458e64891cf9d38',
         'https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/'
         'f982a07559d4a2f6c8744d840bf6fccab30eea96/mmproj-Qwen3VL-8B-Instruct-F16.gguf'),
        ('chatrlabs-omni-turbo-8step-fp32.safetensors', 671_148_320,
         '77e8863bed85e7baebd31e242810a708e11071674e42b7c21b0ff9c88cd94b43',
         'https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1/resolve/'
         '63a5339deed64c829baef5600c8c199c64d18a58/chatrlabs-omni-turbo-8step-fp32.safetensors'),
    ),
    'klein9': (
        ('flux-2-klein-9b-Q4_0.gguf', 5_616_208_032,
         'a7e77afa96871d16679ff7b949bd25f20c8179f219c4b662cac91e81ed99b944',
         'https://huggingface.co/leejet/FLUX.2-klein-9B-GGUF/resolve/'
         'cc588497a95ffc2937ebbd6b9b3916a11ada6e5b/flux-2-klein-9b-Q4_0.gguf'),
        ('flux2-klein-9b-uncensored-text-encoder-q5_k_m.gguf', 5_851_108_960,
         '82a6a6fe47794e9328bb55c841bfa6a5dc8e9318b8e95425605480501b645e13',
         'https://huggingface.co/wy8edhuh/flux2-klein-9b-uncensored-text-encoder-Q5_K_M-GGUF/resolve/'
         '5ea891c1a4ac1ddf45e02ebd6329b235bbdcdf6c/flux2-klein-9b-uncensored-text-encoder-q5_k_m.gguf'),
    ),
    'ltx-open': (
        ('ltxv23_uncensored_v1.4_Q4_K_M.gguf', 14_183_407_072,
         '83f116fa1adcdb76f4ca6d4d43a399af7141f29df90a1393fc7fac148b8f2918',
         'https://huggingface.co/ChrisColeTech/LTX-2.3-uncensored-v1.4-FP8/resolve/'
         '481bed5fe0ffa9def880c69afbf207a0099cb676/split/diffusion_models/ltxv23_uncensored_v1.4_Q4_K_M.gguf'),
        ('gemma-3-12b-it-ablit-norms-biproj-Q4_K_M.gguf', 7_300_777_088,
         '0f1e9cb5e2f1d2e59de62e744649982cb09e305cb5ca993efa19033714e9b7ea',
         'https://huggingface.co/ChrisColeTech/LTX-2.3-uncensored-v1.4-FP8/resolve/'
         '481bed5fe0ffa9def880c69afbf207a0099cb676/split/text_encoders/gemma-3-12b-it-ablit-norms-biproj-Q4_K_M.gguf'),
        ('ltxv23_uncensored_v1.4_projections.safetensors', 2_312_122_880,
         '615020312313c6d0405e48d74fc18919080a384bf4b67329082b6daf2f0ed37f',
         'https://huggingface.co/ChrisColeTech/LTX-2.3-uncensored-v1.4-FP8/resolve/'
         '481bed5fe0ffa9def880c69afbf207a0099cb676/split/text_encoders/ltxv23_uncensored_v1.4_projections.safetensors'),
        ('ltxv23_uncensored_v1.4_video_vae.safetensors', 1_452_238_698,
         '3d0b59f25e0cc6bee4b7b612c85d279f783d227ed14e52dd91b4370f0a91e642',
         'https://huggingface.co/ChrisColeTech/LTX-2.3-uncensored-v1.4-FP8/resolve/'
         '481bed5fe0ffa9def880c69afbf207a0099cb676/split/vae/ltxv23_uncensored_v1.4_video_vae.safetensors'),
        ('ltxv23_uncensored_v1.4_audio_vae.safetensors', 364_834_852,
         'a984974f053c200b38ee6ca20113d9e30eaa9c01f8d98146c37debf4f6f5ca92',
         'https://huggingface.co/ChrisColeTech/LTX-2.3-uncensored-v1.4-FP8/resolve/'
         '481bed5fe0ffa9def880c69afbf207a0099cb676/split/vae/ltxv23_uncensored_v1.4_audio_vae.safetensors'),
    ),
    'ltx': (
        ('ltx-2.3-22b-distilled-1.1-Q3_K_M.gguf', 10_629_508_128,
         'f58cbbe86bffecc5779170142fcacf13b1eadf31940ea6945a03f07f2791940d',
         'https://huggingface.co/unsloth/LTX-2.3-GGUF/resolve/'
         '96e8ed4925ead3db9ff4d0084f165ef6a74f28d0/distilled-1.1/ltx-2.3-22b-distilled-1.1-Q3_K_M.gguf'),
        ('gemma-3-12b-it-Q4_K_M.gguf', 7_300_778_336,
         '15b8fd9d8672cd4240c178c217ca781409291f34e353d2e913b29c7602ceb3ff',
         'https://huggingface.co/unsloth/gemma-3-12b-it-GGUF/resolve/'
         'd15e4c7dc21dc55d56bf8549db57a71ad8a2a35d/gemma-3-12b-it-Q4_K_M.gguf'),
        ('ltx-2.3-22b-distilled_embeddings_connectors.safetensors', 2_312_144_712,
         'c61cbb396e2a8175d8b2da51f0fdac885a4ccd22c9f64dafa5aa2c455dc8a507',
         'https://huggingface.co/unsloth/LTX-2.3-GGUF/resolve/'
         '96e8ed4925ead3db9ff4d0084f165ef6a74f28d0/text_encoders/ltx-2.3-22b-distilled_embeddings_connectors.safetensors'),
        ('ltx-2.3-22b-distilled_video_vae.safetensors', 1_452_256_522,
         'e68d6d8f8a42942ac9b862cc315beb3bc30805a8876c7ad63ba5bf7a2b8e168a',
         'https://huggingface.co/unsloth/LTX-2.3-GGUF/resolve/'
         '96e8ed4925ead3db9ff4d0084f165ef6a74f28d0/vae/ltx-2.3-22b-distilled_video_vae.safetensors'),
        ('ltx-2.3-22b-distilled_audio_vae.safetensors', 364_853_140,
         '3cd6a6eb8cb28f5ecc12f1f3126952b2a3d2b0b42ad3270e63cefafafe0d9b57',
         'https://huggingface.co/unsloth/LTX-2.3-GGUF/resolve/'
         '96e8ed4925ead3db9ff4d0084f165ef6a74f28d0/vae/ltx-2.3-22b-distilled_audio_vae.safetensors'),
    ),
}
