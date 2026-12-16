// Prépare les images de l'application : voiture détourée et icônes.
// Usage : npm run assets
import sharp from 'sharp'

const SOURCE = 'design/mg3-luxury-grey-source.png'
const CROP = { left: 230, top: 236, width: 1620, height: 840 }

// Le rendu MG est éclairé pour un fond clair. On le baisse pour un studio sombre.
const car = sharp(
  await sharp(SOURCE).extract(CROP).linear([0.84, 0.85, 0.88], [-6, -5, -3]).png().toBuffer(),
)
for (const width of [840, 1620]) {
  await car
    .clone()
    .resize({ width })
    .webp({ quality: 86, alphaQuality: 92, effort: 6 })
    .toFile(`src/assets/mg3-${width}.webp`)
}

const icon = (size, inset) => Buffer.from(`
<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 512 512">
  <rect width="512" height="512" fill="#101214"/>
  <g transform="translate(256 256) scale(${1 - inset}) translate(-256 -256)" fill="none" stroke-linecap="round" stroke-linejoin="round">
    <path d="M76 300c10-34 34-52 74-62l44-58c12-16 30-25 50-25h74c22 0 42 9 56 26l40 50c18 8 26 24 26 46v29" stroke="#D5D9DD" stroke-width="20"/>
    <path d="M76 340h360" stroke="#3B4249" stroke-width="20"/>
    <path d="M76 340h214" stroke="#D5D9DD" stroke-width="20"/>
  </g>
</svg>`)

for (const [name, size, inset] of [
  ['icon-192', 192, 0],
  ['icon-512', 512, 0],
  ['maskable-512', 512, 0.2],
  ['apple-touch-icon', 180, 0.06],
  ['favicon-48', 48, -0.12],
]) {
  await sharp(icon(size, inset), { density: 300 }).resize(size, size).png().toFile(`public/icons/${name}.png`)
}
// Pastille monochrome des notifications Android.
await sharp(Buffer.from(`
<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="60 120 392 260">
  <path d="M76 300c10-34 34-52 74-62l44-58c12-16 30-25 50-25h74c22 0 42 9 56 26l40 50c18 8 26 24 26 46v29M76 340h360" fill="none" stroke="#fff" stroke-width="26" stroke-linecap="round"/>
</svg>`)).resize(96, 96, { fit: 'contain', background: '#0000' }).png().toFile('public/icons/badge-96.png')
