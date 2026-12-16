# Supervisión visual de páginas

En **Máxima calidad editorial automática** y en el modo nocturno, Mika compara la página compuesta con el original antes de guardarla. Si detecta un defecto, ensaya una corrección local y vuelve a comprobar el resultado. Si faltan pruebas suficientes, conserva la última versión comprobada y señala la región. La traducción inicial, las anotaciones manuales y la imagen fuente se mantienen separadas del ensayo.

## Qué interpreta el supervisor

| Señal | Prueba | Respuesta |
| --- | --- | --- |
| Globo sin OCR, lectura vacía o fragmento sin cubrir | Contorno cerrado, polaridad, trazos alineados y correspondencia con las cajas OCR | Solicitar dos lecturas locales antes de añadir o sustituir una región |
| Texto sin colocar, ilegible, cortado o pequeño | Resultado del compositor, texto solicitado frente al compuesto, tamaño de la fuente y contraste de los núcleos de los glifos | Recalcular encaje o contraste y medir otra vez |
| Tinta fuera del globo, desequilibrio o colisión | Contorno del papel, posición y máscaras de tinta por propietario | Recentrar o recomponer el grupo afectado |
| Fondo manchado o resto de idioma fuente | Diferencia de color frente al anillo vecino y comparación de componentes originales aún visibles | Probar otra máscara limitada al texto |
| Símbolo perdido o píxel ajeno alterado | Comparación con el recorte original y unión de las capas autorizadas | Restaurar lo que se pueda demostrar que queda fuera de la edición |
| Categoría contradictoria | Clasificación narrativa frente al tipo de región, cita del original, traducción ya verificada y recinto compatible | Reclasificar únicamente cuando coinciden las pruebas y el nuevo resultado pasa la auditoría |
| Duda de significado, identidad o correspondencia | Revisión semántica registrada, caracteres de origen restantes o indicio de negación omitida en inglés | Conservar la alerta si falta evidencia lingüística |

El OCR posterior se reserva para líneas individuales con riesgo o recuperación previa. Lee la imagen final en CPU, invierte la polaridad si hace falta y compara letras y números normalizados. Una coincidencia de 0,80 o más se registra como lectura compatible. Una lectura muy distinta, con confianza de al menos 0,94 y similitud inferior a 0,48, activa una alerta si se reconocen cuatro o más caracteres. Un resultado débil queda inconcluso. La coincidencia óptica mide legibilidad y correspondencia de caracteres. La fidelidad narrativa necesita su propia evaluación.

### Segunda opinión multimodal

Cuando hay una sesión local compatible y una región prioritaria, [visual_direction.py](../app/visual_direction.py) prepara una lámina con original, resultado y original numerado. El tercer panel superpone los polígonos de limpieza y las cajas de rotulación. Se envían hasta ocho líneas con su texto fuente, español, categoría, estilo y estado de colocación en una sola consulta. Cada número recibe un código de defecto y una recomendación de rotulación. La respuesta debe respetar el contrato completo. Los campos extra, los identificadores inventados y los valores ajenos al catálogo invalidan la respuesta.

[El supervisor](../app/visual_supervisor.py) contrasta el defecto con la misma región antes de ensayar una sugerencia. La opción `keep` mantiene el estilo. Las recomendaciones de diálogo, pensamiento, narración, escritura a mano y efectos se limitan a categorías compatibles. El grito, la sorpresa y el impacto necesitan además respaldo del estilo detectado. Los perfiles locales determinan familia, peso, cursiva e intensidad. `clear` prueba Noto Sans con peso normal, `contrast` añade contorno y `straight` permite probar un efecto sin rotación ni curvatura. Los controles tipográficos explícitos de la obra y las correcciones manuales tienen prioridad.

Cada ensayo consume una unidad de `supervision_retries`. El supervisor comprueba la fuente efectivamente utilizada, la integridad del texto, la geometría, las máscaras y los píxeles externos. Una letra previamente pequeña debe crecer. Para corregir bajo contraste, el nuevo núcleo de tinta debe alcanzar una diferencia mediana de al menos 60 niveles respecto al papel. Si falla una propuesta, el supervisor conserva la composición previa y puede ensayar la alternativa geométrica cuando queda presupuesto. Los resultados quedan en `diagnostics.supervision.style_applied` por identificador. El modelo no puede cambiar directamente las coordenadas, los archivos ni el texto traducido.

La vista reducida orienta la búsqueda. Las comprobaciones de tinta y de píxeles externos usan las máscaras a resolución de página. En ausencia del proyector visual o de una respuesta válida, siguen disponibles los controles de geometría, cobertura, OCR y texto.

