# Arquitectura y mantenimiento

En **Máxima calidad editorial automática**, el trabajador procesa un bloque de diálogos, guarda el avance y publica el resultado página a página. Primero reconoce el texto, luego analiza la escena, traduce y revisa. Los componentes gráficos componen la página y comprueban el resultado. Cada etapa puede dejar observaciones en SQLite. El [informe editorial](EDITORIAL.md) reúne las decisiones sobre modelos, mediciones y límites observados. La [guía de uso](USO.md) describe los controles de la interfaz.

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
| `app/editorial_pipeline.py` | Orden de las sesiones, reanudación por grupo, traducciones conjuntas y límites de reintento. |
| `app/scene_model.py` | Sesiones Qwen con llama.cpp, formatos de respuesta, tiempo y cancelación. |
| `app/narrative.py`, `app/scene_director.py` | Declaraciones explícitas, notas, citas, hipótesis de escena y continuidad entre turnos. |
| `app/characters.py`, `app/japanese.py`, `app/japanese_lexicon.py` | Reparto, alias, lecturas, contexto de nombres y tratamientos. |
| `app/semantic_editor.py` | Comparación bilingüe por conversación y comprobación de las propuestas. |
| `app/language_checks.py`, `app/scene_checks.py` | Comprobación de negación, límites de nombres y glosario, compatibilidad de las intenciones y referencias de tercera persona. |
| `app/editorial_style.py`, `app/art_lettering.py`, `app/expressive_symbols.py` | Prioridad del texto, fuentes, transformación de rótulos y protección de símbolos. |
| `app/balloon_geometry.py`, `app/balloon_wrap.py` | Espacio interior, alternativas de posición, líneas y división silábica. |
| `app/reconstruction.py`, `app/repair_cache.py` | Reparación por recorte, evaluación y reutilización de resultados. |
| `app/visual_direction.py`, `app/visual_supervisor.py` | Preparación de imágenes para Qwen, controles visuales independientes y recomposición selectiva. |
| `app/balloon_inventory.py`, `app/coverage_recovery.py` | Detección complementaria de posibles omisiones y recuperación con lecturas locales. |
| `app/resources.py` | Métricas de procesos, RAM, GPU y disco, prioridad y propiedad de procesos en Windows. |
| `app/exporting.py` | PDF rasterizado, carpetas PNG/JPG y empaquetado ZIP/CBZ. |
| `scripts/`, `tests/` | Instalación y diagnóstico reproducibles, pruebas sintéticas y medición. |

## Selección de componentes

