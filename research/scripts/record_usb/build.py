from pathlib import Path
import hashlib,shutil,zipfile,json,os
base=Path.cwd()
tmp=base/'tmp/sign-update'
build=tmp/'portable-build-v2.1.3'
src=base.parent
runtime=tmp/'portable-runtime/python'
out=base/'dist/QUAY_VIDEO_KY_HIEU_VSL_ASL_v2.1.3'
tool=out/'UngDung'
tool.mkdir(exist_ok=True,parents=True)
assert out.resolve()==out and tool.resolve()==tool
recordings=out/'VIDEO_GUI_DRIVE'
if recordings.resolve()!=recordings or (recordings.exists() and any(recordings.iterdir())):
 raise RuntimeError("Không thể đóng gói vào thư mục đã có bản quay hoặc bị chuyển hướng.")
recordings.mkdir(exist_ok=True)
bat="""@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title MediVoice 2.1.3 - QUAY VIDEO KY HIEU VSL ASL
if not exist "UngDung\\python\\python.exe" (
  echo Thieu tep. Hay chep day du thu muc QUAY_VIDEO_KY_HIEU_VSL_ASL_v2.1.3.
  pause
  exit /b 1
)
"UngDung\\python\\python.exe" -I -B -X utf8 "UngDung\\ban_quay.py" %*
if errorlevel 1 (
  echo Neu khong mo duoc, kiem tra USB hoac dong cua so ban quay cu va thu lai.
  pause
)
"""
(out/'01_MO_BAN_QUAY.bat').write_bytes(bat.replace('\n','\r\n').encode('ascii'))
(out/'00_DOC_TRUOC.txt').write_bytes((base/'scripts/record_usb/doc_truoc.txt').read_text('utf8').replace('\n','\r\n').encode('utf-8-sig'))
manual=(src/'docs/sign_basic/SO_TAY_QUAY_KI_HIEU.html').read_text('utf8')
assert 'Run_MediVoice_Quay_Ki_Hieu.bat' in manual and 'Hình động' not in manual
(out/'02_SO_TAY_QUAY.html').write_text(manual.replace('Run_MediVoice_Quay_Ki_Hieu.bat','01_MO_BAN_QUAY.bat').replace('Trong thư mục quay, giữ','Trong thư mục VIDEO_GUI_DRIVE, giữ'),encoding='utf8')
for p in (base/'scripts/record_usb/ban_quay.py',src/'src/web/sign_recordings.py',src/'LICENSE',src/'THIRD_PARTY_NOTICES.md'):
 shutil.copyfile(p,tool/p.name)
assets={p.relative_to(build/'dist').as_posix():p for p in (build/'dist').rglob('*') if p.is_file()}
assert {'index.html','huong-dan-quay.json','ki-hieu-vsl/index.json','ki-hieu-vsl/extra.json'}<=assets.keys()
assert sum(name.endswith('.mp4') for name in assets)==178 and sum(name.endswith('.jpg') for name in assets)==356
for rel in ('hand_landmarker.task','pose_landmarker_lite.task','wasm/vision_wasm_internal.js','wasm/vision_wasm_internal.wasm'):
 assets['api/sign/assets/'+rel]=src/'models/mediapipe'/rel
for rel in ('ort-wasm-simd-threaded.wasm','ort-wasm-simd-threaded.mjs'):
 assets['api/sign/assets/ort/'+rel]=src/'models/ort'/rel
for pack in ('vsl_basic','asl_basic'):
 for ext in ('json','onnx'):
  name=pack+'.'+ext
  assets['api/sign/assets/model/'+name]=src/'models/sign'/name
with zipfile.ZipFile(tool/'tai-nguyen.zip','w') as z:
 for rel,p in sorted(assets.items()):
  assert p.is_file() and p.resolve()==p and p.suffix in {'.html','.json','.mjs','.js','.css','.woff2','.svg','.webmanifest','.jpg','.mp4','.png','.webp','.onnx','.task','.wasm'},p
  z.write(p,rel,compress_type=zipfile.ZIP_STORED if p.suffix in {'.jpg','.mp4','.woff2'} else zipfile.ZIP_DEFLATED,compresslevel=2)
assert (runtime/'python.exe').is_file()
shutil.copytree(runtime,tool/'python',dirs_exist_ok=True)
def digest(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
files=[(p.relative_to(out).as_posix(),digest(p),p.stat().st_size) for p in sorted(out.rglob('*')) if p.is_file() and p.name!='SHA256SUMS.txt']
(out/'SHA256SUMS.txt').write_text(''.join(f'{h}  {rel}\n'for rel,h,_ in files),encoding='utf8')
print(out,len(files),sum(v[2]for v in files),digest(out/'SHA256SUMS.txt'))
