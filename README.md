# Mika Translator · Manga Translation Studio

Aplicación de escritorio para Windows que importa obras ilustradas, reconoce su texto, lo traduce en el equipo y compone páginas editables. El destino inicial es español latinoamericano. El recorrido se probó con material sintético en inglés y japonés, incluido japonés horizontal y vertical.

## Iniciar

Abre **[INICIAR.bat](INICIAR.bat)**. Pulsa **Importar** o arrastra un PDF a la ventana. Selecciona la obra, pulsa **Iniciar** y revisa las páginas en **Comparar** o **Regiones OCR** conforme se publiquen. **Exportar** usa las páginas terminadas disponibles en ese momento.

Con clic derecho en una obra puedes elegir **Traducir desde cero…** o **Quitar de la biblioteca…**. **Vaciar biblioteca…** permite archivar todas las obras de una vez. La opción **Ajustes → Personajes…** guarda las grafías, el género y el tratamiento de cada personaje confirmado en la obra seleccionada.

La instalación de este equipo incluye Python x64, OCR local, Hy‑MT3 con llama.cpp, OPUS‑MT ligero, MI‑GAN para reconstrucción por región y Qwen3.5 como revisor experimental. Para preparar otro entorno o reconstruir este, usa `INSTALAR.bat`. Ejecuta `DIAGNOSTICO.bat -VerifyModel` para comprobar el equipo y verificar los modelos. `REPARAR.bat` reinstala las dependencias fijadas y verifica los componentes instalados. Para respaldar las obras trabajadas, conserva `.data` junto con sus originales.

## Motores de traducción

**Automático** en **Máxima calidad** conserva el GGUF contextual. En los otros perfiles puede usar OPUS‑MT INT8 para japonés e inglés hacia español cuando la RAM disponible es menor. El nombre del motor aparece durante el trabajo y queda registrado por región. Puedes elegir **GGUF en CPU**, **GGUF en Vulkan** u **OPUS‑MT ligero** en **Ajustes**. La activación de Vulkan depende del margen de RAM y VRAM y del soporte del binario local.

El motor ligero conserva el glosario de coincidencias exactas. Su traducción es por región. Para trabajar con el contexto de la obra, usa Hy‑MT3 y las notas de **Memoria narrativa**. En caso de presión crítica Mika guarda lo confirmado, cierra el proceso de trabajo y deja la obra en pausa.

## Documentación

- [Uso, importación, revisión y exportación](docs/USO.md)
- [Instalación, diagnóstico, reparación, procedencia y licencias](docs/INSTALACION.md)
- [Arquitectura, datos, procesos y mantenimiento](docs/ARQUITECTURA.md)
- [Pruebas reproducibles, mediciones y criterios de aceptación](docs/PRUEBAS.md)
- [Actualización de japonés y validación](docs/ACTUALIZACION_JAPONESA.md)
- [Efectos sonoros y texto artístico](docs/EFECTOS_SONOROS.md)
- [Versiones y recuperación](docs/VERSIONES.md)
- [Revisión de la propuesta de actualización integral](docs/REVISION_ACTUALIZACION.md)
- [Avance y trabajo pendiente](PROGRESO.md)

Las primeras pruebas usaron documentos generados por `tests/fixtures.py`. El reconocimiento, la traducción y edición se ejecutan localmente. Durante el procesamiento, llama.cpp abre un puerto autenticado en `127.0.0.1` para el proceso de Mika. Las descargas de dependencias y pesos se hacen en la instalación.
