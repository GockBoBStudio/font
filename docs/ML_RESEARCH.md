# AI 슬롯 생성 — 선행 연구와 외부 데이터 조사

조사일: 2026-09-25. arXiv, OpenAlex, Semantic Scholar, GitHub, AI Hub에서 찾았다. 학습 계획은 [ML_PLAN](ML_PLAN.md)에 있다.

"읽은 범위"가 초록인 항목은 초록만 보고 적었다.

## 계획을 바꾼 발견

1. **한글 손글씨 few-shot 생성의 기준 실험이 있고, 그 데이터 대부분이 이미 우리에게 있다.**
   - DM-Font(ECCV 2020)는 어비(UhBee) 손글씨 86종, 2,448자로 실험했다. 참고 글자 30자를 주고 나머지를 만들었다.
   - 이 실험의 폰트 목록은 공개 코드(`clovaai/dmfont`의 `meta/kor_split.json`)에 있다.
   - 그 86종 중 75종(학습 60, 평가 15)이 우리 수집본(눈누 어비 76종)과 파일 이름으로 일치한다. 75종 모두 2,448자를 빠짐없이 담고 있다.
   - 한국어 학습 체크포인트(`korean-handwriting.pth`, 192MB)가 공개돼 있다.
2. **자모 픽셀 라벨이 없어도 학습할 수 있다.** DM-Font는 음절에 어떤 자모가 있는지(유니코드로 계산되는 라벨)만 쓰고, 자모별 상자나 마스크는 쓰지 않는다. MX-Font도 자모 라벨을 약한 감독으로만 쓴다. 윤곽 배정이나 영역 모델은 출력을 슬롯 단위로 할 때만 필요하다.
3. **자모마다 한 번씩 보려면 최소 28자가 필요하다.**
   - DM-Font는 참고 글자를 초성 19·중성 21·종성 28개가 모두 나오도록 골랐다(최소 28자). 참고 글자에서 자모별 필체 특징을 꺼내 쓰는 구조라 이 조건을 전제로 한다.
   - 통합 저장소의 한국어 참고 글자 목록(`data/kor/ref_chars.json`)은 36자이고 초성 19·중성 21·종성 28을 모두 덮는다(직접 확인).
   - MX-Font는 참고 글자 4자로 생성했고, 중국어로 학습한 모델로 한글도 만들었다. 28자 미만 선택지는 이런 모델이 있어야 한다.
4. **"표준 글꼴을 사용자 필체로 변형하는" 방식은 표준 글꼴처럼 보이는 결과로 수렴할 수 있다.**
   - 한 개인 프로젝트 보고서(2608.15812)의 결과다. 사용자 한 명의 한자 197자로 실험했고, 확산 모델 개인화·필체 임베딩·변형 기반 방법이 모두 "표준 글꼴의 변형" 같은 결과를 냈다.
   - 결국 여러 사람의 실제 손글씨 중 사용자와 가장 맞는 것을 글자마다 골라 섞는 방식(한 줄에 약 30명의 글씨)이 가장 나았다.
   - 단일 저자 프리프린트이고 동료 심사를 받지 않았다. 그래도 우리 비교 기준과 평가 설계에 직접 걸리는 위험이다.
5. **자모를 다 덮으면 참고 글자를 무작위로 골라도 결과가 거의 같았다.**
   - DM-Font에서 서로 다른 무작위 참고 세트 8개의 SSIM 표준편차는 0.001이었다.
   - 2606.16502는 모자란 부분(획 모양 특징)을 가장 많이 채우는 글자를 다음에 요청하는 방식이 무작위보다 낫다고 보고했다. 라틴 대문자(Google Fonts)로만 확인됐다. 보완 루프의 선례다.

## 공개 코드

