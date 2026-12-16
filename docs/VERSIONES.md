# Versiones y recuperación

## Elegir qué copia abrir

La rama local `mika-editorial-final` se creó desde `bdadc08`, el mismo commit de la etiqueta `v0.2.0-rc.1`. La rama editorial tiene su propia carpeta de trabajo. Si ya tienes las dos copias preparadas, para volver a producción basta con pausar el trabajo editorial, esperar a que se liberen los modelos y abrir el `INICIAR.bat` de **Mika Translator - Producción**. Puedes volver a la rama editorial con el lanzador de su carpeta. El historial de ambas se conserva.

| Copia o referencia local | Cómo reconocerla |
| --- | --- |
| `mika-editorial-final` | Ofrece **Máxima calidad editorial automática**. Por defecto instala Qwen3.5 2B para analizar escenas, Qwen3.5 4B para revisar las traducciones y un proyector para cada tamaño de Qwen. |
| `mika-production` · `v0.2.0-rc.1` · `bdadc08` | Ofrece **Máxima calidad automática**. El traductor usa contexto cercano y reglas de memoria. La revisión experimental es opcional. |
| `actualizacion-integral` · `ca3d137` | Punto de partida de la copia de producción. |
| `v0.1.0` · `0dda778` | Primera versión recuperable anterior a la actualización integral. |

Cada carpeta usa su propio entorno y, por defecto, su propia biblioteca en `.data`. Si has personalizado `MIKA_DATA_DIR`, comprueba que apunta a una carpeta distinta para cada versión. Una biblioteca vacía en la rama editorial es normal en el primer arranque. Los cambios en los proyectos de una instalación quedan en esa biblioteca. [Guía de uso](USO.md) · [Evaluación de la rama editorial](EDITORIAL.md)

## Respaldo anterior a la rama editorial

En el equipo de desarrollo, la copia de producción guarda el respaldo previo en `.backups/antes-editorial-bdadc08/`. Estos archivos son locales y quedan fuera de Git.

| Archivo | Qué permite recuperar |
| --- | --- |
| `codigo.bundle` | Historial de Git en el punto de partida de la rama editorial. |
| `studio.db` | Instantánea de la biblioteca SQLite de producción, esquema 9, con sus ajustes y el trabajo guardado hasta el momento de la copia. |
| `manifest.json` | Información para identificar y comprobar el respaldo. |

**El código y la biblioteca se recuperan por separado.** Un respaldo de SQLite contiene textos y referencias a archivos privados. Consérvalo junto con los originales y los resultados de `.data/renders` en un lugar privado. Si necesitas consultar esa instantánea, usa una instalación compatible en una carpeta nueva. Antes de abrirla por primera vez, coloca allí una copia de la base como `.data/studio.db`. Mantén disponibles las rutas que figuran en la base. Conserva intacta la biblioteca de trabajo, que puede contener avances posteriores al respaldo.

### Recuperar el código de producción en otra carpeta

Si falta la copia preparada, abre PowerShell en una carpeta del repositorio local que conserve la etiqueta. El ejemplo crea una carpeta nueva en tu perfil de Windows. Elige otro nombre si ya existe.

```powershell
$destino = Join-Path $HOME 'Mika-produccion-recuperada'
git clone --no-hardlinks --branch v0.2.0-rc.1 . $destino
git -C $destino rev-parse --short HEAD
```

El resultado esperado es `bdadc08`. Si solo dispones del respaldo, desde la carpeta que contiene `codigo.bundle` consulta las referencias disponibles con `git bundle list-heads .\codigo.bundle`. Si incluye `refs/tags/v0.2.0-rc.1`, puedes recuperar esa misma versión con los siguientes comandos en lugar de los anteriores.

```powershell
$destino = Join-Path $HOME 'Mika-produccion-recuperada'
git clone --branch v0.2.0-rc.1 '.\codigo.bundle' $destino
git -C $destino rev-parse --short HEAD
```

Abre PowerShell en la nueva carpeta y usa el instalador incluido en esa versión. En `bdadc08`, para preparar PLaMo, Comic Text Detector y LaMa junto a la instalación base, ejecuta cada comando después de que el anterior termine correctamente.

```powershell
.\INSTALAR.bat -InstallJapaneseTranslator -InstallComicTextDetector -InstallLama
.\DIAGNOSTICO.bat -VerifyModel
.\INICIAR.bat
```

En la rama editorial, la [instalación predeterminada](INSTALACION.md) ya incluye esos componentes y los modelos Qwen. Usa siempre el entorno creado por el instalador de cada copia.

