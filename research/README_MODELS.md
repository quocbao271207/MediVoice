# Mô hình nghiên cứu MediVoice 2.1.2

Chạy bước khôi phục trọng số nghiên cứu theo [hướng dẫn chính](../README.md) trước khi thử các lệnh dưới đây. Các đường dẫn trong tài liệu này tính từ thư mục `research/`. Môi trường thử nghiệm này tách riêng với ứng dụng ở thư mục gốc.

## Kiểm tra bộ phát hiện người nói R4

Sau khi cài các thư viện Python trong [requirements-r4.txt](requirements-r4.txt), chạy lệnh sau từ thư mục `research/`.

```sh
python -c "import numpy as np; from src.speaker_r4.candidate import CandidateDetector; print(CandidateDetector().detect(np.zeros(16000, dtype=np.float32), 16000))"
```

Lệnh nạp bốn tệp trong `models/speaker_r4/`. Đầu vào là một giây im lặng tổng hợp ở 16 kHz. Kết quả mong đợi là `[]`. Phép thử chỉ kiểm tra việc nạp mô hình và xử lý tín hiệu. Nó chưa đo tỉ lệ phát hiện, báo nhầm hay độ trễ trên RB3.

Bản 2B dùng `segmentation-3.0.onnx` từ [pyannote qua ONNX Community](https://huggingface.co/onnx-community/pyannote-segmentation-3.0/tree/733a93b6473d019a773298e08cefa686894b1854), theo [giấy phép MIT của CNRS](models/speaker_r4/LICENSE). Ba bộ trọng số của dự án là `turns.npz`, `short_overlap.npz` và `overlap_scan.npz`. Chúng dùng để phát hiện đổi người và nói đè. Xem [định dạng đầu vào và các giới hạn](models/speaker_r4/README.md).

## Chọn đúng bộ trọng số

| Đường dẫn | Công dụng |
| --- | --- |
| `models/asr/ct2/` | PhoWhisper-small và distil-small.en được chuyển sang CTranslate2 INT8 để nhận giọng trên CPU. |
| `models/mt/ct2/` | VinAI Translate v2 cho hai chiều Việt – Anh, cùng NLLB-600M cơ sở và bản tinh chỉnh để đối chiếu. |
| `models/mt/marian_vi2en_*/` | Ba bản Marian hoàn chỉnh đã tinh chỉnh cho Việt sang Anh. Đường dẫn tham chiếu máy dựng trong hai tệp cấu hình đã được chuyển sang dạng tương đối. |
| `models/mt/` và `models/asr/` | Các thư mục chứa `adapter_config.json` là bộ điều chỉnh LoRA. Xem mục dưới trước khi nạp thử. |
| `models/tts/` | Giọng đọc Piper, VieNeu và bộ mã hóa âm thanh MOSS. Các giọng thử nghiệm được giữ trong `candidates/`. |
| `models/aihub/` | Các bản xuất bộ mã hóa Marian, NLLB và bản tham chiếu Whisper-Small-Quantized cho QCS6490. Tệp bộ mã hóa riêng chỉ chạy một phần của mô hình dịch. |
| `outputs/rb3_2026-12-16/` | Bản Parakeet F400 biên dịch cho QCS6490, cần thiết bị cùng môi trường QNN tương thích. |
| `outputs/vsl131/` | Hai tệp `seed0.pt` và `seed1.pt` là trọng số VSL 131 nhãn trước khi xuất ONNX. Chỉ nạp bằng PyTorch có `weights_only=True` sau khi kiểm tra SHA-256. |

Các phiên bản thử nghiệm và bản đối chiếu cũ tồn tại để tái lập nghiên cứu. [Cấu hình](configs/pipeline_config.yaml) chọn VinAI CT2 cho đường dịch mặc định của bản nghiên cứu. Nếu thử bộ điều chỉnh LoRA, lấy tên mô hình nền từ `base_model_name_or_path`, lấy mã phiên bản tại `base_models` trong [artifact_lock.yaml](configs/artifact_lock.yaml) và tải mô hình nền từ Hugging Face lần đầu. Sau đó ghép bộ điều chỉnh bằng `PeftModel.from_pretrained`. Bản `phowhisper-small-medical-cpu-smoke` chỉ phục vụ kiểm tra kỹ thuật. Máy mới cần kết nối mạng để tải các tài nguyên ngoài kho. Gói nghiên cứu không kèm dữ liệu huấn luyện, giọng nhân bản, đầu vào mẫu dùng cho đo kiểm hay trạng thái của trình huấn luyện.

## Nguồn và giấy phép

Khi chia sẻ tiếp, giữ ghi công và giấy phép tương ứng của từng mô hình. Việc công khai mã nguồn không thay đổi điều kiện sử dụng của trọng số bên thứ ba. Các bản chuyển định dạng, biên dịch, tinh chỉnh, trộn trọng số và lượng tử hóa trong dự án là các thay đổi so với bản gốc.

| Nguồn | Điều kiện và thay đổi chính |
| --- | --- |
| [NLLB-200 600M của Meta](https://huggingface.co/facebook/nllb-200-distilled-600M) và [MMS tiếng Việt](https://huggingface.co/facebook/mms-tts-vie) | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), dùng cho mục đích phi thương mại. NLLB có các bản LoRA, WiSE-FT, CT2 INT8 và bộ mã hóa ONNX. MMS dùng trọng số gốc. |
| [M2M100 của Meta](https://huggingface.co/facebook/m2m100_418M) | [MIT](models/licenses/MIT-M2M100.txt), hai bộ điều chỉnh thử nghiệm. |
| [Marian của Helsinki-NLP](https://huggingface.co/Helsinki-NLP/opus-mt-vi-en) | [Apache 2.0](models/licenses/Apache-2.0.txt), gồm bản tinh chỉnh và bộ mã hóa xuất sang ONNX. |
| [PhoWhisper của VinAI](https://huggingface.co/vinai/PhoWhisper-small) và [Distil-Whisper](https://huggingface.co/distil-whisper/distil-small.en) | [BSD 3-Clause](models/licenses/BSD-3-Clause-PhoWhisper.txt) và [MIT](models/licenses/MIT-Distil-Whisper.txt). |
| [VinAI Việt – Anh](https://huggingface.co/vinai/vinai-translate-vi2en-v2) và [Anh – Việt](https://huggingface.co/vinai/vinai-translate-en2vi-v2) | [AGPL 3.0](models/licenses/AGPL-3.0.txt). |
| [Parakeet-TDT-0.6B-v2 của NVIDIA](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), bản thử nghiệm đã chuyển đổi và biên dịch cho QNN. |
| [Whisper-Small-Quantized của Qualcomm](https://huggingface.co/qualcomm/Whisper-Small-Quantized) | [Thông báo của Qualcomm](models/licenses/Whisper-Small-Quantized.txt), [Apache 2.0](models/licenses/Apache-2.0.txt) và [MIT của Whisper](models/licenses/MIT-Whisper.txt). |
| [VieNeu-TTS v3 Turbo của Phạm Nguyễn Ngọc Bảo](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Turbo) và [MOSS của OpenMOSS](https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX) | [Apache 2.0](models/licenses/Apache-2.0.txt). |
| [Piper](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a) | Trình cài dùng bản sao trên GitHub khi có. Với Lessac và 25hours_single, tệp được tải từ nguồn gốc. Kiểm tra `MODEL_CARD` tương ứng cho từng giọng trước khi sử dụng hoặc phân phối lại. |

Một số giọng thử nghiệm có điều kiện sử dụng riêng. Tham khảo các thư mục [Cori](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/en/en_GB/cori), [Lessac](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/en/en_US/lessac), [Ryan](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/en/en_US/ryan/high), [VAIS-1000](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/vi/vi_VN/vais1000/medium), [VIVOS](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/vi/vi_VN/vivos/x_low) và [25hours_single](https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/vi/vi_VN/25hours_single/low).
