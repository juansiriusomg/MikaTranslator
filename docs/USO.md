# Guía de uso de Mika Translator

## Abrir la copia de producción

Haz doble clic en `INICIAR.bat` dentro de la carpeta de `mika-production`. Ese lanzador usa su propio entorno y biblioteca. La biblioteca empieza vacía y se llena al importar obras. El respaldo previo a producción permite recuperar el punto anterior en una copia aparte. [Instalación](INSTALACION.md) · [Versiones y recuperación](VERSIONES.md)

## Importar y traducir una obra

1. Abre la aplicación desde su lanzador.
2. Pulsa **Importar** para seleccionar uno o varios archivos, **Carpeta** para seleccionar una carpeta de imágenes o arrastra los archivos a la ventana. Puedes importar PDF, CBZ, ZIP, PNG, JPG, JPEG, WEBP, TIFF, TIF y BMP.
3. Si eliges una sola obra de varias páginas con el selector, puedes indicar un rango o combinar páginas y rangos. Una selección como `1-4, 8, 11-13` conserva el orden de la obra. Mika numera las páginas de la selección desde uno. La importación por lotes y el arrastre incorporan todas las páginas.
4. Selecciona la obra en **Biblioteca y cola**. En **Ajustes**, elige el idioma de origen y la dirección de lectura y pulsa **Aplicar ajustes**. Para un manga en japonés suele corresponder **Derecha a izquierda**. Si una página mezcla idiomas, prueba **Automático por región** y comprueba el resultado en el editor. El destino predeterminado es **Español latinoamericano**.
5. Deja seleccionado **Máxima calidad automática** para que Mika elija cómo procesar cada región y pulsa **Iniciar**. Puedes abrir las páginas a medida que se guardan, comparar con el original y exportar las que ya están disponibles.

La obra se lee desde la ubicación que seleccionaste. Conserva allí el archivo o la carpeta mientras trabajas. Si el contenido del original cambia, Mika detiene el trabajo para proteger los avances vinculados a esa versión. Si importas otra vez el mismo contenido con las mismas páginas, Mika selecciona la entrada existente.

### Leer el progreso

**Procesadas** cuenta las páginas guardadas. **Validadas** cuenta las que superaron las comprobaciones de Mika o cuya revisión confirmaste. **Pendientes** indica las que aún debe procesar. El encabezado también distingue las páginas en revisión y las que terminaron con error. Muestra la fase, el motor activo cuando está disponible y el tiempo de trabajo. La estimación restante aparece tras al menos tres mediciones de páginas y usa la mediana de las ocho más recientes.

Los recuentos de regiones reflejan etapas distintas. Una región **detectada** procede del OCR. **Traducidas** cuenta las que tienen una traducción activa y excluye las copias automáticas del original, por ejemplo, las cifras conservadas en una tabla. **Compuestas** cuenta las regiones que aparecen en páginas guardadas. **Recuperadas** es la parte de las compuestas que necesitó un OCR complementario, otra máscara o una recolocación. Evita sumar ambas cifras. Algunas regiones quedan en revisión cuando su significado, lectura o edición gráfica siguen siendo inciertos.

## Cola y pausa

Puedes mantener varias obras en la biblioteca. El menú de clic derecho de una obra permite **Poner en cola**, **Dar prioridad**, **Enviar al final** o **Quitar de la cola**. **Iniciar** pone la obra seleccionada en cola y activa el procesamiento. Mientras la cola está activa, Mika termina una obra y continúa con la siguiente según su prioridad. Las obras en espera, sus prioridades y el bloqueo de la cola se guardan al cerrar. Quitar un trabajo pendiente devuelve la obra al estado **Lista** y conserva lo guardado.

En ese menú, **Traducir desde cero…** archiva la versión actual y crea un trabajo nuevo para las mismas páginas. Mika vuelve a ejecutar el OCR y la traducción. Las fichas de personajes y los ajustes de la obra pasan al nuevo trabajo. El OCR, las traducciones, el glosario y las correcciones anteriores quedan en la versión archivada.

**Quitar de la biblioteca…** retira solo esa obra de la vista y de la cola. **Vaciar biblioteca…** retira todas. Ambos comandos archivan las obras y piden confirmación. Desde **Obras archivadas…** puedes recuperar una obra o eliminar definitivamente esa copia interna. Los originales y las exportaciones están fuera del alcance de estos comandos.

