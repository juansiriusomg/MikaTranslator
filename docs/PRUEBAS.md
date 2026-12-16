# Pruebas y resultados

## Repetir las pruebas editoriales en Windows

Los resultados y sus límites están en [Evaluación editorial](EDITORIAL.md). Para reproducirlos, abre una sesión nueva de PowerShell en la raíz de *mika-editorial-final* con la [instalación completa](INSTALACION.md). Los bancos usan escenas y dibujos sintéticos. El PDF japonés requiere MS Gothic, Meiryo o Yu Gothic Medium en Windows. La prueba de visión usa Arial Bold.

Ejecuta un solo banco a la vez. Los bloques comparten la variable `$salida`. Elige una nueva carpeta para cada serie y guarda el estado de Git junto a los informes. La variable `MIKA_DATA_DIR` aísla la biblioteca y Qt funciona fuera de pantalla. Al terminar, cierra esa sesión de PowerShell para que el próximo arranque use tu configuración habitual.

```powershell
$python = (Resolve-Path -LiteralPath '.\.venv\Scripts\python.exe').Path
$salida = Join-Path (Get-Location).Path ('.data\ensayo-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $salida -ErrorAction Stop | Out-Null
$env:MIKA_DATA_DIR = Join-Path $salida 'biblioteca'
$env:QT_QPA_PLATFORM = 'offscreen'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
git rev-parse HEAD | Set-Content -Encoding utf8 "$salida\revision.txt"
git status --short | Add-Content -Encoding utf8 "$salida\revision.txt"
.\DIAGNOSTICO.bat -VerifyModel -InstallEditorial
if ($LASTEXITCODE -ne 0) { throw 'Revisa la instalación editorial antes de medir.' }
& $python -X utf8 -m unittest discover -s tests -v > "$salida\pruebas.txt" 2>&1
$codigo = $LASTEXITCODE
Get-Content -LiteralPath "$salida\pruebas.txt" -Tail 15
if ($codigo -ne 0) { throw 'Consulta el registro completo en pruebas.txt.' }
```

La batería automática cubre la instalación, la interfaz, la persistencia y las rutas de recuperación. Algunas pruebas simulan respuestas de los modelos para provocar errores concretos. Los bancos siguientes ejecutan inferencias reales cuando se indica.

### Dirección narrativa, edición y visión

```powershell
& $python -X utf8 -m tests.quality_scene_model "$salida\anterior.json" --legacy
& $python -X utf8 -m tests.quality_scene_model "$salida\texto-2b.json" --size 2B
& $python -X utf8 -m tests.quality_scene_model "$salida\texto-4b.json" --size 4B
& $python -X utf8 -m tests.quality_scene_model "$salida\vision-2b.json" --size 2B --vision
& $python -X utf8 -m tests.quality_scene_model "$salida\vision-4b.json" --size 4B --vision
& $python -X utf8 -m tests.quality_narrative "$salida\escenas" --director 2B --editor 4B
& $python -X utf8 -m tests.quality_references "$salida\referencias" --editor auto
```

El [control inicial](../tests/quality_scene_model.py) presenta cinco borradores. En `--legacy` se puntúa si el revisor anterior cambió o conservó cada uno. El control de texto de Qwen puntúa la categoría del error. Son tareas distintas. La prueba visual intercambia el color de dos camisetas y exige identificar el número y el saludo del globo que corresponde a la persona de rojo. Comprueba los dos valores de `examples[].pass` y las llamadas con `image` y `valid` activos. El instalador completo incluye un proyector por modelo.

El [banco narrativo](../tests/quality_narrative.py) compara 17 intervenciones en cuatro conversaciones japonesas. Guarda por separado los cinco controles bilingües en `controles.json`.

| Variante | Entrada y etapa evaluada | Archivos cuyos segundos se suman para el coste de la variante |
| --- | --- | --- |
| A | PLaMo sin turnos vecinos | `A.json` |
| B | PLaMo con contexto local y traducciones previas admitidas | `B.json` |
| C | Análisis de escena y PLaMo con pistas y originales vecinos | `director.json` y `C.json` |
| D | Revisión bilingüe de B | `B.json` y `D.json` |
| E | Revisión bilingüe de C | `director.json`, `C.json` y `E.json` |

`summary.json` cuenta coincidencias léxicas. `sentido.json` aplica nueve controles sobre referencias, concordancia, intención y continuidad. Son reglas de prueba que pueden rechazar paráfrasis válidas o aceptar errores. Contrasta cada turno con los anteriores y examina los cambios en `semantic_review`. El banco aísla el lenguaje y excluye OCR, composición y exportación.

Para reanudar una medición interrumpida repite el comando sin cambiar código, modelos ni parámetros. El banco reutiliza etapas guardadas si coincide la huella que comprueba. `--score-only` recalcula únicamente `sentido.json` cuando ya existen A–E. Para comparar solo al director alternativo utiliza otra carpeta con `--director 4B --director-only`.

