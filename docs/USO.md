# Guía de uso de Mika Translator

## Abrir la versión editorial

Haz doble clic en `INICIAR.bat` dentro de la carpeta de `mika-editorial-final`. Cada copia utiliza de forma predeterminada el entorno y la biblioteca de su propia carpeta. Una biblioteca vacía al abrir esta versión por primera vez es normal. Los proyectos anteriores siguen en su carpeta de origen.

[Instalación](INSTALACION.md) · [Versiones y recuperación](VERSIONES.md) · [Modelos y resultados de las pruebas](EDITORIAL.md)

## Importar y traducir una obra

1. Abre la aplicación desde su lanzador.
2. Pulsa **Importar** para seleccionar uno o varios archivos, **Carpeta** para seleccionar una carpeta de imágenes o arrastra los archivos a la ventana. Puedes importar PDF, CBZ, ZIP, PNG, JPG, JPEG, WEBP, TIFF, TIF y BMP.
3. Si eliges una sola obra de varias páginas con el selector, puedes indicar un rango o combinar páginas y rangos. Una selección como `1-4, 8, 11-13` conserva el orden de la obra. Mika numera las páginas de la selección desde uno. La importación por lotes y el arrastre incorporan todas las páginas.
4. Selecciona la obra en **Biblioteca y cola**. Los ajustes iniciales son **Automático por región**, lectura de derecha a izquierda y destino **Español latinoamericano**. Si tu obra se lee de izquierda a derecha, cambia **Ajustes → Lectura** y pulsa **Aplicar ajustes** antes del primer reconocimiento.
5. Deja seleccionado **Máxima calidad editorial automática** y pulsa **Iniciar**. Puedes abrir las páginas a medida que se guardan, compararlas con el original y exportar las que ya están disponibles.

La obra se lee desde la ubicación que seleccionaste. Conserva allí el archivo o la carpeta mientras trabajas. Si el contenido del original cambia, Mika detiene el trabajo para proteger los avances vinculados a esa versión. Si importas otra vez el mismo contenido con las mismas páginas, Mika selecciona la entrada existente.

### Qué hace cada modelo

En el perfil predeterminado, con los componentes instalados y memoria suficiente, Mika reparte el trabajo entre varios modelos locales. Durante el procesamiento, el encabezado indica la fase y, cuando corresponde, el modelo cargado.

| Fase | Qué puedes esperar |
| --- | --- |
| Análisis narrativo | Qwen3.5 2B interpreta grupos de diálogos y busca indicios sobre la intención, los interlocutores y las frases interrumpidas. Puede dejar una identidad sin determinar. |
| Traducción | PLaMo 3 Translate 2B propone el español para japonés. Hy‑MT3 1.8B es el traductor general, incluido el inglés. El traductor puede interpretar dos globos como una sola oración y repartirla entre los recuadros originales. |
| Revisión bilingüe | Mika prefiere Qwen3.5 4B para contrastar las traducciones automáticas con el original. Si hay poco margen puede usar 2B. Examina también diálogos sin alertas previas. Una corrección propuesta puede rechazarse tras la comparación. |
| Composición y supervisión | Mika ajusta la letra al espacio libre y mide las posibles colisiones y omisiones. En casos difíciles puede consultar a Qwen3.5 4B o 2B con el componente de visión correspondiente. El programa comprueba la imagen antes de aceptar una reparación. |

Cada modelo trabaja por turnos. Si hay dudas sobre el sentido, el nombre de una persona o una zona del dibujo, Mika puede conservar el texto anterior o la imagen de esa región y registrar una excepción. Las hipótesis del análisis de escena pueden ser incorrectas, sobre todo si un personaje habla sobre alguien ausente.

### Leer el progreso

El **porcentaje** mide las páginas procesadas. La calidad se consulta con los recuentos de validación y excepciones. Por ejemplo, una obra al 100 % con dos páginas en revisión tiene todas sus páginas guardadas y dos con avisos pendientes.

