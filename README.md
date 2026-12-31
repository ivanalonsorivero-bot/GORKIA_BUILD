# GorkIA — Pensamiento Virtual de Gorka

Aplicación de escritorio nativa (**PySide6**), ligera y **100% portable** (Windows `.exe` y macOS `.app` compartiendo pendrive `exFAT`) diseñada para reconstruir, acumular y aplicar el **marco mental y cadena de razonamiento** de **Gorka** ([El Dividendo — @eldividendo3101](https://www.youtube.com/@eldividendo3101)) con trazabilidad total (**"caja de cristal"**).

## Qué hace diferente a GorkIA

1. **Extracción cognitiva profunda (el "cómo" y el "porqué"):** no guarda frases sueltas, sino **cadenas causales** (*señal observada → comprobaciones → lógica → conclusión*), **excepciones/umbrales** y **precedentes fechados**.
2. **Exclusividad de Gorka + Cuarentena de invitados:** distingue fuentes *Solo Gorka* frente a directos con terceros (ej. *Loco del Dividendo*) y aparta automáticamente cualquier idea dudosa a una bandeja de **Cuarentena**.
3. **Fundamentales en tiempo real (Yahoo Finance integrado, 0 € y sin API Key) + Validez temporal:** consulta en directo cotización, PER, EV/EBITDA, ROIC, ROE, márgenes, Deuda Neta/EBITDA, FCF, Payout sobre FCF e historial de 4 años para cualquier empresa o ticker (`Enagás`, `Novo Nordisk`, `PEP`, `ITX.MC`). **La API financiera pone el dato objetivo de hoy y el Cerebro de Gorka pone el criterio**, evitando anacronismos con vídeos antiguos.
4. **Cerebro evolutivo con Historial de Cartera, Diagnóstico de Lagunas y Versionado:** registra compras, ventas y rotaciones reales de Gorka (`portfolio_events`), acumula contexto progresivamente, guarda versiones (`v1`, `v2`, `v3`…) con restauración en 1 clic e identifica **lagunas cognitivas**.
5. **Estilo y Voz Neural Gratuita sin contaminar el criterio:**
   - **Modo Neutro (Recomendado):** análisis frío y causal (tanto en consulta abierta sin opciones como comparando alternativas A/B).
   - **Modo Estilo (2 pasos):** Paso 1 neutro intacto + Paso 2 reescritura estilística con auditoría lado a lado del Paso 1.
   - **Voz TTS en español integrada y gratuita (`edge-tts` — Microsoft Edge Neural, sin API Key):** voz `es-ES-AlvaroNeural` lista para usar al instante (más soporte opcional para ElevenLabs y Fish Audio), con reproductor nativo `QMediaPlayer` y caché portable en `audio_cache/`.
6. **100% portable (Windows y macOS compartiendo pendrive exFAT):**
   ```text
   MiPendrive/GorkIA/
   ├── GorkIA.exe               # Ejecutable Windows
   ├── GorkIA.app               # Paquete macOS
   ├── criterio_y_datos.db      # SQLite + FTS5 (journal_mode=DELETE, seguro para exFAT)
   ├── config.json              # APIs (Gemini, Claude, OpenRouter, TTS) y preferencias
   ├── inbox_contexto/          # Bandeja portable para soltar transcripciones/PDFs en lote
   ├── audio_cache/             # MP3 generados (rutas relativas portables)
   └── exports/                 # Informes exportados a .md
   ```

## Ejecución en desarrollo

```bash
python3.14 -m venv ~/gorkia-venv
source ~/gorkia-venv/bin/activate   # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Compilación portable

- **Windows:** ejecutar `build_windows.bat` → genera `dist\GorkIA.exe`
- **macOS:** ejecutar `./build_mac.sh` → genera `dist/GorkIA.app`
- **GitHub Actions:** `.github/workflows/build.yml` ejecuta las pruebas y compila ambos ejecutables automáticamente en cada push o ejecución manual (*workflow_dispatch*), subiéndolos como *artifacts*.

## Pruebas automatizadas

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```