El [control de referencias](../tests/quality_references.py) parte de once borradores preparados. En dos conversaciones se ha cambiado la persona gramatical de cuatro respuestas. Otras dos prueban el destinatario explícito y un topónimo común con lectura en kana. El informe de dirección y `proposals.json` permiten comprobar qué filas recibieron una hipótesis alternativa. Examina también el voto, la cita y `verified` de cada decisión. Una propuesta por sí sola no demuestra que la corrección se haya aplicado. El control omite el OCR y la primera traducción para aislar al director, la generación de alternativas con PLaMo y la revisión.

Para comprobar si el revisor prefiere la primera opción por su posición, repite solo la comparación de las propuestas de PLaMo ya guardadas. El modo de repetición exige la misma conversación de prueba y solo evalúa las líneas que habían recibido una hipótesis explícita. Compara el contenido elegido en ambos ensayos. La misma frase cambia de letra al invertir el orden. En el flujo normal, una corrección basada en un referente explícito requiere que `comparison` y `reverse_comparison` elijan el mismo texto y citen el original. Una discrepancia queda registrada como `order_disagreement`.

```powershell
& $python -X utf8 -m tests.quality_references "$salida\voto" --editor 4B --replay "$salida\referencias"
& $python -X utf8 -m tests.quality_references "$salida\inverso" --editor 4B --replay "$salida\referencias" --reverse
```

### Rotulación y supervisión

```powershell
git archive --format=zip --output="$salida\base.zip" bdadc08 app assets/fonts
Expand-Archive -LiteralPath "$salida\base.zip" -DestinationPath "$salida\base"
& $python -X utf8 -m tests.quality_balloon_layout "$salida\antes" --engine-root "$salida\base"
& $python -X utf8 -m tests.quality_balloon_layout "$salida\despues" --against "$salida\antes"
& $python -X utf8 -m tests.quality_supervision --ocr --artifacts "$salida\supervision"
```

`despues\comparison.json` compara los mismos dibujos, máscaras y textos. Lee la cobertura junto al tamaño mínimo y mediano, integridad, desbordamientos, colisiones, símbolos y píxeles protegidos. Las láminas permiten examinar el centrado y los cortes de palabras. En `supervision\metrics.json` distingue defectos clasificados, acción elegida, mejora medida, casos omitidos y falsos positivos en controles sanos. `--ocr` añade dos controles locales con RapidOCR. Consulta [Composición y máscaras](COMPOSICION_EDITORIAL.md), [Estilos y OCR artístico](ESTILO_EDITORIAL.md) y [Supervisión visual](SUPERVISION_VISUAL.md) para las pruebas opcionales y los criterios.

### Recorrido de principio a fin

El [recorrido editorial](../tests/quality_editorial_workflow.py) genera *La última salida*, con seis diálogos y un cartel en tres páginas. Para comparar con producción, sustituye la ruta de ejemplo por una copia independiente de `bdadc08` con sus propios motores en `.runtime` y pesos en `models`. El archivo ZIP del ensayo de rotulación solo contiene código y fuentes. Si preparas una copia limpia de esa revisión, las opciones de su instalador son `.\INSTALAR.bat -InstallJapaneseTranslator -InstallComicTextDetector -InstallLama`. Ejecuta las mediciones desde la rama editorial.

```powershell
$referencia = 'C:\Ruta\mika-production\Mika Translator'
git -C $referencia rev-parse HEAD
git -C $referencia status --short
& $python -X utf8 -m tests.quality_editorial_workflow "$salida\referencia" --checkout $referencia --backend auto
if ($LASTEXITCODE -ne 0) { throw 'La referencia quedó incompleta.' }
& $python -X utf8 -m tests.quality_editorial_workflow "$salida\editorial" --against "$salida\referencia" --backend auto
if ($LASTEXITCODE -ne 0) { throw 'La comparación quedó incompleta.' }
$informe = Get-Content -LiteralPath "$salida\editorial\informe.json" -Raw -Encoding utf8 | ConvertFrom-Json
$informe.summary | ConvertTo-Json -Depth 4
$informe.paused, $informe.resumed | Format-Table
```

Para medir únicamente la nueva rama, ejecuta el segundo comando de Python sin `--against` ni su ruta. Para generar solo la entrada usa `--prepare-only` en otro directorio. Cada ejecución exige un destino inexistente bajo `.data`, utiliza su propia carpeta `library` y registra la revisión y la huella del código. Los modos admitidos son `auto`, `cpu` y `vulkan`. Mantén el mismo modo y comprueba el motor efectivo en los registros.

El banco exige al menos 4800 MiB de RAM disponible al iniciar y reanudar el trabajador. Limita a 720 segundos cada una de esas dos ejecuciones y se detiene ante presión sostenida de memoria. Conserva los registros parciales si se interrumpe. Una medición completa contiene `informe.json` y las dos exportaciones. `--against` comprueba las huellas del PDF y de las anotaciones antes de generar `comparacion.json` y las tres láminas PNG.

