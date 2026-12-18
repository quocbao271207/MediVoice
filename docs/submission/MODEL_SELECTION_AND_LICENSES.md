# Chọn mô hình và kiểm tra giấy phép (cập nhật 12/11/2026)

Máy đo: laptop Ryzen 5 5500U (6 nhân / 12 luồng), 15,4 GB RAM, Windows 11, chỉ CPU, mạng tắt.
Số liệu chi tiết và lệnh tái lập nằm ở các tài liệu kết quả:
[`ASR_RESULTS_2026-11.md`](ASR_RESULTS_2026-11.md), [`PAIRS_RESULTS_2026-11.md`](PAIRS_RESULTS_2026-11.md),
[`MEDICAL_TERMS_RESULTS_2026-11.md`](MEDICAL_TERMS_RESULTS_2026-11.md),
[`HEALTH_STATION_2026-11.md`](HEALTH_STATION_2026-11.md). Đa số số đo thời gian 11/2026 được đo khi
máy đang quá tải, chỉ dùng để so sánh tương đối.

> Đây là phân tích kỹ thuật, không phải tư vấn pháp lý.

## 1. Stack đã chọn

| Khâu | vi | en | zh | ko |
|---|---|---|---|---|
| Tách câu | Silero VAD v6.2 (MIT) | ← | ← | ← |
| Nhận ngôn ngữ trong cặp | whisper-tiny CT2 (MIT) | ← | ← | ← |
| ASR | gipformer-65M-rnnt INT8 (MIT) | Parakeet-TDT-0.6B-v2 INT8 (CC-BY-4.0) | SenseVoice-Small INT8 (FunASR v1.1) | SenseVoice-Small INT8 |
| ASR dự phòng | PhoWhisper-small INT8 (BSD-3) | distil-small.en INT8 (MIT) | — | — |
| MT | VinAI Translate v2 CT2 INT8 (AGPL-3.0) cho vi⇄en; HY-MT1.5-1.8B Q4_K_M (Tencent HY) cho vi⇄zh; vi⇄ko: chế độ **Nhanh** NLLB-200 1.3B INT8 (CC-BY-NC-4.0), chế độ **Chính xác** YanoljaNEXT-Rosetta-4B-2511 Q4_K_M (Gemma Terms) | VinAI v2 | HY-MT1.5 | Nhanh: NLLB-200 1.3B · Chính xác: Rosetta-4B |
| TTS | VieNeu-TTS v3 Turbo INT8 (Apache-2.0); dự phòng Piper vais1000 (CC-BY-4.0), Supertonic 3 vi | Piper cori-high (PD), john-medium (PD) | MeloTTS zh_en (MIT) | Supertonic 3 INT8 (OpenRAIL-M) |

Nguồn, revision và SHA-256 ghim trong `scripts/fetch_models.py`; danh sách đầy đủ và lời ghi công bắt
buộc trong [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md).

## 2. ASR

| Mô hình | Ngôn ngữ | Giấy phép | Đĩa | WER BTC | Hết âm thanh → transcript p50* | Quyết định |
|---|---|---|---:|---:|---:|---|
| **gipformer-65M-rnnt INT8** + hotword thuốc | vi | MIT | 74 MB | **1,10 %** | 201 ms | **chọn** |
| VietASR zipformer INT8 | vi | Apache-2.0 | 74 MB | 1,96 % | 177 ms | dự bị nếu cần Apache thay MIT; không đóng gói |
| PhoWhisper-small INT8 | vi | BSD-3 | 240 MB | 4,66 % | 3 250 ms | dự phòng (và ASR vi của `pairs.yaml`) |
| **Parakeet-TDT-0.6B-v2 INT8** + hotword thuốc | en | CC-BY-4.0 | 631 MB | 11,34 % | 1 084 ms | **chọn** (BLEU qua MT cao nhất 39,72) |
| distil-small.en INT8 | en | MIT | 165 MB | 14,30 % | 4 171 ms | dự phòng |
| Moonshine-base | en | MIT | 274 MB | 16,82 % | 283 ms | loại: WER cao |
| whisper-small.en / whisper-large-v3-turbo | en | MIT | 464 MB / 1,6 GB | 14,19 % / 12,93 % | 2,1 / 4,4 s | loại: chậm, không hơn Parakeet |
| hynt Zipformer-30M-RNNT-6000h | vi | CC-BY-NC-ND-4.0 | | | | loại: cấm thương mại, không xét |
| **SenseVoice-Small INT8 2024-07-17** | zh / ko | FunASR v1.1 | 228 MB | CER 3,01 % / 3,94 % | 306 / 267 ms | **chọn** |
| SenseVoice INT8 2025-09-09 | ko | | | CER 91,8 % | | loại: bản fine-tune tiếng Quảng Đông |
| whisper-large-v3-turbo | ko | MIT | 1,6 GB | CER 41,7 % | 11,3 s | loại |