| Control | Resultado |
| --- | --- |
| **Pausar** | Pide que el trabajo seleccionado llegue a un punto de control y cierre el proceso que mantiene el modelo. La interfaz muestra **Pausando y liberando recursos** mientras termina la operación actual. |
| **Reanudar** | Pone la obra pausada en cola con el último avance guardado. |
| **Detener** | Termina el trabajo seleccionado y conserva las páginas y regiones guardadas. Usa **Iniciar** para retomarlo. |
| **Pausar cola** | Pausa la obra activa e impide que empiece la siguiente. **Reanudar cola** reactiva el procesamiento y vuelve a poner en cola la obra pausada por ese control. Las obras pausadas manualmente se retoman con **Reanudar**. |
| **Liberar recursos** | Interrumpe de inmediato el proceso de Mika y mantiene la cola en pausa. Puede descartarse el paso en curso. Las páginas y correcciones guardadas siguen disponibles. |
| **Reintentar** | Vuelve a poner la obra con error en cola y retoma las páginas afectadas. |

Al cerrar la aplicación durante el procesamiento, Mika solicita una pausa antes de salir. Si Windows se reinicia o la sesión se interrumpe, al abrir Mika otra vez la obra activa queda **En pausa** con el último estado recuperable. Usa **Reanudar** para continuar. **A la bandeja** oculta la ventana sin interrumpir el trabajo cuando Windows admite la bandeja del sistema.

En una pausa por recursos, el estado de la obra muestra la causa disponible, como la RAM libre, la memoria de video o la temperatura de GPU. La traducción y el avance guardados sirven para continuar la unidad pendiente.

En **Ajustes**, activa **Reanudar automáticamente tras una pausa por recursos** y pulsa **Aplicar ajustes** si quieres dejar una obra trabajando en esta sesión. Mika espera al menos tres lecturas seguras durante diez segundos y amplía la espera si vuelve a pausarse en el mismo punto. Para cancelar la reanudación pendiente, usa **Pausar** o **Detener**. Las pausas manuales y la recuperación al volver a abrir Mika se retoman con **Reanudar**.

## Visor y atajos

El selector **Ir a un capítulo…** aparece cuando Mika encuentra capítulos en las carpetas de imágenes, en las rutas del archivo ZIP/CBZ o en los marcadores del PDF. Cada entrada lleva a la primera página importada del capítulo.

Selecciona una página en la barra lateral. Las miniaturas se cargan según el tramo de la lista que tienes a la vista.

| Vista | Uso |
| --- | --- |
| **Comparar** | Muestra el original y la traducción lado a lado. |
| **Deslizador** | Superpone original y traducción. Mueve el control inferior para cambiar cuánto ves de cada uno. |
| **Original** o **Traducción** | Muestra una sola versión de la página. |
| **Regiones OCR** | Marca sobre el original los recuadros de texto. Haz clic en uno para abrirlo en **Edición**. |
| **Viñetas** | Dibuja los contornos que Mika identifica por su forma y separación. Las páginas con límites abiertos o complejos pueden requerir interpretación manual. |
| **Doble página** | Coloca la página seleccionada junto a la siguiente según la dirección de lectura. Muestra la traducción terminada de cada página cuando está disponible y usa el original mientras tanto. |

**Preliminar** compone una vista con las regiones traducidas de una página aún en curso y abre **Comparar** con la etiqueta **Traducción preliminar**. La composición preliminar se consulta en el visor. La exportación usa las páginas renderizadas guardadas.

Activa **Seguir progreso** para que el visor seleccione la página en traducción o composición. Pulsa el botón con el número de página para saltar a otra y usa **Ajustar** o **Ancho** para cambiar el encuadre. En **Doble página**, los controles anterior y siguiente avanzan en pares.

| Atajo | Acción |
| --- | --- |
| `Ctrl+O` | Abrir el selector de archivos |
| `Ctrl+E` | Exportar las páginas disponibles |
| `Re Pág` / `Av Pág` | Ir a la página anterior o siguiente |
| `Ctrl+0` | Ajustar la página a la ventana |
| `Ctrl` + rueda del ratón | Acercar o alejar |
| `F11` | Entrar o salir de pantalla completa |

## Edición automática y revisión

**Máxima calidad automática** comienza con máscaras y limpieza local, según la tinta y el fondo. En una región reconocida con evidencia suficiente puede probar una máscara más precisa, recurrir a Comic Text Detector si está disponible y pasar a reconstrucción por recorte con MI-GAN o LaMa ONNX cuando están instalados. Si el presupuesto de memoria no alcanza, Mika guarda el punto de control y deja la tarea pendiente por recursos. Si falta evidencia para una edición segura, conserva la zona original y registra el motivo en la auditoría.

En globos estrechos, el tamaño automático puede separar palabras en sílabas para ganar espacio y mantener una letra legible.