| 저장소 | 내용 | 라이선스 | 확인한 것 |
|---|---|---|---|
| `clovaai/dmfont` | DM-Font 원본 구현, 한국어·태국어 체크포인트 | MIT | 128×128, batch 12, 20만 회(`cfgs/kor.yaml`). 폰트 목록 `meta/kor_split.json`. 픽셀 평가 `evaluator.py --mode cv-save` |
| `clovaai/fewshot-font-generation` | FUNIT·DM-Font·LF-Font·MX-Font 통합 구현, 평가용 분류기 학습(`train_evaluator.py`) | MIT. 단 FUNIT 폴더와 `base/modules/modules.py`(43줄, FUNIT에서 가져옴)는 NVlabs FUNIT의 CC BY-NC-SA 4.0 | 한국어 가중치는 DM만 있고 MX는 중국어뿐. MX 기본 80만 회, batch 8. `.cuda` 호출 155곳. 폰트는 한 확장자만 읽는다(`glob("*.ttf")`). Pillow 10에서 없어진 `font.getsize`를 쓴다. 글자마다 외곽 상자를 128px에 맞춰 늘려 그려 음절 칸 안의 위치·크기가 사라진다 |
| `ammar-deep/SKFont` | SKFont(TensorFlow 1.13) | 개인·학술 용도만 | 새 필체마다 파인튜닝 |

## 외부 데이터

### AI Hub 71307 「개인 특정을 위한 자필과 모사 필기체 데이터」(받음, `datasets/aihub/71307/`)

- 라벨링 데이터만 받았다: `TL.zip` 14.1GB(69,090 JSON), `VL.zip` 1.8GB(8,700 JSON). 압축을 풀면 약 115GB다. CRC 검사는 통과했다.
- JSON마다 펜 궤적(`track[].sensing_feature`의 x·y, 필압, DOWN/UP/MOVE, 시각)과 작성자 정보(성별·연령대·자세)가 있다.
- 작성자 학습 2,303명 + 검증 290명이고 두 세트에 겹치는 사람이 없다. **한 사람은 문장 하나만** 자세 3가지 × 5회 = 15번 썼다. 자필 폴더마다 같은 번호의 모사(다른 사람이 흉내 냄) 폴더가 짝으로 있다.
- 문장 30개(수능·모의평가 문구)는 음절 153종이고, 초성 19/19·중성 14/21·종성 20/27을 덮는다.
- 궤적을 그려 보니 글자가 또렷하고 단어 사이가 떨어져 있다.
- 쓸 곳: 글자 이미지 → 획 순서·좌표 복원 모델의 학습 데이터, 같은 사람 안의 편차 측정("내 글씨 같다"의 기준).
- 못 쓰는 곳: 몇 자로 한 사람의 필체를 배우는 학습(한 사람당 약 13자).

### AI Hub 81 「한국어 글자체 이미지」(받지 않음)

- 11,172자 인쇄체 폰트 50종, 손글씨 약 250만 자(성별·연령별 작성), 간판 등 실사 10만 장. 라벨은 글자 내용과 상자 좌표다. 펜 궤적은 없다.
- 작성자 번호가 라벨에 있으면 실제 손글씨 평가 세트가 될 수 있다. 소개 페이지로는 확인하지 못했다.

## 관련 연구

