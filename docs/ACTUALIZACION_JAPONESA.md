# Actualización de japonés y validación

La línea base es `v0.1.0`. El banco de calidad usa frases japonesas fijas, extractos de contexto y una lista de condiciones semánticas por caso. Las referencias aceptan varias formulaciones en español. El banco visual usa la misma imagen anotada antes y después y mide detección, agrupación y OCR por separado.

## Comparación de traducción nativa

| Motor y configuración | Casos que cumplen los indicadores | Tiempo total en CPU | Pico de memoria del proceso nativo muestreado |
| --- | ---: | ---: | ---: |
| Hy‑MT3 1.8B en `v0.1.0` | 7/14 | 76,83 s | 1.896 MiB |
| Hy‑MT3 con reglas nuevas y plantilla de Mika | 13/14 | 118,56 s | 1.896 MiB |
| Hy‑MT3 con reglas nuevas y plantilla oficial | 12/14 | 57,11 s | 1.895 MiB |
| PLaMo 3 Translate 2B Q4_K_M con PFML3 | 14/14 | 45,25 s | 2.808 MiB |

Las ejecuciones usaron dos hilos, 1.536 tokens de contexto y CPU. Los tiempos incluyen la carga y variaciones de actividad en Windows. Los indicadores representan casos de prueba, con una muestra de nombres, usos literales, lecturas, tratamiento, sujetos, negación y registro. Hy‑MT3 con la plantilla de Mika mantuvo la prohibición pero cambió «caja» por «paquete». La plantilla oficial acertó ese sustantivo y perdió dos nombres protegidos. En ese conjunto, PLaMo conservó los 14 indicadores a cambio de más memoria residente. El modelo japonés puede seleccionarse por obra. [Plantillas de Hy‑MT3](https://github.com/Tencent-Hunyuan/Hy-MT3#prompt) · [Formato PFML3](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF#pfml3-prompt-format)

En seis casos repetidos, PLaMo conservó los seis indicadores con 14 capas en Vulkan. Las seis llamadas sumaron 12,33 s, frente a 17,73 s en CPU. El pico del proceso bajó de 2.807 a 2.066 MiB de RAM y el mínimo de VRAM libre muestreado fue 1.536 MiB. Estas cifras corresponden a las llamadas de la muestra y no estiman por sí solas la duración de una obra completa.

PLaMo 0.8B Q4_K_M se probó como alternativa de baja memoria con 12 capas en Vulkan. Pasó 13 de los mismos 14 casos en 13,08 s, con un pico de RSS de 786 MiB y un mínimo de VRAM libre muestreada de 2.138 MiB. Conservó quién debía venir en la frase «Me gustaría que la señorita Kuroda viniera mañana temprano», pero escribió «Cuítala bien» en el diálogo de la llave. El banco se corrigió para aceptar el subjuntivo válido y detectar ese error ortográfico. Las diferencias de hardware y configuración impiden comparar directamente sus tiempos con la corrida de 2B en CPU. [PLaMo 0.8B](https://huggingface.co/pfnet/plamo-3-translate-0.8b-GGUF/tree/437115d67f543bcf630eac1cdc0735f8cdee4b2e)

SudachiPy 0.6.10 y el diccionario pequeño 20260428 se comprobaron en Windows. El índice de JMnedict de la prueba registró 613.080 grafías y 745.525 lecturas candidatas. Sirve para mostrar lecturas posibles, mientras que una ficha o el japonés de la obra aportan la evidencia de la decisión. El prototipo conservó «Hikaru» en la confesión y «la luz» al hablar de un pasillo. [Fuente de JMnedict](https://www.edrdg.org/enamdict/enamdict_doc.html)

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_japanese --format mika
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_japanese --format hy-mt3-official
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_japanese --model '.\models\plamo-3-translate-2b-Q4_K_M.gguf'
```

## Comparación de detección

| Imagen de evaluación | CER antes / después | F1 al asociar regiones con IoU ≥ 0,5 | Mediana antes / después |
| --- | ---: | ---: | ---: |
| Japonés 1000 × 780 | 15 % / 0 % | 1,00 / 1,00 | 0,485 / 0,702 s |
| Japonés 2000 × 1560 | 55 % / 35 % | 0,75 / 0,75 | 0,532 / 0,786 s |
| Control de inglés | 0 % / 0 % | 1,00 / 1,00 | 0,388 / 0,409 s |

Las medianas usan tres repeticiones alternadas tras el calentamiento. En el fixture japonés el híbrido recuperó los dos efectos con su clase y lectura correctas. En la imagen ampliada, el método cuenta un globo como omitido porque su caja queda justo debajo del IoU de 0,5, aunque el OCR leyó su texto. La prueba de auditoría encontró un quinto globo omitido tras procesar cuatro regiones. Este conjunto aún cubre pocos diseños artísticos.

En cuatro recortes idénticos, el modelo alternativo Manga OCR INT8 obtuvo un CER de 10 % y RapidOCR de 15 %. Manga OCR corrigió la primera onomatopeya y confundió la segunda. En un recorte vacío generó una frase. El híbrido de página recuperó ambos efectos en esta muestra. Manga OCR queda en el banco experimental. [Pesos de Manga OCR INT8](https://huggingface.co/onnx-community/manga-ocr-base-ONNX)

También se probó Koharu HighRes ONNX en CPU sobre la página japonesa de 1000 × 780. Al delimitar la tinta de cada referencia, ambos métodos recuperaron cuatro regiones y clasificaron los dos efectos. El IoU medio de las cajas fue 0,751 para Koharu y 0,723 para el híbrido de Mika. Las máscaras de los dos efectos de Koharu obtuvieron IoU de 0,832 y 0,839. La inferencia tardó 113,18 s con dos hilos, alcanzó 2.822 MiB de RSS y dejó al menos 2.188 MiB de RAM libre en la medición. El híbrido de Mika mantiene su papel predeterminado con 0,702 s de mediana en esa página. [Koharu](https://github.com/koharu-rs/koharu#machine-learning-models) · [Conversión ONNX de Koharu](https://huggingface.co/erdeneetemp/koharu-layout-highres-onnx/tree/a5818861f184f496c2e45063c9542ffb7abccd37)

Comic Text Detector ONNX se evaluó para proponer máscaras cuando falla la limpieza de fondos. En un recorte sintético con trama, la máscara obtuvo IoU de 0,867 sin recorte y 0,914 al limitarla a la zona de seguridad anotada. Al aplicarla con MI-GAN, el error absoluto medio sobre la tinta bajó de 108,17 a 61,89. Cambiaron 76 píxeles cercanos fuera de la tinta y cero píxeles del dibujo protegido en esa prueba. En el recorte privado de la página 5, el área propuesta quedó dentro de los polígonos OCR. Esa coincidencia geométrica permite evaluar el candidato y deja pendiente verificar su limpieza visual. El detector tardó 3,2–3,8 s por recorte en CPU, con picos muestreados de 601–646 MiB. [Comic Text Detector](https://github.com/dmMaze/comic-text-detector) · [Publicación de pesos](https://github.com/zyddnys/manga-image-translator/releases/tag/beta-0.2.1)

Mika ofrece CTD como complemento de reconstrucción para regiones autorizadas por el usuario. El detector funciona solo si falla la limpieza inicial y hay polígonos OCR. En cuatro regiones de las páginas 5, 19 y 25 se ejercitó la ruta de composición completa. Una obtuvo máscara válida, se reconstruyó y se rotuló. Las otras tres conservaron todos los píxeles. En la región compuesta se comprobó que los cambios quedaron dentro de la máscara o del espacio de rotulación. Esa prueba verifica la composición y la protección del dibujo. La lectura OCR de ese recorte sigue sujeta a revisión.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_vision --repetitions 3
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_koharu --case japanese_1000 --threads 2
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_ctd --repair
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -q
```

## Comparación de reconstrucción con LaMa

MI‑GAN y LaMa FP32 de Carve recibieron el mismo recorte sintético de 392 × 242 píxeles y las mismas tres máscaras de Comic Text Detector, limitadas al soporte anotado. Para ambos motores se centró el recorte en un lienzo de 512 × 512 píxeles con bordes reflejados, a escala 1:1. La prueba de Comic Text Detector de la sección anterior procesó MI‑GAN a tamaño nativo. El fondo rayado sin texto permite medir el error absoluto medio (MAE) sobre los píxeles de tinta de referencia. Antes de reparar, ese MAE era 108,17 en una escala de 0 a 255.

| Umbral de máscara | Píxeles de máscara | MI‑GAN · MAE / tiempo | LaMa · MAE / tiempo |
| --- | ---: | ---: | ---: |
| 0,30 | 5.875 | 48,32 / 2,40 s | 33,46 / 10,62 s |
| 0,50 | 5.397 | 60,72 / 2,43 s | 47,42 / 11,24 s |
| 0,70 | 4.905 | 74,31 / 2,53 s | 71,73 / 12,08 s |

La composición aplicó cada resultado solo dentro de su máscara. En los seis renders, el recuento de píxeles modificados fuera de la máscara y en el dibujo protegido fue cero. Con el umbral 0,30, MI‑GAN cambió 21 píxeles oscuros dentro de la máscara y fuera de la tinta de referencia. LaMa cambió 22. Los motores se ejecutaron en procesos sucesivos con hasta dos hilos de CPU. Los picos de RSS muestreados fueron 654 MiB para Comic Text Detector, 371 MiB para MI‑GAN y 590 MiB para LaMa. El mínimo de RAM disponible durante la prueba fue 5.029 MiB.

LaMa dejó menos error sobre la tinta en este recorte. En el umbral 0,30, tardó 4,4 veces lo medido con MI‑GAN. Este ensayo cubre un solo diseño de trama y rotulación. Mika mantiene **MI‑GAN** como motor de reconstrucción ejecutable y conserva **LaMa** para la evaluación aislada. El peso evaluado ocupa 208.044.816 bytes y se comprobó contra el SHA‑256 publicado de la revisión fijada. [LaMa FP32 de Carve](https://huggingface.co/Carve/LaMa-ONNX/blob/c3c0c9e468934d62e79c329e35d82dd09ff8c444/lama_fp32.onnx)

La prueba requiere al menos 4.700 MiB libres al iniciar cada fase. Busca el peso de LaMa en `.data/diagnostico/lama/lama_fp32.onnx` y el de Comic Text Detector en `.data/diagnostico/comic-text-detector/comictextdetector.pt.onnx`. El informe se emite en JSON con métricas por motor y máscara.

    .\.venv\Scripts\python.exe -X utf8 -m tests.quality_repair

## Evidencia en una obra real

Se usó una copia exacta del PDF, una base de datos separada y PLaMo 2B. La prueba comenzó en CPU y continuó en Vulkan desde sus puntos de control. La primera página recuperó seis regiones y produjo «Ve a declararte a Hikaru ahora mismo.». El primer render colocó tres traducciones. La limpieza posterior por componentes aislados colocó las seis y la auditoría no detectó tinta residual en esas regiones. En los ensayos de recomposición de las páginas 3 y 5, las regiones colocadas pasaron respectivamente de 5 a 8 y de 6 a 10. Quedaron problemas de limpieza o posibles omisiones. Los diagnósticos se conservan localmente para comprobar su causa.

Al pausar el trabajo real tras cinco páginas, la RAM disponible pasó de 2.546 a 5.581 MiB. La reanudación reutilizó lo traducido y continuó desde el punto de control. En otra copia, se verificó que la migración de SQLite del esquema 8 al 9 permite recuperar las 74 páginas de un intento archivado.

El siguiente corte, tras 19 páginas y 33 min 50 s de procesamiento, registró 199 salidas en PLaMo. Entre los diálogos con `光`, 16 de 18 conservaron «Hikaru» y ninguno escribió «luz». Las 11 menciones de `黒田` conservaron «Kuroda». Las diez apariciones completas con `さん` conservaron el tratamiento «señorita» de la ficha. El diagnóstico visual encontró que 34 avisos de tinta residual se referían a regiones donde la limpieza o el choque de textos ya habían conservado la versión original. Se conservaron los avisos de la causa concreta.

Una corrección de vocativos y de atribuciones con evidencia en la misma página permitió retraducir exclusivamente las dos apariciones que faltaban. PLaMo recuperó «Hikaru» en ambas. Al volver a auditar el corte, las señales de tinta duplicadas pasaron de 34 a cero y los posibles textos artísticos de 34 a 14 tras comprobar la polaridad de la tinta. Los tres globos posiblemente omitidos siguieron señalados.

En cinco páginas con colisiones, un reintento de colocación protegiendo las cajas de glifos individuales recuperó cuatro composiciones. Las colisiones bajaron de 14 a 10. Se verificó una coincidencia exacta de los píxeles en las huellas de las 50 regiones que ya se componían correctamente. Los avisos por limpieza insegura se conservaron.

En las primeras 30 páginas comparables, la versión anterior guardó 276 traducciones y el nuevo recorrido guardó 308. La composición más reciente de ese tramo colocó 217. Las traducciones restantes tienen obstáculos de OCR, limpieza o colocación. Los conteos de texto guardado y texto colocado miden fases diferentes.

En las primeras ocho páginas, se comparó cada PNG con el escaneo original de las mismas dimensiones. La versión anterior modificó 40 de 73 áreas con traducción y la nueva modificó 65 de 81. El indicador cuenta una caja cuando al menos 15 píxeles y un 1,2 % del área cambian más de 18 niveles en algún canal. Mide cambios visibles aproximados dentro de regiones con traducción.

La copia alcanzó 34 de 74 páginas antes de otra pausa automática por presión de recursos. Se exportaron esas 34 páginas a un PDF de comprobación y se verificó su apertura y su recuento. El original de la obra conservó el SHA‑256. La biblioteca de la versión inicial se comprobó por separado.

Tras reanudar, el corte de 40 páginas comparables reunió 408 traducciones guardadas frente a 364 en el intento inicial. Se compusieron 255 regiones en la copia nueva. Hubo 23 apariciones de «Hikaru» asociadas a `光`, cero resultados con «luz» en ese conjunto y cero «señor Kuroda». El intento inicial tenía 12 resultados con «luz» y 11 con «señor Kuroda» en el mismo tramo. La composición visual sigue siendo la principal brecha.

El recorrido completo procesó las mismas 74 páginas seleccionadas en el intento anterior. El PDF fuente contiene 76 páginas y la selección empezaba en la tercera. La prueba completó la ejecución sin errores, con 2 páginas completadas y 72 en revisión. Guardó 812 traducciones activas de 861 regiones y compuso 423. Se exportaron las 74 páginas incluyendo las de revisión y se verificaron con PDFium. El SHA‑256 de la copia fuente coincidió con el del original. El trabajador registró 68 min 9 s acumulados en sus distintas ejecuciones, excluidas las pausas. La última reanudación usó PLaMo 2B con 18 capas en Vulkan.

En el primer recorrido completo, 27 de las 29 traducciones con `光` usaron «Hikaru». Las otras dos usaron «Hikari» en un sujeto sin partícula y un vocativo sin puntuación. El recuento de «luz» en esas regiones y de «señor Kuroda» asociado a `黒田` fue cero. Otro recorte descubrió que `に負ける` había dejado «perdiste a Hikaru», con el sentido de perder a una persona. El control de oponentes explícitos obtuvo «perdiste contra Hikaru» a partir del mismo borrador. Su prueba preservó las pérdidas literales y marcó la frase para revisión cuando un nombre repetido podía cumplir varias funciones.

Se retradujeron tres regiones con PLaMo 2B y los controles nuevos, conservando las otras traducciones de sus páginas.

| Página | Antes | Después |
| --- | --- | --- |
| 3 | Como perdiste a Hikaru, ya deberías rendirte. | Como perdiste contra Hikaru, ya deberías rendirte. |
| 12 | ¿Ves que está frente a la escuela Hikari? | ¿Ves a Hikaru frente a la puerta de la escuela? |
| 16 | Entonces, vamos a Hikari. | Entonces, Hikaru, vamos. |

Las reglas del sujeto elíptico y vocativo exigieron evidencia independiente de la identidad. Mika la buscó en la página y, en su defecto, en las dos páginas adyacentes. Una mención de la misma grafía como destino impide aplicar la regla. Con los reintentos, 29 de 29 traducciones con `光` conservaron «Hikaru» en esta obra. El banco sintético conserva además los casos en que `光` sí significa «luz».

Se recompusieron en memoria las 32 páginas con avisos de superposición, con y sin el nuevo reintento dentro del globo. El reintento colocó tres diálogos adicionales y redujo las superposiciones de 73 a 70. Se compararon las máscaras y áreas de texto de las 179 colocaciones anteriores y todos sus píxeles coincidieron. Las diferencias de cada página quedaron dentro de las áreas de las incorporaciones. Tras guardar las tres recomposiciones, la validación ajustada contó 426 regiones compuestas, 806 traducciones activas y 72 páginas en revisión. Se verificó también el PDF ajustado de 74 páginas.

Con el OCR de la corrida completa, el filtro de lecturas cortas sin evidencia habría detenido 75 regiones antes de la inferencia. Todas habían recibido traducción automática y ninguna se había compuesto. La regla conserva el recorte con un aviso y se limita a lecturas latinas o numéricas de baja confianza fuera de una viñeta detectada, sobre un fondo complejo y con la obra configurada en japonés. Si existe una coincidencia confirmada en el glosario o reparto, una corrección explícita o una lectura de respaldo coincidente, Mika conserva el flujo normal. El recuento mide el alcance de la regla y deja abierta la identificación visual de cada recorte. En un reintento de la página 37, seis lecturas conservaron su recorte y recibieron el aviso específico. El PNG de esa página coincidió píxel a píxel con el del recorrido previo.

En otro recorrido local se interrumpió el trabajador tras confirmar la primera página de una obra sintética de tres capítulos. Mika la recuperó como pausada, reanudó y exportó las 18 páginas. La primera imagen conservó sus bytes. El ensayo con OPUS‑MT duró 32,28 s.

## Recursos revisados

- **Estudios completos.** Los once repositorios enumerados en la propuesta respondieron en GitHub. BallonsTranslator, Manga Image Translator y Koharu sirvieron para contrastar detección, edición y composición. Lumina documenta cómo conservar contexto entre páginas y capítulos. La licencia del repositorio y la de sus pesos pueden ser distintas. [BallonsTranslator](https://github.com/dmMaze/BallonsTranslator) · [Manga Image Translator](https://github.com/zyddnys/manga-image-translator) · [Koharu](https://github.com/koharu-rs/koharu) · [Lumina](https://github.com/lumina-tl/lumina)
- **Datos y OCR.** Las fuentes de COO describen anotaciones de texto y vínculos entre fragmentos. La redistribución de imágenes Manga109 se rige por condiciones propias. Se verificó la disponibilidad pública de Comic Text Detector, Hayai Segmentation, Baberu y Hayai OCR. En la evaluación local se descargó solo la conversión INT8 de Manga OCR. [COO](https://github.com/ku21fan/COO-Comic-Onomatopoeia#license) · [Comic Text Detector](https://github.com/dmMaze/comic-text-detector) · [Hayai Segmentation](https://huggingface.co/JustANormalTinkerer/hayai-yolo26l-segmentation) · [Baberu](https://huggingface.co/genshiai-daichi/baberu-ocr) · [Hayai OCR](https://github.com/NopeNopeGuy/hayai-ocr)
- **Reconstrucción.** MI‑GAN se ejecuta en Mika por recorte y reutiliza la caché de resultados. La comparación anterior mide LaMa FP32 sobre el mismo fondo sintético y las mismas máscaras de MI‑GAN. Se comprobó la disponibilidad de Bear y su evaluación queda pendiente. [LaMa](https://github.com/advimman/lama) · [Bear](https://github.com/k-omiq/Bear) · [MI‑GAN](https://github.com/Picsart-AI-Research/MI-GAN)
- **Lengua y onomatopeyas.** Se verificaron los recursos de EDRDG, Jamdict, GiNZA y SudachiPy. El léxico de Mika reúne equivalencias propias con evidencia contextual. Los materiales públicos sobre efectos permiten contrastar categorías y ejemplos. La reutilización de un corpus exigiría comprobar sus condiciones por separado. [EDRDG](https://www.edrdg.org/) · [Jamdict](https://github.com/neocl/jamdict) · [GiNZA](https://github.com/megagonlabs/ginza) · [SudachiPy](https://pypi.org/project/SudachiPy/) · [Estudio de Inose](https://www.jstage.jst.go.jp/article/its/10/0/10_1009/_article/-char/en)

## Alcance verificado

- La lectura de furigana se comprobó con OCR horizontal y vertical. Mika la vincula cuando la caja kana es pequeña y hay una sola base kanji claramente alineada. Las agrupaciones dudosas quedan separadas.
- El control de máscaras permite ajustar el margen y ver el fondo sin rotulación. La corrección de un efecto puede ajustar estilo, rotación, curvatura o equivalencia. La unión y separación conserva las correcciones de los fragmentos.
- La suite automatizada pasó 129 pruebas fuera de pantalla. El visor cargó polígonos, máscaras y el fondo limpio. La mayor limitación observada en las páginas reales fue la composición sobre fondos complejos, con 304 avisos de limpieza en el primer recorrido completo. Queda pendiente ampliar la evaluación anotada de efectos y reconstrucción.

## Mantenimiento

Las reglas y los ejemplos de trabajo de Codex se incluyen como skills del proyecto. [Traducción japonesa](../.agents/skills/japanese-manga-translation/SKILL.md) · [Procesamiento de efectos](../.agents/skills/manga-sfx-processing/SKILL.md)

La búsqueda comunitaria encontró enfoques con alcances distintos. Revayat documenta pruebas por píxel y rotulación persa, con clientes alojados opcionales. Manga Text Removal combina Comic Text Detector y LaMa en dos entornos de Python. TranslateImage requiere una clave de un servicio externo. Las dos skills de Mika se diseñaron para el flujo local en Windows, con sus propios bancos y sin un servicio remoto. [Revayat](https://github.com/KiaroSama/Revayat-Comic-Skill) · [Manga Text Removal](https://github.com/Arybil/manga-text-removal/blob/main/SKILL.md) · [TranslateImage](https://github.com/translateimage/translate-image-skills#setup)

[Uso](USO.md) · [Efectos sonoros](EFECTOS_SONOROS.md) · [Versiones](VERSIONES.md)
