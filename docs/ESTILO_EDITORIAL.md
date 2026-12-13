# Decisiones editoriales, tipografía y símbolos

## Qué hace Mika con cada región

La función `apply_editorial` recibe todas las regiones y las mismas lecturas en los dos perfiles. Antes de traducir anota en `editorial` la categoría, prioridad, acción, motivo, estilo y perfil. Una región conservada lleva `editorial_preserve`. La decisión se recalcula al cambiar el perfil. No elimina su OCR ni fija una exclusión manual permanente.

| Prioridad | Ejemplos y criterio |
|---|---|
| Obligatorio | Diálogo, pensamiento, narración, título y cartel. Una cláusula fuera de globo también puede contar como narración. |
| Relevante | Nota, expresión vocal, efecto sonoro, movimiento, sensación y énfasis. Las regiones inciertas piden verificación. |
| Secundario | Créditos, texto decorativo y repeticiones ambientales sobre una ilustración compleja. |
| Decorativo o no textual | Firma aislada, símbolo o elemento gráfico confirmado. Se conserva el dibujo. |

**Edición natural** conserva los secundarios indicados en la tabla. El primer efecto ambiental se intenta traducir. Una mención en diálogo o una región omitida no cuenta como primera aparición. **Traducción exhaustiva** intenta también los secundarios textuales. Ambos perfiles respetan el original si se ha indicado conservar la región. Una equivalencia explícita, la traducción manual o una petición de alternativa tienen prioridad sobre la conservación automática.

La clasificación utiliza indicaciones del original, gramática elemental, tipo de región y el diccionario de efectos con contexto cercano. Una palabra breve fuera del globo puede seguir como incierta. Un estilo de letra no demuestra una emoción ni la identidad de un personaje. Por ejemplo, se requieren signos repetidos o información adicional para tomar un texto en mayúsculas por un grito.

## Fuentes

Los archivos de `assets/fonts` se abren directamente desde el proyecto. No requieren instalación en Windows. La prueba local de cobertura en Pillow a 24 px comprobó `áéíóúüñÁÉÍÓÚÜÑ¿¡…—«»` en todas las variantes incluidas y en las tres alternativas descargadas para evaluación. Las cinco variantes distribuidas carecen de los dos caracteres de control `♥` y `☆`. Por eso las marcas gráficas requieren tratamiento separado.

