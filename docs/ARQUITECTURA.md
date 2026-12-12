# Arquitectura y mantenimiento

## Estructura

| Componente | Responsabilidad |
|---|---|
| `app/ui.py` | Ventana Qt, biblioteca, cola, trabajo asíncrono, ajustes y monitor. |
| `app/viewer.py`, `app/editor.py` | Visualización, comparación, regiones y corrección manual. |
| `app/store.py` | SQLite, migraciones, huellas, cola, historial, notas y correcciones. |
| `app/imaging.py` | Inspección de archivos, rasterización por página, OCR, regiones, limpieza y tipografía. |
| `app/worker.py` | Trabajo secuencial, puntos de control, traducción contextual y publicación progresiva. |
| `app/review_summary.py` | Agrupación de incidencias de páginas en revisión o con error. Lee los avisos guardados en SQLite y deduplica los mensajes de cada página. |
| `app/translation.py` | Gestión de llama.cpp y OPUS‑MT, peticiones locales y liberación de modelos. |
| `app/narrative.py` | Recuperación de diálogos anteriores y notas confirmadas. |
| `app/resources.py` | Métricas de procesos, RAM, GPU y disco, prioridad y propiedad de procesos en Windows. |
| `app/exporting.py` | PDF rasterizado, carpetas PNG/JPG y empaquetado ZIP/CBZ. |
| `scripts/`, `tests/` | Instalación y diagnóstico reproducibles, pruebas sintéticas y medición. |

## Selección de componentes