- **Integridad.** Comprueba `input_identical`, `first_image_preserved`, las tres páginas de cada salida y `exports.cbz.exact_pages`. El trabajador se pausa después de publicar la primera página y continúa tras reabrir SQLite.
- **Cobertura.** Cada anotación se empareja una sola vez con una detección con IoU de al menos 0,50. `cer` mide errores sobre caracteres alfanuméricos normalizados. Distingue texto generado, compuesto, verificado por el editor y conservado. Los recuperados ya cuentan entre los colocados. Examina `extra_regions`, `outside_pixels` y las advertencias aunque todos los objetivos estén cubiertos.
- **Fidelidad.** Contrasta `results[].matches` con `goal` y `example_es` de las anotaciones. Revisa los cambios entre borrador y resultado, los dictámenes y los recortes. Una aprobación automática puede equivocarse.
- **Recursos.** `paused` y `resumed` registran segundos, pico RSS muestreado del banco y sus hijos y memoria disponible del equipo antes, durante y después. La VRAM puede aparecer sin datos. `total_seconds` incluye preparar la entrada y exportar. No sumes los picos de memoria entre etapas.

### Comparación adicional de composición y fondos

Con las dos instalaciones anteriores preparadas, también puedes aislar la limpieza y la colocación con [veinte imágenes anotadas](../tests/composition_fixtures.py). Los ensayos reciben las regiones y las traducciones preparadas. Una ejecución por caso mide integridad y produce ejemplos. Para estimar tiempos con más precisión conviene repetir la medición.

```powershell
foreach ($serie in @('primary', 'holdout')) {
    & $python -X utf8 -m tests.quality_composition synthetic --engine-root $referencia --suite $serie --automatic-repair --repetitions 1 --examples "$salida\antes-$serie" --output "$salida\antes-$serie.json"
    & $python -X utf8 -m tests.quality_composition synthetic --suite $serie --automatic-repair --repetitions 1 --examples "$salida\despues-$serie" --output "$salida\despues-$serie.json"
}
```

Comprueba que cada pareja de resultados tenga idéntico `fixture_sha256`. Contrasta `composed_regions` con `expected_regions`. Examina los píxeles modificados fuera del área autorizada y en líneas protegidas, además del error sobre la tinta antes de rotular. La mera colocación de un texto no demuestra una reconstrucción limpia.

### Repetir el control de recuperación sobre las páginas publicadas

Con la comparación terminada, ejecuta el [ensayo de recuperación](../tests/quality_editorial_recovery.py) para validar la rotulación y la supervisión en el mismo proceso durante 24 ciclos.

```powershell
& $python -X utf8 -m tests.quality_editorial_recovery "$salida\editorial" "$salida\recuperacion" --cycles 24
if ($LASTEXITCODE -ne 0) { throw 'Consulta las diferencias en recovery.json.' }
```

El ensayo abre SQLite en modo de solo lectura y vuelve a componer las tres páginas con las traducciones guardadas. Lee el escaneo incluido en el PDF para mantener la compresión de la prueba. Recorta un tercio de la primera frase en una copia, altera 144 píxeles externos en la segunda página y deja la tercera intacta. Compara el resultado con las páginas publicadas y guarda las imágenes del primer ciclo. Mide el RSS del proceso al terminar cada página. Son 72 composiciones de tres originales, sin volver a ejecutar la traducción ni la revisión lingüística.

## Pruebas históricas de las versiones anteriores

Las cifras siguientes corresponden a las revisiones y configuraciones indicadas en cada apartado. Algunos comandos requieren motores opcionales y muestras locales de esas versiones.

```powershell
.\DIAGNOSTICO.bat -VerifyModel
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -X utf8 -m tests.benchmark --backend marian --reserve-mib 2200
.\.venv\Scripts\python.exe -X utf8 -m tests.benchmark --backend cpu --reserve-mib 3650
.\.venv\Scripts\python.exe -X utf8 -m tests.benchmark --backend vulkan --reserve-mib 3650
.\.venv\Scripts\python.exe -X utf8 -m tests.native_controls inference --backend vulkan
.\.venv\Scripts\python.exe -X utf8 -m tests.native_controls rendering
.\.venv\Scripts\python.exe -X utf8 -m tests.long_recovery --pages 18
.\.venv\Scripts\python.exe -X utf8 -m tests.secondary_languages --reserve-mib 3400 --context-tokens 1024
```

Ejecuta una medición de traducción a la vez. `--reserve-mib` configura la reserva del banco de pruebas. La reserva efectiva también depende del tamaño del GGUF. El banco interrumpe bajo presión de RAM y registra datos antes y después de la ejecución. El procesamiento normal usa las reservas del perfil o tus ajustes.

