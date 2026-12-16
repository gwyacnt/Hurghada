"""Pinned per-profile media weights. These are data only. No repository code is loaded."""
ASSETS = {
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
