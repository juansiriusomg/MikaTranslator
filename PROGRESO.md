# Avance del proyecto

## Rama editorial del 12 al 16 de diciembre de 2026

- El punto de partida de `mika-editorial-final` es `bdadc08`. Se conservaron el historial, la base de datos y las opciones de producción. La copia editorial usa otra biblioteca y su propia instalación.
- Se verificaron las sesiones locales de Qwen3.5, PLaMo y Hy-MT3. El director trabaja por conversación y el revisor contrasta también las traducciones sin avisos. Las consultas por imagen son selectivas. Se verificaron los proyectores de 2B y 4B y se elevó el margen de memoria tras una interrupción real en el banco integral.
- Se corrigieron errores de lectura de furigana, concordancia, procesamiento de sujetos omitidos y conservación de texto. Las correcciones necesitan evidencia del original y los cambios manuales tienen prioridad.
- Se añadieron fuentes con licencia, seguimiento de la escala de cada viñeta, distribución por máscaras de tinta y protección de símbolos. La auditoría conserva el mejor resultado conocido, confirma los reintentos de OCR y guarda respuestas visuales completas antes de una pausa.
- Se compararon escenas, composiciones y recuperaciones sobre material de prueba. El [informe editorial](docs/EDITORIAL.md) recoge resultados, excepciones y límites. El [procedimiento de pruebas](docs/PRUEBAS.md) permite repetirlos. Las cifras de las secciones históricas siguientes corresponden a versiones anteriores.

## 8 de diciembre de 2026

- Se diagnosticó Windows 10 IoT Enterprise LTSC x64, Ryzen 5 3400G, GTX 1650 de 4 GiB y 16 GiB de RAM. Python del sistema era de 32 bits. El intérprete x64 y sus dependencias viven en el directorio del proyecto.
- Se instalaron y verificaron OCR en CPU, llama.cpp en CPU y Vulkan, Hy‑MT3 1.8B Q4_K_M y dos pares locales OPUS‑MT INT8. El GGUF dio respuestas válidas en CPU. Vulkan reconoció la GPU y se detuvo bajo presión de RAM antes de terminar una traducción.
- Se implementaron cola persistente, puntos de control por región, visualización progresiva, comparación, editor, glosario, notas narrativas, monitor, recuperación y exportación.
- Se verificaron los formatos de entrada principales, OCR japonés e inglés, composición segura, exportación, edición concurrente y pausa con material sintético. Las mediciones, los comandos de repetición y el estado por criterio están en [Pruebas](docs/PRUEBAS.md).
- El perfil Automático usa un motor pequeño cuando el margen de RAM impide lanzar el GGUF. Esta decisión permite seguir trabajando con otras aplicaciones y conserva la opción de exigir el modelo contextual desde Ajustes.

## 9 de diciembre de 2026

- Hy‑MT3 completó el PDF sintético en CPU y en Vulkan. Vulkan mantuvo al menos 897 MiB de VRAM libre en la ejecución exitosa y regresó a aproximadamente el nivel previo. Hy‑MT3 conservó una referencia contextual a la llave en dos regiones de páginas distintas.
- OPUS‑MT sigue operativo con menos margen de RAM. Una prueba encontró una frase omitida en un globo inglés. La segmentación nueva y la verificación de todas las partes resolvieron esa omisión. El modelo ligero sigue necesitando revisión de pronombres y contexto.
- Se añadió el revisor experimental Qwen3.5 2B con evidencia validada, carga separada y activación opcional. Sus resultados justifican conservar las alertas lingüísticas existentes.
- Se resolvió una carrera de Windows entre el lanzador de Python y la propiedad del proceso. El trabajador se inicia con el intérprete x64 directo, dentro del mismo entorno virtual. El arranque y la limpieza de procesos se comprobaron fuera de pantalla.
- Se añadieron deslizador, vista doble, ajuste de tipografía, miniaturas cargadas bajo demanda, candidatos de viñeta y OCR secundario opcional de Windows.
- Se comprobó la pausa durante inferencia Vulkan y enmascarado. La reanudación reutilizó el diálogo y el PNG confirmados. Una interrupción brusca en una obra sintética de 18 páginas conservó la primera página y permitió terminar la exportación.
- Los ocho idiomas secundarios pasaron sus pruebas de OCR y generaron una traducción al español. Se documentaron dos fallos de contenido en la comparación de los ocho diálogos.
- Los escaneos PDF compatibles conservan sus píxeles nativos. Las páginas con contenido adicional se rasterizan. Se añadió composición horizontal con verificación de fuentes locales para otros alfabetos.
- Las obras admiten navegación por capítulos a partir de las carpetas y los marcadores PDF. Se añadió MI-GAN opcional por región y se comprobó que la reparación de un fondo sintético preserva los píxeles fuera de la máscara.
- Se corrigió el mensaje de OPUS‑MT para la consola de Windows. El instalador verificó los complementos, el revisor opcional y el entorno sin volver a descargar los componentes válidos.

## 11 de diciembre de 2026

- La copia de desarrollo procesó las 74 páginas de la selección real y se abrió su PDF de exportación de 74 páginas. La auditoría conservó 72 páginas en revisión. La causa más frecuente que dejó tinta original fue una limpieza incierta.
- Se compararon modelos de traducción japoneses, se verificó el índice de lecturas y se probó la reconstrucción selectiva con Comic Text Detector y MI‑GAN. El informe documenta diferencias de velocidad, cobertura y calidad, además de la comparación experimental con LaMa. [Actualización japonesa](docs/ACTUALIZACION_JAPONESA.md)