El 9 de diciembre pasaron 38 pruebas automatizadas. También se verificó el arranque `INICIAR.bat` en una instancia Qt fuera de pantalla y la creación de la base en una carpeta aislada. Se inspeccionó la comparación de páginas a 1180 × 830 y se comprobó la interacción del deslizador y de la vista doble.

## Composición automática de producción

### Recorrido guardado de 74 páginas

El diagnóstico de solo lectura de la revisión `ca3d137` contó 861 regiones, 823 con OCR, 806 traducciones activas y 426 composiciones (52,85 % de las traducciones activas). Las 380 traducciones que quedaron fuera de la imagen se repartieron en 298 rechazos de limpieza, 70 colisiones, 9 problemas de tamaño legible y 3 casos de fuente sin cobertura. La auditoría señaló 90 posibles omisiones de texto artístico y 21 de globos. Son candidatos geométricos sujetos a comprobación. El informe incluye la causa registrada para cada región y lee solo los metadatos de SQLite.

### Comparación sobre imágenes sintéticas anotadas

| Banco | `v0.1.0` | `ca3d137` | Producción |
| --- | ---: | ---: | ---: |
| Principal | 8/13 | 8/13 | 13/13 |
| Reserva | — | 3/7 | 7/7 en el primer recorrido |

Los cocientes cuentan traducciones colocadas con el mismo texto y la misma geometría de partida. Se comprobó el SHA‑256 de cada dibujo y sus anotaciones entre revisiones. El banco principal incluye globos blancos, negros, grises y de color, texto fragmentado y contorneado, y fondos de trama y degradado. En producción conservó todos los píxeles de las líneas protegidas y del dibujo fuera de las áreas autorizadas. Los dos efectos contorneados se limpiaron con un error absoluto medio de 0,00 sobre la tinta anotada.

La reserva usó otros textos, ángulos, grosores y fondos. En el primer recorrido detectó dos defectos pese a la colocación. El contorno original del letrero sobre un degradado de color seguía visible y el error sobre la tinta subió de 104,94 a 108,92. En otra imagen, la rotulación cubrió 14 píxeles de una línea protegida. Un reintento específico sobre esos dos dibujos bajó el error del letrero a 0,24 y dejó intactos todos los píxeles de la línea. La prueba compara el fondo limpio conocido con la reconstrucción previa a la rotulación.

```powershell
$anterior = 'C:\Ruta\actualizacion-integral\Mika Translator'
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_composition audit "$anterior\.data\validacion-jp\studio.db"
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_composition synthetic --engine-root $anterior
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_composition synthetic --automatic-repair
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_composition synthetic --suite holdout --automatic-repair
```

Para repetir solo los dos casos reparados, añade `--case holdout_colour_sign --case holdout_close_line` al último comando. Para comparar `v0.1.0`, indica una copia de esa revisión en `--engine-root`. `--output` guarda el JSON completo y `--examples` genera comparaciones PNG en un directorio de datos local. Usa destinos nuevos para cada medición. La reconstrucción neuronal utiliza los modelos locales disponibles. [Instalación de modelos](INSTALACION.md)

En la comparación de tipografía, el globo de 88 × 240 px pasó de quedar vacío a admitir letra de 18 px. En el de 145 × 270 px, un diálogo largo pasó de 17 a 23 px. En el control amplio se mantuvieron los 46 px y las palabras completas. El ajuste permite guiones en límites silábicos. La comparación local se encuentra en `.data/benchmarks/rotulacion/comparacion.png`.

### Recorrido integral de producción

El PDF sintético de 20 páginas se procesó con el perfil automático y sus regiones anotadas. Mika detectó 20 de 20 a IoU ≥ 0,50 y compuso 19. De las 19, 15 usaron algún mecanismo de recuperación. El error de caracteres fue 0 % en el recuento normalizado, que excluye espacios y puntuación. La página restante conservó `ザワザワ`. El OCR recuperó sus cuatro caracteres, pero la escena sintética no establecía si describían un murmullo o inquietud. Otros tres avisos se debieron a palabras latinas aisladas que conservaron un idioma de origen incierto. Sus traducciones se compusieron. El resultado fue de 16 páginas completadas y 4 con avisos.

Se comprobó la primera página antes de terminar la obra. Tras pausar y reanudar, conservó su PNG byte a byte. El SHA‑256 del PDF de entrada permaneció idéntico. PDFium abrió las 20 páginas del PDF exportado y el CBZ pasó el control de sus entradas. PLaMo 2B tradujo el japonés y Hy‑MT3 el inglés. Los modelos de reconstrucción se usaron en recortes. El banco comprobó las conexiones locales a lo largo de ambas ejecuciones.