| 논문 | 연도·게재 | ID | 읽은 범위 | 시사점 |
|---|---|---|---|---|
| Few-shot Compositional Font Generation with Dual Memory (DM-Font) | 2020 ECCV | arXiv 2005.10510, `clovaai/dmfont` | 본문 | 한글 손글씨 기준 실험. 어비 86종·2,448자, 폰트 80%/글자 90% 분할, 참고 30자. 최소 28자로 모든 자모를 덮음. 자모 라벨만 사용. 참고 세트 8개의 SSIM 표준편차 0.001. 비전문가 88명 × 150자로 따로 평가 |
| Few-shot Font Generation with Localized Style Representations and Factorization (LF-Font) | 2021 AAAI | arXiv 2009.11042 | 본문 일부 | 자모 요소 × 필체 요소 분해로 참고 글자를 줄이려는 설계 |
| Multiple Heads are Better than One (MX-Font) | 2021 ICCV | arXiv 2104.00887, `clovaai/mxfont` | 본문 일부 | 참고 4자. 자모 라벨은 약한 감독. 중국어로 학습해 한글 생성 |
| Diff-Font | 2024 IJCV | arXiv 2212.05895 | 초록 | 획 단위 조건의 diffusion, 참고 1자 |
| FontDiffuser | 2023 | arXiv 2312.12142 | 본문 일부 | 참고 1자 diffusion, DPM-Solver++ 20단계 |
| HFH-Font | 2024 ACM TOG | arXiv 2410.06488 | 본문 일부 | 자모 인지 조건, 참고 글자 선택 전략, 증류로 1단계 생성, 1024px 뒤 벡터화. 사용자 판별 정답률 51.07%(93명) |
| Text-Conditioned Diffusion Model for High-Fidelity Korean Font Generation (DK-Font) | 2025 | arXiv 2504.21325 | 본문 일부 | 한국어, 참고 1자, 발음 텍스트 인코더, 2,350자, 학습 T=1000. 생성 단계 수는 확인하지 못함 |
| DML-Font | 2026 KSII TIIS | doi 10.3837/tiis.2026.05.013 | 초록 | 한글 자모 분해 텍스트 인코딩 + 여러 참고 이미지 diffusion |
| Positional Component-Guided Hangul Font Image Generation | 2025 Electronics | doi 10.3390/electronics14132699 | 초록 | YOLOv8-Seg로 초·중·종 위치별 자모 분할 데이터를 만들고 cGAN을 조건화. 슬롯 라벨의 선례 |
| SKFont: skeleton-driven Korean font generator | 2021 IJDAR | doi 10.1007/s10032-021-00374-4, `ammar-deep/SKFont` | 초록(저장소 README) | 114자 → 나머지. 음절 생성 → 골격 추출 → 필체 입히기의 3단계 pix2pix. 필체마다 파인튜닝(예시 500 epoch). 비교 대상일 뿐 기반 모델 후보는 아님 |
| Hangul Fonts Dataset | 2019 | arXiv 1905.13308 | 초록 | 한글 폰트 35종 × 11,172자 조합 구조 데이터셋 |
| Active Reference Acquisition in Few-Shot Font Generation | 2026 | arXiv 2606.16502 | 본문 일부 | 다음에 요청할 글자를 부분 특징 범위로 고르면 무작위보다 나음. 라틴 대문자만 |
| Few-Part-Shot Font Generation | 2025 | arXiv 2509.10006 | 본문 일부 | 글자 일부 모양만으로 폰트 생성. 라틴, 폰트 패밀리 단위 분할 |
| From Generation to Matching (개인 한자 손글씨) | 2026 | arXiv 2608.15812 | 본문 | 단일 저자 프리프린트. 표준 글꼴 중심 개인화는 표준 글꼴처럼 보임. 여러 사람 실제 글씨를 글자마다 골라 섞는 방식이 나았음. 맞음과 닮음을 따로 평가 |
| FontRNN | 2019 CGF | doi 10.1111/cgf.13861 | 초록 | 글자를 궤적 점열로 생성. 수백 자로 학습해 수천 자 생성 |
| SCFont | 2019 AAAI | doi 10.1609/aaai.v33i01.33014015 | 초록 | 궤적 변환 뒤 윤곽 세부 복원 |
| Write Like You | 2021 CGF | doi 10.1111/cgf.142621 | 초록 | 온라인 한자 손글씨 필체 전이(메타 학습) |
| Disentangling Writer and Character Styles (SDT) | 2023 | arXiv 2303.14736 | 본문 일부 | 작가·글자 수준 필체 분리. CASIA-OLHWDB 1,020명·약 370만 자. 일본어·인도 문자에도 적용 |
| DNA: Open-Set Online Handwriting Generation | 2025 | arXiv 2511.22064 | 초록 | 본 적 없는 글자의 온라인 손글씨 생성 |
| Decoupling Layout from Glyph in Online Chinese Handwriting Generation | 2025 ICLR | arXiv 2410.02309 | 초록 | 배치와 글자 모양을 따로 생성 |
| Online trajectory recovery from offline handwritten Japanese kanji | 2020 | arXiv 2009.04284 | 초록 | 이미지에서 펜 궤적 복원 |
| Handwriting Trajectory Recovery with Diffusion Models | 2026 | arXiv 2607.03422 | 초록 | diffusion 궤적 복원, 다른 문자로 옮겨도 동작 |
| Advancements in Chinese font generation since deep learning era: A survey | 2025 | arXiv 2508.06900 | 초록 | 한자 폰트 생성 조사 논문. 추가 문헌 찾을 때 참고 |