\* máy quá tải khi đo. Nhận ngôn ngữ: whisper-tiny + giải mã kép khi không chắc: 200/200 câu BTC vi+en,
58/60 câu tiếng Anh giọng Việt (giọng TTS).

## 3. MT VI⇄EN: VinAI Translate v2 (giữ từ 01/11)

Trên 100 câu mẫu BTC mỗi chiều (CTranslate2 INT8, chấm như BTC), VinAI v2 beam 5 thắng NLLB-200-600M
fine-tune của đội ở cả hai chiều: chrF2 / BLEU văn bản chuẩn VI→EN 57,9 / 37,9 (NLLB tốt nhất 53,4 /
33,8), EN→VI 59,2 / 37,8 (57,3 / 36,3). Bootstrap 1 000 lần: xác suất VinAI tốt hơn 0,96–0,999 tùy
chiều; trên tập blind khóa 200 câu VI→EN +4,9 chrF2 (KTC 95 % +2,9…+6,8). Bản NLLB fine-tune
từng thấy 80/100 câu mẫu khi train nên không được dùng làm bằng chứng.

Từ 11/2026 thêm, không đổi mô hình: bảo vệ tên thuốc trước MT, sửa tên thuốc trên mọi n-best, xếp lại
n-best giữ tên thuốc (`src/pipeline/medical_terms/`): VI→EN giữ đúng 151/151 tên thuốc (trước 124/151),
BLEU 200 câu BTC không đổi (600/600 bản dịch giống hệt).

## 4. MT VI⇄ZH, VI⇄KO: HY-MT1.5-1.8B

| Hệ | vi→zh BLEU / chrF | zh→vi | vi→ko | ko→vi | RAM |
|---|---|---|---|---|---|
| NLLB-200 distilled 1.3B int8 | 30,20 / 26,16 | 19,28 / 40,15 | 19,45 / 30,24 (+haeyo, n=100) | 19,20 / 38,54 | 1,7 GB |
| **HY-MT1.5-1.8B Q4_K_M + câu mẫu làm ví dụ (+haeyo cho ko)** | **42,60 / 38,01** | **26,12 / 52,96** | 15,52 / **31,93** | 17,05 / **40,93** | ~1,9 GB |

n = 20 câu (zh) / 100 câu (ko), văn bản tham chiếu, câu mẫu làm ví dụ theo kiểu leave-one-out. Chọn HY-MT cho cả 4
hướng: thắng rõ ở VI⇄ZH, chrF cao hơn ở VI⇄KO, nhận glossary thuốc qua prompt, và chỉ một mô hình MT
trong RAM. NLLB cao hơn 2–4 BLEU ở VI⇄KO nhưng **CC-BY-NC-4.0** (cấm thương mại) và thêm 1,4–1,7 GB
RAM. **Cập nhật 13/11:** đo lại trên tách DEV/TEST (90/90 câu), NLLB-1.3B beam 2 thắng HY-MT trên TEST cả hai chiều VI⇄KO (văn bản: 19,20 vs 15,61 và 17,31 vs 15,03 BLEU) nên VI⇄KO chuyển sang NLLB; câu có tên thuốc vẫn qua HY-MT (glossary). Chi tiết: `PAIRS_RESULTS_2026-11.md`. **Cập nhật 13/11 tối:** VI⇄KO có hai chế độ trong Cài đặt: **Nhanh** (NLLB-200 1.3B, mặc định) và **Chính xác** (YanoljaNEXT-Rosetta-4B-2511 Q4_K_M, ~2 s/câu, +2,5 GB RAM, chỉ nạp khi chọn). Văn bản TEST: vi→ko BLEU/chrF/COMET 20,32 / 31,82 / 88,80 so với 19,20 / 28,39 / 87,22; ko→vi 22,34 / 43,27 / 87,84 so với 17,31 / 36,02 / 84,84. Đã đo và loại: HY-MT1.5-7B (6,6 GB RSS, 12 s/câu, không hơn), TranslateGemma-4B (BLEU thấp hơn NLLB, COMET dưới Rosetta), bỏ phiếu MBR NLLB + HY-MT + Rosetta (thắng DEV, không thắng TEST). Đã xem nhưng không đo đủ: opus-mt (chỉ có zh→vi), NLLB 3.3B (vượt RAM),
MADLAD-400 3B, Hunyuan-MT-7B, TranslateGemma-4B (quá lớn cho CPU này), Qwen2.5/3 instruct (ưu tiên mô
hình dịch chuyên biệt cùng cỡ).