| Etapa | Tiempo | RAM disponible inicial / mínima / final | VRAM libre inicial / mínima / final | Pico RSS muestreado |
| --- | ---: | ---: | ---: | ---: |
| Primera página y pausa | 8,94 s | 6.038 / 4.251 / 6.162 MiB | 2.843 / 1.421 / 2.845 MiB | 1.983 MiB |
| Reanudación y resto de la obra | 97,56 s | 6.163 / 3.864 / 6.136 MiB | 2.845 / 1.419 / 2.886 MiB | 2.451 MiB |

La ejecución midió 106,50 s entre las dos etapas. Las medidas de RAM corresponden a memoria disponible en Windows y el RSS incluye los procesos propios del banco. La mayor caída de VRAM libre al comparar el inicio de cada etapa con su mínimo fue de 1.426 MiB. Es una medida del equipo completo y puede incluir otras aplicaciones. Las métricas describen estas 20 páginas.

En una prueba separada de 36 páginas sintéticas en seis capítulos se interrumpió el proceso después de publicar la primera página. Al abrir de nuevo, la cola quedó en pausa, la página conservó exactamente sus bytes y el trabajador completó el PDF de 36 páginas tras reanudar. El recorrido tomó 54,42 s, de los que 47,70 s correspondieron a la reanudación. Sigue pendiente una prueba de varias horas.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_workflow '.data/validacion-nueva' --suite all
.\.venv\Scripts\python.exe -X utf8 -m tests.long_recovery --pages 36
```

La suite completa del código `26f724e` pasó 211 pruebas automatizadas en 102,403 s. El recorrido de 20 páginas se realizó antes del último ajuste de relectura y tratamiento plural del inglés. La última ejecución sobre el cómic publicado ya incluyó esos cambios.

En una reconstrucción nativa de LaMa, un recorte de 850 × 236 px obligó a cruzar el límite de un mosaico de 512 px. Sobre la tinta anotada, el error absoluto medio bajó de 140,65 a 11,48 y ningún píxel exterior a la máscara cambió. La operación tomó 23,09 s y registró 536 MiB de RSS máximo. El banco compara con un fondo limpio conocido. Ejecuta `python -m tests.quality_reconstruction --wide` para repetir esa prueba.

La rama de producción también arrancó mediante `INICIAR.bat` en una sesión Qt fuera de pantalla. `REPARAR.bat` reinstaló las dependencias fijadas y `DIAGNOSTICO.bat -VerifyModel` confirmó PLaMo, Comic Text Detector, MI‑GAN y LaMa. El SHA‑256 de la biblioteca aislada de validación coincidió antes y después de la reparación.

### Contraste con un cómic publicado

Se analizaron las páginas físicas 3 a 6 de *Central Tendency*, de [Comixplain](https://www.comixplain.cc/), con la edición española como referencia humana. © 2025 Comixplain Team, University of Applied Sciences St. Pölten. Ilustraciones de Magdalena y Alena Boucher. Traducción española de referencia de Yhonatan Jesus Iquiapaza. Las comparaciones muestran recortes de la edición inglesa con traducción y rotulación automáticas de Mika bajo [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). [Ediciones originales](https://github.com/fhstp/comixplain/tree/09a8ac7e4aa0feb833753333a622bb9814d4dd6b/Comixplain_Editions/Central%20Tendency)

Se repitió el recorrido desde el PDF con el mismo manifiesto, una biblioteca nueva por ejecución y Hy‑MT3 en Vulkan. La primera columna de resultados corresponde a la primera prueba de este cómic durante el desarrollo de producción. La muestra tiene ocho zonas anotadas elegidas para detectar errores concretos y se usó para ajustar el programa. Los resultados no estiman la cobertura de un manga nuevo.

| Medición | Primera pasada | Última pasada |
| --- | ---: | ---: |
| Detecciones con intersección sobre unión (IoU) de al menos 0,50 | 5/8 | 7/8 |
| Lecturas alfanuméricas exactas de la región más próxima | 5/8 | 7/8 |
| Traducciones colocadas con IoU de al menos 0,50 | 3/8 | 6/8 |
| Zonas de control gráfico idénticas al original | 0/10 | 10/10 |
| Páginas con advertencias | 4/4 | 4/4 |
| Tiempo del trabajador | 363,94 s | 112,66 s |

La inspección del PDF confirmó siete textos de referencia visibles en español. El suspiro quedó legible con una caja que solo alcanzó 0,336 de IoU. El rótulo manuscrito del peso permaneció en inglés. Se corrigió «modo» por «moda» en la definición estadística, se recuperó un globo breve tras dos lecturas coincidentes y se pudo rotular un párrafo que tenía una línea resaltada. En esta última intervención el gris se sustituye por el blanco del papel. Los diez recortes de control cubren logotipos, rostros, cifras y trazos que la primera pasada alteraba. En los PNG finales, las diferencias con el original quedaron dentro de las cajas registradas de máscaras y texto. La comprobación no certifica cada píxel dentro de esas cajas.

En toda la muestra, el estudio contó **208 detecciones, 70 traducciones activas, 57 compuestas y 42 recuperadas**. Las recuperadas forman parte de las 57. De las 13 traducciones pendientes de colocar, 7 quedaron sin máscara segura, 5 chocaban con otras regiones y 1 necesitaba otra fuente. Se protegieron 118 regiones de medidas, fórmulas o cifras. Las copias automáticas iguales al original tampoco aumentan el contador de traducciones. Estos datos no son comparables directamente con el recuento histórico de 74 páginas.

En la última prueba la RAM disponible pasó de 6.194 a un mínimo de 4.251 MiB y terminó en 6.252 MiB. El pico de RSS muestreado fue de 1.979 MiB. La VRAM libre pasó de 2.839 a un mínimo de 1.462 MiB y terminó en 2.890 MiB. Los tiempos varían con la actividad del equipo. El SHA‑256 de entrada se mantuvo, las cuatro páginas se exportaron a PDF y CBZ y ninguna terminó con error.

Persisten omisiones en encabezados de tablas, rótulos manuscritos y texto entremezclado con dibujos. La revisión del tratamiento plural corrigió «vosotros» por «ustedes» en una intervención, pero el giro «usen ustedes mismos» quedó poco natural. En otro diálogo el modelo escribió «datos» en lugar de «manzanas». Los controles de composición miden presencia y posición. La fidelidad lingüística requiere una evaluación separada.

La muestra local está en `.data/validacion-licenciada/`. Contiene `ATRIBUCION.md`, los dos PDF, el manifiesto con las huellas y los informes de cada prueba. Los recortes se encuentran en `inspeccion/pasada-07/comparacion.png` y las mediciones por zona en `prueba-mika-07/control-pixeles.json`. Estos archivos se mantienen fuera de Git. Con la muestra disponible puede repetirse el recorrido usando una carpeta de salida nueva.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tests.quality_workflow '.data/validacion-licenciada/otra-prueba' --manifest '.data/validacion-licenciada/muestra.json'
```