### 최신 연구(2026-09-28 추가)

목표가 손글씨 외 일반 폰트, 문장 이미지·프롬프트 입력으로 넓어져 2025~2026년 연구를 더 찾았다. 대부분 초록만 읽었다. 기반 모델, 코드 공개, 라이선스는 따로 적지 않은 한 확인하지 못했다.

| 논문·자료 | 연도·게재 | ID | 읽은 범위 | 시사점 |
|---|---|---|---|---|
| Beyond Patches: Global-aware Autoregressive Model for Multimodal Few-Shot Font Generation (GAR-Font) | 2026 CVPR | arXiv 2601.01593 | 초록 | 자기회귀. 전역 인지 토크나이저, 참고 글자 + 선택적 스타일 문장을 받는 스타일 인코더(가벼운 어댑터), 후처리 정제. 한국어를 대상으로 언급. Cozens가 자기회귀 계열 최고로 평가. 라틴 Google Fonts로 다시 학습하니 빈 글자만 냈다고 함 |
| VecGlypher: Unified Vector Glyph Generation with Language Models | 2026 CVPR | arXiv 2602.21461, `xk-huang/VecGlypher` | 프로젝트 페이지 | 언어 모델(27B·70B)이 스타일 문장 또는 참고 글자 1~8개에서 SVG 윤곽을 직접 씀. Envato 39,497종으로 1차, Google Fonts 2,497종(태그 포함)으로 2차 학습. 라틴만. 학습 밖 폰트 패밀리에서 FID 2.32(이미지 참고) 대 DualVector 105.5. 전체 폰트는 "문장으로 몇 자 만들고 그걸 참고로 나머지"를 제안 |
| VecFontLLM: Anchor-Guided Direct Synthesis of Chinese Vector Fonts | 2026 | arXiv 2607.17251 | 초록 | 한자 벡터 글자를 다중모달 언어 모델로 직접 생성. 앵커(부품 배치) → 베지어 점 순서. 벡터화 없이 복잡한 한자 few-shot |
| LoGAN: Multilingual Font Localization with Generative Agents | 2026 ECCV | arXiv 2609.07029 | 초록 | 폰트·로고의 글자 몇 개에서 CJK 포함 27개 이상 언어의 글자 세트를 만든다. 글자 단위 diffusion + 스타일 LoRA + 자간·커닝 전이 + 질감 확장 + VLM 에이전트. FLUX·Nano-Banana보다 글자 정확도가 높다고 보고. 입력 (b)에 가장 가까움 |
| FontCrafter: Element-Driven Artistic Font Creation with Visual In-Context Generation | 2026 CVPR | arXiv 2603.22054 | 초록 | 요소 이미지(꽃·불꽃 등)를 문맥으로 주고 인페인팅 모델이 글자 영역을 채움. 글자 모양 어댑터, 학습 없는 어텐션 조정으로 획 환각 억제 |
| FLUX-Font: Stylized Font Generation Based on Fine-Tuning Pre-trained Diffusion Transformer | 2025 ACPR | doi 10.1007/978-981-95-4395-3_23 | 초록(검색 요약) | 사전학습 FLUX를 LoRA로 한자 폰트용으로 조정. 작은 diffusion을 처음부터 학습하면 글자 구조가 틀리기 쉽다고 지적. OCR 기반 글자 손실 |
| UTDesign: A Unified Framework for Stylized Text Editing and Generation in Graphic Design Images | 2025 | arXiv 2512.20479 | 초록 | DiT 기반 글자 스타일 전이, 투명 레이어 출력, 다중 조건 인코더. 영어·중국어 |
| Structure-Level Disentangled Diffusion for Few-Shot Chinese Font Generation | 2026 | arXiv 2602.18874 | 초록 | 스타일 모듈만 갱신하는 파라미터 효율 미세조정, 글자 정확도용 OCR 지표 |
| Stroke Modeling Enables Vectorized Character Generation with Large Vectorized Glyph Model | 2025 | arXiv 2511.11119 | 제목 | 획 단위 벡터 글자 생성 |
| The State of AI Font Generation(Simon Cozens) | 2026-06 | simoncozens.github.io/state-of-ai-font-generation | 전문 | 폰트 개발자 관점 평가. 한자는 실무 수준, 라틴은 아님. 거의 모두 이미지 → 벡터화이고 벡터화가 약점(Glyph Tracy, img2bez가 개선 중). DiT 계열(UTDesign)이 다음 흐름. 연구 결과가 디자이너 기준에 못 미침. "3~4년 남았다" |
| Qwen-Image / Qwen-Image-Edit | 2025 | `QwenLM/Qwen-Image` | 모델 카드 | 20B 이미지 생성·편집, 글자 렌더링 강점(공식은 중국어·영어, 한국어는 ComfyUI 문서와 제3자 주장). **Apache 2.0** |
| FLUX.1 Kontext [dev] | 2025 | `black-forest-labs/FLUX.1-Kontext-dev` | 모델 카드·라이선스 | 12B 편집 모델. **비상업 라이선스**, 출력으로 경쟁 모델 학습 금지. 상업 라이선스는 유료 |

