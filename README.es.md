> English documentation: [README.md](README.md). Esta es la versión en español.

# w2s-stickers

Pasa tus stickers de WhatsApp (estáticos **y animados**) a un pack de stickers de **Signal**.

[![CI](https://github.com/alexceend/w2s-stickers/actions/workflows/ci.yml/badge.svg)](https://github.com/alexceend/w2s-stickers/actions/workflows/ci.yml)

## Tutorial (sin saber programar)

### Qué necesitas (3 cosas) y dónde conseguirlas

| Qué | Para qué | Dónde |
|---|---|---|
| **Signal Desktop** (vinculado a tu móvil) | recibe el pack | <https://signal.org/download/> |
| **Firefox** (lo más fácil) o **Chrome / Edge / Brave** + la extensión **W2S** | captura los stickers de WhatsApp Web | <https://www.mozilla.org/firefox/new/> · las dos extensiones vienen en la descarga de abajo |
| **La aplicación W2S Stickers** | convierte y sube el pack | [**Releases**](https://github.com/alexceend/w2s-stickers/releases/latest) |

No hace falta instalar Python. Al abrir la aplicación, la sección **Guía** te dice qué de esto ya tienes (✓) y qué falta (✗), con un botón para descargarlo o instalar la extensión.

### 1. Descarga
Ve a [**Releases**](https://github.com/alexceend/w2s-stickers/releases/latest), baja `w2s-stickers-vX.Y.Z-windows.zip` (o `-linux.zip`) y descomprímelo. Dentro hay:

| Archivo | Para qué sirve |
|---|---|
| `w2s-stickers.xpi` | la extensión de Firefox |
| `chrome-extension/` | la misma extensión para Chrome / Edge / Brave (mira «Chrome, Edge, Brave» más abajo) |
| `W2S-Stickers/` | la aplicación que convierte (`w2s-stickers.exe` en Windows) |
| `LEEME.txt` | estas instrucciones, en corto |

### 2. Instala la extensión (una sola vez)
**Firefox:** arrastra `w2s-stickers.xpi` a una ventana de Firefox y pulsa **Añadir** (o pulsa **Instalar** en la Guía de la app).

**Chrome, Edge o Brave:** la versión de Chrome no está en la tienda de Chrome, así que se carga a mano:
1. Deja la carpeta `chrome-extension` del zip en un sitio fijo (Chrome la lee de ahí cada vez).
2. Abre `chrome://extensions` (`edge://extensions`, `brave://extensions`) y activa **Modo desarrollador**.
3. Pulsa **Cargar descomprimida** y elige la carpeta `chrome-extension`.

Chrome puede avisar al arrancar de «extensiones en modo desarrollador»: cierra el aviso.

### 3. Captura tus stickers
1. Abre <https://web.whatsapp.com> e inicia sesión. La extensión está **apagada por defecto**: pulsa su icono en la barra del navegador (en Chrome, si no lo ves, está en el menú de la pieza de puzle: fíjalo). El icono muestra **ON** y aparece el panel flotante **W2S sticker capture** (se mueve arrastrando su barra superior). Pulsa el icono otra vez para apagarla.
2. Marca **Auto-capture**, abre el selector de stickers (favoritos, recientes o cualquier pack) o un chat, y **haz scroll**: verás aparecer las miniaturas.
3. Escribe el nombre del pack y el autor, y pulsa **Export ZIP**. Se guarda `nombre-autor-w2s-stickers.zip` en Descargas.

### 4. Convierte y sube
1. Abre `W2S-Stickers/w2s-stickers` (doble clic). La barra lateral tiene **Guía** (con ✓/✗ de lo que ya tienes), **Convertir** e **Historial**.
2. En **Convertir**, pulsa **Elegir ZIP…**, selecciona el ZIP del paso anterior y pulsa **Convertir y subir**. La app convierte los stickers y elige un emoji para cada uno (la primera vez descarga un modelo pequeño, ~155 MB, que se ejecuta en tu equipo).
3. Te enseña el pack para **revisarlo**: miniaturas animadas, y puedes pulsar el emoji de cualquiera para cambiarlo.
4. Pulsa **Subir a Signal** y confirma. Si Signal Desktop está abierto la app lo cierra (guarda antes lo que estés escribiendo), lo abre en modo local, sube el pack con los emojis ya puestos, lo instala, vuelve a abrir Signal y te da el enlace (también queda copiado al portapapeles).
5. **Historial** guarda lo que has subido y te avisa si intentas subir otra vez los mismos stickers.

> Windows puede avisar «Windows protegió su PC» porque la app no está firmada digitalmente: pulsa **Más información → Ejecutar de todos modos**.

⚠️ Los packs **no se pueden editar ni borrar**. Prueba primero con 2 stickers.

Los emojis los elige solo una IA pequeña que corre en tu equipo: la primera vez descarga el modelo (~155 MB, con comprobación de integridad). Acierta bien con animales, objetos y escenas y peor con emociones o memes.

> Cómo funciona: Signal Desktop se arranca con un puerto de depuración solo local (`127.0.0.1`) y el pack se entrega, cifrado, a la misma función de subida que usa el creador de stickers de Signal. Requiere Signal Desktop vinculado a tu móvil; no se lee ni se guarda ninguna contraseña. Mientras Signal está abierto así, cualquier programa de tu equipo podría hablar con él, por eso la app cierra esa instancia en cuanto termina.

*Alternativa manual:* en Signal Desktop, **Archivo → Crear/subir pack de stickers** (pulsa Alt si no ves el menú), arrastra los `.png` y elige un emoji para cada uno; `PASOS-SIGNAL.txt` lista los sugeridos.

## Cómo funciona
- La extensión (`extension/`, el mismo código para Firefox y Chrome) solo lee las imágenes que WhatsApp Web ya ha descifrado en tu pestaña; no envía nada a ningún sitio.
- El conversor (`converter/`) ajusta tamaño, fps y colores de los animados para cumplir el límite de Signal (APNG, ≤ 300 KB, ≤ 3 s) y valida el resultado con las mismas reglas que Signal Desktop.
- Emojis: Signal los pide uno por sticker. La app los elige con un modelo pequeño (CLIP, local); `converter/emoji_suggest.py` lo hace también por línea de comandos. Subida por línea de comandos: `python3 converter/signal_import.py CARPETA-SIGNAL` (`--dry-run` para probar sin subir).

## Para desarrolladores
```bash
pip install -r requirements.txt
python3 converter/w2s_convert.py w2s-stickers.zip out/ --title "Mi pack" --author yo
python3 converter/validate.py out/
python3 converter/w2s_app.py            # abre la ventana
python3 converter/tests/test_converter.py && node extension/test/test.js
```
Más detalle en [README.md](README.md), `extension/README.md` y `PLAN.md`. Licencia MIT.