## Medición en Windows con el equipo en uso

El PDF de prueba tiene dos páginas escaneadas sintéticas. Contiene un globo inglés de dos oraciones, un diálogo japonés horizontal y otro japonés vertical. Cada medición exitosa incluyó detección, OCR, traducción real, composición y reproducción del PDF exportado. Se comprobó que el archivo original conservó sus bytes. Los tiempos incluyen el arranque y el OCR. Son mediciones de una muestra corta realizada con cargas del equipo que variaron entre ejecuciones.

| Motor | Tiempo para dos páginas | Pico RSS total de la prueba | RAM disponible antes / mínima / después | VRAM libre antes / mínima / después |
|---|---:|---:|---:|---:|
| OPUS-MT INT8 CPU | 10,25 s | 368 MiB | 4159 / 3673 / 4106 MiB | 2225 / 2228 / 2249 MiB |
| Hy-MT3 1.8B Q4_K_M CPU | 29,66 s | 2145 MiB | 4021 / 2045 / 4445 MiB | 2284 / 2271 / 2271 MiB |
| Hy-MT3 1.8B Q4_K_M Vulkan, GTX 1650 | 36,47 s | 1977 MiB | 4573 / 2696 / 4536 MiB | 2269 / 897 / 2273 MiB |
| Hy-MT3 CPU, escaneo nativo y auditoría de red | 25,53 s | 2231 MiB | 5128 / 2974 / 5198 MiB | 2262 / 2261 / 2280 MiB |

El RSS incluye el programa de medición, con 73 MiB de base. Los valores de RAM y VRAM libre son del sistema, por eso pueden variar por actividad ajena a la prueba. Los modos CPU no cargaron un modelo en GPU. En Vulkan, la primera página tardó 23,76 s y la segunda 11,52 s. En CPU, tardaron 15,53 s y 12,47 s. Estas dos páginas no bastan para estimar qué motor termina antes una obra larga. Las primeras pruebas de Vulkan, con menos RAM disponible, se interrumpieron y liberaron la VRAM.

### Traducción y coherencia

La primera prueba de OPUS‑MT omitió la segunda oración de `We found the key. Keep it safe.`. Se corrigió dividiendo oraciones completas y verificando que el motor entregue todas las partes. Tras la corrección, OPUS‑MT produjo «Encontramos la llave. Mantenlo a salvo.». La omisión se resolvió y quedó un error de concordancia. En CPU y Vulkan, Hy‑MT3 produjo «Encontramos la llave. Guárdala bien.» y tradujo `大事にしてね` como «Guárdala bien.» al disponer del contexto previo sobre la llave. OPUS‑MT tradujo ese último diálogo como «Cuídate.» al procesarlo por separado.