**Câu mẫu chỉ là ví dụ văn phong, không bao giờ là đáp án:** `configs/pairs.yaml` đặt
`memory.exact: false`; HY-MT nhận 2 cặp câu mẫu BTC gần nhất làm ngữ cảnh văn phong, và một câu trùng
nguyên văn câu mẫu không bao giờ được đưa chính câu mẫu đó làm ví dụ (`lookup(..., skip_identical=True)`).
App không trả bản tham chiếu của BTC.

## 5. TTS

| Giọng | Ngôn ngữ | Giấy phép | Kết quả | Quyết định |
|---|---|---|---|---|
| **VieNeu-TTS v3 Turbo INT8** | vi | Apache-2.0 | dùng từ bản 01/11 (âm thanh đầu p50 0,33 s ở chiều EN→VI khi đó); chạy trong `.venv-tts` | **chọn** (bản GGUF của VieNeu Nano là CC-BY-NC, không dùng) |
| Piper vais1000-medium | vi | CC-BY-4.0 | | dự phòng |
| **Piper cori-high** / **john-medium** | en | PD / PD | | **chọn** (13/11: john thay ryan-high CC BY-NC-SA sau khi người dùng nghe thử 6 giọng nam) |
| **MeloTTS zh_en** | zh | MIT | CER khứ hồi 5,75 %, chunk đầu 1,08 s* | **chọn** |
| Piper zh_CN xiao_ya | zh | dữ liệu Baker: phi thương mại | CER 2,87 % nhưng 22 kHz, chậm hơn | loại vì giấy phép dữ liệu |
| Kokoro v1.1 INT8 | zh | Apache-2.0 | chunk đầu 7,3 s* | loại: quá chậm |
| **Supertonic 3 INT8, 5 bước** | ko | OpenRAIL-M | CER khứ hồi 2,74 %, chunk đầu 1,26 s* | **chọn** (3 bước nhanh hơn nhưng CER 11,5 %) |

## 6. Điều kiện giấy phép từng thành phần mới