| Indicador de páginas | Interpretación |
| --- | --- |
| **Con OCR** | Pasaron por reconocimiento. Puede faltar texto en alguna de ellas. |
| **Con traducción** | La etapa de traducción ya dejó al menos una traducción activa en la página. Puede ser preliminar. |
| **En composición** | El trabajador prepara la imagen y comprueba el resultado antes de guardarlo. |
| **Supervisadas** | Tienen un informe de supervisión visual. Puede haber excepciones aunque el análisis se haya ejecutado. |
| **Procesadas** | Tienen un resultado guardado, incluidas las que requieren revisión. |
| **Validadas** | Superaron los controles aplicados o confirmaste tú su revisión. Puede quedar algún error de interpretación. |
| **Con excepciones** | Tienen avisos pendientes de revisión o un error de procesamiento. **Resumen de revisión** agrupa las causas. |
| **Pendientes** | Quedan por procesar. Los errores se indican aparte. |

Las etapas se solapan. Por ejemplo, una página validada puede figurar a la vez entre las procesadas y las supervisadas. La estimación de tiempo restante aparece tras al menos tres mediciones de páginas y usa la mediana de hasta ocho páginas recientes.

Los contadores de **regiones** ayudan a localizar en qué paso quedó una diferencia. Las **detectadas** proceden del reconocimiento. Las **traducidas** tienen texto de destino activo, que aún puede estar pendiente de colocar. Las **compuestas** aparecen en la imagen guardada. Las **recuperadas** forman parte de las compuestas y necesitaron otra lectura, máscara o colocación. Las **conservadas** incluyen símbolos, medidas y otras zonas que se mantienen por el perfil elegido o por una decisión tuya. No sumes todos estos contadores para calcular porcentajes.

## Cola y pausa

Puedes mantener varias obras en la biblioteca. El menú de clic derecho de una obra permite **Poner en cola**, **Dar prioridad**, **Enviar al final** o **Quitar de la cola**. **Iniciar** pone la obra seleccionada en cola y activa el procesamiento. Mientras la cola está activa, Mika termina una obra y continúa con la siguiente según su prioridad. Las obras en espera, sus prioridades y el bloqueo de la cola se guardan al cerrar. Quitar un trabajo pendiente devuelve la obra al estado **Lista** y conserva lo guardado.

Para empezar de nuevo con una obra que se está procesando, pulsa **Detener** en esa obra y espera a que se liberen sus recursos. En el menú de clic derecho, **Traducir desde cero…** archiva la versión actual y crea un trabajo nuevo para las mismas páginas. Mika vuelve a ejecutar el OCR y la traducción. Las fichas de personajes y los ajustes de la obra pasan al nuevo trabajo. El OCR, las traducciones, el glosario y las correcciones anteriores quedan en la versión archivada.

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

En **Ajustes → Edición** puedes elegir cuánto texto adaptar. **Edición natural** es la opción inicial. Intenta traducir la información narrativa y puede conservar créditos, decoración y ciertas repeticiones ambientales sobre un dibujo complejo. **Traducción exhaustiva** intenta también esos textos secundarios. Ambos perfiles protegen firmas, símbolos e indicaciones explícitas de conservación. Al cambiar de perfil y aplicar los ajustes, algunas regiones secundarias pueden quedar pendientes de actualizar. Las traducciones manuales mantienen prioridad.

Para encajar las letras, Mika examina el interior del globo, prueba la división silábica y compara posiciones y tamaños. Puede recolocar un símbolo asociado al diálogo cuando encuentra espacio seguro. Si la frase sigue sin caber, puede evaluar una versión más breve y conservarla solo si supera las comprobaciones lingüísticas y visuales. Consulta los [ejemplos de rotulación](COMPOSICION_EDITORIAL.md).

En fondos difíciles, el programa puede usar Comic Text Detector para precisar la máscara y MI‑GAN o LaMa para reconstruir un recorte. Si una recuperación no supera las comprobaciones, puede conservar el dibujo y señalar el problema. Algunas tareas de reconstrucción quedan pendientes por memoria. La [guía de supervisión visual](SUPERVISION_VISUAL.md) describe qué comprueba el programa y cuándo vuelve a intentarlo.

El editor sirve para resolver excepciones. Para solicitar una reconstrucción concreta, marca **Reconstruir fondo complejo (MI-GAN)** en la región y guarda. La vista **Preliminar** permite consultar el borrador con edición básica mientras Mika completa el flujo.