El revisor opcional Qwen3.5 2B arrancó en 2,56 s y respondió tres veces en 10,38–18,86 s por región. Alcanzó aproximadamente 1952 MiB de RSS. La estructura se validó en las tres respuestas. Aceptó una traducción ya correcta, pasó por alto una omisión y dio evidencia contradictoria en un caso de género. Su integración es experimental y no borra las advertencias cuando el modelo propone conservar una traducción.

### Reconstrucción sobre ilustraciones

MI-GAN ejecutó un recorte de 512 × 512 píxeles en CPU. En una imagen sintética con textura, la operación conservó todos los píxeles fuera de la máscara de 2652 píxeles antes de colocar el texto nuevo. Dentro de esa máscara, el error absoluto medio frente al fondo limpio bajó de 108,45 a 25,83. La operación completa tomó 3,22 s y alcanzó 359 MiB de RSS. Otra prueba verificó que una máscara ambigua deja la ilustración intacta. La comprobación manual sigue siendo parte de este modo.

El OCR recuperó las frases exactas y etiquetó los ocho idiomas secundarios en una página mixta, además de reconocer cada uno en selección manual. En la prueba de traducción separada, Hy‑MT3 produjo español y conservó el nombre y la cantidad en los ocho casos. Seis pasaron todos los indicadores de la prueba. Coreano redujo «cerrar con llave» a «cerrar». Chino tradicional añadió «autobús» a una referencia que solo decía «boletos» y suavizó una instrucción. La ejecución de los ocho diálogos duró 44,44 s, con 4,42–5,91 s por diálogo y un pico de 1852 MiB de RSS para el servidor. Estas muestras cubren un diálogo por idioma, con resultados de calidad variable. Los destinos distintos de español se ofrecen como experimentales.

### Pausa y red

La prueba pidió pausa durante una petición de inferencia real en Vulkan. Mika confirmó el diálogo, cerró el servidor de inferencia y guardó la página en fase `translated`. Tras cerrar quedaron 2269 MiB de VRAM libre, frente a los 2277 MiB iniciales. Tras reanudar, Mika compuso la página en 1,22 s y reutilizó la misma traducción, sin lanzar otra inferencia. En otra prueba, la pausa se solicitó dentro del recorrido real de enmascarado. La página confirmó su PNG y retomó el estado terminado tras reabrir el trabajo.

Una ejecución completa de OPUS‑MT duró 7,70 s con conexiones externas bloqueadas en Python. Se tomaron ocho muestras de las conexiones de sus procesos. Una ejecución de Hy‑MT3 CPU con el mismo método registró 27 muestras. En ambas se observaron únicamente conexiones locales o ausencia de conexiones. La conexión de las demás aplicaciones de Windows siguió disponible.

En una prueba adicional se interrumpió bruscamente el trabajador tras publicar la primera página de una obra sintética de 18 páginas y tres capítulos. Tras reabrir SQLite, la obra quedó en pausa y se reanudó. Conservó la ruta y el SHA‑256 del primer PNG y exportó un PDF de 18 páginas. El recorrido completo tomó 34,09 s con OPUS‑MT.

## Cobertura del proyecto

| Área | Evidencia disponible | Alcance pendiente |
|---|---|---|
| Importar PDF, imágenes, carpetas, ZIP y CBZ | PDF de una página y de varias, archivos de imagen, orden natural, ZIP/CBZ y archivos dañados en `test_imaging.py`. Prueba con la ventana Qt y el selector interno en `test_studio.py`. | Compatibilidad CBR y prueba con una obra larga aportada por el usuario. |
| Reconocer inglés, japonés e idiomas secundarios | Comparación con textos exactos, incluidos japonés vertical y horizontal y los ocho idiomas adicionales en modo manual y mixto. | Tipografía estilizada, furigana, onomatopeyas y variaciones de los ocho idiomas en obras reales. |
| Traducción local y contexto | Dos recorridos completos con Hy‑MT3 y uno con OPUS‑MT. Caso de referencia entre páginas. Pruebas de glosario y de preservación de oraciones. | Evaluación comparativa con diálogos más extensos, género, voz, terminología y pronombres difíciles. |
| Edición gráfica | Globos y cuadros, máscara localizada, dimensiones, texto omitido, texto largo y fondo dudoso. MI-GAN en textura sintética y conservación exacta fuera de máscara. | Reconstrucción y maquetación de calidad editorial en variedad de obras. |
| Avance y revisión en la interfaz | Qt fuera de pantalla, importación, página original y traducida, navegación y exportación de resultados confirmados. | Evaluación visual prolongada y pruebas de interacción en varios tamaños de pantalla. |
| Pausa, cierre e interrupción | Pausa de OCR, inferencia real Vulkan y enmascarado, liberación del servidor y reanudación desde sus puntos de control. Cierre normal y abrupto de árboles sintéticos de Windows. | Interrupciones y recuperación con colas reales de varias horas. |
| Protección de datos | Original íntegro tras exportar. Rechazo de destino igual a un original o a la base de datos. Detección de cambios en la fuente. Combinación de correcciones con puntos de control recientes. Reanudación tras interrupción de 18 páginas. | Prueba prolongada de recuperación y respaldo de varios proyectos simultáneos. |
| Local y sin API de pago | Pesos verificados e instalados localmente. OCR probado con conexiones de Python bloqueadas. El banco de traducción restringe las conexiones de Python a loopback y observa las conexiones de procesos propios. | Prueba con una desconexión física o del sistema, que afectaría a las demás aplicaciones del equipo. |
| Arranque, diagnóstico y reparación | `INICIAR.bat` abrió Qt fuera de pantalla con base de datos aislada. `INSTALAR.bat` y diagnóstico pasaron. La reparación se probó con datos de proyecto sintéticos preservados. | Pruebas de instalación limpia en más equipos Windows. |

