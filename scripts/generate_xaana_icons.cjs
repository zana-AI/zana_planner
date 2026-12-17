// From repo root, with sharp@0.34.5 and png-to-ico@2.1.8 installed:
// node scripts/generate_xaana_icons.cjs
const fs = require('node:fs');
const sharp = require('sharp');
const ico = require('png-to-ico');

const svg = fs.readFileSync('webapp_frontend/src/components/ui/xaana.svg', 'utf8');
const light = svg.replace('#57F2CE', '#008C82').replace('#73C6FF', '#2865D8').replace('#B092FF', '#7443D9');
const dirs = ['assets', 'webapp_frontend/public/assets', 'webapp_frontend/Xaana Design System_v2/assets'];

function render(source, size, inset = 0) {
  const box = [-inset, -inset, 559 + inset * 2, 559 + inset * 2].join(' ');
  const vector = source.replace('0 0 559 559', box).replace('<svg ', '<svg width="2048" height="2048" ');
  const image = sharp(Buffer.from(vector)).resize(size);
  return inset ? image.flatten({ background: '#0B1020' }) : image;
}

async function generate() {
  const icons = {
    'xaana_icon.png': await render(light, 660).png().toBuffer(),
    'xaana_icon_dark.png': await render(svg, 660).png().toBuffer(),
    'xaana_icon_192.png': await render(svg, 192, 48).png().toBuffer(),
    'xaana_icon_512.png': await render(svg, 512, 48).png().toBuffer(),
    'favicon.ico': await ico(await Promise.all([16, 32, 48, 64].map(size =>
      render(svg, size, 15).png().toBuffer()))),
  };
  for (const dir of dirs) {
    for (const [file, data] of Object.entries(icons)) fs.writeFileSync(dir + '/' + file, data);
    // Keep previously published URLs working.
    fs.writeFileSync(dir + '/xaana_icon_dark_wText.png', icons['xaana_icon_dark.png']);
  }
  fs.writeFileSync('webapp_frontend/public/favicon.ico', icons['favicon.ico']);
}
generate();