**Ver advertencias** muestra todos los avisos de la página y el número de región cuando corresponde. **Requiere revisión** indica que queda al menos una excepción, por ejemplo una posible omisión, una duda semántica, una comprobación que no pudo ejecutarse o un problema de composición. El procesamiento puede continuar con otras páginas. Los avisos de clasificación pueden aparecer también en páginas completadas. Tras revisar la imagen, usa **Confirmar revisión** para incluir esa página en la exportación habitual. Las advertencias se conservan como referencia y una edición posterior requiere confirmar la versión nueva.

Para localizar lo pendiente en toda la obra, abre **Resumen de revisión** junto a los controles de procesamiento o desde el menú de la biblioteca. Despliega una causa, selecciona una página y consulta los avisos completos en el panel inferior. El doble clic o **Ir a la página** abren esa página en el visor y desactivan **Seguir progreso**. El total de páginas cuenta una sola vez cada página, aunque tenga incidencias de varias clases.

Mika conserva el dibujo cuando la propuesta coincide con el original, cuando detecta una serie numérica o cuando una lectura débil parece una marca aislada. Las interpretaciones dudosas se pueden corregir en el editor. Un rótulo conservado puede seguir visible en la imagen aunque haya un borrador en el campo de traducción. La vista **Comparar** muestra el resultado que se exporta.

**Recomponer página** vuelve a generar la imagen desde el OCR, las traducciones y los ajustes guardados. **Retraducir página** vuelve a pasar las regiones automáticas por el motor seleccionado y mantiene las correcciones manuales. Si la obra está pausada y queda trabajo, pulsa **Reanudar**.

La rotulación automática puede usar Comic Neue para diálogos y pensamientos, Noto Sans para narración, Kalam para susurros o manuscritos y Bangers para títulos, gritos e impactos. Puedes seleccionar otra fuente por región. En papel blanco, la limpieza automática puede retirar una banda gris junto al texto para que el resaltado anterior no quede debajo de palabras distintas. Usa **Conservar la región original** si el resaltado debe quedar intacto. [Estilos y símbolos](ESTILO_EDITORIAL.md)

### Identidad de personajes

En **Ajustes → Personajes…** puedes vincular varias grafías japonesas con el mismo nombre. El género y el tratamiento son campos independientes. Si se confirma el género pero se deja el tratamiento vacío, Mika usa el nombre sin título. Las fichas pertenecen a la obra seleccionada. Se conservan al reiniciar esa obra y al importar la misma fuente y el mismo rango desde el archivo.

En **Formas de salida** puedes conservar las formas usadas en cada diálogo. Si la obra confirma el nombre y el apellido de una misma persona, puedes distinguir sus formas de tratamiento. Por ejemplo, la ficha de Hana Mori con grafías `花, 森` puede tener las reglas `花=Hana, 森=Mori`. El campo **Lecturas** admite pares como `花=はな`. **Ver apariciones** muestra la página y la evidencia disponible. En una región puedes confirmar **Habla** o **Destinatario** para que el traductor use esa referencia. Al corregir una ficha, Mika vuelve a poner en espera las regiones automáticas que pueden referirse al personaje. Tus traducciones manuales conservan prioridad.

Si queda un nombre japonés en el borrador, Mika puede recuperar una lectura escrita en el original o una equivalencia confirmada. Cuando la lectura sigue siendo dudosa, puede conservar los caracteres del nombre y marcar la región para revisión. En los nombres sin ficha, el sufijo `さん` se trata como forma de cortesía neutra cuando puede identificarse sin confundirlo con un parentesco o cargo.

### Ajustes de una región