Una discrepancia semántica aún vigente puede activar la consulta con imagen, incluso si las letras caben. El envío incluye la categoría de duda y la intención cuando hay una cita válida. Una consulta ya completada se registra antes de la auditoría, junto con su huella, los intentos y las posibles propuestas más breves. Así una pausa posterior conserva la respuesta. Una interrupción durante la generación permite reintentar. Una respuesta completa inválida agota un intento. Al recomponer expresamente se abre un presupuesto nuevo, con reutilización de los resultados válidos para la misma entrada. Las [pruebas de pausa](../tests/test_visual_retries.py) comprueban estas diferencias al reabrir SQLite.

Si el OCR posterior contradice una línea y quedan intentos para arreglarla, se reserva una lectura de confirmación. La recuperación se descarta cuando la nueva comprobación sigue contradiciendo la traducción. Si falta presupuesto para confirmarla, se mantiene el resultado anterior y se registra la incidencia. Los [controles de borradores en varios idiomas](../tests/test_narrative_safeguards.py) verifican que una mezcla accidental de japonés y español se mantenga como borrador sin eliminar el texto original y sin sumar una traducción a la cobertura. Las traducciones manuales y las grafías explícitas del glosario tienen prioridad.

## Recuperación y límites

1. [balloon_inventory.py](../app/balloon_inventory.py) busca papel claro y oscuro. Distingue recintos vacíos, puntuación, tinta dudosa, regiones reconocidas o preservadas, huecos y posibles fragmentos. Para buscar una segunda línea descuenta los glifos conocidos y su margen.
2. [coverage_recovery.py](../app/coverage_recovery.py) prueba dos recortes de la misma zona con distinto margen, escala y contraste. En un globo oscuro invierte ambos. Exige acuerdo de texto e idioma, confianza, intersección sobre unión de al menos 0,48 y componentes visibles en el original. Solo se reutiliza un identificador cuando la caja vacía coincide y carece de intervención manual. Las regiones restantes conservan su orden. Se registra el motivo del rechazo si falla la comprobación.
3. [imaging.py](../app/imaging.py) registra el soporte exacto de las máscaras de limpieza, rotulación y símbolos en memoria. El supervisor consume y descarta esos datos temporales. Una captura incompleta desactiva la reparación y genera una advertencia. La comparación del exterior recorre franjas de 384 filas y repone los píxeles ajenos a las capas. Los recortes expresamente preservados tienen prioridad incluso si una máscara de limpieza vecina los incluye por error. Los reintentos protegen también a las regiones vecinas que aún no tienen una capa compuesta.
4. Se prueba una configuración por grupo. Una colisión puede reunir hasta tres propietarios conectados. La página anterior se mantiene intacta durante el ensayo. Si falla un miembro se descarta el grupo entero. Si todos pasan, se retiran las capas antiguas y se copian las nuevas únicamente por sus máscaras. Un símbolo trasladado exige un destino de igual tamaño y una copia exacta de los píxeles del original.
5. La edición manual se respeta. Una variante breve requiere una revisión verificada para esa misma región y ese mismo texto, y debe conservar los números. Una sugerencia visual aislada carece de permisos para cambiar un diálogo.

Los parámetros internos por página son `supervision_retries` para ensayos de composición, `post_ocr_budget` para lecturas finales y `recovery_budget` para zonas omitidas. Sus valores de respaldo son 3, 2 y 3, respectivamente. Se limitan a 12 y admiten cero. Restaurar píxeles externos no consume intentos de composición. El trabajador registra la ronda de recuperación OCR para evitar repetirla al recomponer.

La traza `diagnostics.supervision` contiene `initial`, `suggestions`, `post_ocr`, `attempts`, `balloons`, `recovered`, `concise_applied`, `reclassified` y `pending`. Los campos `exact_layers`, `restored_pixels` y `outside_after` distinguen la disponibilidad de máscaras, los píxeles recuperados y los cambios exteriores corregidos en la última pasada. Los hallazgos finales están en `diagnostics.audit` y las lecturas de zonas omitidas en `diagnostics.ocr_recovery`.

## Estudio de edición visual y decisión de hardware

El equipo de referencia tiene una GTX 1650 de 4 GiB, según la [configuración de instalación](INSTALACION.md). La meta es mantener diálogo editable, respetar el dibujo y comprobar cada cambio. Se revisaron los proyectos siguientes en sus fuentes primarias. La comparación es documental. No se descargaron pesos de difusión ni se atribuyen al equipo local los resultados publicados por sus autores.

