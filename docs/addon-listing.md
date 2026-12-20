# Add-on page text (addons.mozilla.org / GitHub)

**Name:** W2S Sticker Capture

**Icon:** `extension/shared/icons/icon-128.png` (master: `docs/icon-master.png`)

**Category:** Social & Communication · **Tags:** whatsapp, signal, stickers, export, animated

**Summary (≤ 250 characters)**
> Capture the stickers your WhatsApp Web already shows, static and animated, and export them as a ZIP to turn into a Signal sticker pack.

**Resumen (es)**
> Captura los stickers que WhatsApp Web ya muestra, estáticos y animados, y expórtalos en un ZIP para crear un pack de stickers de Signal.

## Description (EN)

Move your favorite WhatsApp stickers to Signal.

W2S Sticker Capture adds a small floating panel to WhatsApp Web. It is off until you click its toolbar button. Open the sticker picker (favorites, recents, any pack) or a chat, scroll, and the add-on collects every sticker as it appears, including animated ones. Then press **Export ZIP** and use the free **W2S Stickers** app to convert the ZIP into a ready-to-upload Signal pack.

**Features**
- Auto-capture while you scroll, or scan what is on screen with one click
- Static and animated stickers, exported untouched
- Floating, draggable, translucent panel (Catppuccin theme that follows WhatsApp's light/dark mode)
- Toolbar button to show or hide the panel
- Optional emoji per sticker; named exports: `title-author-w2s-stickers.zip`

**Privacy:** everything happens in your browser. The add-on only reads the sticker images that WhatsApp Web has already decrypted and displayed in your own tab, saves nothing except the ZIP you export, and sends no data anywhere (no network requests, no analytics).

**Permissions:** access to `web.whatsapp.com` (to find the stickers on the page) and `activeTab` (to show/hide the panel from the toolbar button); your ZIP is saved through the normal browser download.

Unofficial: not affiliated with or endorsed by WhatsApp/Meta or Signal. Only convert stickers you have the right to use.

Open source (MIT): https://github.com/alexceend/w2s-stickers

## Descripción (ES)

Lleva tus stickers favoritos de WhatsApp a Signal.

W2S Sticker Capture añade un pequeño panel flotante a WhatsApp Web. Está apagado hasta que pulsas su botón de la barra. Abre el selector de stickers (favoritos, recientes, cualquier pack) o un chat, haz scroll y el complemento recoge cada sticker según aparece, también los animados. Después pulsa **Export ZIP** y usa la aplicación gratuita **W2S Stickers** para convertir el ZIP en un pack listo para subir a Signal.

**Funciones**
- Captura automática mientras haces scroll, o escaneo de lo visible con un clic
- Stickers estáticos y animados, exportados sin modificar
- Panel flotante, movible y translúcido (tema Catppuccin que sigue el modo claro/oscuro de WhatsApp)
- Botón en la barra para mostrar u ocultar el panel
- Emoji opcional por sticker; exporta como `titulo-autor-w2s-stickers.zip`

**Privacidad:** todo ocurre en tu navegador. El complemento solo lee las imágenes de stickers que WhatsApp Web ya ha descifrado y mostrado en tu propia pestaña, no guarda nada salvo el ZIP que exportas y no envía datos a ningún sitio (sin peticiones de red ni analítica).

**Permisos:** acceso a `web.whatsapp.com` (para encontrar los stickers) y `activeTab` (para mostrar/ocultar el panel desde el botón de la barra); el ZIP se guarda con la descarga normal del navegador.

No oficial: sin relación con WhatsApp/Meta ni con Signal. Convierte solo stickers que tengas derecho a usar.

Código abierto (MIT): https://github.com/alexceend/w2s-stickers

## Notes for the maintainer
- The add-on is signed on the *unlisted* channel, so it has no public AMO page; this text is ready if you later submit it as *listed* (AMO then asks for the icon, summary, description, categories and a privacy statement, all above).
- "No network requests" is true of the add-on: the only `fetch` calls read `blob:` URLs of the current page.