1. Abre una página en **Edición** y selecciona una región en la lista o en la vista **Regiones OCR**.
2. Compara **OCR** con el recorte del original que aparece sobre el campo. Corrige el texto reconocido o la traducción cuando haga falta. Los detalles muestran, si están disponibles, la confianza, el OCR inicial o alternativo, el motor, la decisión de estilo, las hipótesis de escena, las propuestas de traducción y la cita que usó el revisor.
3. Ajusta **Idioma** y **Tipo** según la región. Las coordenadas de **Región** se escriben en píxeles como `izquierda, arriba, derecha, abajo`, con origen en la esquina superior izquierda. En **Ajustes** puedes excluir onomatopeyas, carteles, notas o texto decorativo. Estas preferencias se aplican a regiones con el tipo correspondiente.
4. Usa **Tamaño** para fijar la letra o **Automático** para adaptarla al recuadro. **Desplazamiento** mueve el texto en X o Y. **Fuente → Elegir…** admite archivos locales TTF, OTF y TTC, y **Restaurar** recupera la fuente predeterminada. Puedes aplicar **Negrita**, **Cursiva** y **Contorno** por región.
5. Pulsa **Guardar**. Mika guarda la edición y actualiza la composición cuando la página se procesa. Si quieres conservar el contenido visible del original en un área, marca **Conservar la región original** y guarda.

**Añadir** crea un recuadro editable para texto omitido. Desmarca **Conservar la región original** si quieres incorporar su traducción. **Quitar** retira el recuadro del proyecto y **Deshacer** o **Rehacer** recorre el historial de la página. Si una página cambia al mismo tiempo que la editas, vuelve a revisar el contenido antes de guardar.

El visor **Detecciones** identifica en cian la primera pasada y en naranja las propuestas complementarias. Al apuntar a un polígono puedes ver el texto, el estado y el motivo de descarte cuando está disponible. **Máscaras y rotulación** muestra los contornos de limpieza y el área de las letras. **Fondo reconstruido** permite ver la limpieza antes de colocar la traducción. **Auditoría de página** muestra las zonas que podrían conservar tinta original o contener texto omitido. Para ajustar la limpieza, cambia **Ajuste de máscara** en **Edición**. [Efectos sonoros y texto artístico](EFECTOS_SONOROS.md)

**Ajustes → Modelo japonés–español** aplica un GGUF solo a ese par de idiomas. Los demás idiomas usan el modelo general. **Capas en GPU** permite fijar cuántas capas del traductor carga Vulkan. **Automático** deja decidir al motor y **0** carga los pesos en CPU. Con **Equivalencias de efectos…** puedes confirmar una variante para esta obra y elegir su estilo de adaptación desde **Efectos sonoros**.

Usa **Retraducir** para volver a traducir la región seleccionada o **Alternativa** para solicitar otra propuesta con un modelo GGUF. Guarda primero cualquier cambio de OCR. Estas acciones permiten sustituir una traducción manual en la región seleccionada. **Retraducir página** vuelve a procesar las traducciones automáticas de la página y conserva las correcciones manuales.

### Glosario y memoria narrativa

Para fijar un nombre o término, pulsa **Guardar par en el glosario** desde una región con ambos textos. En **Ajustes → Editar glosario de la obra**, también puedes escribir un par por línea con el formato `término = traducción`. El glosario está ligado a la obra y se aplica a las traducciones posteriores.

En **Ajustes → Editar memoria narrativa**, la sección **Escenas · Hipótesis del modelo y citas originales** aparece cuando hay escenas disponibles hasta la página seleccionada. Muestra el modelo, el texto original, los posibles interlocutores, la intención y la emoción. Un signo `?` indica que Mika dejó esa identidad sin determinar. Los nombres de intención y emoción pueden aparecer en inglés. Una hipótesis de escena no basta para confirmar un personaje.

También puedes registrar personajes, apodos, pronombres, relaciones, voz, escenas, eventos y dudas. Escribe una nota por línea con el formato `tipo | página | región | descripción`. La página y la región son opcionales. Anteponer `?` guarda una nota como duda. Mika usa las notas confirmadas junto con diálogos cercanos y referencias previas al traducir con GGUF. La sección **Referencias guardadas** muestra fragmentos y algunas declaraciones de nombres o pronombres detectadas en los diálogos.

```text
personaje | 2 | | Akira lleva la llave.
?relación | 3 | | Podrían ser hermanos.
```

## Ajustes y recursos

**Recursos → Diagnóstico del entorno** muestra información técnica y la presencia de los motores. **Limpiar temporales de render** se ofrece con el trabajo detenido y actúa sobre temporales del programa de más de cinco minutos.

