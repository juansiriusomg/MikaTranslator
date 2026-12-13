# Composición editorial y prueba de rotulación

La referencia es el código de `bdadc08`. Las tres láminas muestran el original, la salida de referencia y la composición editorial sobre los mismos píxeles, con la misma traducción. Son dibujos sintéticos originales de 416 × 464. Permiten contar los píxeles que invaden el dibujo y separar la calidad de la rotulación de la del OCR o la traducción.

| Medida en 14 páginas y 15 bloques | Referencia | Editorial |
| --- | ---: | ---: |
| Bloques colocados y con texto íntegro | 14/15 | 15/15 |
| Cobertura | 93,33 % | 100 % |
| Bloques que superan el control de legibilidad | 13/15 | 15/15 |
| Tamaño mediano entre colocados | 31,5 px | 46 px |
| Tamaño mínimo entre colocados | 14 px | 22 px |
| Equilibrio mediano de los renglones | 0,546 | 0,679 |
| Peor equilibrio de los renglones | 0,137 | 0,419 |
| Guiones al final de línea | 3 | 5 |
| Contraste mínimo entre bloques, escala 0–255 | 215 | 215 |
| Píxeles de tinta fuera del área autorizada | 0 | 0 |
| Colisiones de tinta en píxeles | 0 | 0 |
| Píxeles modificados del corazón | 0/1663 | 0/1663 |
| Píxeles residuales fuera de la rotulación | 303 | 0 |

El tamaño en píxeles mide el cuerpo de la fuente. En este banco, el control de legibilidad exige texto completo, cuerpo de al menos 16 px, contraste de al menos 100 niveles en el núcleo de los trazos y cero tinta fuera de la máscara. Es un indicador reproducible que necesita complementarse con lectura humana al tamaño de destino. El contraste se calcula contra el fondo limpio conocido. El equilibrio divide el ancho de la línea más corta por el de la más larga. Los residuos cuentan diferencias de al menos 12 niveles en algún canal frente al fondo limpio fuera de la tinta, incluidos los caracteres originales que quedaron sin sustituir. El banco conserva además la cuenta exacta de píxeles originales sin modificar, incluso diferencias mínimas de antialiasing.

En el globo negro el cuerpo pasa de 14 a 60 px. El párrafo largo baja de 35 a 33 px para evitar la sílaba final aislada. En el cuadro narrativo cambia también la familia y el cuerpo baja de 47 a 43 px. El diálogo estrecho conserva sus 23 px. Los guiones adicionales permitieron, entre otros casos, colocar el bloque en mayúsculas.

![Óvalo, vertical, mayúsculas, lóbulos y estrella](rotulacion/comparacion-1.png)

![Dentado, invertido, color, narración y abierto](rotulacion/comparacion-2.png)

![Recortado, símbolo, asimétrico y párrafo](rotulacion/comparacion-3.png)

## Qué decide el motor

1. Se buscan contornos compatibles con los trazos reconocidos. Si los primeros fallan, se examinan componentes claros y oscuros, aperturas morfológicas y fondos de color. Una caja delimita la búsqueda. La máscara de escritura depende del interior real, el margen al borde, los estrechamientos de la cola, los trazos ajenos, los símbolos y las demás regiones. Para papel de color homogéneo también se contrastan los canales RGB.
2. La transformada de distancia aporta centros ópticos y máximos separados. Los intervalos libres por fila generan hasta 24 posiciones, incluidas posiciones fuera del centro. Un rectángulo inscrito desaprovecharía las zonas anchas de un óvalo. Aquí cada línea aprovecha su propio ancho y la máscara de los glifos valida el resultado.
3. En contornos compartidos, cada intervención conserva el anclaje del original. Se prueban hasta tres repartos para grupos de hasta cinco intervenciones si alguna falla o los tamaños difieren mucho. Se prioriza completar todos los bloques, después el tamaño mínimo y la coherencia del grupo. Los bloques manuales se reservan primero. Solo hay colisión entre capas de tinta si coinciden píxeles activos.
4. El ajuste combina tamaño, interlineado, equilibrio, márgenes, posición y coste de los guiones. La programación dinámica respeta los párrafos. Pyphen propone cortes del español incluso en bloques íntegramente en mayúsculas y durante la recolocación automática. Se conservan nombres protegidos, puntuación y texto guardado. El control final descarta una rotulación que pierda caracteres.
5. La referencia de legibilidad depende de la página, la viñeta si está identificada, la escala original y el estilo. En automático se evalúa otra fuente compatible si falla la editorial. Los símbolos permanecen en su lugar salvo que una separación segura y el papel uniforme permitan copiar el original sin alterarlo como último recurso. Se registran las dos máscaras del traslado.
6. Si el diálogo sigue sin caber, el resultado incluye `request_concise`. La revisión semántica puede proponer una variante más breve si está habilitada y supera sus controles. El supervisor vuelve a comprobar las capas resultantes. Cuando no hay salida válida se conserva el original con la causa de la excepción.

