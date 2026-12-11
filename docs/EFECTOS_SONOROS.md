# Efectos sonoros y texto artístico

El tratamiento especializado distingue el significado del efecto de su aspecto. RapidOCR y la segunda pasada aportan candidatos de texto. El léxico local propone una interpretación a partir de la grafía y del diálogo cercano. La rotulación recibe la interpretación elegida y la compone como tinta sobre el fondo limpio.

## Interpretación

El léxico admite hiragana y katakana, grafías de ancho medio y dakuten separados. Conserva repeticiones y vocales largas. Incluye sonidos, movimientos, sensaciones, estados de ánimo, silencio y expresiones de voz. Las equivalencias en español son ejemplos adaptables a la obra. La distinción entre sonidos y expresiones miméticas sigue la investigación sobre traducción de manga. [Inose, *Translating Japanese Onomatopoeias and Mimetic Words in Manga*](https://www.jstage.jst.go.jp/article/its/10/0/10_1009/_article/-char/en)

| Preferencia de obra | Resultado ilustrativo para ドキドキ |
| --- | --- |
| Español natural | TUM TUM |
| Convenciones internacionales | THUMP THUMP |
| Transcripción fonética | DOKI DOKI |
| Descripción breve | Latidos rápidos |
| Conservar el original | ドキドキ permanece en la ilustración |

Por ejemplo, una mención cercana de la cerradura favorece «CLIC» para ガチャ. Una apertura explícita favorece «CLAC». Cuando hay evidencia de ambas lecturas o falta contexto, Mika conserva el original y muestra las alternativas para revisión. Las traducciones automáticas antiguas quedan fuera de esa evaluación. Una equivalencia confirmada en la obra permite elegir una salida para sus próximas apariciones.

## Corregir fragmentos

Mantén Ctrl mientras seleccionas varias regiones en Edición y pulsa **Unir fragmentos**. Mika conserva sus cajas individuales para limpiar solo donde haya texto. **Separar fragmentos** restaura los identificadores, las correcciones guardadas y el orden de las regiones unidas. También permite dividir una región agrupada por OCR. Cuando el texto reconocido no se puede asignar a una caja con seguridad, se conserva la lectura conjunta como referencia para corregir cada fragmento.

## Rotulación y recomposición

Los estilos de impacto, movimiento, vibración, grito, susurro, respiración, manuscrito, tenue e irregular parten de Comic Neue. El compositor ajusta tamaño, contorno, espaciado y contraste según el estilo y el análisis de la región. Cuando la geometría del OCR permite estimar la inclinación original, se usa para la rotulación automática. Los ajustes de rotación y curvatura permiten refinarla. Una región estrecha puede dividir el efecto en dos líneas. El compositor comprueba la huella de la tinta y evita superponerla a otra región.

El fondo y la rotulación se calculan por separado. La reparación neuronal puede reutilizar un resultado local por recorte y máscara al modificar la forma de las letras. El caché guarda solo los píxeles reparados en el equipo. La máscara de la reparación y la huella de tinta quedan registradas con la composición. Un fondo ambiguo conserva el original para revisión.

## Validación y alcance

`tests.test_art_sfx` cubre interpretaciones alternativas, perfiles de adaptación, rotación automática y manual, curvatura, conservación del dibujo y reutilización de máscaras reparadas. Una prueba del compositor completo sustituyó el efecto de una página sintética por «¡CLIC!» y comprobó que una línea próxima y el área exterior a las máscaras siguieran idénticas.

El léxico inicial cubre las formas que contiene. Las expresiones nuevas y los contextos difíciles requieren revisión o equivalencias confirmadas. La curvatura por glifo se aplica a rotulación latina para mantener la composición de escrituras con caracteres unidos. La fidelidad estética y la cobertura en páginas complejas deben validarse con una muestra más amplia.