El selector superior ofrece **Ligero**, **Equilibrado**, **Máxima calidad editorial automática** y **Nocturno**. Ligero favorece el ahorro de recursos y Nocturno permite más hilos de traducción. **Según el perfil** mantiene las reservas, los hilos, el contexto y las páginas vecinas del perfil. En **Páginas vecinas** ajustas cuántas páginas se consultan a cada lado.

| Motor | Comportamiento |
| --- | --- |
| **Automático** | Decide entre CPU y Vulkan. En máxima calidad conserva un traductor GGUF. En los demás perfiles puede elegir OPUS‑MT para japonés o inglés al español según el modelo seleccionado y la memoria disponible. |
| **GGUF en CPU** | Carga el modelo contextual en CPU con la reserva de RAM configurada. |
| **GGUF en Vulkan** | Solicita aceleración en GPU y necesita margen de RAM y VRAM. |
| **OPUS‑MT ligero** | Traduce por región en CPU de japonés o inglés al español. Aplica coincidencias exactas del glosario. Al elegir este motor se omiten el análisis de escenas y la revisión con Qwen. |

**Modelos instalados…** lista los GGUF locales. Para mantener la selección automática, deja vacíos los campos **Modelo GGUF** y **Modelo japonés–español** usando **Restaurar** en cada uno y pulsa **Aplicar ajustes**. Si eliges un traductor general de forma manual, también puede usarse para japonés cuando dejes vacío el campo específico. Los modelos Qwen de análisis se eligen en **Modelo editorial**. El archivo de visión se carga con su modelo compatible.

### Controles editoriales avanzados

**Análisis y revisión con IA local** viene activado para la traducción al español en máxima calidad y nocturno. **Modelo editorial → Automático** permite usar tamaños distintos durante el análisis de escenas y la revisión. Forzar **Qwen3.5 2B** o **Qwen3.5 4B** limita la selección a ese tamaño. Si faltan el modelo, el componente visual compatible o la memoria para una consulta, Mika puede registrar una excepción y continuar con los controles disponibles.

| Control | Inicial | Qué regula |
| --- | ---: | --- |
| **Diálogos por grupo** | 6 | Tamaño objetivo del grupo de análisis. Mika puede dividirlo según el texto y la memoria. Una página puede necesitar varios grupos. |
| **Segunda lectura semántica** | 1 | Permite recuperar más contexto o solicitar otra lectura de una región dudosa. También habilita la evaluación de una propuesta más breve si falta espacio. |
| **Recortes de recuperación** | 3 | Limita las zonas que se vuelven a leer para resolver dudas de OCR o recuperar texto omitido. |
| **Consultas visuales por página** | 1 | Limita las consultas con imagen a Qwen. Con cero se mantienen los controles de geometría y OCR. |
| **Recortes de OCR final** | 2 | Limita cuántas regiones de riesgo se leen en la imagen compuesta. |
| **Recomposiciones locales** | 3 | Limita los ensayos de recolocación o reparación de grupos afectados. |

Son límites de trabajo. En páginas sencillas pueden quedar intentos sin usar. Aumentarlos puede prolongar el procesamiento.

**Consultar OCR de Windows en recortes dudosos** añade una lectura opcional para regiones horizontales de baja confianza cuando Windows dispone del paquete OCR del idioma. Puedes consultar el candidato en **Edición**.

Al traducir al español, Mika comprueba si el modelo introdujo «vosotros» o «vuestro». En máxima calidad puede pedir una variante con «ustedes» y contrastarla con el original. Se conserva el voseo singular. La cantidad de avisos por sí sola no justifica sustituir el borrador.

Con una obra seleccionada, los ajustes de procesamiento se guardan para esa obra. La dirección de lectura y el idioma de origen se aplican al OCR pendiente. El tema, las notificaciones, el muestreo y la reanudación por recursos son preferencias generales.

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
- Los fondos complejos, el furigana, los efectos tipográficos y el texto pequeño pueden generar excepciones de revisión. El nombre de un personaje puede requerir una lectura escrita o una equivalencia respaldada por la obra. El formato CBR sigue fuera de los formatos de importación admitidos. Las mediciones de las pruebas corresponden a las muestras indicadas en cada informe. [Pruebas y resultados](PRUEBAS.md) · [Avance del proyecto](../PROGRESO.md)
