# Mika Translator · Manga Translation Studio

Mika traduce y rotula obras ilustradas en Windows. Puedes importar un PDF, un CBZ o imágenes, consultar cada página junto al original y exportar el resultado. El idioma de destino predeterminado es el español latinoamericano.

Esta guía corresponde a la rama local **`mika-editorial-final`**, creada a partir de `bdadc08` (`v0.2.0-rc.1`). La copia de producción conserva su propio lanzador y su biblioteca. [Diferencias entre versiones y recuperación](docs/VERSIONES.md)

## Abrir Mika

Si la copia editorial ya está instalada, abre **[INICIAR.bat](INICIAR.bat)** en su carpeta. Para una copia nueva en Windows x64, reserva unos 15 GiB libres más el espacio de las obras. Necesitas conexión para la descarga inicial. Abre PowerShell en la carpeta del proyecto y ejecuta cada comando cuando el anterior termine sin errores.

```powershell
.\INSTALAR.bat
.\DIAGNOSTICO.bat -VerifyModel -InstallEditorial
.\INICIAR.bat
```

`INSTALAR.bat` prepara por defecto Python, los motores de OCR y traducción, los dos modelos Qwen con sus respectivos proyectores visuales, Comic Text Detector, MI-GAN y LaMa. Puedes consultar la selección con `.\INSTALAR.bat -PlanOnly` antes de descargar. Para recuperar el conjunto completo, cierra Mika y ejecuta `.\REPARAR.bat -InstallEditorial`. [Instalación, opciones y licencias](docs/INSTALACION.md)

## Traducir una obra

1. Pulsa **Importar**, elige **Carpeta** o arrastra un archivo a la ventana. Mantén el original en su ubicación. Si la obra se lee de izquierda a derecha, cambia **Ajustes → Lectura** y pulsa **Aplicar ajustes** antes de empezar.
2. Selecciona la obra, deja **Máxima calidad editorial automática** y pulsa **Iniciar**. Con **Edición natural**, Mika da prioridad a los diálogos y conserva algunos elementos secundarios. **Traducción exhaustiva** intenta adaptar también esos textos.
3. Abre **Comparar** para ver las páginas guardadas. El porcentaje muestra el avance del procesamiento. Si una página indica **Requiere revisión**, abre **Resumen de revisión** para consultar los motivos agrupados. Puedes pausar y reanudar desde el último avance guardado.
4. Pulsa **Exportar**. Los formatos PDF, CBZ e imágenes incluyen las páginas ya compuestas. Comprueba cuántas hay antes de exportar una obra completa.

Para empezar de nuevo, haz clic derecho en una obra detenida y elige **Traducir desde cero…**. La versión anterior queda archivada. **Quitar de la biblioteca…** y **Vaciar biblioteca…** también permiten recuperar las obras desde **Obras archivadas…**.

![Studio compara la primera página de la historia de prueba con el resultado en español](docs/validacion/studio.png)

## Qué modelo interpreta y revisa la historia

En el perfil predeterminado con destino español, los modelos locales se ejecutan por turnos. La selección automática depende de los archivos instalados y de la memoria disponible.

| Etapa | Función |
| --- | --- |
| Análisis narrativo | **Qwen3.5 2B** analiza diálogos cercanos y propone interlocutores, intención y continuidad entre globos. Puedes consultar sus hipótesis y citas en **Ajustes → Editar memoria narrativa**. |
| Traducción | **PLaMo 3 Translate 2B** traduce del japonés al español. **Hy-MT3 1.8B** es el motor general, incluido el inglés. |
| Revisión bilingüe | Mika prefiere **Qwen3.5 4B** para comparar el borrador con el original y valorar alternativas. Puede recurrir a 2B. También revisa diálogos sin avisos previos. |
| Supervisión visual | El programa comprueba el encaje, las colisiones y los cambios en la imagen. Puede consultar a **Qwen3.5 4B o 2B con su proyector visual** sobre recortes difíciles y comprobar una nueva composición. |

Una referencia ambigua puede seguir mal interpretada tras la revisión. Cuando la obra confirma un nombre, género o tratamiento, puedes registrarlo en **Ajustes → Personajes…**. El [informe editorial](docs/EDITORIAL.md) explica qué se ha medido y qué errores persisten.

## Datos locales

El OCR, la traducción y la edición se ejecutan en tu equipo. Durante la inferencia con GGUF, llama.cpp utiliza un puerto autenticado en `127.0.0.1`. Cada instalación usa por defecto su propia carpeta `.data`. Para respaldar el trabajo, conserva esa carpeta, los originales y las exportaciones. Mantén los documentos, las bases de datos y las copias de seguridad fuera de cualquier repositorio público.

## Documentación

- [Uso, importación, revisión y exportación](docs/USO.md)
- [Instalación, diagnóstico, reparación y licencias](docs/INSTALACION.md)
- [Modelos, evaluación narrativa y resultados editoriales](docs/EDITORIAL.md)
- [Criterios editoriales, tipografía y símbolos](docs/ESTILO_EDITORIAL.md)
- [Ajuste del texto al globo y comparaciones visuales](docs/COMPOSICION_EDITORIAL.md)
- [Supervisión visual y correcciones locales](docs/SUPERVISION_VISUAL.md)
- [Arquitectura, datos, procesos y mantenimiento](docs/ARQUITECTURA.md)
- [Pruebas reproducibles, mediciones y criterios de aceptación](docs/PRUEBAS.md)
- [Actualización de japonés y validación](docs/ACTUALIZACION_JAPONESA.md)
- [Efectos sonoros y texto artístico](docs/EFECTOS_SONOROS.md)
- [Versiones y recuperación](docs/VERSIONES.md)
- [Revisión de la propuesta de actualización integral](docs/REVISION_ACTUALIZACION.md)
- [Avance y trabajo pendiente](PROGRESO.md)