### 본체 설계 관련 연구(2026-09-28 추가, 「지향점」: 내용 이미지 + 라벨 없는 참고 + 내장 검증)

arXiv 검색(초록)과 GitHub 검색으로 찾았다. 코드·라이선스는 GitHub 검색 결과 기준이며 저장소 안 파일은 읽지 않았다. "라이선스 -"는 검색 결과에 표기가 없다는 뜻이다.

| 논문·자료 | 연도·게재 | ID·코드 | 본체 설계에 주는 것 |
|---|---|---|---|
| FontDiffuser: One-Shot Font Generation via Denoising Diffusion | 2023 AAAI 2024 | arXiv 2312.12142, `yeungchenwa/FontDiffuser`(★565, **LICENSE 파일 없음**: 기본 저작권이라 허락 없이 상업 사용 불가), 가중치 공개(UNet 315MB + 스타일 인코더 82MB + 내용 인코더 5MB, fp32 기준 약 1억 파라미터 추정) | 내용 이미지 + 참고 1자 diffusion의 기준 구현. 다중 스케일 내용 집계(획이 복잡한 글자 보존), 스타일 대조 학습 모듈. 본체 B2의 출발점 후보 |
| SmartFont: Dynamic Condition Allocation for Few-Shot Font Generation | 2026 | arXiv 2606.13382 | diffusion. 전역 내용·스타일 조건에 약지도 부품 전문가(지역 보정)를 더하고, 잡음 단계마다 조건 비중을 바꾼다. 부품 조건 없이 추론. "자모를 다 덮어야 하는" 문제 없이 지역 필체를 살리는 방법 |
| DA-Font: Few-Shot Font Generation via Dual-Attention Hybrid Integration | 2025 ACM MM | arXiv 2509.16632, `wrchen2001/DA-Font`(★58, Apache-2.0, PaddlePaddle 구현, 가중치 공개 여부 미확인) | 내용 이미지의 부품 정보로 스타일 전이를 이끄는 어텐션, 모서리 일관성·탄성 격자 손실로 획 오류·흐림을 줄인다. 코드가 상업 사용 가능한 라이선스 |
| DRG-Font: Dynamic Reference-Guided Few-shot Font Generation | 2026 | arXiv 2604.13797 | 참고 후보 풀에서 가장 알맞은 참고를 고르는 모듈, 스타일·내용 대조 분리. 라벨 없는 참고 여러 장에서 고르는 문제와 같다 |
| One-Shot Multilingual Font Generation via ViT | 2024 | arXiv 2412.11342 | ViT + MAE(가린 영역 복원) 사전학습으로 복잡한 설계 없이 CJK·알파벳 모두, 학습에 없던 글자·사용자가 만든 글자까지 생성. 검색으로 참고를 가져오는 RAG 모듈. 본체 항목 1(가린 글자 맞히기)·3과 가장 가깝다 |
| GAS-NeXt: Few-Shot Cross-Lingual Font Generator | 2022 | arXiv 2212.02886 | 영어 참고 → 중국어 글자. 다국어 필체 전이 기준선. 우리는 반대 방향(한글 → 라틴) |
| Text-Conditioned Diffusion Model for High-Fidelity Korean Font Generation | 2025 ICOIN | arXiv 2504.21325 | 한국어 손글씨·인쇄체, 참고 1자 diffusion. 발음 표현(자모)을 넣는 텍스트 인코더로 학습에 없던 글자도 맞게. DG-Font 스타일 인코더 재사용. 자모 토큰 보조 조건의 선례 |
| MX-Font++: Mixture of Heterogeneous Aggregation Experts | 2025 ICASSP | arXiv 2503.02799 | MX-Font의 부품 전문가를 채널·공간 집계 전문가로 바꿔 내용·스타일 분리 개선. 옛 계열의 최근 개선 |
| Few-Part-Shot Font Generation | 2025 ICDAR 워크숍 | arXiv 2509.10006 | 글자 전체가 아니라 부분 모양(획 조각)만 참고로 폰트 전체를 만든다. 로고·간판처럼 온전한 글자가 적은 입력 (b)에 관련 |
| Active Reference Acquisition in Few-Shot Font Generation | 2026 ICDAR | arXiv 2606.16502 | 다음에 받을 참고 글자를 모델이 고른다(지역 부품 적용 범위 기준). 앱의 "이 글자만 더 써 주세요"와 같은 문제 |
| Emuru: Zero-Shot Styled Text Image Generation, but Make It Autoregressive | 2025 CVPR | arXiv 2503.17074, `aimagelab/Emuru-autoregressive-text-img`(★29, MIT), 가중치 공개(MIT, 본체 2.9GB·약 7억 파라미터 추정 + VAE 56MB) | 글자 이미지 VAE + 자기회귀 트랜스포머로, 내용 문자열과 스타일 예시(손글씨·폰트)에서 학습에 없던 스타일을 만든다. 라틴 손글씨. 후속(2510.23240, WACV 2026)은 멈춤·반복 문제를 고침 |
| Bridging Online and Offline Handwriting via Differentiable Physical Rendering | 2026 ECCV | arXiv 2608.03198 | 펜 궤적(온라인)과 이미지(오프라인)를 미분 가능한 물리 렌더링으로 잇는다. 앱의 획 입력과 이미지 입력을 한 모델에 넣는 데 관련 |
| ScribeTokens: Fixed-Vocabulary Tokenization of Digital Ink | 2026 | arXiv 2603.02805 | 펜 궤적을 10개 기본 토큰 + BPE로 표현, 손글씨 생성 CER 17%(벡터 70%). 획을 직접 생성하는 설계를 고를 때 후보 |
| Calligrapher: Freestyle Text Image Customization | 2025 | arXiv 2506.24123, `EzioBy/Calligrapher`(★299, 라이선스 -) | 사전학습 T2I로 스타일 벤치마크를 자동 구축(자기 증류), Q-Former 스타일 인코더, 문맥 안 생성. 앞단(프롬프트·이미지 → 참고 글자) 후보 |

요약:
- 내용 이미지 + 참고 방식은 한자에서 표준이 됐고(FontDiffuser, DA-Font, SmartFont), 다국어·학습 밖 글자 일반화는 MAE 사전학습 ViT(2412.11342)와 자기회귀(GAR-Font, Emuru)가 보고했다.
- 내장 검증 머리를 명시한 폰트 논문은 찾지 못했다. 가까운 것은 DM-Font의 자모 보조 분류기(학습 손실), FLUX-Font·Structure-Level의 OCR 손실·지표다. 생성 뒤 확인 신호로 쓰는 것은 우리 설계에서 새로 정하는 부분이다.
- 한글 → 라틴 필체 전이를 다룬 논문은 찾지 못했다(LoGAN은 폰트·로고 → 여러 언어로 가장 가깝다).
- 코드·라이선스(2026-09-28 GitHub API 확인): FontDiffuser는 LICENSE 파일이 없어 구조 참고만 가능하다. DA-Font는 Apache-2.0(PaddlePaddle), Emuru는 코드·가중치 모두 MIT다. GAR-Font(`xTryer-s/GAR-Font`)는 공식 여부 미확인.