Consulta [Arquitectura](ARQUITECTURA.md) para el alcance de cada fase y [Avance](../PROGRESO.md) para el trabajo pendiente.

## Corrección de una pausa y del ajuste en un globo vertical

La consulta de solo lectura mostró seis regiones traducidas con OPUS-MT en la primera página, pese al perfil de máxima calidad, y una pausa posterior al solicitar GGUF. La segunda página empezaba con un recorte de dos caracteres, idioma sin determinar y confianza de 47,35 %. La corrección conserva ese recorte para revisión y mantiene el motor ya cargado al procesar los demás diálogos.

En una copia local, Hy-MT3 CPU retradujo las seis regiones de la primera página y el diálogo de comprobación en la segunda. El ensayo tardó 40,11 s, usó una sola instancia del motor y siguió trabajando con 4299 MiB libres tras la carga. Se comprobó que ni el PDF ni el PNG previo cambiaran. El contexto ya no reutiliza como evidencia una traducción ligera o marcada para revisión.

Tras estas correcciones pasaron 55 pruebas automatizadas, incluidas la reutilización del motor, el OCR dudoso, la recomposición de una página pausada, el tratamiento de nombres ambiguos y la limpieza de halos en un globo blanco.

La rotulación anterior se limitaba a un rectángulo OCR de 202 × 532 píxeles. La nueva detectó el cuerpo del globo y usó Comic Neue Bold. Con el mismo texto, el tamaño nominal subió de 41 a 60 píxeles. El ensayo comparó los píxeles fuera del globo y verificó que permanecieran iguales. Los archivos de comparación se guardan localmente en datos privados y quedan fuera de la documentación del repositorio.

## Reinicio de una obra, cobertura y coherencia de personajes

La ejecución guardada procesó 74 páginas en 10 min 17 s. Registró 699 traducciones de Hy‑MT3, dejó 70 páginas para revisión y cuatro como completadas. El análisis de solo lectura detectó 14 apariciones de «luz» en traducciones con `光` en el OCR y 11 apariciones de «señor Kuroda». La primera página tenía un solo recorte guardado. Con esa detección, el nuevo control de cobertura avisó de cuatro posibles globos omitidos. La comprobación de un resultado con pocos recortes tiene alcance geométrico y puede pasar por alto otros tipos de globo.

Se reinició una copia local de las páginas 1, 3 y 5 con la ficha de Kuroda confirmada. La prueba tomó 268,48 s en CPU, volvió a detectar seis regiones en la página 1 y once en cada una de las otras dos, y produjo 28 traducciones. La primera página recuperó «Ve a declararte a Kuroda ahora mismo.». La quinta produjo «Kuroda está ahí, ¿verdad?» y «No le hables a Kuroda…». Las tres páginas conservaron advertencias que requieren comprobación, incluidas las de OCR, composición o fidelidad. Se verificó el SHA‑256 del original antes y después.

En el diálogo de la página 3 el primer ensayo aplicó «señorita» y asignó mal la acción de venir. Tras corregir la interpretación de esa construcción, una prueba adicional de Hy‑MT3 en CPU obtuvo «Que la señorita Kuroda venga a leer manga como antes…» y «Que la señorita Aoki venga pronto mañana.». También verificó que «Ha llegado Yamada.» conserva un tratamiento neutro y que «Se ve la luz del túnel.» mantiene el sentido literal. El ensayo tardó 17,33 s. El diagnóstico sobre el OCR guardado confirmó que las fichas y las reglas identifican `光` como personaje en los 14 casos candidatos, sin ejecutar inferencia en todas esas páginas.

La batería de 63 pruebas cubre el reinicio con un identificador nuevo, la conservación del historial archivado, el vaciado de varias obras en una transacción, la reimportación limpia, la restauración y la eliminación limitada a los archivos internos. Incluye pruebas de nombres distintos, un término común que coincide con una grafía de personaje y el control de cobertura de OCR. La muestra real abarca tres páginas y la validación completa de la nueva traducción de las 74 páginas queda pendiente.
