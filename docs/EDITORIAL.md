# Mika Translator · Informe de la rama editorial

## Qué decide cada componente

El punto de partida es `bdadc08d4504416ffbaaa6959953447edc77069c`. En `mika-editorial-final` el perfil **Máxima calidad editorial automática** usa las siguientes etapas para traducir a español en un equipo con Ryzen 5 3400G, 16 GB de RAM y GTX 1650 de 4 GB. Todo el procesamiento de páginas ocurre en el equipo. Los [pesos verificados y sus licencias](INSTALACION.md) se preparan durante la instalación.

| Etapa | Elección automática | Evidencia y límites |
|---|---|---|
| Lectura | PP-OCRv6 mediante RapidOCR, detección híbrida, inventario y máscaras de Comic Text Detector | Lectura del original, detecciones descartadas, cajas, orden y alternativas. Los recortes de recuperación necesitan corroboración. |
| Escena | Qwen3.5 2B Q4_K_M | Propone intención, emoción, continuidad, hablante e interlocutor en un bloque de conversación. Las atribuciones pasan por reglas de evidencia. Permite consultar las citas en la memoria narrativa. |
| Traducción | [PLaMo 3 Translate 2B](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF) para japonés y [Hy-MT3 1.8B](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF) para inglés y ruta general, ambos Q4_K_M | El motor depende del idioma resuelto, el destino y los ajustes. Se respetan el glosario, las fichas de personaje y las decisiones confirmadas. Los efectos con una lectura conocida tienen su propio diccionario. |
| Revisión | Qwen3.5 4B Q4_K_M con alternativa 2B si faltan recursos | Contrasta el original con los borradores por grupo, incluidos los diálogos sin avisos. Una segunda consulta compara variantes con orden A/B reproducible. Es el mismo modelo, así que ambas consultas pueden compartir un error. |
| Rotulación | Motor local de segmentación, limpieza, composición y fuentes | Calcula el espacio disponible, comprueba las huellas reales y respeta máscaras, símbolos y ediciones manuales. MI-GAN y LaMa siguen disponibles para fondos complejos. |
| Supervisión | Comparación de capas y píxeles, OCR selectivo y Qwen3.5 4B o 2B con proyector F16 para los casos difíciles | El modelo recibe una lámina con el original, el resultado y una vista anotada. Sugiere problemas y estilos. Los cambios locales deben superar mediciones independientes antes de aplicarse. |

### Cómo se llegó a esta configuración

La versión de referencia recuperaba contexto de frases cercanas, notas, lecturas y observaciones mediante reglas. El revisor opcional de `Work.review` elegía hasta cuatro candidatos con avisos. Un texto español fluido y semánticamente falso podía publicarse sin ninguna comparación bilingüe. La primera rotulación exploraba pocas posiciones ante una colisión. Los efectos ya podían girar o curvarse y el sistema de limpieza ya tenía protecciones reutilizables.

En la copia de la biblioteca de producción, al terminar la obra de **72 páginas** había 2 validadas y 70 con revisión. El proceso acumuló 3.617,47 s. Se habían detectado 890 regiones, 844 con OCR, 631 con traducción y 434 colocadas (68,78 % de las traducciones). Había 238 recuperaciones. Hay 758 campos de traducción con contenido en la base. La consulta de producción descarta exclusiones, efectos retenidos y resultados idénticos al original salvo edición manual. Eso explica por qué se contabilizan 631 traducciones. De las 197 traducciones sin colocar, 123 carecían de máscara, 61 chocaban, 3 excedían los límites de la máscara, 9 no cabían y 1 carecía de fuente. Por categoría se repartían en 151 textos sobre dibujo, 31 diálogos y 15 sin clasificar. Estos datos corresponden a producción. Las pruebas de esta rama usan obras de prueba independientes y no permiten atribuir a aquellas 72 páginas una mejora medida.

Se conservó el repositorio y una copia SQLite coherente en el respaldo local de producción. La rama editorial tiene su propio entorno, modelos y biblioteca. Las pruebas utilizan directorios separados bajo `.data`. Los originales, los respaldos y los modelos se excluyen de Git. Consulta [Versiones y recuperación](VERSIONES.md).

### Selección de modelos y prueba visual

Las [salidas del piloto](validacion/piloto.json) incluyen hipótesis equivocadas de versiones de desarrollo, lecturas de control y el intercambio de personajes. Se conservan para mostrar las razones del cambio de contrato.

