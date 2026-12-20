# w2s-stickers: WhatsApp Web -> Signal sticker pack

## Arquitectura
1. `extension/` (Firefox y Chrome/Edge/Brave: `shared/` + un manifest por navegador; capture-only): captura los stickers que WhatsApp Web ya descifró (`blob:` URLs) y exporta un ZIP.
2. `converter/` (Python, Pillow): convierte el ZIP/carpeta a un pack compatible con Signal (PNG / APNG) + `manifest.json`.
3. Subida: arrastrar la carpeta a Signal Desktop (File > Create/Upload Sticker Pack) o `signal-cli uploadStickerPack manifest.json`.

## Contrato de intercambio (extension -> converter)
Carpeta o ZIP:
```
stickers/001.webp        bytes exactos capturados, sin tocar
stickers/002.webp
meta.json
```
`meta.json`:
```json
{"title": "My pack", "author": "me",
 "stickers": [{"file": "stickers/001.webp", "emoji": null, "animated": true}]}
```
`emoji` puede ser null; el converter usa `--default-emoji`.

## Salida del converter (limites Signal)
- 512x512, canvas transparente, aspecto conservado.
- Estatico -> PNG. Animado -> APNG, suma de duraciones <= 3000 ms (remuestrear frames, no truncar), bucle infinito.
- <= 300 KiB por sticker: bajar fps/frames primero, luego escala; cuantizar paleta solo como ultimo recurso (iOS + APNG con paleta reportado problematico).
- <= 200 stickers. Un emoji por sticker.
- `manifest.json`: `{title, author, cover?, stickers:[{file, emoji, contentType}]}` (formato signal-cli).

## Verificacion
- `converter/tests` con fixtures generados por Pillow + `validate.py`.
- La captura en WhatsApp Web NO es verificable desde aqui; prueba manual del usuario.
