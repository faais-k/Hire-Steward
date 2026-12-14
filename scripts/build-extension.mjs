import { copyFile, mkdir, readFile } from 'node:fs/promises';

const root = new URL('../extension/', import.meta.url);
const manifest = JSON.parse(await readFile(new URL('manifest.json', root), 'utf8'));
const output = new URL('dist/', root);
await mkdir(output, { recursive: true });
for (const file of ['manifest.json', manifest.action.default_popup, manifest.background.service_worker, 'popup.js', 'popup.css', 'lever-contact.js']) {
  await copyFile(new URL(file, root), new URL(file, output));
}
console.log('Unpacked Hire-Steward extension ready at extension/dist');
