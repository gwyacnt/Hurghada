"""Release-pinned ONNX files shared by the installer and the private CPU worker."""

ASSETS = {
    'bisenet_resnet_34.onnx': (
        '4a0b8c958a3c938913bd06a8365dbb3c8761afba6ecbf0d14b3b1f77eb230c96',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/bisenet_resnet_34.onnx'),
    'arcface_w600k_r50.onnx': (
        'f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/arcface_w600k_r50.onnx'),
    'hyperswap_1b_256.onnx': (
        '5124031789c42f71b9558fb71954ef7aedb6da7ed9fac79293e23c61a792a73e',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.3.0/hyperswap_1b_256.onnx'),
    'live_portrait_feature_extractor.onnx': (
        '980d26afc9af6d1b6c946329df08b89a4a8582c9bb668d9475f5254e69434d15',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/live_portrait_feature_extractor.onnx'),
    'live_portrait_generator.onnx': (
        'db9274114fed504226c5921fc736b9558505e68682e7448631aea7b62cb3048a',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/live_portrait_generator.onnx'),
    'live_portrait_motion_extractor.onnx': (
        'ef4a00ff50d5d864994eeecb226dc3b298e62afacec8fa4fc8b912835ec4b0ab',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/live_portrait_motion_extractor.onnx'),
    'modnet.onnx': (
        '07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9',
        'https://huggingface.co/Xenova/modnet/resolve/fa2fa546052fba4c08921230a26cc69a333fca12/onnx/model.onnx'),
    'yoloface_8n.onnx': (
        '821cdbb1e65fbbabdde7dd0933f754797a343e56fd962729c61ffcefcd135929',
        'https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/yoloface_8n.onnx'),
}