## 12 de diciembre de 2026

- La rama `mika-production` tiene su propia instalación y biblioteca. Se comprobó el lanzador, la reparación del entorno y un respaldo íntegro de la biblioteca anterior.
- El perfil automático incorpora máscaras por tinta y fondo, reconstrucción localizada, recuperación de texto omitido y separación silábica española. En el banco de composición principal colocó 13 de 13 regiones con la misma entrada anotada.
- La prueba de 20 páginas partió del PDF y recorrió OCR, traducción, composición, pausa, reanudación y ambas exportaciones. Colocó 19 regiones y conservó un efecto ambiguo con aviso. [Pruebas y mediciones](docs/PRUEBAS.md#recorrido-integral-de-producción)
- Se verificó la recuperación tras interrumpir el proceso en una prueba de 36 páginas y seis capítulos. La cola se recuperó en pausa, mantuvo el primer PNG intacto y terminó la exportación al reanudar.
- El resumen de revisión agrupa avisos por causa y abre la página correspondiente con doble clic. Los contadores distinguen las traducciones de las cifras conservadas.
- Se contrastaron cuatro páginas de una edición publicada de Comixplain con ocho referencias anotadas y diez controles de conservación del dibujo. Se corrigieron falsas detecciones en diagramas, espacios del PDF, texto con resaltado y lecturas horizontales dudosas. [Comparación del cómic](docs/PRUEBAS.md#contraste-con-un-cómic-publicado)

## Pendiente de validación o desarrollo

- Ampliar la validación con una obra japonesa autorizada completa y más efectos artísticos. Los ocho controles de Comixplain corresponden a un cómic didáctico en inglés.
- Validación prolongada de los límites de Windows y del presupuesto de VRAM con diferentes cargas.
- Mayor cobertura de idiomas secundarios, destinos distintos de español y detección en globos con mezcla de idiomas en la misma línea.
- Detección semántica de personajes, escenas y onomatopeyas en una obra. Las viñetas y algunos tipos de texto tienen candidatos geométricos. La memoria extrae declaraciones explícitas y requiere notas editoriales para relaciones y escenas complejas.
- Validación de la reconstrucción neuronal en ilustraciones reales, tipografía editorial más avanzada y análisis detallado de omisiones, género y coherencia.
- Prueba prolongada de varias horas y validación del conjunto de una obra real.

## Correcciones tras la primera prueba del usuario

- Una copia local de la obra permitió reproducir el uso de OPUS-MT en máxima calidad, la pausa al intentar cargar GGUF en el siguiente recorte y la tipografía ajustada al rectángulo OCR. La lectura del estado guardado se hizo en modo de solo lectura.
- Máxima calidad en Automático conserva GGUF y comprueba la reserva de arranque solamente al abrir el modelo. El OCR breve con baja confianza queda para revisión y el siguiente diálogo avanza.
- La rotulación adopta Comic Neue, usa la forma interior del globo y mejora la limpieza de halos sin tocar la ilustración. **Recomponer página** aplica el diseño a un resultado existente.
- Se añadieron verificaciones para destinatarios y lecturas de nombres japoneses. La obra completa y otros casos de traducción editorial siguen pendientes de revisión. Consulta las [mediciones del caso real](docs/PRUEBAS.md#corrección-de-una-pausa-y-del-ajuste-en-un-globo-vertical).

## Reinicio de biblioteca y coherencia entre obras

- La biblioteca permite quitar una obra, vaciar la lista o traducir desde cero. Los intentos anteriores quedan archivados y pueden recuperarse. El reinicio ejecuta otra vez el OCR y la traducción y conserva las fichas confirmadas.
- Cada obra puede confirmar sus propios nombres, alias, género y tratamiento. Se verificaron los usos de un nombre ambiguo con Hy‑MT3 y se añadieron casos con personajes distintos y con referencias literales. El tratamiento de cortesía japonés tiene una salida neutral cuando falta evidencia del género.
- Las advertencias de OCR, traducción y limpieza siguen requiriendo atención. Las alertas puramente informativas de clasificación se muestran sin cambiar por sí solas el estado de la página. Un control adicional detecta posibles globos omitidos en páginas con pocos recortes OCR.
- Se verificó el recorrido de tres páginas reales en una copia local y se documentaron sus resultados y límites. [Pruebas](docs/PRUEBAS.md#reinicio-de-una-obra-cobertura-y-coherencia-de-personajes)

## Punto de restauración y revisión de la actualización integral

- Se versionó el estado actual como `v0.1.0`. Se verificaron el bundle de Git y la copia local de SQLite. [Versiones y recuperación](docs/VERSIONES.md)
- La revisión detectó casos nuevos de nombres ambiguos y texto artístico que el sistema actual maneja de forma incorrecta. Se documentaron las brechas de la propuesta y el orden de evaluación para futuras mejoras. [Revisión de la actualización](docs/REVISION_ACTUALIZACION.md)

## Implementación de la actualización integral

- La rama `actualizacion-integral` se desarrolla en una copia separada de `v0.1.0`. Implementa evidencia de nombres por aparición, furigana, análisis lingüístico local, comparación de plantillas nativas, revisión selectiva y diagnósticos por página.
- La ruta visual añade detección complementaria, agrupación reversible, interpretación y rotulación de efectos, máscaras con margen editable y auditoría. La primera página real pasó de tres a seis traducciones compuestas en la comparación del render.
- Las 107 pruebas automatizadas pasaron. La medición sobre la obra real se ejecuta en una base separada. [Mediciones y alcance](docs/ACTUALIZACION_JAPONESA.md)