| Thành phần | Giấy phép (đã đọc từ) | Thương mại | Điều kiện phải làm |
|---|---|---|---|
| gipformer-65M-rnnt | MIT (model card trên đĩa) | được | giữ thông báo bản quyền |
| Parakeet-TDT-0.6B-v2 | CC-BY-4.0 (model card trên đĩa, NVIDIA card) | được | **ghi công** NVIDIA + link giấy phép + nêu thay đổi (ONNX/INT8) — đã ghi trong `THIRD_PARTY_NOTICES.md` §4 |
| Silero VAD v6.2 | MIT (`LICENSE` tag v6.2) | được | giữ thông báo |
| sherpa-onnx | Apache-2.0 (metadata wheel) | được | giữ NOTICE/LICENSE |
| SenseVoice-Small | FunASR Model Open Source License v1.1 (`MODEL_LICENSE` của FunASR, nay lưu cạnh trọng số) | không cấm, không nói rõ; cho phép dùng/sao chép/sửa/chia sẻ | ghi nguồn và tác giả, giữ tên mô hình; điều khoản "chỉ để tham khảo và học tập" ở phần miễn trừ trách nhiệm; giấy phép **tự chấm dứt** nếu "bôi nhọ, xúc phạm vô căn cứ" phần mềm; Alibaba có thể sửa điều khoản và bản mới tự áp dụng; điều khoản luật áp dụng còn để trống "[Country/Region]" |
| Tencent HY-MT1.5-1.8B | Tencent HY Community License (`License.txt` trên đĩa) | được, trong Lãnh thổ; >100 triệu MAU phải xin phép | **Lãnh thổ loại trừ EU, Anh, Hàn Quốc**; kèm bản giấy phép + file Notice; đưa các hạn chế sử dụng vào điều khoản với người dùng; công bố rõ đơn vị cung cấp sản phẩm và rằng Tencent không liên quan; không dùng output để cải thiện mô hình AI khác; AUP cấm "quyết định tự động rủi ro cao trong y tế" và "hành nghề y không phép" |
| YanoljaNEXT-Rosetta-4B-2511 (chế độ Chính xác VI⇄KO, từ 13/11) | Gemma Terms of Use + Gemma Prohibited Use Policy (model card `license: gemma`, base google/gemma-3-4b-pt) | được, có hạn chế sử dụng | kèm điều khoản Gemma + `NOTICE.txt` ("Gemma is provided under and subject to the Gemma Terms of Use…"); đưa Prohibited Use Policy vào điều khoản với người dùng; ghi rõ trọng số đã lượng tử hoá; policy cấm **"hành nghề y không phép"** và **"quyết định tự động trong lĩnh vực ảnh hưởng quyền/an sinh như y tế"**; không có giới hạn lãnh thổ (khác HY-MT) |
| llama-cpp-python | MIT | được | giữ thông báo |
| MeloTTS zh_en | MIT, © 2024 MyShell.ai (`LICENSE` trên đĩa) | được | giữ thông báo |
| Supertonic 3 | trọng số: BigScience OpenRAIL-M (Supertone/supertonic-3 `LICENSE`); mã: MIT | được, có hạn chế sử dụng | kèm bản giấy phép; đưa 13 hạn chế sử dụng vào điều khoản; yêu cầu người dùng tuân thủ; hạn chế liên quan: **"cung cấp lời khuyên y tế hoặc diễn giải kết quả y tế"**, công bố nội dung do máy tạo |
| whisper-tiny (Systran export) | MIT | được | giữ thông báo |
| VinAI Translate v2 | AGPL-3.0 | được | đưa toàn bộ mã nguồn tương ứng cho người nhận (mục 8) |
| VieNeu-TTS v3 Turbo + MOSS codec | Apache-2.0 (HF card) | được | giữ thông báo |
| Piper vais1000 | dữ liệu CC-BY-4.0 (MODEL_CARD) | được | ghi công VAIS-1000 |
| Piper cori-high | dữ liệu public domain (LibriVox) | được | — |
| Piper ryan-high (đã thay) | dữ liệu **CC BY-NC-SA 4.0** (MODEL_CARD) | **không** | không còn dùng |
| opencv-python-headless | Apache-2.0; wheel kèm FFmpeg LGPL-2.1 | được | giữ thông báo LGPL (có trong wheel) |
| bleak, winrt-* | MIT | được | |
| FastAPI / Starlette / uvicorn | MIT / BSD-3 / BSD-3 | được | |
| React, Vite, lucide-react | MIT / MIT / ISC | được | |
| Be Vietnam Pro (font tự host) | SIL OFL 1.1 | được | giữ bản quyền; không bán font riêng lẻ |

## 7. Rủi ro giấy phép cho kinh doanh và cách giảm

