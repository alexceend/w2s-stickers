> English documentation: [README.md](README.md). Esta es la versión en español.

# w2s-stickers

Pasa tus stickers de WhatsApp (estáticos **y animados**) a un pack de stickers de **Signal**.

[![CI](https://github.com/alexceend/w2s-stickers/actions/workflows/ci.yml/badge.svg)](https://github.com/alexceend/w2s-stickers/actions/workflows/ci.yml)

## Tutorial (sin saber programar)

Necesitas **Firefox** (con WhatsApp Web) y **Signal Desktop**. No hace falta instalar Python.

### 1. Descarga
Ve a [**Releases**](https://github.com/alexceend/w2s-stickers/releases/latest), baja `w2s-stickers-vX.Y.Z-windows.zip` (o `-linux.zip`) y descomprímelo. Dentro hay:

| Archivo | Para qué sirve |
|---|---|
| `w2s-stickers.xpi` | la extensión de Firefox |
| `W2S-Stickers/` | la aplicación que convierte (`w2s-stickers.exe` en Windows) |
| `LEEME.txt` | estas instrucciones, en corto |

### 2. Instala la extensión (una sola vez)
Arrastra `w2s-stickers.xpi` a una ventana de Firefox y pulsa **Añadir**.

### 3. Captura tus stickers
1. Abre <https://web.whatsapp.com> (pulsa **F5** si ya la tenías abierta). Aparece un panel flotante **W2S sticker capture**: se mueve arrastrando su barra superior y el botón de la extensión en la barra de Firefox lo oculta o lo muestra.
2. Marca **Auto-capture**, abre el selector de stickers (favoritos, recientes o cualquier pack) o un chat, y **haz scroll**: verás aparecer las miniaturas.
3. Escribe el nombre del pack y el autor, y pulsa **Export ZIP**. Se guarda `nombre-autor-w2s-stickers.zip` en Descargas.

### 4. Conviértelos
1. Abre `W2S-Stickers/w2s-stickers` (doble clic). La ventana tiene una pestaña **Guía** con estos mismos pasos.
2. En **Convertir**, pulsa **Elegir ZIP…**, selecciona el ZIP del paso anterior y pulsa **Convertir**.
3. Al terminar se abre una carpeta con los stickers listos (`001.png`, `002.png`…) y un `PASOS-SIGNAL.txt`.

> Windows puede avisar «Windows protegió su PC» porque la app no está firmada digitalmente: pulsa **Más información → Ejecutar de todos modos**.

### 5. Súbelos a Signal
En Signal Desktop: **Archivo → Crear/Subir pack de stickers**. Arrastra todos los `.png`, elige un emoji para cada uno, pon título y autor y sube.

⚠️ Los packs **no se pueden editar ni borrar**. Prueba primero con 2 stickers y míralos en el móvil.

### Emojis automáticos (opcional, avanzado)
El creador de Signal Desktop obliga a elegir el emoji de cada sticker a mano y no tiene opción para hacerlo en bloque. Lo único automático es subir el pack con [`signal-cli`](https://github.com/AsamK/signal-cli), que lee los emojis de `manifest.json`:

```bash
# 1. emojis sugeridos por una IA pequeña local (CLIP, ~155 MB la primera vez), escritos en el manifest
pip install -r converter/requirements-emoji.txt
python3 converter/emoji_suggest.py CARPETA-SIGNAL emojis.json --download --apply
# 2. vincula signal-cli a tu cuenta (una vez; escanea el QR en Signal del móvil: Ajustes → Dispositivos vinculados)
signal-cli link -n w2s
# 3. sube el pack: imprime el enlace para instalarlo
signal-cli -a +TUNUMERO uploadStickerPack CARPETA-SIGNAL/manifest.json
```
Los emojis sugeridos aciertan bien en animales, objetos y escenas y peor en emociones y memes; revisa la lista que imprime el paso 1. Los packs no se pueden editar ni borrar.

## Cómo funciona
- La extensión (`extension/`) solo lee las imágenes que WhatsApp Web ya ha descifrado en tu pestaña; no envía nada a ningún sitio.
- El conversor (`converter/`) ajusta tamaño, fps y colores de los animados para cumplir el límite de Signal (APNG, ≤ 300 KB, ≤ 3 s) y valida el resultado con las mismas reglas que Signal Desktop.
- Emojis: Signal los pide uno por sticker. Por defecto se usa 😀; `converter/emoji_suggest.py` puede proponerlos con un modelo pequeño (CLIP) que se descarga aparte.

## Para desarrolladores
```bash
pip install -r requirements.txt
python3 converter/w2s_convert.py w2s-stickers.zip out/ --title "Mi pack" --author yo
python3 converter/validate.py out/
python3 converter/w2s_app.py            # abre la ventana
python3 converter/tests/test_converter.py && node extension/test/test.js
```
Más detalle en [README.md](README.md), `extension/README.md` y `PLAN.md`. Licencia MIT.
