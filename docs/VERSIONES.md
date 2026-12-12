# Versiones y recuperación

## Primera versión recuperable

La etiqueta local `v0.1.0` apunta a `0dda778`, el estado de Mika anterior a la actualización integral propuesta el 9 de diciembre de 2026. Incluye código, pruebas, documentación, fuentes y manifiestos de instalación. La base de datos del estudio, los documentos importados, las exportaciones, los pesos y los entornos locales quedan fuera de Git. El repositorio se creó con este estado como primer punto recuperable.

| Copia | Contenido |
| --- | --- |
| `.backups/v0.1.0/mika-translator.bundle` | Historial del código hasta `v0.1.0`. Permite recuperar Git aunque se pierda la carpeta `.git`. |
| `.backups/v0.1.0/studio.db` | Copia consistente de SQLite con el esquema 8. Guarda obras activas y archivadas, OCR, traducciones, fichas, correcciones y ajustes. |

Se verificó la integridad del respaldo SQLite y se recuperó el código del bundle en una carpeta aislada. La copia recuperada coincidió con la etiqueta y pasó 28 pruebas de traducción y biblioteca. La suite completa del proyecto pasó 63 pruebas.

## Copia de producción y respaldo previo

`v0.2.0-rc.1` identifica la candidata local de producción del 12 de diciembre. El acceso **Mika Translator - Producción** del escritorio de este equipo apunta a su `INICIAR.bat`. La carpeta de la copia debe mantenerse en su ubicación para que funcione el acceso. El código quedó respaldado en `.backups/v0.2.0-rc.1/codigo.bundle`. Conserva por separado las bibliotecas, las imágenes de entrada, los modelos y las exportaciones.

`mika-production` parte de `actualizacion-integral` en `ca3d137`. La etiqueta `v0.1.0` y la rama `actualizacion-integral` se conservan como puntos de recuperación. Abre el `INICIAR.bat` de la carpeta correspondiente a la versión que quieres usar. La copia de producción tiene sus propios `.venv`, `models` y `.data`, con una biblioteca vacía antes de importar.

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
