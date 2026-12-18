import {fileURLToPath,pathToFileURL} from 'node:url'
import {dirname,resolve,join} from 'node:path'
import {readFileSync,writeFileSync,copyFileSync,cpSync,existsSync,readdirSync} from 'node:fs'
import {createRequire} from 'node:module'
const root=dirname(fileURLToPath(import.meta.url))
// Run with node build.mjs [relative path to medivoice-edge-submission/web].
// Accept either scripts/record_usb in the app or a neighbouring Onevoice checkout.
function locateWeb(){
 const valid=p=>existsSync(join(p,'src/screens/SignRecordCatalog.tsx')) && existsSync(join(p,'package.json'))
 if(process.argv[2]){
   const p=resolve(process.cwd(),process.argv[2])
   if(!valid(p)) throw Error('Expected a MediVoice web project at '+p)
   return p
 }
 for(let dir=root;dir!==dirname(dir);dir=dirname(dir)){
   for(const p of [join(dir,'web'),join(dir,'medivoice-edge-submission','web')])if(valid(p))return p
 }
 throw Error('Run node build.mjs <path-to-medivoice-edge-submission/web>')
}
const web=locateWeb()
const req=createRequire(join(web,'package.json'))
const {build}=await import(pathToFileURL(req.resolve('vite')))
const read=p=>readFileSync(p,'utf8').replaceAll('\r\n','\n')
const source=p=>read(join(web,'src',p))
const write=(name,s)=>writeFileSync(join(root,name),s)
const block=(s,first,last)=>{
 const a=s.indexOf(first),b=s.indexOf(last,a+first.length)
 if(a<0||b<0) throw Error('Source changed: '+first+' / '+last)
 return s.slice(a,b)
}
const sign=source('screens/Sign.tsx')
const camera=source('health/camera.ts')
const ui=source('ui.tsx')
write('ui.tsx', 'import {memo,useState,useEffect} from "react";\nimport {CircleAlert} from "lucide-react";\n'+
  block(ui,'type Listener =','/** Run an API call')+block(ui,'export function Dots(','export function BrandMark('))
write('camera.ts',camera
 .replace('import { readBoardFrames } from "./mjpeg";','')
 .replace(block(camera,'    let board = false;','    try {\n      if (!navigator.mediaDevices'), '    setBoard(false);\n')
 .replace('Không tìm thấy camera trên máy này. Có thể tải ảnh lên thay vì chụp.', 'Không tìm thấy camera trên máy này.'))
let panel=block(sign,'    <section className={`panel df-box df-cambox','      {practice ? (')
panel=panel.replace(block(panel,'                {RECORD_BUILD && practice','              </p>'),'                Bật camera để quay {pack.short}\n')
 .replace('disabled={(!neural && !(RECORD_BUILD && practice)) || !!(practice && !practice.target)}','disabled={!practice.target}')
 .replace('className="df-camoff df-switch-camera"','className="df-camoff df-switch-camera" disabled={takeBusy}')
if(panel.includes('RECORD_BUILD')||panel.includes('modelLoading'))throw Error('Unexpected camera markup')
write('entry.tsx',read(join(root,'entry-head.tsx'))
 .replace('/* CAMERA_SWITCH */',block(sign,'  const switchCamera = () => {','  const practice = usePractice('))
 .replace('/* FRAMING */',block(sign,'  const framing: Record<LiveView','  return ('))
 .replace('{/* CAMERA_PANEL */}',panel)
 +'\n'+block(sign,'function useLiveController():','export function SignScreen('))
const normal=p=>p.replaceAll('\\','/')
const appSource=normal(join(web,'src'))
const dest=join(root,'dist')
const plugin={
 name:'quay-portable-only',
 enforce:'pre',
 async resolveId(id,importer){
   if(id==='../ui' && importer?.includes('/screens/Sign'))return normal(join(root,'ui.tsx'))
   if(importer && normal(importer).startsWith(normal(root)+'/') && /^(?:react|react-dom|lucide-react)(?:\/|$)/.test(id)){
     return this.resolve(id,appSource+'/main.tsx',{skipSelf:true})
   }
 },
 transform(code,id){
   if(!id.endsWith('/screens/SignRecordCatalog.tsx'))return
   const s=code.replaceAll('\r\n','\n')
   // The portable kit has a fixed, signed-off reference set in the guide itself.
   return s.replace('import { loadReverseCatalog } from "../sign/reverse.ts";','')
     .replace('const [published, setPublished]', 'const [published]')
     .replace(block(s,'  useEffect(() => {\n    let active = true;\n    void loadReverseCatalog','  useEffect(() => {\n    if (busy)'), '')
 },
 generateBundle(_,bundle){
   for(const [name,file] of Object.entries(bundle)) {
     if(name.endsWith('.woff'))delete bundle[name]
     else if(file.type==='asset' && name.endsWith('.css'))file.source=String(file.source).replace(/,\s*url\([^)]*\.woff\)\s*format\(["']woff["']\)/g,'')
   }
 }
}
await build({root,base:'/',configFile:false,envDir:false,publicDir:false,
  resolve:{alias:{'@app':appSource}},plugins:[plugin],
  define:{'import.meta.env.VITE_SIGN_RECORD':JSON.stringify('1')},
  oxc:{jsx:{runtime:'automatic'}},
  build:{outDir:dest,emptyOutDir:true,assetsInlineLimit:0,reportCompressedSize:false}})
const published=join(web,'dist-quay')
copyFileSync(join(published,'huong-dan-quay.json'),join(dest,'huong-dan-quay.json'))
copyFileSync(join(published,'favicon.svg'),join(dest,'favicon.svg'))
const media=join(published,'ki-hieu-vsl')
cpSync(media,join(dest,'ki-hieu-vsl'),{recursive:true,filter:p=>p===media||/^(?:(?:extra-)?[0-9]{3}(?:\.mp4|-[12]\.jpg)|(?:index|extra)\.json)$/.test(p.slice(media.length+1))})
const js=readdirSync(join(dest,'assets')).filter(n=>n.endsWith('.js')).map(n=>read(join(dest,'assets',n))).join('\n')
if(!js.includes('/api/sign/recordings') || !js.includes('huong-dan-quay.json') || /\/api\/(state|stream|board-camera|translate|sign\/(videos|status))/.test(js))throw Error('Check standalone API scope')
console.log('Standalone ready', readdirSync(join(dest,'ki-hieu-vsl')).length, 'media files', js.match(/\/api\/[\w/-]+/g))