La búsqueda tiene límites para contener memoria y tiempo. Se trabaja con hasta 1,8 millones de píxeles por contorno y 5 millones de píxeles de máscaras preparadas por página. La búsqueda tipográfica en globo admite hasta doce líneas, 84 unidades iniciales y 3000 caracteres por bloque. Fuera de esos límites hay un intento de encaje local seguro. Los globos transparentes, los interiores con tramas fuertes y los cambios de hablante sin anclajes distinguibles siguen requiriendo evaluación en páginas reales.

## Segmentación evaluada

| Proyecto y evidencia | Uso evaluado |
| --- | --- |
| [BubblePop](https://github.com/letmutex/bubble-pop) | U-Net con MobileNetV3-Small, 0,93 millones de parámetros y salida de máscara, borde y confianza. Se ejecutó la variante ONNX FP16 en CPU. El autor indica limitaciones en transparencias y colas finas. |
| [Speech balloon segmentation](https://github.com/xulihang/speech-balloon-segmentation) | Usa los pesos de BubblePop, aporta posprocesamiento y una alternativa OpenCV. Su reducción del borde y su tratamiento de huecos son útiles para comparar. El relleno completo de huecos puede incluir ilustraciones o símbolos que deben sobrevivir. |
| [Comic text and bubble detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector) | RT-DETR-v2 detecta cajas de globo, texto interior y texto suelto. Sirve para proponer regiones. Las cajas necesitan una etapa posterior que determine el interior utilizable. |
| [Hayai YOLO26l](https://huggingface.co/JustANormalTinkerer/hayai-yolo26l-segmentation) | Segmentación de instancias de textos, efectos, globos y viñetas con unos 27,9 millones de parámetros. Interesa para asociar capas de página. Quedan por verificar el coste local y las condiciones de distribución antes de integrarlo. |
| [Kitsumed YOLOv8m](https://huggingface.co/kitsumed/yolov8m_seg-speech-bubble) | Hay versión ONNX dinámica y máscaras por globo. La propia ficha advierte de bordes ondulados. Requiere holgura y validación de tinta. |

Se midió un segmentador neural, BubblePop. Las otras referencias se estudiaron documentalmente. Se usó el peso local de 1 904 999 bytes con SHA-256 `2c1a2cec608ba68ed1e2326570d47622db5920127bf53a80e713d393c74192d7`. La entrada es gris, con proporción conservada y bandas blancas, de 768 × 1024. El ensayo usa probabilidad de máscara de 0,5, componentes de al menos 60 píxeles y media de máscara y confianza de 0,60. Estos son parámetros del ensayo.

| Resultado frente al área anotada | Páginas con IoU ≥ 0,5 | IoU mediana |
| --- | ---: | ---: |
| Contornos iniciales | 7/14 | 0,4678 |
| Máscara BubblePop | 10/14 | 0,8547 |
| Contornos geométricos ampliados | 14/14 | 0,9600 |
| Área final de escritura, con márgenes y reservas | 14/14 | 0,7935 |

IoU mide la intersección dividida por la unión. La última fila sacrifica superficie para mantener distancia al borde y cero píxeles prohibidos. La geometría recibe anclajes de OCR conocidos, mientras BubblePop procesa la página sin ellos. En esta máquina la mediana de las propuestas geométricas fue de 4,31 ms por página y la de la inferencia con preparación y posproceso de 268,12 ms en CPU con un hilo. Los tiempos excluyen carga, OCR, rotulación y reconstrucción. Estas mediciones sobre formas sintéticas justifican mantener la geometría por defecto. Conviene repetir la comparación con globos abiertos sobre dibujos complejos antes de extrapolarla a un catálogo.

## Reproducción

Ejecutar desde la raíz del proyecto en PowerShell. Cada prueba de imágenes crea un directorio nuevo y rechaza mezclar referencias de contenido distinto. `git archive` permite comparar el motor histórico sin cambiar la rama activa.

```powershell
$p = '.\.venv\Scripts\python.exe'
$d = Join-Path '.data' ('rotulacion-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $d
git archive --format=zip --output="$d/base.zip" bdadc08 app assets/fonts
Expand-Archive -LiteralPath "$d/base.zip" -DestinationPath "$d/base"
& $p -X utf8 -m unittest tests.test_balloon_geometry tests.test_balloon_wrap
& $p -X utf8 -m tests.quality_balloon_layout "$d/antes" --engine-root "$d/base"
& $p -X utf8 -m tests.quality_balloon_layout "$d/despues" --against "$d/antes"
& $p -X utf8 -m tests.quality_lettering --output "$d/divisiones"
```

Para la comparación opcional con BubblePop, colocar el [modelo FP16](https://github.com/letmutex/bubble-pop/blob/main/model_fp16.onnx) en `$d/model_fp16.onnx`. El script valida la huella antes de cargar el fichero. El programa de producción prescinde de estos pesos.

```powershell
& $p -X utf8 -m tests.quality_balloon_masks "$d/model_fp16.onnx" "$d/segmentacion.json"
```

Se incluyen los [resultados de rotulación](rotulacion/comparacion.json) y los [resultados de segmentación por página](rotulacion/segmentacion.json). El programa escribe además `metrics.json` en cada directorio con las huellas de entrada, tiempos, tipografías en píxeles y advertencias por página.
