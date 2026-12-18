"""Render the aggregate, offline R4 results page. Does not read recordings."""
from pathlib import Path
import json

DOCS = Path(__file__).resolve().parents[1] / "docs/research"


def render():
    results = json.loads((DOCS / "SPEAKER_R4_METRICS.json").read_bytes())
    metrics = {}
    for split in ("KD", "PT"):
        group = results[split]["counts"]
        metrics[split] = {k: [v["positive"], v["files"]] for k, v in group.items()
                          if k in ("single", "change", "overlap", "L", "M", "H", "X",
                                   "T1", "T2", "T3", "T4", "S1", "S2", "S3", "S4")}
    if sum(results[s]["counts"]["all"]["frames"] for s in metrics) != 2909158688:
        raise ValueError("This review describes the first 8,000-file benchmark only.")
    path = DOCS / "SPEAKER_R4_RESULTS.html"
    path.write_text(PAGE.replace("__METRICS__", json.dumps(metrics)), encoding="utf8")


PAGE = """<!doctype html>
<html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MediVoice · Kiểm định người nói R4</title>
<style>
*{box-sizing:border-box}body{background:#f2f5fa;font:16px/1.55 system-ui,sans-serif;color:#132844;margin:0}
main{max-width:980px;margin:auto;padding:30px 24px}article,section{border:1px solid #dce4ef;background:white;border-radius:18px;padding:20px 24px}
header,nav{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
header{color:#2457b9;font-weight:750;margin-bottom:20px}header span{font-size:14px;font-weight:500;color:#4c6378}
h1{font-size:clamp(26px,4.3vw,38px);line-height:1.2;letter-spacing:-.8px;margin:8px 0}
h2{font-size:20px;margin:0 0 7px}p{margin:5px 0;color:#455d75}aside{background:#ffeace;color:#843d08;border-radius:8px;padding:6px 12px;font-size:14px;font-weight:650;display:inline-block}
.lead{padding:4px 0 22px}.lead b{color:#123e8b}.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:14px 0}
article strong{font:700 32px/1.5 system-ui;display:block;letter-spacing:-.8px}article b{font-size:15px}small{color:#53697e;font-size:14px}
button{border:1px solid #c2d3ec;color:#1e4b85;background:white;border-radius:9px;padding:10px 15px;font:600 14px system-ui;cursor:pointer}
button[aria-pressed=true]{background:#1b54b9;color:white;border-color:transparent}
.row{display:grid;grid-template-columns:230px 1fr 76px 95px;align-items:center;gap:12px;font-size:15px;margin:10px 0;font-variant-numeric:tabular-nums}
.row b,.row small{text-align:right}.track{background:#ecf1f6;border-radius:10px;height:10px}
.fill{height:100%;background:#326cc7;border-radius:inherit}.bad{background:#c75d24}
section{margin:14px 0}section p{font-size:15px}.detail{border-top:1px solid #dae3ed;padding-top:12px;margin-top:16px}
footer{font-size:14px;color:#53697e}a{color:#174caa}
@media(max-width:760px){main{padding:18px 13px}.cards{grid-template-columns:1fr;gap:8px}article,section{padding:15px}article{display:grid;grid-template-columns:1fr auto;align-items:center}article strong{font-size:24px}article small{grid-column:1/-1}.row{grid-template-columns:1fr auto auto;gap:6px;font-size:14px;margin:15px 0}.track{grid-row:2;grid-column:1/-1}button{padding:9px}}
@media print{body{background:white}main{padding:0}section{break-inside:avoid}*{print-color-adjust:exact}}
</style>
<main>
<header>MediVoice Edge &nbsp; / &nbsp; R4 <span>18.12.2026 · Thử nghiệm ngoại tuyến</span></header>
<div class="lead"><aside>Chưa đủ điều kiện phát hành</aside>
<h1>Nhận diện người nói trong hội thoại</h1>
<p>Đã xử lý <b>50 giờ 30 phút 22 giây</b> từ <b>8.000 WAV tổng hợp</b>. Thời lượng mỗi tệp được tính một lần, kể cả khi có nhiều giọng cùng lúc.</p></div>
<nav><div><button aria-pressed="true" data-id="KD">Kiểm định</button> <button data-id="PT">Phát triển</button></div><small id="volume"></small></nav>
<div class="cards" id="cards" aria-live="polite"></div>
<section id="groups"></section>
<section><h2>300 ca nhạy cảm trong tập kiểm định</h2>
<p><b>289 ca bị chặn trước khi nhận dạng lời nói.</b> Còn 11 ca lọt qua, gồm 5 ca liều lượng, 3 ca tên thuốc và 3 ca phủ định. Khi yêu cầu xác nhận thủ công, số lần gọi loa mô phỏng giảm từ 11 xuống 0. Chưa đo loa thật khi bật tự phát.</p></section>
<footer>Đổi người phải khớp đủ mọi biên trong ±100 ms. Nói đè yêu cầu giao trên hợp ≥0,5. Chưa đo mức tăng p95 trên RB3, mục tiêu ≤150 ms. Dữ liệu do máy tổng hợp, chưa kiểm định trên hội thoại người thật. <a href="SPEAKER_R4_RESULTS.md">Phương pháp và giới hạn</a></footer>
</main>
<script>
const data=__METRICS__;
const get=id=>document.getElementById(id);
const fmt=n=>n.toLocaleString('vi-VN');
function draw(split){
 const group=data[split];
 get('volume').textContent=split==='KD'?'1.600 WAV · 9 giờ 53 phút 26 giây':'6.400 WAV · 40 giờ 36 phút 56 giây';
 document.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.id===split));
 const rate=k=>group[k][0]*100/group[k][1];
 const percent=k=>rate(k).toLocaleString('vi-VN',{maximumFractionDigits:2})+'%';
 const ratio=k=>group[k].map(fmt).join('/');
 get('cards').innerHTML=[['overlap','Định vị nói đè'],['change','Đúng mọi lần đổi người'],['single','Báo nhầm một người']].map(([key,label])=>
 '<article><b>'+label+'</b><strong>'+percent(key)+'</strong><small>'+ratio(key)+' · Mục tiêu '+(key==='single'?'≤2,5%':'≥95%')+'</small></article>').join('');
 get('groups').innerHTML=[
 ['Nói đè','L M H X',['Dưới 300 ms','300–799 ms','Từ 800 ms','Ba người, có chồng tiếng']],
 ['Đổi người','T1 T2 T3 T4',['Cách nhau dưới 100 ms','Cách nhau 100–400 ms','Hai người, sáu lượt','Ba người, bốn lượt']],
 ['Báo nhầm · càng thấp càng tốt','S1 S2 S3 S4',['Nói dài hoặc kể chuyện','Ngập ngừng hoặc tự sửa','Ho, tạp âm hoặc tiếng vọng','Đổi ngôn ngữ']]
 ].map(([name,keys,labels],i)=>'<h2 class="'+(i?'detail':'')+'">'+name+'</h2>'+keys.split(' ').map((k,j)=>
 '<div class="row"><span>'+labels[j]+'</span><div class="track"><div class="fill '+(i===2?'bad':'')+'" style="width:'+rate(k)+'%"></div></div><b>'+percent(k)+'</b><small>'+ratio(k)+'</small></div>').join('')).join('');
}
document.querySelectorAll('button').forEach(b=>b.onclick=()=>draw(b.dataset.id));draw('KD');
</script></html>"""


if __name__ == "__main__":
    render()