| Proyecto | Técnica relevante | Decisión para Mika |
| --- | --- | --- |
| [AnyText2](https://github.com/tyxsspa/AnyText2#readme) | Acondiciona la generación con atributos de fuente y color por línea. Sus autores recomiendan al menos 8 GB de GPU para desplegar la demostración. | Separar atributos tipográficos por región es útil en el compositor existente. La tarjeta tiene menos memoria de la recomendada. |
| [FLUX.2 Klein](https://github.com/black-forest-labs/flux2#readme) y [ficha oficial de la versión 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | Edición con una o varias imágenes de referencia. La ficha sitúa la versión 4B en unos 13 GB de VRAM y muestra descarga parcial a CPU. | Mantener fuera del flujo habitual. La descarga a RAM requeriría medir memoria, latencia y fidelidad en esta máquina. La edición por referencia por sí sola tampoco garantiza la conservación de píxeles. |
| [KOMA Studio](https://github.com/klaus-2/koma-studio#readme) | Separa detección, segmentación de texto, limpieza y rotulación dentro del área útil. Documenta perfiles con CTD y LaMa y una comprobación de diferencias fuera de máscara. | Mantener máscaras por propietario y contrastar el exterior con el original. Conservar los motores locales ya disponibles. |
| [Manga Image Translator](https://github.com/zyddnys/manga-image-translator#readme) | Permite ajustar dilatación de máscaras, método de reconstrucción, fuente mínima, color, orientación y espaciado. | Evaluar el margen de la máscara y el encaje como operaciones independientes. Un margen global excesivo puede borrar trazos del dibujo. |
| [MTL Studio](https://github.com/yucarez/mtl-studio#readme) | Agrupa líneas según su orientación y orden, valida regiones antes de guardar y conserva el original ante un fallo de encaje. | Mantener la última versión comprobada, hacer visible la omisión y reintentar solo la región afectada. |

Se mantienen Comic Text Detector, MI‑GAN, LaMa y la reconstrucción localizada. Las [pruebas previas de máscaras y reconstrucción](ACTUALIZACION_JAPONESA.md) ofrecen una referencia local. El supervisor solo permite máscaras clásicas durante el ensayo adicional para evitar otra carga pesada. Una futura alternativa generativa tendría que demostrar ventaja frente a esa referencia en los mismos recortes, conservar exactamente el exterior y respetar la reserva de memoria. La salida de página completa sigue bajo el control del compositor.

## Banco de defectos controlados

Desde la raíz del proyecto, en PowerShell, con el entorno instalado y un directorio de resultados nuevo

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest tests.test_visual_supervision tests.test_coverage_recovery
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_supervision --ocr --artifacts .data/prueba-supervision
```

El segundo comando guarda `metrics.json` y una lámina PNG por caso con original, fallo inyectado y resultado. El parámetro `--ocr` añade dos pruebas con RapidOCR local en CPU. Sin ese parámetro se mide el supervisor geométrico y semántico con datos de prueba. La generación de casos dibuja dos elipses y texto de referencia sin pedir al compositor su veredicto. Se comprueban las coordenadas conocidas de las elipses, tinta visible en ambas mitades, restos de color, coincidencia con la tinta fuente, píxeles del símbolo y estabilidad del vecino.

| Medición en esta revisión | Resultado |
| --- | --- |
| Casos con la causa esperada detectada | 15 de 15 |
| Defectos omitidos | 0 |
| Casos con la acción esperada propuesta | 15 de 15 |
| Correcciones aceptadas que cambiaron los píxeles y pasaron el control independiente | 13 de 15 |
| Controles con falso positivo | 0 de 5 |
| Pruebas de unidad e integración incluidas en el primer comando | 31 superadas |
| Tiempo de los 20 casos en esta ejecución | 4,75 s |
| Tiempo incluyendo el OCR adicional | 7,45 s |

Se corrigieron una omisión de composición, un recorte, una fuente diminuta, una colisión, un símbolo eliminado, una mancha, un desborde, poco contraste, daño exterior, una categoría con evidencia verificada, tinta residual, una composición descentrada y un fallo de fuente declarado por el compositor. Quedaron señalados dos problemas lingüísticos sin alternativa fiable, una negación perdida y un nombre en caracteres de origen. Los controles incluyeron globo claro, oscuro, región preservada, globo vacío y puntos suspensivos.

El OCR recuperó el texto de prueba «Open the gate!» en las dos polaridades con confianzas de 0,9935 y 0,9999. La lectura posterior de «¡Abre la puerta!» obtuvo similitud normalizada de 1,0 en ambos casos.

Las pruebas de integración de las recomendaciones usan respuestas simuladas y el compositor real. Una sugerencia de letra clara ante un bloque diminuto elevó el cuerpo de 8 a 61 px con Noto Sans y dejó iguales los píxeles de la mitad vecina. También se probaron el contraste, el rechazo de parámetros inventados, la incompatibilidad con la categoría, un aviso sin defecto medible y la conservación del resultado al agotar el presupuesto. Estas pruebas aíslan el comportamiento ante recomendaciones conocidas. La capacidad del modelo de proponer por sí mismo el estilo adecuado exige pruebas multimodales aparte.

Estos resultados describen ejemplos sintéticos de 840 × 440 píxeles. El fallo de fuente se simula con el estado del compositor. Los casos de idioma y categoría contienen evidencia preparada. Las cifras no estiman la precisión en una obra completa, el rendimiento de un modelo multimodal ni la corrección del significado en idiomas arbitrarios. Los globos abiertos, el texto curvo, las tramas densas, los recintos muy grandes y los glifos aislados pueden necesitar revisión.