- RapidOCR con ONNX Runtime reutiliza los modelos PP‑OCR para detección y reconocimiento en CPU. Se complementa con modelos específicos para coreano y cirílico. El OCR de Windows aporta una lectura opcional en los idiomas con paquete instalado. Manga OCR sigue siendo un candidato de comparación para furigana y japonés difícil. [RapidOCR](https://rapidai.github.io/RapidOCRDocs/main/en/) · [Manga OCR](https://github.com/kha-white/manga-ocr)
- PDFium y Pillow cubren la importación, las miniaturas y las imágenes de trabajo. Qt para Python ofrece el visor y el editor nativos de Windows x64. SQLite permite confirmar cada cambio y recuperar la cola sin instalar un servicio aparte. [PDFium en Python](https://pypdfium2.readthedocs.io/en/stable/python_api.html) · [Qt para Windows](https://doc.qt.io/qt-6/windows.html) · [SQLite WAL](https://sqlite.org/wal.html)
- En máxima calidad y nocturno, con destino español, `backend` en `auto`, `cpu` o `vulkan` y `editorial_enabled` activo, el trabajador puede consultar a [Qwen3.5 2B](https://huggingface.co/Qwen/Qwen3.5-2B) y [Qwen3.5 4B](https://huggingface.co/Qwen/Qwen3.5-4B). En automático prefiere 2B para las escenas y 4B para la revisión. La selección considera los archivos presentes y el margen al abrir cada sesión. La revisión con imágenes requiere el proyector de la misma variante. La instalación editorial incluye ambos proyectores.
- La traducción japonés–español de esos dos perfiles prioriza [PLaMo 3 Translate 2B](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF) cuando sus pesos están disponibles y ambos campos de modelo están vacíos. Una ruta japonesa explícita tiene prioridad sobre la general. [Hy‑MT3 1.8B](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF) es el traductor general predeterminado. [llama.cpp](https://github.com/ggml-org/llama.cpp) ejecuta los GGUF en CPU o Vulkan. OPUS‑MT cubre los dos pares prioritarios en CPU con menor presión de memoria. [Mediciones de traducción](PRUEBAS.md)
- OpenCV calcula máscaras y propone reparaciones locales. [MI‑GAN](https://github.com/Picsart-AI-Research/MI-GAN) y LaMa pueden reconstruir fondos difíciles bajo control de las máscaras y del presupuesto disponible. La dirección visual devuelve indicios de defectos por identificador. La edición de píxeles corresponde al compositor y al supervisor.

## Procesamiento y recuperación

La importación guarda el orden de las páginas, referencias dentro de la fuente, capítulos a partir de marcadores o carpetas y una huella SHA‑256 para detectar obras duplicadas y cambios en el original. Los escaneos PDF compatibles se decodifican con los píxeles de su imagen nativa. PDFium rasteriza bajo demanda las demás páginas. Los archivos de ZIP y CBZ se leen en memoria con límites y sin extraer sus rutas al disco. PDFium se protege con un bloqueo por proceso. RapidOCR usa modelos ONNX locales para detectar líneas y agrupar regiones por geometría. Cada región tiene un ID, polígono o caja, idioma, texto, puntuación del OCR cuando existe y advertencias.

### Estados de la página

| Estado persistente | Trabajo o resultado |
| --- | --- |
| `pending`, `detecting` | Página aún pendiente o en reconocimiento. Se puede adelantar el OCR de páginas vecinas. |
| `ocr` | Regiones disponibles para la selección editorial y el análisis narrativo. Una recuperación de texto puede volver a este estado. |
| `translating` | El trabajador guarda cada traducción al obtenerla y reutiliza regiones vigentes. |
| `translated`, `revising` | Borrador disponible o evaluación por grupos. Los resultados de revisión vuelven a `translated` antes de componer. |
| `rendering` | Reparación, rotulación y, según el perfil, auditoría o supervisión. |
| `done`, `review` | Imagen guardada y disponible. El segundo estado conserva excepciones. La aprobación manual también puede llevar una página a `done`. |
| `error` | El paso no pudo terminar. El reintento depende de los datos guardados. |

Los PNG se escriben atómicamente con nombres únicos. La publicación comprueba la revisión de la página mediante una transacción. Si una edición manual cambió esa revisión, el trabajador descarta el intento de publicación y vuelve a leer el estado. El editor combina los campos modificados con el último punto de control para conservar las traducciones recién guardadas en otras regiones. Las exportaciones recorren instantáneas de resultados guardados y cargan una imagen por vez.

### Reconocimiento y edición gráfica

En los perfiles con OCR híbrido, una línea inglesa horizontal de confianza baja dentro de un grupo legible puede volver a leerse a resolución nativa. Se examinan hasta tres grupos por página. Las dos variantes del recorte deben coincidir con confianza mínima de 0,93 y se conserva la primera lectura en `raw_ocr`. El cotejo con texto seleccionable del PDF solo corrige espacios si los caracteres coinciden. La agrupación separa las filas numéricas y las fórmulas de la prosa contigua para conservar la posición de sus cifras. El glosario del usuario tiene prioridad sobre los equivalentes técnicos sugeridos por el contexto.

Tras detectar, `apply_editorial` registra para cada región la categoría, la prioridad, el estilo y el motivo de la decisión. `editorial_profile=natural` puede preservar créditos, decoración y repeticiones ambientales. `exhaustive` también intenta esos textos secundarios. Ambos mantienen los símbolos gráficos independientes y las exclusiones del usuario. El original reconocido se conserva. Cambiar de perfil puede reabrir regiones secundarias sin borrar traducciones manuales. [Estilos y símbolos](ESTILO_EDITORIAL.md)

La máscara `highlighted_line` busca una banda gris rectangular en papel blanco con varios caracteres alineados. Rechaza trazos que atraviesan la franja, colores y formas sin texto. Al componer, las ampliaciones de la caja también descartan márgenes que contengan trazos oscuros conectados. La decisión queda registrada por fragmento en el diagnóstico.

El compositor estudia los intervalos libres y las zonas más alejadas del borde para proponer posiciones en globos irregulares. Evalúa la huella de los glifos, el tamaño, los márgenes y el equilibrio de líneas. Puede separar sílabas, distribuir el texto entre lóbulos y reservar las zonas ya ocupadas. La fuente de diálogo habitual es Comic Neue Bold. También hay estilos con Kalam, Bangers y Noto Sans. [Prueba comparativa de rotulación](COMPOSICION_EDITORIAL.md)

En fondos simples se reparan los píxeles de los caracteres. En máxima calidad, la planificación prueba fondos uniformes, degradados comprobados y patrones repetibles antes de solicitar MI‑GAN o LaMa. Las máscaras se calculan desde el original inmutable. Cada región confirma todos sus fragmentos antes de aplicar una sola reparación. La rotulación va sobre una capa de fondo ya compuesta. La evaluación comprueba contorno, textura y conservación exterior al comparar candidatos. Comic Text Detector puede proponer otra máscara dentro del soporte OCR. LaMa divide recortes grandes en mosaicos nativos con solapamiento. La caché distingue revisión, peso, máscara y parámetros. El traductor se descarga antes de abrir una sesión de reconstrucción y los reconstructores se ejecutan por turnos. Las variantes ambiguas conservan el original y se marcan para revisión. [Comic Neue](https://github.com/crozynski/comicneue)

### Supervisión y recuperación visual

En equilibrado se ejecuta la auditoría básica. En máxima calidad y nocturno, el compositor conserva temporalmente máscaras de la limpieza, la tinta nueva y los símbolos. El supervisor compara los cambios con esas áreas autorizadas, rastrea colisiones y examina el interior de los globos. Puede leer de nuevo líneas de riesgo y comprobar restos de tinta, pérdidas de símbolos o texto fuera de borde. Cuando ensaya una reparación, comprueba el grupo afectado antes de sustituir las capas anteriores.

Si la IA editorial está habilitada y hay indicios suficientes, `visual_direction.advise` prepara una imagen con el original, la composición y una vista numerada con máscaras y límites de rotulación. Envía hasta ocho regiones prioritarias por consulta al modelo local con el texto fuente, el español, la categoría y el estado de colocación. La salida admite códigos acotados por región. El supervisor contrasta esas sugerencias con mediciones independientes. Si falta el proyector o la respuesta es inválida, la auditoría geométrica sigue disponible. [Criterios de supervisión visual y ensayos](SUPERVISION_VISUAL.md)

En máscaras compatibles, la comprobación de tinta residual compara los trazos del original con el fondo reparado. Al ensayar una ampliación local exige reducir al menos un 55 % los píxeles residuales medidos y respetar las áreas vecinas. Los resultados de los intentos quedan en `composition`.

En los casos de posible omisión, la recuperación compara recortes con distinta escala, margen y polaridad. Si las lecturas coinciden y superan los controles, actualiza las regiones y vuelve a `ocr`. El diagnóstico `ocr_recovery` limita esta ronda para que una omisión persistente no repita el trabajo de forma indefinida.

### Pausa y reanudación

El trabajador comprueba la orden de pausa entre unidades. En una consulta editorial activa puede cerrar la sesión local desde el control periódico de la petición. Si el proceso sigue ocupado pasados 22 segundos, la interfaz solicita el cierre del trabajo. **Liberar recursos** fuerza ese cierre de inmediato. Windows Job Objects acotan la terminación a procesos del trabajo. Los puntos de control confirmados quedan en SQLite. Al reabrir, `Store.recover` devuelve los estados interrumpidos a una fase repetible. La aplicación mantiene un bloqueo local de la biblioteca mientras funciona.

## Memoria narrativa y revisión

### Evidencia e identidad

El trabajador recupera líneas cercanas en orden de lectura, notas confirmadas y referencias anteriores. Las notas se pueden vincular a una página o región. Las dudas quedan fuera del contexto confirmado. El índice FTS5 con trigramas permite hallar menciones anteriores en la misma obra. Las citas de escenas previas se recuperan a partir de coincidencias en el original. Los extractos de las nuevas regiones editoriales usan el texto fuente mientras la traducción automática carezca de una revisión vigente. Las correcciones manuales tienen prioridad.

El director recibe los originales de un grupo y una selección del contexto. `plan_scene` guarda las páginas, los identificadores disponibles de viñeta y región, las declaraciones explícitas, el texto fuente, las hipótesis y las citas correspondientes. Filtra acontecimientos, relaciones y referencias que no procedan del texto consultado. El modelo puede interpretar mal una cita auténtica. Las notas confirmadas y los indicios narrativos se guardan por separado.

Para atribuir un turno se consultan primero las identidades asignadas a la región. En su ausencia se comprueban indicios como una presentación explícita o un vocativo. Una mera mención de un nombre puede aludir a otra persona. En ciertas preguntas japonesas de ubicación, `topic_reference` conserva como hipótesis que la persona nombrada sea el tema de la conversación. La pista requiere una forma respaldada y tiene alcance limitado a los turnos cercanos.

En japonés, `references` combina alias, contexto de uso, lecturas escritas y análisis léxico. Una lectura posterior explícita y sin contradicciones puede reabrir apariciones automáticas inciertas. La identidad, el género y el tratamiento son datos distintos. Antes de la revisión bilingüe, `residual_readings` puede recuperar un nombre japonés aislado en el borrador cuando la fuente y la traducción presentan una sola aparición y existe una lectura respaldada sin conflicto de tratamiento. Se guarda la evidencia en `name_recovery`. Las lecturas sin respaldo permanecen pendientes.

### Continuidad y vigencia

El director trabaja con grupos de hasta seis turnos por defecto. Puede dividirlos por longitud y reducir el tamaño con poca RAM. Guarda las escenas por grupo y calcula una huella del texto, las viñetas, los roles, el contexto y las opciones relevantes. `Store.scene_history` solo acepta escenas de páginas terminadas o con revisión cuya fuente aún coincida con los identificadores y textos guardados, incluido el fragmento de una página posterior si corresponde.

`can_join` exige indicios sintácticos y de escena para unir dos regiones. Descarta respuestas, cambios de interlocutor identificados y ciertas categorías ajenas al diálogo. El trabajador puede consultar la primera región de la página siguiente dentro del mismo capítulo. Traduce la oración como unidad y reparte el resultado por límites de palabra con los identificadores originales. La segunda parte de una oración entre páginas se guarda en `outgoing_sentence` y se vuelve a comprobar al abrir la página siguiente. Si la fuente o los roles cambiaron, el trabajador puede rechazar esa continuación.

### Revisión bilingüe por grupos

`Work.review` envía al editor los diálogos automáticos pertinentes, incluidos los que carecen de alertas. Se excluyen traducciones manuales, regiones conservadas, medidas y coincidencias directas del glosario de la obra. El tamaño del grupo acota una petición. Los grupos siguientes permiten revisar más de cuatro diálogos en una página. El antiguo `Reviewer` permanece disponible para comparación en pruebas.

El editor recibe el original, el borrador, el contexto, las alternativas existentes y los nombres o términos protegidos. Pide una interpretación en español y una cita literal del original. El servidor aplica un esquema JSON y el cliente verifica campos, identificadores, tipos, valores permitidos y claves duplicadas. Para distinguir entre propuestas se puede solicitar otra comparación con el orden de las opciones determinado por la huella de la entrada. El mismo modelo realiza las dos consultas, por lo que ambas pueden compartir errores.

Antes de admitir un cambio, el programa contrasta la evidencia y aplica controles de números, negación, nombres, glosario y símbolos. Puede conservar la versión previa, solicitar más contexto o pedir una relectura localizada. Las modificaciones de una oración dividida entre dos regiones de la misma página se validan juntas. Los resultados llevan una huella de entrada en `semantic_review`, lo que permite reanudar desde los turnos pendientes o volver a comprobar una región modificada. Si no hay suficiente evidencia, el dictamen queda pendiente o se registra una excepción.

## Presupuesto de recursos

| Perfil | Hilos del traductor GGUF | Contexto de traducción | Vecinas por lado | Reserva inicial RAM / VRAM |
|---|---:|---:|---:|---:|
| Ligero | 2 | 768 tokens | 1 | 4900 / 1024 MiB |
| Equilibrado | 3 | 1536 tokens | 1 | 4300 / 896 MiB |
| Máxima calidad editorial automática | 3 | 2048 tokens | 2 | 4300 / 896 MiB |
| Nocturno | 5 | 2048 tokens | 2 | 4000 / 768 MiB |

Los objetivos se usan para planificar la carga. El consumo real incluye cachés y asignaciones del sistema. Automático conserva el GGUF en Máxima calidad. En los otros perfiles puede usar OPUS‑MT para los dos pares prioritarios con un mínimo inicial de 2200 MiB disponibles. OPUS‑MT carga un par por vez. Para el GGUF, Automático favorece CPU por debajo de 5500 MiB disponibles y puede probar Vulkan con margen adicional. El trabajador conserva un modelo activo incluso cuando la RAM libre baja por su propia carga. La reserva inicial se verifica al abrir un motor. Vulkan ajusta su presupuesto con el valor de VRAM dedicada reportado por NVIDIA cuando está disponible.

Las sesiones Qwen tienen su propio contexto de 4096 tokens y usan hasta tres hilos. Para el texto, el umbral inicial de RAM libre es de 4.300 MiB para 2B y 6.200 MiB para 4B. Para la visión asciende a 5.400 y 7.200 MiB, respectivamente. Una reserva del usuario más alta puede elevarlo. El adaptador restringe el uso de Vulkan según la VRAM disponible y ejecuta el proyector en CPU. Los umbrales se consultan antes de cargar el modelo y difieren de las mediciones de uso durante la inferencia.

| Parámetro editorial | Valor inicial | Alcance |
| --- | ---: | --- |
| `scene_batch` | 6 | Objetivo de turnos por grupo. La interfaz permite de 2 a 8 y la revisión limita cada grupo a 7. |
| `editorial_retries` | 1 | Permite una consulta adicional de contexto, una relectura semántica o evaluar una versión breve cuando corresponda. |
| `visual_budget` | 1 | Consultas de imagen por página. Un mismo intento registrado puede reutilizarse si la entrada coincide. |
| `recovery_budget` | 3 | Regiones examinadas por las rutas de recuperación y segunda lectura. |
| `post_ocr_budget` | 2 | Recortes examinados después de componer. |
| `supervision_retries` | 3 | Ensayos de recomposición local en la supervisión. |

El proceso de trabajo usa prioridad inferior a la normal. El monitor mide los procesos propios y GPU a través de psutil y NVML, aplica histéresis ante presión y muestra las métricas no disponibles como tales. El RSS suma el conjunto residente de los procesos. Incluye memoria compartida y difiere del valor privado de un proceso. En este equipo, el disco se mide en bytes por segundo.

## Datos y privacidad

La biblioteca activa y las versiones archivadas se administran con transacciones de SQLite. Archivar guarda el estado y retira el trabajo de la cola. Traducir desde cero genera una ID nueva y páginas pendientes para las mismas referencias. La ficha de reparto confirmada se guarda en las opciones de cada obra. Los índices de diálogos y de observaciones se reconstruyen al restaurar una versión. La eliminación definitiva opera sobre una obra archivada y sus archivos de render administrados.

El esquema 9 guarda diagnósticos por página. La versión editorial amplía el JSON de `pages.diagnostics` y los registros de `pages.regions`. Los campos dependen de las etapas ejecutadas y pueden faltar en una biblioteca anterior.

| Registro | Contenido |
| --- | --- |
| `detection`, `ocr_recovery` | Pasadas, propuestas, agrupación e intentos de recuperación. |
| `scenes`, `outgoing_sentence` | Interpretación por grupo, citas originales y posible continuación en la página siguiente. |
| `editorial_calls`, `timings_s` | Modelo, tipo de llamada, uso de imagen, validez de la respuesta y tiempos de etapas disponibles. |
| `semantic`, `editorial_exceptions` | Totales de regiones elegibles, evaluadas, verificadas y cambiadas, junto con incidencias del procesamiento editorial. |
| `composition`, `render` | Intentos y causas de composición por región, máscaras y texto colocado. |
| `visual_direction`, `supervision`, `audit` | Indicios del modelo, comprobaciones, reparaciones y excepciones localizadas. |

Los contadores de la interfaz proceden de `Store.composition_counts` y `Store.editorial_progress`. Una página con informe de supervisión puede conservar incidencias. Una región traducida puede seguir sin colocar. Las regiones conservadas intencionalmente se contabilizan aparte. Las recuperadas que aparecen en el resultado forman parte de las compuestas. Los tiempos de una etapa pueden incluir trabajo de sus subetapas. Para medir el coste total conviene utilizar el tiempo transcurrido del trabajo.

El trabajador carga un solo traductor nativo a la vez. Para japonés–español puede usar una ruta y una plantilla independientes. Las reparaciones de fondo se pueden reutilizar por identidad de recorte, máscara y modelo. Los perfiles equilibrado, calidad y nocturno permiten cobertura y auditoría complementarias con una comprobación de pausa entre pasadas. [Validación de la actualización](ACTUALIZACION_JAPONESA.md)

`.data/studio.db` guarda rutas locales de fuentes, progreso, OCR, traducciones, notas y configuraciones. `.data/renders` contiene PNG publicados. Estos datos son privados. Para copiar el proyecto, cierra la aplicación, respalda `.data` y conserva acceso a las rutas originales. Los archivos originales no se sobrescriben al exportar. Los modelos y el entorno se pueden regenerar mediante los instaladores. `.gitignore` excluye datos del programa, binarios, modelos y la carpeta personal de pruebas que ya existía.

El historial técnico de la cola guarda fechas y estados. Los diálogos se conservan en la base de datos y en las salidas locales. Las notificaciones de la bandeja muestran estados generales. Los modelos se cargan de archivos instalados y las peticiones al GGUF pasan por una conexión autenticada de loopback, con `--offline` activo. Las descargas de instalación no requieren imágenes ni documentos de la biblioteca.

## Extensiones

- Añade un motor detrás de la interfaz `translate(..., context, glossary)` y verifica sus pares de idioma, formatos de respuesta, límites y licencias antes de habilitarlo.
- Mantén independientes los códigos de idioma del OCR y la traducción. Declara soporte al pasar pruebas reales de ambos componentes.
- Para modificar SQLite, añade una migración versionada y conserva las correcciones manuales y las referencias a los resultados.
- Para cambiar un revisor o un reconstructor, mide el rendimiento con el traductor fuera de memoria. Compara los resultados sobre los mismos originales y conserva el resultado anterior como referencia.

## Referencias para mejorar la traducción de manga

- **BallonsTranslator** permite combinar detectores, OCR y composición. Su documentación incluye Koharu Layout HighRes para detección y máscaras y Manga OCR para japonés. Sirve como referencia para probar recuperación de globos y restauración sin cambiar el motor de traducción. [Documentación de BallonsTranslator](https://github.com/dmMaze/BallonsTranslator/blob/dev/README_EN.md)
- **Manga Image Translator** ofrece un modo por lotes local y comparación entre su detector predeterminado y Comic Text Detector. El documento recomienda OCR de 48 píxeles para japonés y especifica qué traductores admiten contexto multipágina. [Documentación de Manga Image Translator](https://github.com/zyddnys/manga-image-translator#usage)
- **Lumina** documenta contexto de página y continuidad entre capítulos. Para traducir utiliza un endpoint de IA configurable, con opciones locales compatibles como Ollama o LM Studio. [Documentación de Lumina](https://github.com/lumina-tl/lumina#translation)

La comparación de calidad debe medir cobertura de globos, palabras no reconocidas, nombres, tratamientos, referentes y fidelidad de la traducción. La investigación publicada también evalúa la imagen y el contexto de páginas completas porque afectan a la interpretación del diálogo. [Context-Informed Machine Translation of Manga, COLING 2025](https://aclanthology.org/2025.coling-main.232/)