| Familia y procedencia | Variantes disponibles | Decisión |
|---|---|---|
| [Comic Neue](https://github.com/google/fonts/tree/main/ofl/comicneue) | 300, 400 y 700 con cursivas | Incluye 700 normal e inclinada para diálogo y pensamiento. OFL 1.1 en `OFL.txt`. |
| [Kalam](https://github.com/google/fonts/tree/main/ofl/kalam) | 300, 400 y 700 | Incluye 400 para manuscritos, susurros, voz temblorosa y respiración. OFL 1.1 en `OFL-Kalam.txt`. |
| [Bangers](https://github.com/google/fonts/tree/main/ofl/bangers) | 400 de exhibición | Impacto, grito y título. OFL 1.1 en `OFL-Bangers.txt`. |
| [Noto Sans](https://github.com/google/fonts/tree/main/ofl/notosans) | Peso y ancho variables, archivo separado para cursivas | Incluye el archivo normal para narración, avisos y cansancio. OFL 1.1 en `OFL-NotoSans.txt`. |
| [Patrick Hand](https://github.com/google/fonts/tree/main/ofl/patrickhand) | 400, OFL | Alternativa manuscrita evaluada. |
| [Caveat](https://github.com/google/fonts/tree/main/ofl/caveat) | Peso variable, OFL | Alternativa manuscrita evaluada. |
| [Permanent Marker](https://github.com/google/fonts/tree/main/apache/permanentmarker) | 400, Apache 2.0 | Alternativa de rotulación gruesa evaluada. |

Kalam y Bangers cubren los usos principales de las tres alternativas. Se excluyeron los archivos redundantes. La prueba de cobertura compara cada carácter con la máscara del carácter faltante. No evalúa por sí sola el gusto estético ni la facilidad de lectura en un teléfono real.

## Recomendación visual y control manual

`prepare_lettering` trabaja con una copia de renderizado. Las fuentes personalizadas, la posición manual y el texto guardado pertenecen al usuario. La elección automática comprueba todos los caracteres y permite la reserva del compositor si faltan glifos o el estilo no cabe. Una paleta estable por estilo puede configurarse desde código mediante `options["style_families"]`, por ejemplo `{"dialogue": "comic", "narration": "noto"}`.

El director de escena puede recomendar sorpresa y narración con una cita del original. La interfaz `visual_directive` admite además familia local, estilo, categoría textual, grosor entre 300 y 900, cursiva, contorno, contraste automático o alto, giro de −45 a 45 grados, curva de −30 a 30 e intensidad baja, normal o alta. Esas capacidades del renderizador no implican que el director actual emita todos los campos. Se rechaza en bloque una propuesta con campos desconocidos, una ruta, una cita ausente o valores fuera del intervalo. Una sugerencia no puede ordenar que se omita texto.

El peso de 700 en adelante activa refuerzo de trazo y la intensidad alta o baja lo puede ajustar. El contraste alto solicita un contorno. El compositor decide la polaridad a partir del fondo y la tinta detectada. Las curvas, separación variable, vibración y giro se reservan al compositor artístico. En diálogos prima la legibilidad. Sorpresa, exclamación, temblor y respiración usan combinaciones de familia, inclinación y grosor. El movimiento, el ambiente y la rotulación expresiva se distinguen también por espaciado e irregularidad.

## Símbolos y medidas de seguridad

Una marca independiente conserva su caja. La puntuación unida a una palabra se ajusta con el texto español en la copia temporal. Cuando el OCR incluye un pictograma en el borde de una línea, Mika busca componentes separados de la escritura. Comprueba forma y orientación para corazones, estrellas y gotas. Si la separación es ambigua, conserva el original e informa `symbol_unresolved`.

Solo tras fallar el encaje habitual puede trasladarse una única marca asociada, sin ajustes manuales, dentro del mismo globo. Debe tener un componente de tinta aislado, contorno de papel uniforme y un destino libre de idéntico color. La búsqueda limita el desplazamiento a tres veces el lado mayor de la caja. Se reservan dos píxeles de separación y se comprueba que la caja de texto no invada el destino. Se registran las capas de símbolo, la caja protegida y `symbol_move`. El supervisor compara el recorte final con el original. Este mecanismo no reconoce de forma general pictogramas que el OCR nunca detectó.

En el ensayo integrado con un globo generado de 184 × 90 px, «Hola» mantuvo el corazón en su sitio. Con «Ha pasado mucho tiempo. ¿Me recuerdas?» el compositor trasladó el recorte de 29 × 28 px desde (294, 266) hasta (345, 262). Se verificó la igualdad byte a byte, la ausencia de solape y el respeto del contorno. También se cubren ambas orientaciones de lectura, signos separados, contigüidad dudosa, obstáculos, edición manual y papel irregular.

## OCR de texto artístico

Se mantiene el detector híbrido. Las cuatro alternativas tienen funciones distintas.

- [COO](https://github.com/ku21fan/COO-Comic-Onomatopoeia#license) documenta polígonos y enlaces entre fragmentos de onomatopeyas. Las anotaciones tienen licencia CC BY 4.0 y las imágenes de Manga109 tienen condiciones propias. Sirve como referencia para evaluar agrupación. No se redistribuye el conjunto.
- [Koharu](https://github.com/koharu-rs/koharu#machine-learning-models) separa detección, máscaras y reconocimiento. La [medición previa de Koharu HighRes](ACTUALIZACION_JAPONESA.md) recuperó las mismas cuatro regiones de una página con IoU medio 0,751 frente a 0,723, a cambio de 113,18 s frente a 0,702 s del híbrido. El alcance fue una sola página.
- [Hayai OCR](https://github.com/NopeNopeGuy/hayai-ocr) ofrece reconocimiento especializado en cómics asiáticos. Se revisó la interfaz. No se midió localmente en esta ronda y queda fuera del flujo predeterminado.
- [Baberu OCR](https://huggingface.co/genshiai-daichi/baberu-ocr) tiene 115 millones de parámetros, licencia Apache 2.0 y modelos ONNX. La prueba local empleó visión INT4 y decodificadores INT8 de la [revisión fijada](https://huggingface.co/genshiai-daichi/baberu-ocr/tree/b9868433dbda3ed9ba1357d008599ff4ada873d5).

### Medición reproducible de reconocimiento

Cada motor leyó 24 recortes sintéticos etiquetados, en procesos independientes de CPU con un hilo. Se comparan caracteres alfanuméricos tras NFKC y conversión de mayúsculas. La tasa de error de caracteres, CER, divide la suma de distancias de edición de los 23 recortes con texto por los 277 caracteres de referencia. El control vacío cuenta para el acierto general y tiene una medida específica de falsos positivos. Se miden lecturas sobre recortes ya localizados. Estas cifras no miden detección, traducción, puntuación ni calidad total de una página.

| Motor | Aciertos | Efectos | CER | Lectura falsa en blanco | Carga | Lectura | Pico del proceso | Mínimo libre muestreado |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| PP-OCRv6 | 17/24 | 1/4 | 40/277 · 14,44 % | 0/1 | 2,50 s | 2,533 s | 141 MiB | 6335 MiB |
| Baberu | 18/24 | 3/4 | 20/277 · 7,22 % | 1/1 | 1,47 s | 38,325 s | 259 MiB | 7451 MiB |

Baberu acertó dos efectos adicionales, dos globos japoneses estrechos y el diálogo inglés de dos líneas. Perdió tres aciertos en texto inglés y produjo «そういえば、» sobre el blanco. Ambos fallaron el efecto fragmentado y una línea japonesa vertical. La mejora en efectos merece más muestras antes de activar una segunda lectura automática. El falso positivo y un tiempo de lectura unas 15 veces mayor desaconsejan sustituir el motor principal.

### Comandos desde la raíz del proyecto

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest -q tests.test_editorial_style tests.test_art_sfx.EffectInterpretationTests tests.test_art_sfx.LetteringTests
.\.venv\Scripts\python.exe -X utf8 -m tests.compare_art_ocr pp --output .data/pp-nueva.json
.\.venv\Scripts\python.exe -X utf8 -m tests.compare_art_ocr bab --model-dir .data/baberu-prueba --output .data/bab-nueva.json
```

Los dos últimos comandos requieren los archivos locales de cada motor y un destino nuevo. `tests/compare_art_ocr.py` fija los nombres y SHA-256 de Baberu. No descarga pesos. Para recalcular las métricas de un informe guardado sin cargar modelos se reemplaza `--output` por `--rescore` seguido de la ruta al informe. Los informes locales y los modelos de evaluación quedan fuera del repositorio.
