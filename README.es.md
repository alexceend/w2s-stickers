> English documentation: [README.md](README.md). Esta es la versión en español (notas de desarrollo).

# w2s-stickers

WhatsApp Web -> Signal sticker pack (static + animated).

1. **Capture** (Firefox): load `extension/` (about:debugging -> This Firefox -> Load Temporary Add-on -> `extension/manifest.json`), open a chat with stickers on web.whatsapp.com, use the floating panel: Scan stickers -> select -> Export ZIP. Only rendered messages are scanned; scroll and scan again to collect more. See `extension/README.md`.
2. **Convert**: `python3 converter/w2s_convert.py w2s-stickers.zip out/ --default-emoji 😀 --title "My pack" --author me` then `python3 converter/validate.py out/`.
   Output: 512x512 PNG/APNG (<=300 KiB, <=3 s) + `manifest.json`.
3. **Upload**: Signal Desktop (File > Create/Upload Sticker Pack, drag in `out/*.png`, set emoji) or `signal-cli uploadStickerPack out/manifest.json`.

Status: converter tested (fixtures + adversarial inputs). Extension passes lint/unit tests; the DOM assumptions come from a pasted WhatsApp Web snippet (animated = hidden `<img blob:>` + `<canvas>` inside `[data-testid="sticker-container"]`), but it has not run against the live page. WhatsApp's emoji per sticker is not exposed, so a default emoji is used. See `PLAN.md`.

> **Importante:** tras cargar el complemento temporal, **recarga la pestaña de WhatsApp Web** (F5). Firefox solo inyecta content scripts en páginas cargadas después de instalarlo (comprobado en pruebas).

> **Listas del selector de stickers:** WhatsApp solo carga los stickers visibles. Activa **Auto-capture while I scroll** en el panel, abre el selector (favoritos, recientes, cada pack) y haz scroll por cada lista; se recogen solos. Luego *Export ZIP*.

> **Panel:** es flotante y semitransparente; arrástralo por la cabecera. El botón de la extensión en la barra de herramientas lo muestra/oculta (si la pestaña se abrió antes de cargar el complemento, el primer clic la recarga). El ZIP se guarda como `<título>-<autor>-w2s-stickers.zip`.

> **Emojis (Signal pide uno por sticker):** WhatsApp Web no los expone. Opciones: (1) escribe el emoji en el campo bajo cada miniatura del panel antes de exportar; (2) etiqueta después: `python3 converter/label_sheet.py out/ hoja.png` genera una hoja numerada, escribe `emojis.json` (`{"001":"🔥","002":"😂"}`) y reconvierte con `--emoji-map emojis.json`. Un emoji inválido o más de uno se sustituye por `--default-emoji`.

> **Calidad vs. tope de 300 KiB:** un APNG sin pérdida de 512×512 puede pesar varios MB, así que el conversor busca (por bisección) la mejor combinación de tamaño de lienzo (64–512 px, cuadrado), fps (prefiere ≥8) y paleta (128/64/32 colores) que quepa. `report.json` dice qué eligió por sticker. Con tus datos reales: 19 stickers en ~14 s; los animados suelen salir entre 128 y 460 px y 3–15 fps.
> **Subida a Signal:** las reglas del creador de Signal Desktop 8.36 (APNG cuadrado 10–512 px, ≤307200 bytes, bucle infinito, `acTL` antes de `IDAT`) están portadas a `validate.py`. Eso NO es una subida: prueba primero un pack desechable (1 estático + 1 animado) y míralo en el móvil; los packs no se pueden editar ni borrar. Los emojis del `manifest.json` solo los usa `signal-cli`; en Signal Desktop se asignan a mano en su creador.

> **Emojis automáticos (IA local pequeña):** `converter/emoji_suggest.py` compara cada sticker con ~160 emojis usando CLIP ViT-B/32 cuantizado en ONNX (~155 MB, CPU, sin GPU, nada sale de tu máquina salvo la descarga única del modelo).
> ```
> python3 -m venv .venv && .venv/bin/pip install -r converter/requirements-emoji.txt
> .venv/bin/python converter/emoji_suggest.py out/ emojis.json --download      # 19 stickers en ~3 s
> python3 converter/w2s_convert.py w2s-stickers.zip out/ --emoji-map emojis.json
> ```
> Precisión medida con 19 stickers reales: acierta bien animales, objetos y escenas (lobo, perro, atardecer, espada), y falla más en emociones y memes (un coche destrozado salió 😡, un gato con corazón salió 🐱). Imprime las 3 mejores opciones con su porcentaje para corregir a mano las dudosas.