## Primera versión recuperable

La etiqueta local `v0.1.0` apunta a `0dda778`, el estado de Mika anterior a la actualización integral propuesta el 9 de diciembre de 2026. Incluye código, pruebas, documentación, fuentes y manifiestos de instalación. La base de datos del estudio, los documentos importados, las exportaciones, los pesos y los entornos locales quedan fuera de Git. El repositorio se creó con este estado como primer punto recuperable.

| Copia | Contenido |
| --- | --- |
| `.backups/v0.1.0/mika-translator.bundle` | Historial del código hasta `v0.1.0`. Permite recuperar Git aunque se pierda la carpeta `.git`. |
| `.backups/v0.1.0/studio.db` | Copia consistente de SQLite con el esquema 8. Guarda obras activas y archivadas, OCR, traducciones, fichas, correcciones y ajustes. |

Se verificó la integridad del respaldo SQLite y se recuperó el código del bundle en una carpeta aislada. La copia recuperada coincidió con la etiqueta y pasó 28 pruebas de traducción y biblioteca. La suite completa del proyecto pasó 63 pruebas.

## Copia de producción y respaldo previo

`v0.2.0-rc.1` identifica la candidata local de producción del 12 de diciembre. El acceso **Mika Translator - Producción** del escritorio de este equipo apunta a su `INICIAR.bat`. La carpeta de la copia debe mantenerse en su ubicación para que funcione el acceso. El código quedó respaldado en `.backups/v0.2.0-rc.1/codigo.bundle`. Conserva por separado las bibliotecas, las imágenes de entrada, los modelos y las exportaciones.

`mika-production` parte de `actualizacion-integral` en `ca3d137`. La etiqueta `v0.1.0` y la rama `actualizacion-integral` se conservan como puntos de recuperación. La copia de producción se preparó con sus propios `.venv`, `models` y `.data`, con una biblioteca inicialmente vacía.

| Archivo en la copia de producción | Contenido |
| --- | --- |
| `.backups/antes-de-produccion/codigo.bundle` | Historial completo del punto de partida, con las ramas `mika-production` y `actualizacion-integral` y la etiqueta `v0.1.0`. Se comprobó con `git bundle verify`. |
| `.backups/antes-de-produccion/studio-vigente.db` | Copia consistente de la biblioteca previa a producción, hecha con la API de respaldo de SQLite. Se comprobó con `PRAGMA quick_check`. |
| `.backups/antes-de-produccion/respaldo.json` | Esquema, recuentos de tablas y SHA-256 del archivo SQLite. |

Los respaldos están en la carpeta local `.backups`, ignorada por Git. La base guarda referencias a los originales y a los resultados de la ubicación previa. Para abrir el respaldo en otra copia con acceso a esas rutas, copia `studio-vigente.db` como `.data/studio.db` antes del primer arranque de esa copia. Usa una carpeta nueva para preservar las dos bibliotecas.

Para recuperar `actualizacion-integral` en una carpeta nueva desde la copia de producción, ejecuta lo siguiente en PowerShell. El commit esperado es `ca3d137`.

```powershell
git clone --branch actualizacion-integral '.\.backups\antes-de-produccion\codigo.bundle' '..\Mika-integral-recuperado'
git -C '..\Mika-integral-recuperado' rev-parse --short HEAD
```

## Abrir una versión anterior junto a la actual

Para recuperar `v0.1.0` desde el proyecto estable, ejecuta estos comandos en PowerShell. La carpeta de destino debe ser nueva.

```powershell
git clone --branch main '.\.backups\v0.1.0\mika-translator.bundle' '..\Mika-v0.1.0'
git -C '..\Mika-v0.1.0' rev-parse --short HEAD
```

El resultado esperado es `0dda778`. La copia recuperada tiene sus propios archivos de instalación. Para probar con la biblioteca del punto de restauración, copia `studio.db` del respaldo a `.data` dentro de la copia recuperada **antes** de abrirla. Las referencias a originales y a imágenes compuestas siguen apuntando a los archivos de la instalación en la que se creó el respaldo. El archivo SQLite guarda esas referencias. Para transportar la biblioteca completa a otro disco, conserva también los originales y `.data/renders`.

Antes de una migración de SQLite, guarda un respaldo consistente con la API de copia de SQLite. Así, una aplicación anterior puede abrir su copia compatible sin tocar los datos de una versión posterior. [Instalación](INSTALACION.md) · [Arquitectura](ARQUITECTURA.md)
