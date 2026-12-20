> **Usuarios:** no hace falta nada de esto. Descarga el `.xpi` firmado de la página de Releases y arrástralo a Firefox. Lo de abajo es para desarrollo (complemento temporal).

# W2S Sticker Capture (Firefox and Chrome/Edge/Brave)

Layout: `shared/` (the code, once) · `firefox/manifest.json` · `chrome/manifest.json` (Manifest V3) · `build.py` assembles an add-on: `python3 build.py firefox 0.0.1 ../dist/firefox` or `python3 build.py chrome 0.0.1 ../dist/chrome`.

Capture-only extension: reads the stickers WhatsApp Web already decrypted (`blob:` images) and exports a ZIP (`stickers/001.webp...` + `meta.json`) for `../converter`.

## Manual test
1. Firefox: build it (see above), then `about:debugging` -> This Firefox -> Load Temporary Add-on -> pick `dist/firefox/manifest.json`. Chrome/Edge/Brave: `chrome://extensions` -> Developer mode -> Load unpacked -> `dist/chrome`.
2. Open an already logged-in https://web.whatsapp.com chat that shows stickers (reload the tab after loading the add-on). The add-on is OFF by default: click its toolbar icon (badge ON) to show the panel, click again to turn it off. In the panel (bottom-right): Scan stickers, tick the ones you want, set title/author, Export ZIP.
3. Run the converter on the downloaded `w2s-stickers.zip` (see `../converter`).

The panel reports counts of blob imgs, non-WebP ones, and sticker-sized `<video>`/`<canvas>` elements (animated stickers may not be `<img>`; unverified). Fetch errors are shown in the panel.

Tests: `node test/test.js` (needs `unzip`, `python3`). Lint: `npx web-ext lint --source-dir ../dist/firefox`

> **Importante:** tras cargar el complemento temporal, **recarga la pestaña de WhatsApp Web** (F5). Firefox solo inyecta content scripts en páginas cargadas después de instalarlo (comprobado en pruebas).

> **Listas del selector de stickers:** WhatsApp solo carga los stickers visibles. Activa **Auto-capture while I scroll** en el panel, abre el selector (favoritos, recientes, cada pack) y haz scroll por cada lista; se recogen solos. Luego *Export ZIP*.

> **Panel:** es flotante y semitransparente; arrástralo por la cabecera. El botón de la extensión en la barra de herramientas lo muestra/oculta (si la pestaña se abrió antes de cargar el complemento, el primer clic la recarga). El ZIP se guarda como `<título>-<autor>-w2s-stickers.zip`.

> **Emojis (Signal pide uno por sticker):** WhatsApp Web no los expone. Opciones: (1) escribe el emoji en el campo bajo cada miniatura del panel antes de exportar; (2) etiqueta después: `python3 converter/label_sheet.py out/ hoja.png` genera una hoja numerada, escribe `emojis.json` (`{"001":"🔥","002":"😂"}`) y reconvierte con `--emoji-map emojis.json`. Un emoji inválido o más de uno se sustituye por `--default-emoji`.