El editor sirve para resolver excepciones. Para solicitar una reconstrucción concreta, marca **Reconstruir fondo complejo (MI-GAN)** en la región y guarda. La vista **Preliminar** permite consultar el borrador con edición básica mientras Mika completa el flujo.

**Ver advertencias** muestra todos los avisos de la página y el número de región cuando corresponde. **Requiere revisión** indica que hay que comprobar una posible omisión, traducción dudosa o problema de composición. Los avisos de clasificación pueden aparecer también en páginas completadas. Tras revisar la imagen, usa **Confirmar revisión** para incluir esa página en la exportación habitual. Las advertencias se conservan como referencia y una edición posterior requiere confirmar la versión nueva.

Para localizar lo pendiente en toda la obra, abre **Resumen de revisión** junto a los controles de procesamiento o desde el menú de la biblioteca. Despliega una causa, selecciona una página y consulta los avisos completos en el panel inferior. El doble clic o **Ir a la página** abren esa página en el visor y desactivan **Seguir progreso**. El total de páginas cuenta una sola vez cada página, aunque tenga incidencias de varias clases.

Mika conserva el dibujo cuando la propuesta coincide con el original, cuando detecta una serie numérica o cuando una lectura débil parece una marca aislada. Las interpretaciones dudosas se pueden corregir en el editor. Un rótulo conservado puede seguir visible en la imagen aunque haya un borrador en el campo de traducción. La vista **Comparar** muestra el resultado que se exporta.

**Recomponer página** aplica el ajuste actual al interior del globo y la fuente de diálogo Comic Neue, conservando el OCR y la traducción guardados. **Retraducir página** vuelve a pasar los diálogos automáticos por el motor seleccionado y mantiene las correcciones manuales. Si la obra está pausada, **Reanudar** retoma el trabajo pendiente.

Mika usa Comic Neue Bold para diálogos y narración compatibles, incluida la prosa de varios renglones que aparece en globos abiertos sin estilo detectado. Puedes seleccionar otra fuente por región. En papel blanco, la limpieza automática puede retirar una banda gris de resaltado junto con el texto para que el énfasis no quede debajo de otras palabras al cambiar los saltos de línea. Si necesitas conservar ese detalle, usa **Conservar la región original**.

En **Ajustes → Personajes…** puedes vincular varias grafías japonesas con el mismo nombre. El género y el tratamiento son campos independientes. Si se confirma el género pero se deja el tratamiento vacío, Mika usa el nombre sin título. Las fichas pertenecen a la obra seleccionada. Se conservan al reiniciar esa obra y al importar la misma fuente y el mismo rango desde el archivo.

En **Formas de salida** puedes conservar las formas usadas en cada diálogo. Por ejemplo, una identidad con grafías `光, 黒田` puede tener las reglas `光=Hikaru, 黒田=Kuroda`. El campo **Lecturas** admite pares como `光=ひかる`. **Ver apariciones** muestra la página y la evidencia disponible. En una región puedes confirmar **Habla** o **Destinatario** para que el traductor use esa referencia. Al corregir una ficha, Mika vuelve a poner en espera las regiones automáticas que pueden referirse al personaje. Tus traducciones manuales conservan prioridad.

Cuando Mika identifica un nombre japonés con lectura dudosa, conserva sus caracteres y lo marca para revisión. Puede usar una lectura escrita en el original o una equivalencia confirmada. En los nombres sin ficha, el sufijo `さん` se trata como forma de cortesía neutra cuando puede identificarse sin confundirlo con un parentesco o cargo.

1. Abre una página en **Edición** y selecciona una región en la lista o en la vista **Regiones OCR**.
2. Compara **OCR** con el recorte del original que aparece sobre el campo. Corrige el texto reconocido o la traducción cuando haga falta. Los detalles muestran, si están disponibles, la confianza, el OCR inicial o alternativo, el motor usado, las propuestas de traducción y la evidencia del revisor.
3. Ajusta **Idioma** y **Tipo** según la región. Las coordenadas de **Región** se escriben en píxeles como `izquierda, arriba, derecha, abajo`, con origen en la esquina superior izquierda. En **Ajustes** puedes excluir onomatopeyas, carteles, notas o texto decorativo. Estas preferencias se aplican a regiones con el tipo correspondiente.
4. Usa **Tamaño** para fijar la letra o **Automático** para adaptarla al recuadro. **Desplazamiento** mueve el texto en X o Y. **Fuente → Elegir…** admite archivos locales TTF, OTF y TTC, y **Restaurar** recupera la fuente predeterminada. Puedes aplicar **Negrita**, **Cursiva** y **Contorno** por región.
5. Pulsa **Guardar**. Mika guarda la edición y actualiza la composición cuando la página se procesa. Si quieres conservar el contenido visible del original en un área, marca **Conservar la región original** y guarda.

