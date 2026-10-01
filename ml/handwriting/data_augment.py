"""자모/음절 128x128 이미지 증강 모듈 (D4)
옵션:
  - 굵기 ± (morphology dilation / erosion)
  - 기울기 ±10° (rotation / shear)
  - 크기 0.85 ~ 1.15 (affine scale)
  - 가우시안 블러 (gaussian blur)
학습 및 데이터 생성 스크립트에서 자유롭게 켜고 끌 수 있는 독립 모듈.
"""
import random
from typing import Optional
import numpy as np
from scipy import ndimage
from PIL import Image


def augment_image(
    img: np.ndarray,
    rng: Optional[random.Random] = None,
    thickness: bool = True,
    rotation: bool = True,
    scale: bool = True,
    blur: bool = True,
    p: float = 0.5,
) -> np.ndarray:
    """128x128 uint8 회색조 이미지(배경 255, 잉크 < 128)에 증강을 적용한다.

    img: np.ndarray (shape: (128, 128), dtype: uint8)
    rng: random.Random 객체 (None이면 전역 random 사용)
    p: 각 증강 기법이 적용될 확률
    """
    if rng is None:
        rng = random

    out = img.copy()
    # 잉크 마스크 (True: 잉크, False: 배경)
    ink = out < 128
    if not ink.any():
        return out

    # 1. 굵기 ± (dilation / erosion)
    if thickness and rng.random() < p:
        mode = rng.choice(["thicker", "thinner"])
        struct = ndimage.generate_binary_structure(2, 1)
        if mode == "thicker":
            ink = ndimage.binary_dilation(ink, structure=struct, iterations=1)
        else:
            eroded = ndimage.binary_erosion(ink, structure=struct, iterations=1)
            # 글자가 완전히 사라지지 않도록 최소 픽셀 수 보장
            if eroded.sum() >= 20:
                ink = eroded
        # 굵기를 실제로 적용한 뒤에만 이진화한다. 적용하지 않으면 안티앨리어싱을 남긴다.
        out = np.where(ink, np.uint8(0), np.uint8(255))

    # PIL Image 변환 (회전, 스케일 등 적용)
    pil_img = Image.fromarray(out)

    # 2. 크기 0.85 ~ 1.15. 1보다 크면 키운 뒤 가운데 128을 남긴다(128으로 상한을 두면 확대가 사라진다).
    if scale and rng.random() < p:
        s = rng.uniform(0.85, 1.15)
        new_w = max(16, int(round(128 * s)))
        new_h = max(16, int(round(128 * s)))
        resized = pil_img.resize((new_w, new_h), Image.BILINEAR)
        if new_w <= 128 and new_h <= 128:
            canvas = Image.new("L", (128, 128), 255)
            canvas.paste(resized, ((128 - new_w) // 2, (128 - new_h) // 2))
            pil_img = canvas
        else:
            left = (new_w - 128) // 2
            top = (new_h - 128) // 2
            pil_img = resized.crop((left, top, left + 128, top + 128))

    # 3. 기울기 ±10° (rotation)
    if rotation and rng.random() < p:
        angle = rng.uniform(-10.0, 10.0)
        # expand=False, fillcolor=255
        pil_img = pil_img.rotate(angle, resample=Image.BILINEAR, expand=False, fillcolor=255)

    out = np.asarray(pil_img, dtype=np.uint8)

    # 4. 가우시안 블러
    if blur and rng.random() < p:
        sigma = rng.uniform(0.5, 1.2)
        blurred = ndimage.gaussian_filter(out.astype(np.float32), sigma=sigma)
        out = np.clip(blurred, 0, 255).astype(np.uint8)

    return out
