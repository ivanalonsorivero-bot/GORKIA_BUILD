# Guía rápida de uso — GorkIA (Pensamiento Virtual de Gorka)

Esta guía resume el procedimiento paso a paso para:
1. Preparar el entorno y arrancar GorkIA.
2. Cargar y asimilar contenido de Gorka ([`@eldividendo3101`](https://www.youtube.com/@eldividendo3101)).
3. Preguntar bien en el Evaluador para sacarle el máximo rigor analítico.

---

## 1. Arrancar la aplicación en macOS

### Solo el primer día (crear el entorno virtual fuera de Google Drive)
> **Importante:** creamos el entorno en `~/gorkia-venv` (fuera de Google Drive) para evitar que Drive sincronice miles de archivos internos de PySide6.

```bash
cd "/Users/ivanalonsorivero/Library/CloudStorage/GoogleDrive-ivanalonsorivero@gmail.com/Mi unidad/GORKIA"
python3.14 -m venv ~/gorkia-venv
source ~/gorkia-venv/bin/activate
pip install -r requirements.txt
python main.py
```

### A partir del segundo día (arranque rápido en 1 línea)
```bash
cd "/Users/ivanalonsorivero/Library/CloudStorage/GoogleDrive-ivanalonsorivero@gmail.com/Mi unidad/GORKIA" && ~/gorkia-venv/bin/python main.py
```

### Configuración inicial dentro de la app (Pestaña 4 → Configuración)
1. Selecciona tu proveedor principal (**Google Gemini**, **Anthropic Claude** u **OpenRouter**).
2. Pega tu **API Key 1 (principal)** y, si quieres, una **API Key 2 (respaldo opcional)**: si la clave 1 llega a un límite de cuota (`HTTP 429`), GorkIA salta automáticamente a la clave 2 sin interrumpir el proceso.
3. Pulsa **"Cargar modelos disponibles de la API"** y elige tus modelos:
   - **Modelo principal ("Cerebro"):** el más capaz razonando (ej. *Claude Sonnet/Opus* o *Gemini Pro*).
   - **Modelo extracción rápida (opcional):** rápido/barato para leer vídeos largos (ej. *Gemini Flash*, *Claude Haiku* o modelo `:free` en OpenRouter).
   - **Proveedor para extracción de vídeos (opcional):** incluso puedes combinar **2 proveedores con sus propias claves** (por ejemplo, **Gemini** leyendo vídeos + **Claude u OpenRouter** pensando y evaluando).
4. En **Modo de asimilación**, deja **`Automático con respaldo y cuarentena de dudas`** (o cambia a *Asistido* si quieres revisar cada cambio manualmente).
5. Pulsa **"Probar conexión"** y después **"Guardar configuración en config.json"**.

---

## 2. Cómo cargar contenido de Gorka para construir un Cerebro Pensante sólido

### Cómo traer transcripciones de YouTube sin fricción
- **Opción A — Extracción directa desde URL (la más cómoda):** en **Pestaña 1**, pulsa **"Extraer desde URL de YouTube"** → pega el enlace del vídeo de `@eldividendo3101` → pulsa **"Extraer transcripción de YouTube"**. Rellena automáticamente el **título**, la **fecha de publicación** y la **transcripción completa** sin descargar el vídeo. Revisa si es *Solo Gorka* o *Con invitados* y pulsa Guardar.
- **Opción B — Pegar manualmente:** si un vídeo tuviera los subtítulos restringidos o bloqueados por IP, abre YouTube → **"Mostrar transcripción"** → copia y pega en el mismo cuadro (GorkIA limpia automáticamente las marcas `01:23`).
- **Opción C — En lote con `inbox_contexto/`:** guarda archivos `.txt`, `.md`, `.pdf`, `.srt` o `.vtt` dentro de `inbox_contexto/` nombrándolos con la fecha al inicio (ej. `2024-06-15_trampas_de_dividendo.txt`) y pulsa **"Escanear inbox_contexto/"**.

### Orden recomendado de entrenamiento (por oleadas)
1. **Oleada 1 — Los cimientos (3 a 5 fuentes troncales):**
   - Vídeos o apuntes donde Gorka explica su filosofía, qué es calidad para él, cómo detecta trampas de dividendo, cómo analiza deuda/FCF y su gestión emocional.
   - Márcalos como **`Solo Gorka`** + **`Alta — Fuente clave`** + su **fecha**.
   - Pulsa **"Asimilar fuentes pendientes"** y revisa la `v1` resultante en la **Pestaña 2 (Cerebro Pensante)**.
2. **Oleada 2 — Directos Q&A y análisis de empresas concretas:**
   - Aquí el motor aprende **cadenas causales reales** (*qué señal ve → qué comprueba → por qué descarta o acepta*) y **excepciones sectoriales**.
   - **Imprescindible:** pon siempre la **fecha real del vídeo** para que la regla anti-anacronismo distinga el contexto de mercado de aquel año frente al de hoy.
3. **Oleada 3 — Vídeos con invitados (ej. Loco del Dividendo):**
   - Márcalos siempre como **`Varios interlocutores`** indicando el nombre del invitado.
   - Después de asimilar, entra en **Pestaña 1 → "Notas cognitivas y Cuarentena"** (filtra por *Cuarentena*), aprueba lo que sea claramente de Gorka y descarta el resto.
4. **Consolidación periódica:**
   - Cada vez que sumes un nuevo lote o limpies la cuarentena, ve a **Pestaña 2 → "Sintetizar Cerebro desde notas"**.
   - Fíjate en el panel **"Lagunas detectadas"** de la Pestaña 2: te dirá qué temas aún tienen poca evidencia (ej. *criterios de venta*, *REITs*, *gestión de liquidez*) para saber exactamente qué vídeos buscar después.

---

## 3. Cómo "preguntar" en el Evaluador (Pestaña 3)

### Regla de oro: Datos objetivos en tiempo real + Sesgo de Gorka
En la **Pestaña 3 (Consultar / Evaluar)**:
- **La API integrada de Yahoo Finance aporta los números reales de hoy** (precio, caída desde máximos 52s, PER, EV/EBITDA, FCF Yield, Dividend Yield, Payout contable y **Payout sobre Free Cash Flow**, ROIC estimado, ROE, márgenes, Caja, Deuda Total, **Deuda Neta / EBITDA** y evolución anual de 4 ejercicios), sin coste ni API Key.
- **El Cerebro Virtual de Gorka aporta el marco mental, las exigencias de calidad y el veredicto**, contrastando los datos actuales frente a cualquier comentario o movimiento de cartera histórico.

### Dos modos de consulta (las opciones son 100% opcionales)
1. **Consulta abierta (sin tarjetas de opciones):**
   - Escribe libremente tu pregunta (ej.: *"¿Tendría sentido incorporar Enagás o Novo Nordisk hoy según Gorka?"* o *"¿Qué opina Gorka de superar el 10% en una sola posición?"*).
   - Si tu pregunta trata de empresas concretas, escríbelas en la barra **Datos objetivos en tiempo real — Yahoo Finance** (ej. `Enagás, Novo Nordisk` o `ENG.MC, NVO`). Puedes pulsar **"Ver datos ahora"** para previsualizar sus fundamentales al instante o pulsar directamente **"Consultar al Cerebro de Gorka"**.
2. **Comparador de alternativas (`+ Comparar A vs B` / `+ Añadir opción`):**
   - Añade tarjetas solo cuando quieras enfrentar y puntuar alternativas concretas.
   - En cada tarjeta escribe el nombre o ticker y pulsa **"Traer datos Yahoo"** para rellenar su ficha fundamental automáticamente (o deja marcada la casilla *"Obtener fundamentales en tiempo real automáticamente"*).
   - También puedes añadir una tarjeta llamada **`Mantener liquidez / Esperar`** (GorkIA detecta que no es una acción cotizada y la evalúa como alternativa de paciencia).

### Escuchar la respuesta en voz alta (gratis y sin API Key)
- Al terminar cualquier consulta, pulsa **"Escuchar respuesta"**. Por defecto usa la voz neural gratuita integrada en español (**Microsoft Edge Neural — `es-ES-AlvaroNeural`**) y guarda el `.mp3` en `audio_cache/` para reproducirlo al instante cuando reabras la consulta. Puedes cambiar entre voces gratuitas en español o conectar ElevenLabs / Fish Audio en **Pestaña 4 → Configuración**.

---

## 4. Cómo llevar GorkIA a tu pendrive (con todo el conocimiento ya aprendido)

Todo lo que vas alimentando y entrenando (transcripciones completas, fragmentos FTS5, notas cognitivas, movimientos de cartera, Manual de Criterio, Ficha de Estilo e historial) **vive dentro de un único archivo ligero**: **`criterio_y_datos.db`** (junto con tus ajustes en **`config.json`** y los audios en `audio_cache/`).

Cuando compiles el ejecutable (`./build_mac.sh` para `GorkIA.app` y/o `build_windows.bat` para `GorkIA.exe`), para dejar tu pendrive `exFAT` 100% listo para usar en cualquier Mac o PC Windows solo tienes que copiar en la **misma carpeta del pendrive**:
- `GorkIA.app` (para abrir en macOS) y/o `GorkIA.exe` (para abrir en Windows)
- `criterio_y_datos.db` (todo el Cerebro y transcripciones acumuladas)
- `config.json` (tus claves y preferencias)
- *(Opcional)* `audio_cache/` y `exports/`

---

## 5. Colaborar entre Mac y Windows compartiendo esta carpeta de Google Drive

1. **En Google Drive:** comparte la carpeta `GORKIA` con la otra persona. Ella debe instalar **Google Drive para ordenador** en su PC Windows, añadir la carpeta a *Mi unidad* y marcarla con clic derecho → **Acceso sin conexión → Disponible sin conexión**.
2. **Cómo la abre cada uno con doble clic (desde la carpeta `PARA LANZAR GORKIA`):**
   - **Tú en Mac:** entra en `PARA LANZAR GORKIA` → doble clic en `1_Abrir_GorkIA_en_Mac.command`.
   - **La otra persona en Windows:** entra en `PARA LANZAR GORKIA` → doble clic en `GorkIA.exe` (si ya está ahí) o en `2_Abrir_GorkIA_en_Windows.bat` (que lo prepara y abre solo).
   - **En móvil Android (Modo Bolsillo — Solo Consulta + Yahoo Finance):** instala `GorkIA_Movil.apk`, ve a la pestaña inferior **Datos / IA** y pulsa *"Cargar criterio_y_datos.db desde Drive"* e *"Importar config.json desde Drive"*.
   - **Para fabricar `GorkIA_Movil.apk` y `GorkIA.exe` en la nube gratis:** doble clic en `PARA LANZAR GORKIA/3_Compilar_APK_y_EXE_en_GitHub.command`.
3. **Semáforo automático anti-choque (`gorkia_en_uso.json`):** si uno de los dos tiene GorkIA abierto, al otro le aparecerá un aviso automático indicando quién lo está usando para que no os piséis la base de datos.
4. **Plan B (copiar al disco duro local):** si en algún momento la otra persona prefiere copiar la carpeta a su Escritorio/disco duro local de Windows, funcionará al 100% de forma independiente. Si añade vídeos allí y luego queréis juntar su trabajo con el tuyo, solo tenéis que pulsar **"Fusionar otra base (.db)"** en la **Pestaña 1** y seleccionar su archivo `criterio_y_datos.db`.

### Cómo interpretar y mejorar el resultado
- Empieza leyendo **Sección 2 (Descartadas y reglas violadas)** y **Sección 3 (Cómo llega Gorka a esta conclusión)**.
- Revisa los **datos faltantes** que GorkIA señale: si falta un dato clave (ej. FCF real tras capex), añádelo a la opción y re-evalúa.
- Abre la pestaña **"Trazabilidad (Caja de Cristal)"** para verificar exactamente qué notas causales y qué vídeos de Gorka respaldan el veredicto.
- Si detectas un matiz que sabes que Gorka aplica y el Cerebro aún no refleja, **añade una nota rápida o un vídeo sobre ese tema en la Pestaña 1** y asimílalo: cada iteración afina más el pensamiento virtual.