- RapidOCR con ONNX Runtime reutiliza los modelos PP‑OCR para detección y reconocimiento en CPU. Se complementa con modelos específicos para coreano y cirílico. El OCR de Windows aporta una lectura opcional en los idiomas con paquete instalado. Manga OCR sigue siendo un candidato de comparación para furigana y japonés difícil. [RapidOCR](https://rapidai.github.io/RapidOCRDocs/main/en/) · [Manga OCR](https://github.com/kha-white/manga-ocr)
- PDFium y Pillow cubren la importación, las miniaturas y las imágenes de trabajo. Qt para Python ofrece el visor y el editor nativos de Windows x64. SQLite permite confirmar cada cambio y recuperar la cola sin instalar un servicio aparte. [PDFium en Python](https://pypdfium2.readthedocs.io/en/stable/python_api.html) · [Qt para Windows](https://doc.qt.io/qt-6/windows.html) · [SQLite WAL](https://sqlite.org/wal.html)
- PLaMo 2B es la opción automática japonés–español cuando sus pesos están instalados. Hy‑MT3 1.8B es el modelo contextual general. Sus pesos Q4_K_M ocupan 1,35 GB y llama.cpp puede ejecutar el mismo archivo en CPU o Vulkan. OPUS‑MT cubre los dos pares prioritarios con menor presión de memoria. La selección se apoya en mediciones de calidad y consumo de los dos recorridos. [Hy‑MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Mediciones](PRUEBAS.md)
- OpenCV cubre las máscaras y reparaciones económicas. MI‑GAN y LaMa añaden reconstrucción localizada cuando el perfil de máxima calidad encuentra una máscara confiable. Qwen3.5 se mantiene como revisor opcional por sus errores registrados en las pruebas. [MI‑GAN](https://github.com/Picsart-AI-Research/MI-GAN) · [Qwen3.5 2B](https://huggingface.co/Qwen/Qwen3.5-2B)

## Procesamiento y recuperación

La importación guarda el orden de las páginas, referencias dentro de la fuente, capítulos a partir de marcadores o carpetas y una huella SHA‑256 para detectar obras duplicadas y cambios en el original. Los escaneos PDF compatibles se decodifican con los píxeles de su imagen nativa. PDFium rasteriza bajo demanda las demás páginas. Los archivos de ZIP y CBZ se leen en memoria con límites y sin extraer sus rutas al disco. PDFium se protege con un bloqueo por proceso. RapidOCR usa modelos ONNX locales para detectar líneas y agrupar regiones por geometría. Cada región tiene un ID, polígono o caja, idioma, texto, puntuación del OCR cuando existe y advertencias.

El trabajador transita por detección, OCR confirmado, traducción por región, composición y validación. Guarda cada traducción en cuanto la obtiene. Los PNG se escriben atómicamente con nombres únicos y se publican mediante una transacción. Las exportaciones recorren instantáneas de resultados confirmados y cargan una imagen por vez. Un cambio manual modifica la revisión de la página. Un trabajador con una revisión anterior descarta su intento de publicación y vuelve a leer el estado. El editor combina los campos modificados con el último punto de control para conservar traducciones recién guardadas en otras regiones.

En los perfiles con OCR híbrido, una línea inglesa horizontal de confianza baja dentro de un grupo legible puede volver a leerse a resolución nativa. Se examinan hasta tres grupos por página. Las dos variantes del recorte deben coincidir con confianza mínima de 0,93 y se conserva la primera lectura en `raw_ocr`. El cotejo con texto seleccionable del PDF solo corrige espacios si los caracteres coinciden. La agrupación separa las filas numéricas y las fórmulas de la prosa contigua para conservar la posición de sus cifras. El glosario del usuario tiene prioridad sobre los equivalentes técnicos sugeridos por el contexto.

La máscara `highlighted_line` busca una banda gris rectangular en papel blanco con varios caracteres alineados. Rechaza trazos que atraviesan la franja, colores y formas sin texto. Al componer, las ampliaciones de la caja también descartan márgenes que contengan trazos oscuros conectados. La decisión queda registrada por fragmento en el diagnóstico.

En fondos simples se reparan los píxeles de los caracteres. En un globo cerrado, la rotulación calcula el centro del cuerpo, ajusta cada línea al ancho disponible y verifica que toda la tinta nueva quede dentro del interior. Comic Neue Bold es la fuente inicial de los diálogos cuando cubre los caracteres. En máxima calidad, la planificación prueba fondos uniformes, degradados comprobados y patrones repetibles antes de solicitar MI‑GAN o LaMa. Las máscaras se calculan desde el original inmutable. Cada región confirma todos sus fragmentos antes de aplicar una sola reparación. La rotulación va sobre una capa de fondo ya compuesta. La evaluación comprueba contorno, textura y conservación exterior al comparar candidatos. Comic Text Detector puede proponer otra máscara dentro del soporte OCR. LaMa divide recortes grandes en mosaicos nativos con solapamiento. La caché distingue revisión, peso, máscara y parámetros. El traductor se descarga antes de abrir una sesión de reconstrucción y los reconstructores se ejecutan por turnos. Las variantes ambiguas conservan el original y se marcan para revisión. [Comic Neue](https://github.com/crozynski/comicneue)

La pausa cooperativa termina la unidad en curso y deja de asignar unidades nuevas. Si tarda más de 22 segundos, la interfaz finaliza los procesos del trabajo. La acción **Liberar recursos** los finaliza inmediatamente. Windows Job Objects acotan ese cierre a los procesos de Mika. Los puntos de control ya confirmados quedan en SQLite. Al reabrir, Mika restaura los estados interrumpidos a la fase previa que puede repetir. Una instancia de la interfaz mantiene el bloqueo local de la base de datos.

## Memoria narrativa y revisión

En las líneas horizontales inglesas de un PDF, Mika contrasta el OCR con una franja central de la capa de texto. Solo puede ajustar espacios cuando los demás caracteres coinciden. Conserva la puntuación final del OCR y la lectura inicial en `raw_ocr`. Los escaneos sin texto y las páginas rotadas mantienen la ruta visual. Una cantidad decimal situada en una línea independiente se separa de la frase y conserva su posición en la imagen. Las fichas, las correcciones manuales y el glosario de la obra tienen prioridad sobre las propuestas automáticas.

La auditoría busca posibles omisiones fuera de globos en inglés y japonés. En inglés exige una fila de trazos diferentes y alineados para filtrar patrones repetidos. Dentro de una zona ya rotulada, el análisis compara los componentes de la tinta original con la imagen reparada. Si encuentra restos suficientes en una máscara compatible, máxima calidad prueba una ampliación local una vez. La acepta si reduce al menos un 55 % los píxeles residuales medidos sin invadir zonas vecinas o ya editadas. Los intentos y sus resultados se guardan en `composition`. Los efectos japoneses breves también se comprueban por contraste.

Hy‑MT3 recibe el texto de la región, las líneas cercanas en orden de lectura, las coincidencias del glosario y, en los perfiles de mayor contexto, extractos de diálogos previos y notas confirmadas. Las notas pueden registrar personajes, apodos, pronombres, relaciones, voz, escenas, eventos y dudas. La página y el ID de región vinculan la nota con su evidencia. Las dudas se conservan para revisión humana. Las notas editoriales se introducen desde la interfaz. Mika guarda también extractos literales y declaraciones explícitas de nombre y pronombres. El índice FTS5 con trigramas permite recuperar referencias más antiguas en la misma obra, incluso fuera de las páginas cercanas.

Cada resultado conserva el OCR, la traducción inicial, la versión publicada, el motor y la alternativa cuando existe. Las comprobaciones detectan casos como números perdidos, coincidencia con el original y posibles frases omitidas. El modo de máxima calidad puede volver a traducir las regiones señaladas y elegir una variante si reduce las alertas verificables. El revisor opcional Qwen3.5 se carga después de cerrar el traductor y acepta cambios solamente con una referencia literal válida. La interfaz marca las propuestas aceptadas para comprobación humana. Las ediciones guardan historial y se pueden incorporar al glosario. Las correcciones manuales permanecen al retraducir la página.

## Presupuesto de recursos

| Perfil | Hilos iniciales de GGUF | Contexto | Vecinas por lado | Objetivo inicial RAM / VRAM |
|---|---:|---:|---:|---:|
| Ligero | 2 | 768 tokens | 1 | 4900 / 1024 MiB |
| Equilibrado | 3 | 1536 tokens | 1 | 4300 / 896 MiB |
| Máxima calidad | 3 | 2048 tokens | 2 | 4300 / 896 MiB |
| Nocturno | 5 | 2048 tokens | 2 | 4000 / 768 MiB |

Los objetivos se usan para planificar la carga. El consumo real incluye cachés y asignaciones del sistema. Automático conserva el GGUF en Máxima calidad. En los otros perfiles puede usar OPUS‑MT para los dos pares prioritarios con un mínimo inicial de 2200 MiB disponibles. OPUS‑MT carga un par por vez. Para el GGUF, Automático favorece CPU por debajo de 5500 MiB disponibles y puede probar Vulkan con margen adicional. El trabajador conserva un modelo activo incluso cuando la RAM libre baja por su propia carga. La reserva inicial se verifica al abrir un motor. Vulkan ajusta su presupuesto con el valor de VRAM dedicada reportado por NVIDIA cuando está disponible.

El proceso de trabajo usa prioridad inferior a la normal. El monitor mide los procesos propios y GPU a través de psutil y NVML, aplica histéresis ante presión y muestra las métricas no disponibles como tales. El RSS suma el conjunto residente de los procesos. Incluye memoria compartida y difiere del valor privado de un proceso. En este equipo, el disco se mide en bytes por segundo.

## Datos y privacidad

La biblioteca activa y las versiones archivadas se administran con transacciones de SQLite. Archivar guarda el estado y retira el trabajo de la cola. Traducir desde cero genera una ID nueva y páginas pendientes para las mismas referencias. La ficha de reparto confirmada se guarda en las opciones de cada obra. Los índices de diálogos y de observaciones se reconstruyen al restaurar una versión. La eliminación definitiva opera sobre una obra archivada y sus archivos de render administrados.

El esquema 9 añade diagnósticos por página. Detección persiste pasadas, polígonos candidatos, estado y agrupación. La composición añade contornos de máscara, huellas tipográficas, estado y causa por región. También registra tiempos de OCR, traducción, carga de traductor, composición, auditoría y publicación. La auditoría final añade advertencias localizadas. En máxima calidad puede reexaminar hasta tres posibles omisiones. Si dos recortes corroboran una lectura, incorpora la región y traduce solo el texto nuevo. Las lecturas de efectos con glifos separados conservan las cajas individuales y el OCR inicial. Esos datos se guardan con la misma revisión que el resultado. Las fichas guardan la identidad y la forma de salida por grafía. Cuando cambia una ficha, se invalidan las traducciones automáticas de las apariciones plausibles. Un caso previo sin lectura puede reabrirse si aparece después una lectura explícita no contradictoria. El OCR y las correcciones manuales se conservan.

El trabajador carga un solo traductor nativo a la vez. Para japonés–español puede usar una ruta y una plantilla independientes. Las reparaciones de fondo se pueden reutilizar por identidad de recorte, máscara y modelo. Los perfiles equilibrado, calidad y nocturno permiten cobertura y auditoría complementarias con una comprobación de pausa entre pasadas. [Validación de la actualización](ACTUALIZACION_JAPONESA.md)

`.data/studio.db` guarda rutas locales de fuentes, progreso, OCR, traducciones, notas y configuraciones. `.data/renders` contiene PNG publicados. Estos datos son privados. Para copiar el proyecto, cierra la aplicación, respalda `.data` y conserva acceso a las rutas originales. Los archivos originales no se sobrescriben al exportar. Los modelos y el entorno se pueden regenerar mediante los instaladores. `.gitignore` excluye datos del programa, binarios, modelos y la carpeta personal de pruebas que ya existía.

El historial técnico de la cola guarda fechas y estados. Los diálogos se conservan en la base de datos y en las salidas locales. Las notificaciones de la bandeja muestran estados generales. Los modelos se cargan de archivos instalados y las peticiones al GGUF pasan por una conexión autenticada de loopback, con `--offline` activo. Las descargas de instalación no requieren imágenes ni documentos de la biblioteca.

## Extensiones

- Añade un motor detrás de la interfaz `translate(..., context, glossary)` y verifica sus pares de idioma, formatos de respuesta, límites y licencias antes de habilitarlo.
- Mantén independientes los códigos de idioma del OCR y la traducción. Declara soporte al pasar pruebas reales de ambos componentes.
- Para modificar SQLite, añade una migración versionada y conserva las correcciones manuales y las referencias a los resultados.
- Para introducir reconstrucción neuronal o un revisor separado, mide el rendimiento con el traductor descargado y compara la calidad frente al recorrido actual.

## Referencias para mejorar la traducción de manga

- **BallonsTranslator** permite combinar detectores, OCR y composición. Su documentación incluye Koharu Layout HighRes para detección y máscaras y Manga OCR para japonés. Sirve como referencia para probar recuperación de globos y restauración sin cambiar el motor de traducción. [Documentación de BallonsTranslator](https://github.com/dmMaze/BallonsTranslator/blob/dev/README_EN.md)
- **Manga Image Translator** ofrece un modo por lotes local y comparación entre su detector predeterminado y Comic Text Detector. El documento recomienda OCR de 48 píxeles para japonés y especifica qué traductores admiten contexto multipágina. [Documentación de Manga Image Translator](https://github.com/zyddnys/manga-image-translator#usage)
- **Lumina** documenta contexto de página y continuidad entre capítulos. Para traducir utiliza un endpoint de IA configurable, con opciones locales compatibles como Ollama o LM Studio. [Documentación de Lumina](https://github.com/lumina-tl/lumina#translation)

La comparación de calidad debe medir cobertura de globos, palabras no reconocidas, nombres, tratamientos, referentes y fidelidad de la traducción. La investigación publicada también evalúa la imagen y el contexto de páginas completas porque afectan a la interpretación del diálogo. [Context-Informed Machine Translation of Manga, COLING 2025](https://aclanthology.org/2025.coling-main.232/)
