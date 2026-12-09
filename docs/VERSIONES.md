# Versiones y recuperación

## Primera versión recuperable

La etiqueta local `v0.1.0` apunta a `0dda778`, el estado de Mika anterior a la actualización integral propuesta el 9 de diciembre de 2026. Incluye código, pruebas, documentación, fuentes y manifiestos de instalación. La base de datos del estudio, los documentos importados, las exportaciones, los pesos y los entornos locales quedan fuera de Git. El repositorio se creó con este estado como primer punto recuperable.

| Copia | Contenido |
| --- | --- |
| `.backups/v0.1.0/mika-translator.bundle` | Historial del código hasta `v0.1.0`. Permite recuperar Git aunque se pierda la carpeta `.git`. |
| `.backups/v0.1.0/studio.db` | Copia consistente de SQLite con el esquema 8. Guarda obras activas y archivadas, OCR, traducciones, fichas, correcciones y ajustes. |

Se verificó la integridad del respaldo SQLite y se recuperó el código del bundle en una carpeta aislada. La copia recuperada coincidió con la etiqueta y pasó 28 pruebas de traducción y biblioteca. La suite completa del proyecto pasó 63 pruebas.

## Abrir una versión anterior junto a la actual

Ejecuta estos comandos en PowerShell desde el proyecto. La carpeta de destino debe ser nueva.

```powershell
git clone --branch main '.\.backups\v0.1.0\mika-translator.bundle' '..\Mika-v0.1.0'
git -C '..\Mika-v0.1.0' rev-parse --short HEAD
```

El resultado esperado es `0dda778`. La copia recuperada tiene sus propios archivos de instalación. Para probar con la biblioteca del punto de restauración, copia `studio.db` del respaldo a `.data` dentro de la copia recuperada **antes** de abrirla. Las referencias a originales y a imágenes compuestas siguen apuntando a los archivos de la instalación en la que se creó el respaldo. El archivo SQLite guarda esas referencias. Para transportar la biblioteca completa a otro disco, conserva también los originales y `.data/renders`.

Antes de una migración de SQLite, guarda un respaldo consistente con la API de copia de SQLite. Así, una aplicación anterior puede abrir su copia compatible sin tocar los datos de una versión posterior. [Instalación](INSTALACION.md) · [Arquitectura](ARQUITECTURA.md)