* En el piloto de cuatro intervenciones, el primer contrato de escena consumió 9,09 s de inferencia con 2B y 49,81 s con 4B. Ambos atribuyeron relaciones sin evidencia. Por eso se exige ahora citar palabras exactas, se admite desconocimiento y se restringen las identidades. El piloto mide coste en esas condiciones y sirve para elegir el director ligero. No demuestra superioridad general de 2B.
* En cinco controles bilingües del piloto, el revisor anterior dejó pasar los tres errores introducidos. Con el nuevo contrato 2B corrigió dos y mantuvo los dos borradores correctos. 4B corrigió los tres, pero cambió una ironía válida. Se reforzó el criterio para conservar variantes fieles. Los resultados de la repetición se detallan más abajo.
* El servidor [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) b13079 utilizó la plantilla del GGUF con razonamiento extendido desactivado, JSON restringido y validación local. Se intercambiaron los personajes de dos imágenes de control. Con el mismo enunciado, Qwen3.5 4B identificó la posición y el bocadillo correctos en ambos casos, primero «Hi!» y después «Bye!». Tardó 40,58 s con carga de 5,95 s. El pico muestreado de memoria residente fue 4.223 MiB, la RAM libre mínima 4.895 MiB y la VRAM libre pasó de 3.185 a 1.756 y luego a 3.224 MiB. La prueba acredita que la imagen influye en la respuesta. Atribuir automáticamente cada globo en cualquier manga sigue siendo difícil.
* La [repetición con 2B](validacion/vision-2b.json) también relacionó correctamente ambas posiciones y saludos. Con Vulkan tardó 28,53 s, de los cuales 6,91 s fueron de carga. Se midieron 2.577 MiB residentes de pico y mínimos libres de 3.585 MiB de RAM y 1.360 MiB de VRAM. La carga del equipo fue distinta en los dos ensayos.
* [Gemma 4 E2B](https://huggingface.co/google/gemma-4-E2B) y [E4B](https://huggingface.co/google/gemma-4-E4B) cuentan con alternativas cuantizadas de Google bajo Apache 2.0, [E2B QAT](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf) y [E4B QAT](https://huggingface.co/google/gemma-4-E4B-it-qat-q4_0-gguf). Quedaron como alternativas documentales. No se descargaron para esta comparación ni se les atribuyen mediciones locales.
* La [prueba previa de MangaLMM](REVISION_ACTUALIZACION.md#prueba-multimodal-local-de-mangalmm) con su proyector y el formato japonés MangaVQA acertó dos carteles en 84,59 s. Una orden breve en inglés devolvió dos respuestas vacías. [FumetoTranslate](https://huggingface.co/fumetodev/fumetotranslate-manga-ja-translator) trabaja por ventanas de página japonés–inglés. La publicación que se examinó no precisaba una licencia para todo el conjunto exportado. El traductor directo al español se mantuvo tras contrastar las [variantes PLaMo](ACTUALIZACION_JAPONESA.md).
* [Comparación de OCR y fuentes](ESTILO_EDITORIAL.md) recoge la prueba de Baberu y PP-OCR sobre 24 recortes. Baberu subió de 17 a 18 aciertos frente a PP-OCR, aunque generó una frase sobre un blanco y requirió 38,325 s de lectura frente a 2,533 s. [Supervisión visual](SUPERVISION_VISUAL.md) explica las decisiones relativas a AnyText2, FLUX.2 Klein, KOMA Studio, Manga Image Translator y MTL Studio.

## Contexto y control de errores

La ventana inicial del perfil de calidad es de dos páginas a cada lado. El director recibe fuentes y citas recuperadas, organiza hasta seis intervenciones por grupo de forma predeterminada y acorta los bloques al disminuir la RAM. El índice persistente recupera hasta 40 páginas previas con escenas vigentes. Se distinguen datos expresos, notas confirmadas e hipótesis. Una mención de una persona ausente no basta para convertirla en quien habla. Las traducciones editoriales que carecen de comprobación vigente quedan fuera de la memoria de traducciones.

Una lectura escrita posterior sin contradicciones puede reabrir una mención anterior incierta. Las uniones de dos globos exigen continuidad lingüística y compatibilidad de hablante. También pueden cruzar una página dentro del capítulo. Se conserva la oración completa con sus identificadores. Si no hay un punto de división seguro, se mantienen separados. Las asignaciones personales sin suficiente evidencia, las lecturas homónimas y las interrupciones ambiguas pueden requerir intervención. El sufijo さん por sí solo no fija género, edad ni estado civil.

Las correcciones, las uniones y las propuestas para acortar un globo comparten controles de números, glosario, nombres completos, negaciones y prohibiciones. Por ejemplo, «mañana» no demuestra que se haya conservado el nombre «Ana». El editor debe citar el original. Ante una respuesta inválida, falta de consenso o una identidad sin resolver queda constancia de la duda. La revisión del modelo es un indicador de proceso, no una certificación humana de fidelidad.

## Comparación narrativa

El [banco narrativo](../tests/quality_narrative.py) contiene 17 intervenciones en japonés. Sigue la entrega de una llave, una prohibición partida entre globos, una discusión por llegar tarde y una pregunta por alguien ausente. Cada variante recibe los mismos originales. Se cronometraron cargas, generación y cierres con Vulkan. Cada fila suma las etapas necesarias una sola vez. Los picos de RAM son el máximo observado entre las etapas, las otras dos columnas de memoria indican mínimos libres del equipo. Consulta las [frases, resultados y huellas](validacion/narrativa.json) y el [procedimiento de repetición](PRUEBAS.md).

| Variante de la serie escenas-03 | Léxico, de 17 | Continuidad y sentido, de 9 | Tiempo, s | Pico residente, MiB | RAM libre, MiB | VRAM libre, MiB |
|---|---:|---:|---:|---:|---:|---:|
| A · PLaMo sin vecinos | 16 | 5 | 24,11 | 2.115 | 5.945 | 1.421 |
| B · PLaMo con contexto cercano | 17 | 5 | 32,03 | 2.132 | 5.868 | 1.347 |
| C · Director y PLaMo | 16 | 5 | 66,40 | 2.124 | 6.123 | 1.375 |
| D · B con editor | 17 | 6 | 228,48 | 3.677 | 4.594 | 1.224 |
| E · C con editor | 16 | 7 | 290,32 | 3.674 | 4.644 | 1.281 |

El director tarda 41,06 s. El cambio de B a C incluye la sustitución de borradores vecinos por originales y la oportunidad de unir fragmentos. No se puede atribuir toda la diferencia a una sola intervención. En C se recupera el imperativo «no abras» donde B produjo «no abres». Al revisar C, el editor tarda 223,92 s y cambia «Dallo a Misaki» por «Pásasela a Misaki» y «no lo pierdas» por «no la pierdas». B y D conservan dos cambios erróneos de persona. D da por buenos 17 textos. E aprueba 15 y deja visibles las dos dudas.

El recuento léxico acepta «Dallo a Misaki» por contener el nombre y penaliza «¡Quítate de aquí!» por alejarse de las variantes previstas. Los nueve criterios discursivos se definieron después del piloto y se mantuvieron para las repeticiones. Tampoco son una evaluación humana independiente. Por ejemplo, una frase puede mencionar la puntualidad y perder parte de la ironía. Las dos métricas sirven para localizar ejemplos que merece la pena leer.

En los [cinco controles adicionales](../tests/quality_scene_model.py) el editor de 4B corrigió el objeto, el destinatario y la prohibición. Conservó «Tan puntual como siempre» y «¡Lárgate!». La ronda tardó 81,66 s. La variante «Vuelve a dársela a ella» recupera el destinatario, aunque «devuélvesela» expresa la devolución con más precisión.

### Referencias omitidas

En la serie escenas-04 se repitieron C y E. El resultado fue 5 y 7 de 9 en 62,94 y 298,25 s. En «¿Dónde está Nagisa?» seguido de 駅で待ってるよ。y じゃ、迎えに行こう。, el sistema seguía proponiendo «Te espero en la estación» y «Entonces, vamos a recogerte». Los dos borradores quedaron sin verificar. La segunda lectura de 4B copió español en el campo de evidencia japonesa y omitió el nombre. Las propuestas se rechazaron.

La revisión posterior comprueba la pregunta de origen, la lectura corroborada, los cambios de tema y la presencia de un destinatario explícito. Si una respuesta de ubicación o una propuesta de desplazamiento omite un argumento, PLaMo puede ensayar una lectura japonesa que lo haga explícito. La propuesta permanece separada del OCR y de la memoria. Para aceptarla, se contrasta con la conversación original mediante una votación bilingüe y se comprueban nombre, negación, glosario, evidencia, números y límites de región. Los cambios manuales se respetan. Si los indicios se contradicen, la propuesta sigue pendiente.

### Comprobación con nombres distintos y controles negativos

El [control adicional](../tests/quality_references.py) contiene once borradores preparados. Hay cuatro errores de segunda persona en dos conversaciones, sobre Nagisa en la estación y sobre Ren en la biblioteca. Los otros ejemplos incluyen una mención expresa del interlocutor y la lectura de la palabra «estación». Este banco permite separar la identificación del problema, la generación de alternativas y la decisión de usarlas.

En una primera serie con el editor de 2B y sin alternativas de PLaMo, ninguna línea obtuvo verificación. El editor se abstuvo incluso en frases válidas. Tardó 86,72 s. En la segunda, con PLaMo y el editor de 4B, se propusieron las cuatro alternativas correctas de persona sin pedir una hipótesis en los controles negativos. La comparación por líneas solo aceptó una de las cuatro, «Ren está leyendo un libro en la biblioteca». Las otras tres quedaron pendientes. Conservó «Te espera en el parque» y «Te acompaño hasta allí». La serie completa tardó 296,52 s, con un pico de 3.647 MiB residentes y mínimos libres de 2.619 MiB de RAM y 1.271 MiB de VRAM. Cambiaron tanto las entradas como el editor. Estas dos series no aíslan el efecto del tamaño del modelo.

Después se modificó la comparación. Cuando hay una hipótesis explícita, Qwen ve dos guiones completos en orden de lectura. El orden de las opciones es consistente en los turnos que comparten referente. Sigue decidiendo por separado para cada intervención y debe citar el japonés. La repetición de esa etapa sobre las cuatro propuestas guardadas tardó 44,08 s con carga incluida. Se aceptaron los cuatro cambios de persona. «Nagisa estará esperando en la estación» resuelve el sujeto pero admite un matiz de conjetura que el japonés no exige. Se trata de una repetición dirigida de la comparación. La tabla de 17 intervenciones conserva las mediciones de la serie completa.

La [prueba de orden](validacion/referencias.json) mostró un problema. En esas cuatro decisiones, la alternativa con nombre había quedado siempre en la posición A. Al invertir el orden, el editor mantuvo las dos correcciones sobre Ren y descartó las dos de Nagisa en 41,92 s. Otra consulta, esta vez con el tema de la pregunta entre las pistas de la escena, favoreció dos propuestas en un orden y tres en el inverso. Solo dos se mantuvieron en ambos. La prueba usa los mismos borradores guardados y aísla la etapa de comparación.

Para evitar que una preferencia por la posición cambie un personaje, el editor vuelve a comparar los guiones en orden inverso cuando el primer voto admitiría una corrección de persona basada en una lectura explícita. Exige la misma opción y una cita válida en ambas consultas. Un desacuerdo conserva el borrador como pendiente. Además, PLaMo recibe la pregunta original al generar la alternativa. En cuatro propuestas de control, la pregunta permitió recuperar el presente en «Nagisa está esperando en la estación» y mantuvo las otras tres.

### Repetición final de las cuatro conversaciones

Se repitieron **C y E** con el código de traducción de `ccf1f46` sobre las 17 intervenciones, desde el análisis de escenas y sin reutilizar respuestas anteriores. En [escenas-05](validacion/narrativa-05.json), C cumplió 5/9 criterios discursivos y E cumplió 9/9. El indicador léxico quedó en 16/17 en ambos casos. «¡Quítate de aquí!» sigue fuera de las variantes léxicas previstas para 出て行け！. Se mantuvieron los mismos criterios de puntuación, incluidos los que admiten paráfrasis discutibles.

El director tardó 39,50 s, PLaMo 27,50 s y el editor 257,30 s. La variante C sumó 67,00 s y E sumó 324,30 s. El máximo residente entre las fases fue de 3.656 MiB, con mínimos de 4.839 MiB de RAM y 1.319 MiB de VRAM libres. El modelo dio dictamen favorable a las 17 intervenciones. Estas cuatro correcciones permiten examinar la diferencia entre los dos resultados.

| Contexto | C · Borrador | E · Tras la revisión |
|---|---|---|
| Entregar la llave a Misaki | Dallo a Misaki. | Pásasela a Misaki. |
| Conservar la llave | Sí, no lo pierdas. | Sí, no la pierdas. |
| Responder dónde está Nagisa | Te espero en la estación. | Nagisa está esperando en la estación. |
| Proponer ir a buscarla | Entonces, vamos a recogerte. | Entonces, vamos a recoger a Nagisa. |

Las dos últimas intervenciones obtuvieron A y después B al intercambiar el orden. Se comprobó cada cita contra el japonés. El nombre repetido en dos intervenciones consecutivas puede sonar menos natural que un pronombre. Es una decisión conservadora cuando se desconoce el género. Los ensayos se han utilizado para ajustar el sistema y no equivalen a una evaluación independiente sobre una obra desconocida.

## Prueba integral con el mismo PDF

*La última salida* es una historia original de tres páginas con seis diálogos en japonés e inglés y un cartel sobre un degradado. El PDF y las siete anotaciones se generaron antes de traducir. El trabajador solo recibió el PDF. La comparación usa la misma huella SHA-256 de entrada, `d018d233c9cdb07c8d0dbd5a431170d3d9031bedc47b716b23bf1cce87aa2355`. Las máscaras de evaluación son independientes del compositor.

| Medida | Producción `bdadc08` | Editorial, primera pasada | Editorial `912bb26` |
|---|---:|---:|---:|
| Diálogos detectados, traducidos y colocados | 6/6 | 6/6 | 6/6 |
| Carteles detectados, traducidos y colocados | 1/1 | 1/1 | 1/1 |
| Error del OCR en los textos anotados, normalizado | 0 % | 0 % | 0 % |
| Textos con dictamen bilingüe verificado | 0/7 | 7/7 | 7/7 |
| Regiones detectadas adicionales | 27 | 27 | 27 |
| Traducciones espurias de esas regiones | 23 | 0 | 0 |
| Regiones adicionales conservadas como dibujo | 0 | 27 | 27 |
| Píxeles modificados fuera del área anotada | 23.663 | 0 | 0 |
| Páginas con excepción pendiente | 3 | 1 | 0 |
| Avisos guardados, incluidos informativos | 53 | 2 | 1 |
| Tiempo total, incluida la exportación | 136,41 s | 363,09 s | 305,45 s |
| Pico de memoria residente muestreada, MiB | 2.428 | 4.523 | 4.476 |
| Mínimo de RAM libre, MiB | 5.181 | 3.508 | 3.712 |
| Mínimo de VRAM libre, MiB | 1.227 | 1.186 | 1.153 |

En la referencia, el OCR confundía traviesas de la vía con el carácter 一 y el traductor añadía «Uno» al dibujo. Ahora se comprueba que sean trazos oblicuos alineados, espaciados regularmente y similares en sus píxeles. Se retiene la lectura y se registra el grupo. La máscara de evaluación siguió contando los 27 falsos positivos. Los controles incluyen cifras, texto, regiones manuales y trazos aislados.

La primera pasada editorial produjo «ÚLTIMO TRENO» para el rótulo «LAST TRAIN». Tanto el editor como la inspección visual lo pasaron por alto. El idioma quedó sin determinar y la ruta reutilizó el traductor japonés. La segunda pasada incorporó una comprobación general para rótulos latinos breves. El clasificador local debe preferir el mismo idioma que otra frase cercana, independiente, con una palabra coincidente y sin evidencia contradictoria. El informe conserva la puntuación y el origen. En este caso «train» aparecía también en «But the train is leaving!». Se usó Hy-MT3 y el cartel quedó como «Último tren». Permanece un aviso informativo de texto sobre ilustración.

En la segunda ejecución editorial el director consumió 39,89 s, la traducción 37,80 s y la revisión bilingüe 140,86 s. Los 13,14 s de OCR inicial incluyen la lectura adelantada. La consulta de imagen de la página 2 consumió 64,45 s dentro de la auditoría. Solo esa página requirió consulta visual. Se verificaron las nueve llamadas editoriales completas, con tres escenas, tres revisiones, dos comparaciones y una consulta visual. La salida final conservó los siete borradores. El contador de siete recuperaciones de composición incluye seis limpiezas de fondo plano y una por degradado. El uso de máscaras locales permitió reconstruir las tres páginas sin invocar LaMa ni MI-GAN en este ejemplo. Las [pruebas de reconstrucción neuronal](PRUEBAS.md) se miden aparte.

La pausa se pidió al publicar la primera página. En esa parte el mínimo de RAM libre fue 4.249 MiB y el de VRAM libre fue 1.189 MiB. Tras cerrar el trabajador quedaron 8.192 y 2.678 MiB libres respectivamente. La reanudación abrió otra sesión de SQLite, mantuvo la huella del primer PNG y terminó la obra. Tanto el PDF como el CBZ reabrieron con tres páginas. Cada PNG dentro del CBZ coincidió en bytes con la salida publicada. El PDF de entrada conservó su huella. La exportación consumió 0,14 s.

La RAM y la VRAM libres corresponden al equipo completo. El pico residente procede de muestras del proceso de prueba y sus hijos. La carga externa y la selección automática de CPU o Vulkan varían. La prueba de integración tomó aproximadamente 2,24 veces el tiempo de la referencia. Esta muestra no predice la duración de una novela gráfica completa. Tras el recorrido se afinó el filtrado de elementos preservados en el índice de memoria y se añadió una fuente de respaldo al selector de Qt.

La tercera ejecución, sobre `01cbddd`, conservó la cobertura de los siete originales anotados y las 27 detecciones adicionales. El único aviso fue informativo, sin excepciones ni píxeles externos modificados. Tardó 301,59 s, con un pico de 4.464 MiB residentes y mínimos libres de 3.706 MiB de RAM y 1.245 MiB de VRAM. Tras pausar quedaron 8.029 MiB y 2.723 MiB libres. La primera página mantuvo su huella al reanudar y las dos exportaciones reabrieron con tres páginas.

### Interrupción bajo presión de memoria

Durante la [cuarta ejecución](validacion/estacion-04.json) el vigilante del ensayo interrumpió el proceso de prueba al registrar cuatro muestras consecutivas con menos de 1.800 MiB de RAM libre durante la consulta de imagen de 4B. El primer PNG ya estaba publicado. La segunda página tenía los tres dictámenes completos y la tercera tenía OCR. El guardado de SQLite permitió retomar desde esas fases. Los tres textos de la segunda se conservaron y la primera página mantuvo su huella.

Tras elevar los umbrales de entrada, la recuperación con 6.100 MiB libres al inicio utilizó el proyector de 2B para la segunda página. En la tercera, 2B solicitó confirmar el hablante de dos frases. Hubo cinco dictámenes favorables de siete, una página con excepciones y siete colocaciones. Se preservaron los 27 trazos y no hubo cambios de píxeles externos. El PDF exportado coincidió byte por byte con la tercera ejecución. La recuperación y exportación tardaron 137,95 s con un pico de 2.914 MiB residentes y mínimos libres de 3.006 MiB de RAM y 1.302 MiB de VRAM. El tramo interrumpido carece de cronometraje final, por lo que se excluye de la comparación de tiempos totales.

En modo automático se exigen 6.200 MiB de RAM libre antes de cargar 4B para texto y 7.200 MiB para imagen. Para 2B se exigen 4.300 y 5.400 MiB, respectivamente. La reserva configurada puede aumentar esos mínimos. Otras aplicaciones pueden consumir memoria después de la medición.

### Recorrido final sobre `ccf1f46`

En la [quinta ejecución](validacion/estacion-05.json) se importó el mismo PDF desde cero. Se procesaron las tres páginas en **321,58 s** incluida la exportación. Las tres quedaron validadas. Los seis diálogos y el cartel se detectaron, tradujeron, revisaron y colocaron. Se mantuvieron intactas las 27 regiones de dibujo. Hubo un aviso informativo sobre el cartel y cero píxeles modificados fuera de las zonas anotadas. El OCR posterior del cartel obtuvo similitud 1,0 respecto de «Último tren». El tiempo fue 2,36 veces el de la referencia. La muestra de diálogos es demasiado pequeña para predecir resultados en un tomo real.

| Medición | Resultado |
|---|---:|
| OCR de las tres páginas | 12,55 s |
| Análisis narrativo con Qwen3.5 2B | 43,19 s |
| Traducción con PLaMo y Hy-MT3 | 40,77 s |
| Revisión y comparación con Qwen3.5 4B | 145,78 s |
| Composición | 1,66 s |
| Auditoría, incluida una consulta visual de 68,44 s con 4B | 70,83 s |
| Exportación | 0,15 s |
| Memoria residente máxima muestreada | 4.463 MiB |
| RAM y VRAM libres mínimas | 4.020 y 1.299 MiB |
| RAM y VRAM libres tras la pausa en la primera página | 8.560 y 2.862 MiB |

Los tiempos de etapa no incluyen toda la preparación, la publicación, los cierres y la reanudación. Se confirmaron nueve respuestas editoriales con estructura válida. El control de integridad comparó los tres archivos del CBZ con las imágenes publicadas y reabrió el PDF de tres páginas con PDFium. Cada página del PDF se pudo rasterizar a 1.160 × 1.410 px. El formato PDF usa compresión y puede diferir del PNG. La huella del PDF exportado coincide con la tercera ejecución. Las láminas y la captura enlazadas abajo corresponden a la quinta.

Al ejecutar `INICIAR.bat` con Qt fuera de pantalla y la biblioteca de este ensayo, se [comprobó el arranque](validacion/arranque-05.json) con el modo de calidad, la edición natural y el selector automático. Se verificaron los dos paneles, la cobertura de caracteres japoneses y los contadores.

[Informe de producción](validacion/estacion-base.json) · [Primera pasada](validacion/estacion-01.json) · [Segunda pasada](validacion/estacion-02.json) · [Tercera pasada](validacion/estacion-03.json)

[Primera página](validacion/comparacion-1.png) · [Cartel y degradado](validacion/comparacion-2.png) · [Desenlace](validacion/comparacion-3.png) · [Ventana de Studio](validacion/studio.png)

![Comparación de las tres versiones de la página del cartel](validacion/comparacion-2.png)

## Rotulación y supervisión independientes

En [14 páginas de rotulación](COMPOSICION_EDITORIAL.md), la cobertura de bloques completos pasó de 14/15 a 15/15. La mediana del cuerpo aumentó de 31,5 a 46 px. El mínimo pasó de 14 a 22 px. Hubo cero colisiones de tinta y cero píxeles de letra fuera del área autorizada. La separación silábica aumentó de tres a cinco guiones. En algunos cuadros se eligió un cuerpo ligeramente menor para evitar un renglón desequilibrado. Los símbolos se verificaron contra los píxeles originales.

La [comparación de composición y fondos](validacion/composicion-05.json) repitió la rotulación de 14 páginas en `ccf1f46` y `bdadc08`. Coincidieron todas las métricas y las tres láminas con el ensayo documentado. En otro conjunto de 13 casos principales y siete de reserva, ambas versiones colocaron 20 de 20 regiones. En ambas se registraron cuatro avisos, cero píxeles cambiados fuera del área autorizada y cero píxeles de líneas protegidas modificados. El error medio absoluto de limpieza sobre la tinta del globo oscuro bajó de 0,65 a 0,03. En el irregular varió de 0 a 0,01. En el efecto fragmentado sobre trama se mantuvo en 18,97.

La suma del tiempo de composición de esos 20 casos fue de 112,12 s en producción y 110,52 s en la rama editorial. Solo el efecto fragmentado sobre trama llevó 61,89 y 61,51 s, respectivamente. Es una sola medición por caso con reconstrucción automática. Este conjunto ya tenía cobertura completa. Los textos y las regiones se entregan al compositor, por lo que el resultado tampoco demuestra que se hayan detectado más efectos artísticos en páginas sin anotar.

En [15 defectos provocados y cinco controles](SUPERVISION_VISUAL.md), el supervisor clasificó los 15 defectos y eligió las 15 acciones esperadas. Mejoró 13 salidas según las comprobaciones independientes y dejó dos incidencias semánticas pendientes. Ninguno de los cinco controles provocó un falso positivo. El ensayo local consumió 7,45 s con los controles adicionales de OCR. Los casos diseñados ayudan a localizar fallos, pero la tasa no equivale a una estimación estadística para cualquier manga.

El [ensayo repetido de recuperación](validacion/recuperacion.json) aplicó 24 ciclos sobre las tres páginas publicadas de la segunda pasada. Se cortó una parte del texto de la primera, se modificaron 144 píxeles externos de la segunda y se dejó la tercera intacta. En las 72 comprobaciones se recuperaron los píxeles de referencia. La tercera página quedó intacta en todos los ciclos. Fueron 51,31 s en un mismo proceso, con un máximo de 91,6 MiB residentes y 87,9 MiB al terminar. Se ensayó el supervisor sobre salidas guardadas. La prueba no incluye 72 traducciones distintas, ni permite estimar la continuidad narrativa de una obra larga.

En el código de aplicación `ccf1f46` se repitieron ambos ensayos. El [control de defectos](validacion/supervision-05.json) volvió a clasificar 15 de 15 y mejoró 13 en 7,49 s con OCR. La negación omitida y el nombre sin resolver siguieron pendientes. Hubo cero falsos positivos en los cinco controles. Los [24 ciclos sobre la quinta ejecución](validacion/recuperacion-05.json) dieron 72 de 72 comprobaciones correctas en 50,73 s. El pico fue de 93,5 MiB residentes y la última muestra de 87,9 MiB. Las dos series de 72 comprobaciones usan la misma historia.

[Resultados de supervisión](validacion/supervision.json) · [Comprobaciones narrativas](MATRIZ_NARRATIVA.md) · [Comprobaciones gráficas](MATRIZ_VISUAL.md) · [Arquitectura y datos](ARQUITECTURA.md)

## Cómo verificar el flujo completo

En el código de aplicación de `ccf1f46` se completaron [**321 pruebas sin fallos ni omisiones en 160,638 s**](validacion/pruebas-05.json) con Qt fuera de pantalla. El diagnóstico `DIAGNOSTICO.bat -ModelsOnly -VerifyModel -InstallEditorial` comprobó las huellas de Hy-MT3, PLaMo, Qwen de 2B y 4B, los dos proyectores F16, MI-GAN, LaMa y CTD. Además confirmó que estaban presentes Sudachi, su diccionario y los recursos complementarios del OCR. Las pruebas de software incluyen dobles para provocar interrupciones y respuestas defectuosas. Las series con modelos locales se identifican en cada sección de este informe.

| Alcance | Evidencia disponible | Límite que conviene tener en cuenta |
|---|---|---|
| 1–4 · Instalación y protección | [Instalación](INSTALACION.md), [respaldo y versiones](VERSIONES.md), las tres ramas anteriores y el control de huella al exportar. El estudio editorial se preparó en una carpeta aislada. | Los pesos y el contenido privado se mantienen fuera de Git. La copia SQLite conserva los registros y ajustes, no las imágenes referenciadas. |
| 5–19 · Modelos y continuidad | [Matriz narrativa](MATRIZ_NARRATIVA.md), [banco de lenguaje](../tests/quality_narrative.py), [controles de referencias](../tests/quality_references.py) y [control visual con personajes intercambiados](../tests/quality_scene_model.py). | Las escenas se construyen progresivamente. Los términos ambiguos, la ironía y los referentes ausentes son fuentes de error. |
| 20–36 · Selección y composición | [Matriz visual](MATRIZ_VISUAL.md), [métricas de rotulación](rotulacion/comparacion.json) y [segmentación](rotulacion/segmentacion.json). | Se preservan los signos aislables. La separación óptica de adornos unidos a un trazo sigue siendo difícil. |
| 37–39 · Supervisión y corrección | [Dirección visual](../app/visual_direction.py), [auditoría independiente](../app/visual_supervisor.py), [controles de recuperación y colisiones](../tests/test_visual_supervision.py) y [pruebas de interrupción](../tests/test_visual_retries.py). | La evidencia geométrica puede rechazar una sugerencia visual. Se registran los ensayos y el resultado anterior prevalece cuando no se demuestra una mejora. |
| 40–41 · Cobertura | [Inventario de globos](../app/balloon_inventory.py), [segunda lectura](../app/coverage_recovery.py), [pruebas de recuperación](../tests/test_coverage_recovery.py) y [comparación sobre rótulos y efectos](ESTILO_EDITORIAL.md). | Una región ilegible queda como incidencia. El inventario de contornos y la lectura de efectos complejos no tienen cobertura universal. |
| 42–45 · Recursos y reanudación | [Orden de trabajo](../app/worker.py), [sesiones exclusivas y presupuestos](../app/editorial_pipeline.py), [monitor](../app/resources.py) y [pruebas de la cola](../tests/test_queue_resume.py). | En selección automática se puede recurrir al editor de 2B. Cada modelo usa su propio proyector. Sin margen para 2B se mantiene la auditoría local y la consulta visual puede quedar pendiente. |
| 46–50 · Medición | [Comandos y criterios](PRUEBAS.md), resultados de lenguaje, tipografía, supervisión, prueba de exportación y ciclos de recuperación de este informe. | La meta de superar el 95 % de detección y alcanzar al menos el 98 % de colocación en diálogos se cumple en los seis ejemplos anotados del PDF. La muestra es pequeña y los bancos tienen alcances diferentes. |
| 51–53 · Uso, progreso y excepciones | [Controles del estudio](USO.md), [ventana de prueba](validacion/studio.png), [contadores de SQLite](../app/store.py) y [resumen de revisión](../app/review_summary.py). | La vista preliminar puede cambiar. El tiempo restante requiere al menos tres páginas medidas y usa la mediana de hasta ocho. El porcentaje representa el avance. |
| 54–56 · Entrega y recuperación | [Historial de desarrollo](../PROGRESO.md), [lanzador](../INICIAR.bat) y [vuelta a producción](VERSIONES.md). | La distribución es local y mantiene la biblioteca de producción separada. |