| Rủi ro | Mức | Giảm thiểu |
|---|---|---|
| ~~Piper `en_US-ryan-high` là CC BY-NC-SA~~ | **đã xử lý 13/11** | Thay bằng `en_US-john-medium` (LibriVox, public domain). Không dùng `en_US-lessac-*` (Blizzard 2013: chỉ nghiên cứu) hay `hfc_male` (CC BY-NC-SA). |
| **HY-MT1.5: không được dùng ở EU, Anh, Hàn Quốc** | cao cho cặp VI⇄KO nếu bán sang Hàn Quốc; thấp cho thị trường Việt Nam | Chỉ phân phối/vận hành tại Việt Nam và các nước trong Lãnh thổ; muốn bán ra ngoài thì thay MT zh/ko bằng mô hình giấy phép mở (NLLB không được vì NC; cần ứng viên mới, ví dụ MADLAD-400 Apache-2.0 nhưng quá chậm trên CPU này — chưa có phương án tốt). |
| **HY-MT1.5 AUP cấm "quyết định tự động rủi ro cao trong y tế" và "hành nghề y không phép"; Supertonic OpenRAIL-M cấm "lời khuyên y tế / diễn giải kết quả y tế"** | trung bình | Lập luận: app chỉ dịch lời của nhân viên y tế và người bệnh, không tự đưa lời khuyên hay quyết định; người có chuyên môn luôn ở trong vòng. Cần: (1) điều khoản sử dụng ghi rõ app là công cụ hỗ trợ giao tiếp, không phải phiên dịch viên/thiết bị y tế; (2) không dùng HY-MT hay Supertonic để dịch/đọc phần đánh giá huyết áp của Trạm Xa; (3) nên xin ý kiến pháp lý trước khi thương mại hóa. |
| HY-MT và OpenRAIL-M yêu cầu ghi rõ nội dung do máy tạo | thấp | Thêm nhãn "Bản dịch máy" cạnh mỗi bản dịch (hiện chỉ màn hình Hệ thống ghi "Dịch máy") — **chưa làm**. |
| HY-MT yêu cầu chuyển tiếp hạn chế sử dụng + công bố đơn vị cung cấp | thấp | Đã có trong `THIRD_PARTY_NOTICES.md` §3–4 và `NOTICE.txt`; nên hiện thêm trong màn hình Hệ thống/giới thiệu. |
| SenseVoice: giấy phép FunASR mơ hồ (không nói rõ thương mại, có điều khoản tự chấm dứt khi "bôi nhọ", điều khoản có thể đổi đơn phương) | trung bình-thấp | Ghi công đầy đủ (đã làm). Phương án thay: không có ASR zh/ko nhỏ tương đương đã đo; whisper (MIT) chậm ~10 lần trên CPU này. |
| AGPL-3.0 (VinAI) | thấp cho cuộc thi; cao nếu muốn đóng mã | Phát hành mã nguồn cho người nhận (đã làm). Muốn đóng mã thì phải thay VinAI cho VI⇄EN. |
| Parakeet CC-BY-4.0 | thấp | Ghi công (đã làm). |
| **Rosetta-4B (Gemma Terms) cho chế độ Chính xác VI⇄KO** (từ 13/11 tối) | trung bình | Thương mại được nhưng phải chuyển tiếp Gemma Prohibited Use Policy (cấm hành nghề y không phép, quyết định tự động trong y tế); cùng lập luận như HY-MT/Supertonic: app chỉ dịch lời người nói, người có chuyên môn luôn kiểm tra. Không giới hạn lãnh thổ, nên dùng được cả khi bán sang Hàn Quốc (khác HY-MT). |
| **NLLB-200 1.3B (CC-BY-NC-4.0) cho VI⇄KO** (từ 13/11) | cao nếu bán sản phẩm | Dùng cho cuộc thi vì hơn HY-MT +3,6 / +2,3 BLEU trên nửa TEST (văn bản). Trước khi thương mại hóa: chuyển `mt.directions` VI⇄KO về `hy-mt` (một dòng cấu hình, đã đo: BLEU thấp hơn, COMET tương đương) hoặc tìm mô hình giấy phép mở. |

## 8. AGPL-3.0 ảnh hưởng gì

- AGPL-3.0 cho phép dùng, sửa và **dùng thương mại**; khi phân phối phần mềm có thành phần AGPL (hoặc
  cho người khác dùng qua mạng) phải đưa **toàn bộ mã nguồn tương ứng** theo cùng giấy phép.
- Gói offline gửi BTC là phân phối cho giám khảo: mã nguồn Python và mã giao diện `web/src` đều nằm
  trong gói; `LICENSE` là AGPL-3.0; thông báo bản quyền VinAI được giữ.
- Repo có thể để private: AGPL không bắt công khai, chỉ bắt đưa mã nguồn cho người nhận.
- Các thành phần GPL-3.0 (piper-tts), LGPL-2.1 (FFmpeg trong OpenCV), Apache-2.0, BSD, MIT, ISC, OFL-1.1
  kết hợp được với AGPL-3.0. Giấy phép mô hình (CC-BY, OpenRAIL-M, Tencent HY, FunASR) áp lên trọng
  số, không lên mã của app, nhưng các hạn chế sử dụng của chúng vẫn ràng buộc người dùng app.
- Brief Phase 3 không có quy định về giấy phép mô hình.
