import { createHash } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync, mkdirSync, copyFileSync } from 'node:fs';
import { join } from 'node:path';
import { packs, runtime } from '../public/mt/catalog.js';

export async function prepareTranslation(site) {
  const dir = join(site, 'public/mt/weights');
  mkdirSync(dir, { recursive: true });
  const digest = bytes => createHash('sha256').update(bytes).digest('hex');
  const glue = readFileSync(join(site, 'public/mt/bergamot-translator.js'), 'utf8').replace(/\r\n/g, '\n');
  if (digest(glue) !== 'faff1ef6285b0d26f01787776fd49299dfb756ecb9688aa990c250e66797b47d') {
    throw Error('Unexpected Firefox Translations JavaScript');
  }
  copyFileSync(join(site, 'node_modules/fzstd/umd/index.js'), join(site, 'public/mt/fzstd.js'));
  for (const part of [runtime, ...Object.values(packs).flat()]) {
    const file = join(dir, part.file);
    if (existsSync(file) && digest(readFileSync(file)) === part.sha) continue;
    const res = await fetch('https://firefox-settings-attachments.cdn.mozilla.net/' + part.origin, {
      credentials: 'omit', signal: AbortSignal.timeout(120000),
    });
    if (!res.ok) throw Error('Download failed ' + part.file + ' (' + res.status + ')');
    const data = new Uint8Array(await res.arrayBuffer());
    if (data.length !== part.bytes || digest(data) !== part.sha) throw Error('Unexpected data for ' + part.file);
    writeFileSync(file, data);
  }
}
