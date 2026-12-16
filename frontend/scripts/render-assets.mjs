// Prépare les images de l'application : voiture détourée et icônes.
// Usage : npm run assets
import { existsSync } from 'node:fs'
import sharp from 'sharp'

const SOURCE = 'design/mg3-luxury-grey-source.png'
const CROP = { left: 230, top: 236, width: 1620, height: 840 }

// Le rendu d'origine n'est pas dans le dépôt : sans lui, seules les icônes sont refaites.
if (existsSync(SOURCE)) {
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
}

// L'icône : la voiture de face dans le studio, phares allumés. Même dessin que dans la navigation.
const BODY =
  'M256 128c44 0 74 4 90 16 14 11 28 44 40 74 26 10 40 30 42 60l2 72c0 24-10 36-32 36H114c-22 0-32-12-32-36l2-72c2-30 16-50 42-60 12-30 26-63 40-74 16-12 46-16 90-16Z'
const HEADLIGHT = 'M416 262c-28 2-56 10-82 24 8 14 24 20 44 18 16-2 30-6 40-12 1-10 0-20-2-30Z'
const mirrored = (shape) => `${shape}<g transform="matrix(-1 0 0 1 512 0)">${shape}</g>`

const icon = (scale) => Buffer.from(`
<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 512 512">
  <defs>
    <radialGradient id="mur" cx=".5" cy=".4" r=".7"><stop offset="0" stop-color="#71808f"/><stop offset=".5" stop-color="#333c45"/><stop offset="1" stop-color="#12161a"/></radialGradient>
    <radialGradient id="sol"><stop offset="0" stop-color="#dbe6f0" stop-opacity=".75"/><stop offset=".5" stop-color="#a9b8c6" stop-opacity=".3"/><stop offset="1" stop-color="#a9b8c6" stop-opacity="0"/></radialGradient>
    <linearGradient id="caisse" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3a424a"/><stop offset=".45" stop-color="#1d2227"/><stop offset="1" stop-color="#0b0d0f"/></linearGradient>
    <linearGradient id="contour" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/><stop offset=".45" stop-color="#aab4bd"/><stop offset=".85" stop-color="#aab4bd" stop-opacity="0"/></linearGradient>
    <linearGradient id="vitre" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0a0c0e"/><stop offset="1" stop-color="#2f373f"/></linearGradient>
    <radialGradient id="halo"><stop offset="0" stop-color="#e8f3ff" stop-opacity=".8"/><stop offset=".35" stop-color="#cfe4f8" stop-opacity=".28"/><stop offset="1" stop-color="#cfe4f8" stop-opacity="0"/></radialGradient>
  </defs>
  <rect width="512" height="512" fill="url(#mur)"/>
  <g transform="translate(256 264) scale(${scale * 1.1} ${scale * 0.96}) translate(-256 -264)">
    <ellipse cx="256" cy="412" rx="250" ry="52" fill="url(#sol)"/>
    <ellipse cx="256" cy="402" rx="176" ry="13" fill="#050607"/>
    ${mirrored('<rect x="352" y="356" width="56" height="50" rx="14" fill="#050607"/>')}
    ${mirrored('<path d="M392 214l34-8c8-2 12 4 10 12l-4 12c-2 6-6 8-12 8h-20Z" fill="#2a3036"/>')}
    <path d="${BODY}" fill="url(#caisse)" stroke="url(#contour)" stroke-width="9" stroke-linejoin="round"/>
    <path d="M178 160c24-8 132-8 156 0 12 12 22 36 30 58-60-12-156-12-216 0 8-22 18-46 30-58Z" fill="url(#vitre)"/>
    <path d="M150 322c60 8 152 8 212 0l-18 40c-6 10-14 14-26 14H194c-12 0-20-4-26-14Z" fill="#050607"/>
    <path d="M164 338c56 6 128 6 184 0M172 354c52 5 116 5 168 0" stroke="#4a545d" stroke-width="4" fill="none" stroke-linecap="round"/>
    ${mirrored(`<path d="${HEADLIGHT}" fill="#fff"/>`)}
    ${mirrored('<ellipse cx="380" cy="284" rx="104" ry="58" fill="url(#halo)"/>')}
  </g>
</svg>`)

for (const [name, size, scale] of [
  ['icon-192', 192, 1.02],
  ['icon-512', 512, 1.02],
  ['maskable-512', 512, 0.8],
  ['apple-touch-icon', 180, 1],
  ['favicon-48', 48, 1.12],
]) {
  await sharp(icon(scale)).resize(size, size).png().toFile(`public/icons/${name}.png`)
}

// Pastille monochrome des notifications Android : seule la transparence compte.
await sharp(Buffer.from(`
<svg xmlns="http://www.w3.org/2000/svg" width="384" height="384" viewBox="66 82 380 380">
  <mask id="m"><rect width="512" height="512" fill="#fff"/>
    <path d="M180 164c24-8 128-8 152 0 10 12 20 32 28 54-60-12-148-12-208 0 8-22 18-42 28-54Z" fill="#000"/>
    ${mirrored(`<path d="${HEADLIGHT}" fill="#000"/>`)}
  </mask>
  <g mask="url(#m)" fill="#fff"><path d="${BODY}"/>${mirrored('<rect x="346" y="366" width="60" height="52" rx="16"/>')}</g>
</svg>`)).resize(96, 96).png().toFile('public/icons/badge-96.png')