**Añadir** crea un recuadro editable para texto omitido. Desmarca **Conservar la región original** si quieres incorporar su traducción. **Quitar** retira el recuadro del proyecto y **Deshacer** o **Rehacer** recorre el historial de la página. Si una página cambia al mismo tiempo que la editas, vuelve a revisar el contenido antes de guardar.

El visor **Detecciones** identifica en cian la primera pasada y en naranja las propuestas complementarias. Al apuntar a un polígono puedes ver el texto, el estado y el motivo de descarte cuando está disponible. **Máscaras y rotulación** muestra los contornos de limpieza y el área de las letras. **Fondo reconstruido** permite ver la limpieza antes de colocar la traducción. **Auditoría de página** muestra las zonas que podrían conservar tinta original o contener texto omitido. Para ajustar la limpieza, cambia **Ajuste de máscara** en **Edición**. [Efectos sonoros y texto artístico](EFECTOS_SONOROS.md)

**Ajustes → Modelo japonés–español** aplica un GGUF solo a ese par de idiomas. Los demás idiomas usan el modelo general. **Capas en GPU** permite fijar cuántas capas del traductor carga Vulkan. **Automático** deja decidir al motor y **0** carga los pesos en CPU. Con **Equivalencias de efectos…** puedes confirmar una variante para esta obra y elegir su estilo de adaptación desde **Efectos sonoros**.

Usa **Retraducir** para volver a traducir la región seleccionada o **Alternativa** para solicitar otra propuesta con un modelo GGUF. Guarda primero cualquier cambio de OCR. Estas acciones permiten sustituir una traducción manual en la región seleccionada. **Retraducir página** vuelve a procesar las traducciones automáticas de la página y conserva las correcciones manuales.

### Glosario y memoria narrativa

Para fijar un nombre o término, pulsa **Guardar par en el glosario** desde una región con ambos textos. En **Ajustes → Editar glosario de la obra**, también puedes escribir un par por línea con el formato `término = traducción`. El glosario está ligado a la obra y se aplica a las traducciones posteriores.

En **Ajustes → Editar memoria narrativa** puedes registrar personajes, apodos, pronombres, relaciones, voz, escenas, eventos y dudas. Escribe una nota por línea con el formato `tipo | página | región | descripción`. La página y la región son opcionales. Anteponer `?` guarda una nota como duda. Mika usa las notas confirmadas junto con diálogos cercanos y referencias previas al traducir con GGUF. La sección **Referencias guardadas** muestra fragmentos y algunas declaraciones de nombres o pronombres detectadas en los diálogos.

```text
personaje | 2 | | Akira lleva la llave.
?relación | 3 | | Podrían ser hermanos.
```

## Ajustes y recursos

**Recursos → Diagnóstico del entorno** muestra información técnica y la presencia de los motores. **Limpiar temporales de render** se ofrece con el trabajo detenido y actúa sobre temporales del programa de más de cinco minutos.

El selector superior permite elegir **Ligero**, **Equilibrado**, **Máxima calidad automática** o **Nocturno**. Ligero reserva más recursos para Windows. **Máxima calidad automática** es el perfil predeterminado, amplía el contexto de un GGUF y permite reintentos selectivos cuando detecta problemas. Nocturno permite usar más hilos. **Según el perfil** mantiene los valores de reserva, hilos, contexto y páginas vecinas del perfil. El control **Páginas vecinas** permite ajustar el alcance del contexto cuando usas GGUF.

| Motor | Comportamiento |
| --- | --- |
| **Automático** | Escoge entre CPU y Vulkan al cargar el modelo. En **Máxima calidad automática** mantiene un GGUF. Usa PLaMo 2B para japonés a español cuando está instalado y se dejan los modelos en automático. Para otros pares usa el modelo general. En otros perfiles puede recurrir a OPUS-MT de japonés o inglés al español. El estado de la obra indica el motor activo. |
| **GGUF en CPU** | Usa el modelo contextual en CPU con la reserva de RAM configurada. |
| **GGUF en Vulkan** | Solicita aceleración en GPU y necesita margen de RAM y VRAM. |
| **OPUS-MT ligero** | Traduce cada región en CPU de japonés o inglés al español, con bajo consumo. Aplica coincidencias exactas del glosario. El contexto narrativo y las alternativas se procesan con GGUF. |

**Modelos instalados…** lista los GGUF locales. **Elegir para traducción** selecciona un modelo de esa lista, mientras que **…** permite buscar un archivo local compatible con llama.cpp y con el formato de traducción. **Restaurar** vuelve a Hy-MT3 1.8B Q4_K_M al aplicar los ajustes. Los cambios de motor y perfil se aplican antes de la siguiente traducción cuando corresponde. La dirección de lectura y el idioma de origen se aplican al OCR pendiente. Con una obra seleccionada, los ajustes de procesamiento se guardan para esa obra. El tema, las notificaciones, el muestreo y la reanudación por recursos son preferencias generales.

Al traducir al español, Mika comprueba si el modelo introdujo formas como «vosotros» o «vuestro». En máxima calidad puede pedir otra traducción con tratamiento de «ustedes» cuando el original y el glosario no piden esas formas. La alternativa se acepta si reduce las advertencias. El voseo singular se conserva.

Puedes activar dos comprobaciones opcionales en **Ajustes**, seguidas de **Aplicar ajustes**.

- **Consultar OCR de Windows en recortes dudosos** añade candidatos de WinRT para regiones horizontales de baja confianza cuando Windows dispone del paquete OCR del idioma. El candidato aparece en **Edición** y el resultado del OCR principal se conserva. En este equipo se comprobó con un recorte sintético en inglés.
- **Revisión lingüística experimental en máxima calidad** utiliza el Qwen opcional en CPU después de descargar de memoria el traductor. Requiere el GGUF del revisor instalado, margen de RAM y una traducción GGUF con advertencias. Los cambios aceptados conservan una justificación y evidencia comprobables en **Edición**. Consulta los pasos de instalación y las limitaciones observadas antes de activarlo. [Instalación del revisor](INSTALACION.md#revisión-lingüística-experimental) · [Pruebas](PRUEBAS.md#traducción-y-coherencia)

La pestaña **Recursos** muestra el uso de CPU del equipo y de Mika, la RAM libre y ocupada por el programa, la GPU, la VRAM, la temperatura de GPU y la actividad de disco cuando se pueden consultar. También muestra el historial de la cola. Puedes desactivar la gráfica o ampliar el intervalo de **Muestreo** en Ajustes. Los valores de reserva son umbrales de protección. Cuando vuelve a haber margen, puedes pulsar **Reanudar** o dejar que actúe la opción automática si está activada.

## Exportar páginas

Pulsa **Exportar** cuando haya al menos una página renderizada y elige el formato.

| Formato | Contenido |
| --- | --- |
| **PDF**, **Carpeta PNG**, **Carpeta JPG**, **ZIP** o **CBZ** | Páginas renderizadas en orden. ZIP y CBZ contienen PNG. PDF y JPG permiten elegir calidad de compresión. Las carpetas usan el nombre de la obra con el sufijo `-traducido`. |
| **Textos y coordenadas JSON** | Páginas, estados, advertencias y regiones con sus coordenadas y textos. |
| **Traducciones CSV** | Filas con página, región, idioma, texto reconocido, traducción y motor. |
| **Glosario CSV** | Términos y traducciones guardados para la obra. |
| **Advertencias TXT** | Advertencias de las páginas renderizadas con su número de página. |

Puedes exportar durante el procesamiento. Para imágenes, archivos de páginas, JSON o traducciones CSV, Mika te pregunta si quieres incluir las páginas guardadas con estado **Requiere revisión**. Elige una ubicación fuera de los originales registrados y de la carpeta de datos de Mika.

## Privacidad y alcance actual

- El OCR, la traducción y la edición de imágenes se ejecutan en el equipo. La comunicación con el motor de traducción se limita al bucle local. Las notificaciones de Windows indican estados del trabajo y se pueden desactivar.
- La carpeta `.data` contiene la cola, estados, correcciones, glosarios, notas narrativas y páginas generadas. Si quieres respaldar el estado editable, cierra Mika y copia esa carpeta a una ubicación privada junto con los originales referenciados. Los proyectos conservan las rutas de los originales.
- Las pruebas principales cubren inglés y japonés, incluido japonés vertical, hacia español. También se comprobaron OCR mixto y traducción de frases sintéticas de francés, portugués, italiano, alemán, chino simplificado, chino tradicional, coreano y ruso, con errores observados en coreano y chino tradicional. Los destinos marcados **experimental** requieren validación en tus páginas.
- Los fondos complejos, el furigana, los efectos tipográficos y el texto pequeño pueden generar excepciones de revisión. El nombre de un personaje puede requerir una lectura escrita o una equivalencia respaldada por la obra. El soporte CBR y la validación prolongada con un repertorio más amplio de obras quedan pendientes. [Pruebas y resultados](PRUEBAS.md) · [Avance del proyecto](../PROGRESO.md)
