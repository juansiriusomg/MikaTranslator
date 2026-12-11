# Instalación y mantenimiento en Windows

Manga Translation Studio usa Python 3.12.16 x64, Qt 6.12 y binarios precompilados de llama.cpp. El equipo verificado usa Windows 10 IoT Enterprise LTSC 21H2, un Ryzen 5 3400G y una GeForce GTX 1650 de 4 GiB. Qt 6.12 admite Windows 10 x64 desde la versión 1809. [Plataformas compatibles de Qt](https://doc.qt.io/qt-6/windows.html)

## Primera instalación y arranque

Deja al menos 5 GiB libres para la primera instalación y abre PowerShell en la carpeta del proyecto. Mantén la conexión disponible durante las descargas iniciales. La instalación se ejecuta con prioridad inferior a la normal.

```powershell
.\INSTALAR.bat
.\DIAGNOSTICO.bat -VerifyModel
.\INICIAR.bat
```

- `INSTALAR.bat` prepara `.runtime`, instala el intérprete en `.runtime/python`, instala los paquetes fijados en `.venv` y guarda Hy-MT3 en `models`. También prepara los reconocedores OCR adicionales y los modelos ligeros. Una instalación posterior reutiliza los binarios, el caché y las descargas verificadas. [Bloqueo de dependencias](../requirements.txt)
- `DIAGNOSTICO.bat` muestra Windows, CPU, RAM, disco, la GPU NVIDIA, las versiones de paquetes, los recursos OCR adicionales y el estado de los motores y modelos. `-VerifyModel` verifica el SHA-256 de los traductores, el revisor y los modelos de reconstrucción presentes. Una diferencia de hash devuelve código de salida `1`. Los presupuestos de memoria de Vulkan y las cifras de NVIDIA se incluyen por separado porque cada interfaz los calcula de manera distinta.
- `INICIAR.bat` abre la aplicación desde el directorio del proyecto usando el intérprete `pythonw.exe` de `.venv`. Puedes abrirlo con doble clic después de instalar.

El entorno vive en la carpeta del proyecto y funciona con el usuario habitual. Los archivos de inicio usan `RemoteSigned` solo en su proceso de PowerShell para ejecutar los scripts locales. Los binarios de CPU y Vulkan están precompilados. El diagnóstico consulta la versión que anuncia el controlador NVIDIA y revisa por separado si `nvcc` está en `PATH`. [Políticas de ejecución de PowerShell](https://learn.microsoft.com/es-es/powershell/module/microsoft.powershell.core/about/about_execution_policies) · [Descargas de llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13079)

La traducción ligera usa OPUS-MT en CPU, con un modelo INT8 por par lingüístico. Están disponibles japonés e inglés con traducción directa al español. En este modo se traduce cada región por separado y se aplican las coincidencias exactas del glosario. Si falla la instalación de estos modelos opcionales, el instalador avisa y deja disponible Hy-MT3. `REPARAR.bat` vuelve a comprobar los modelos ligeros y conserva las licencias junto a los pesos en `models/opus-mt`. [OPUS-MT japonés–español](https://github.com/Helsinki-NLP/OPUS-MT-train/blob/master/models/ja-es/README.md) · [OPUS-MT inglés–español](https://github.com/Helsinki-NLP/Tatoeba-Challenge/blob/master/models/eng-spa/README.md)

El instalador agrega en `models/ocr` los reconocedores PP-OCRv5 para coreano y cirílico y los diccionarios de OpenCC para distinguir variantes del chino. También instala la rueda verificada de `py3langid` para identificar idiomas con un modelo local. Si una preparación complementaria falla, el instalador muestra una advertencia y puede terminar con código `0` cuando el entorno base está listo. Puedes reintentar los complementos con `REPARAR.bat`. [Recursos de RapidOCR](https://rapidai.github.io/RapidOCRDocs/main/en/model_list/) · [Diccionarios OpenCC](https://github.com/BYVoid/OpenCC/tree/ver.1.1.9/data/dictionary) · [py3langid](https://github.com/adbar/py3langid)

La instalación de la actualización japonesa añade SudachiPy y el diccionario pequeño a `.runtime/linguistics` con versiones y hashes fijados para Windows x64. El análisis toma evidencia morfológica de ese recurso local. Si falta, Mika usa sus reglas integradas. Puedes agregar lecturas candidatas con un archivo `JMnedict.xml.gz` obtenido de EDRDG. El comando siguiente construye el índice en la misma carpeta. [Dependencias fijadas](../scripts/requirements-japanese.txt) · [Documentación de JMnedict](https://www.edrdg.org/enamdict/enamdict_doc.html) · [Licencia EDRDG](https://www.edrdg.org/edrdg/licence.html)

```powershell
.\.venv\Scripts\python.exe -X utf8 -m app.japanese_lexicon 'C:\Ruta\JMnedict.xml.gz'
```

`INSTALAR.bat -InstallJapaneseTranslator` prepara opcionalmente PLaMo 3 Translate 2B Q4_K_M. Ocupa 1,81 GB en disco y se verifica por SHA‑256. Máxima calidad automática lo selecciona para japonés con destino español cuando está instalado. **Ajustes → Modelo japonés–español** conserva la selección explícita. Hy‑MT3 es el motor general. El archivo y sus condiciones de uso pertenecen a Preferred Networks. [Revisión de PLaMo](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF/tree/784723518cc5a92bdca184a79b4b9934c9543b2d) · [Licencia y usos permitidos](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF#license)

## Reparación

Cierra la aplicación antes de reparar para que Windows libere las bibliotecas y ejecutables que se van a sustituir.

```powershell
.\REPARAR.bat
.\DIAGNOSTICO.bat -VerifyModel
```

La reparación reinstala los paquetes fijados, restaura ambos motores desde sus archivos verificados y comprueba Hy-MT3, los reconocedores adicionales y la traducción ligera. También verifica PLaMo, Qwen, Comic Text Detector y LaMa cuando están instalados. Recupera un peso si su comprobación falla. Si encuentra un GGUF distinto en una de las rutas fijadas, lo conserva en `.runtime/downloads` con un nombre fechado al colocar el archivo verificado. Los proyectos, los originales, las traducciones y las bases de datos se conservan.

## Procedencia e integridad

El instalador comprueba SHA-256 de los archivos descargados antes de usarlos. `uv` verifica las ruedas con los hashes de `requirements.txt` y obtiene la compilación de Python de su catálogo de intérpretes administrados. [Publicación de uv 0.13.13](https://github.com/astral-sh/uv/releases/tag/0.13.13) · [Distribución de Python de Astral](https://github.com/astral-sh/python-build-standalone)

| Archivo | SHA-256 |
| --- | --- |
| `uv-x86_64-pc-windows-msvc.zip` 0.13.13 | `b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a` |
| `llama-b13079-bin-win-cpu-x64.zip` | `a34830c6a18f9a3409eebf5ad83d64d06acb74e252612a26b9e10cf4f0f36451` |
| `llama-b13079-bin-win-vulkan-x64.zip` | `25a2dab9aefb5b46b4585479b9e8683fd0ff68f43ad06ba41639383a6fc1ec2e` |
| `Hy-MT3-1.8B-Q4_K_M.gguf` | `bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942` |
| `Qwen3.5-2B-Q4_K_M.gguf` (opcional) | `aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223` |
| `korean_PP-OCRv5_rec_mobile.onnx` | `cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b` |
| `cyrillic_PP-OCRv5_rec_mobile.onnx` | `90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711` |
| `STCharacters.txt` de OpenCC 1.1.9 | `ed1d268e0ad028511dcf5b0089faed0a980ad332449ec11d481ceefde6879f41` |
| `TSCharacters.txt` de OpenCC 1.1.9 | `6b5a0a799bea2bb22c001f635eaa3fc2904310f0c08addbff275477a80ecf09a` |
| `py3langid-0.4.0-py3-none-any.whl` | `c25bd038147951ba3a89efe9ec12cc7d2116cb6f311ff8af84ade398a8bc0616` |
| OPUS-MT JA→ES `opus-2020-01-16.zip` | `e75f9b1b950e5ea1daa9de17fa479df32e9403eddd48b55bdc1391b781838b81` |
| OPUS-MT EN→ES `opus-2021-02-19.zip` | `f76bd91280deb275a36ccee61c1069e7808badd3e19ac73f0def08f18aaf896d` |
| CTranslate2 4.9.2, rueda de Python 3.12 para Windows x64 | `a934e7de1423696b7e880e946688829eecee9281e511cc183ee1301a9e23b969` |
| SentencePiece 0.2.3, rueda de Python 3.12 para Windows x64 | `972af959c63cde446210a8935524806820c253afa4b0a97d83c206b857085f44` |

Los pesos de traducción provienen del repositorio de Tencent y se descargan desde la revisión `02969629feae5b30a9c084179517a5de188f8862`. El archivo ocupa 1.348.432.160 bytes. [Revisión y licencia del modelo](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/tree/02969629feae5b30a9c084179517a5de188f8862)

## Revisión lingüística experimental

El modelo opcional de revisión es `models/Qwen3.5-2B-Q4_K_M.gguf`, una cuantización de 1.280.835.840 bytes de Qwen3.5 2B publicada por Unsloth en la revisión `f6d5376be1edb4d416d56da11e5397a961aca8ae`. El modelo original y la cuantización usan Apache 2.0. [Modelo original](https://huggingface.co/Qwen/Qwen3.5-2B) · [Descarga fijada de la cuantización](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf)

Para agregarlo, ejecuta `INSTALAR.bat` con la opción `-InstallReviewer`. El instalador comprueba primero si el archivo coincide con el SHA-256 de la tabla. Cuando debe descargarlo, comprueba que haya 2 GiB libres. `REPARAR.bat -InstallReviewer` también permite agregarlo a una instalación existente. Un fallo al instalar o verificar el revisor solicitado devuelve código `1`.

```powershell
.\INSTALAR.bat -InstallReviewer
.\DIAGNOSTICO.bat -VerifyModel
```

El revisor usa el motor local en CPU con el traductor descargado. Puede recibir un GGUF compatible en `reviewer_model_path`. Las correcciones requieren una justificación y una cita comprobada del diálogo, del contexto incluido en la consulta o del glosario pertinente. Las respuestas incompletas o sin evidencia verificable conservan la traducción inicial.

En tres diálogos sintéticos, Qwen devolvió JSON válido y conservó correctamente una traducción fiel. Pasó por alto una omisión en inglés y devolvió evidencia inválida para una corrección de género en japonés. Por ello, el revisor sigue en evaluación. La prueba comenzó con 4656 MiB libres de RAM, registró un mínimo de 2446 MiB y un máximo muestreado de 1952 MiB residentes del proceso. La carga tomó 2,56 s y las consultas entre 10,38 y 18,86 s. El proceso terminó al cerrar el revisor.

## Reconstrucción de fondos

El instalador prepara `models/inpaint/migan_pipeline_v2.onnx`, de 28 079 181 bytes, con SHA-256 `6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b`. Conserva el aviso MIT en el mismo directorio. El modelo se usa desde ONNX Runtime en CPU. Máxima calidad automática lo considera cuando la reparación clásica del recorte resulta insuficiente. Se descarga el artefacto de inferencia de la revisión fijada. [Pesos oficiales publicados por el primer autor](https://huggingface.co/andraniksargsyan/migan/tree/406830d0fa60666da0071c342ad2fbc8f30c5c64) · [Licencia de los pesos](https://github.com/Picsart-AI-Research/MI-GAN/blob/main/LICENSE-WEIGHTS)

Puedes añadir el detector de máscaras Comic Text Detector con `INSTALAR.bat -InstallComicTextDetector`. Ocupa 94 669 756 bytes. El instalador conserva su licencia GPL 3.0 y verifica SHA‑256 `1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f`. La detección se ejecuta en CPU cuando una edición de fondo complejo autorizada necesita una máscara adicional y existen polígonos OCR para delimitarla. `REPARAR.bat` vuelve a verificar el modelo si ya está instalado. [Publicación de pesos](https://github.com/zyddnys/manga-image-translator/releases/tag/beta-0.2.1) · [Licencia de la publicación](https://github.com/zyddnys/manga-image-translator/blob/162c05a0e6bd9c6170157b64b216f5a0f28196a2/LICENSE)

LaMa se añade con `INSTALAR.bat -InstallLama`. El peso local `models/inpaint/lama_fp32.onnx` ocupa 208 044 816 bytes. La revisión Apache 2.0 está fijada a `c3c0c9e468934d62e79c329e35d82dd09ff8c444` y SHA‑256 `1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6`. Mika lo usa en CPU y dispone mosaicos de 512 px en recortes grandes. [Publicación de LaMa ONNX](https://huggingface.co/Carve/LaMa-ONNX/tree/c3c0c9e468934d62e79c329e35d82dd09ff8c444)

Para preparar el mismo conjunto que usa la rama de producción en este equipo, ejecuta desde su carpeta.

```powershell
.\INSTALAR.bat -InstallJapaneseTranslator -InstallComicTextDetector -InstallLama
.\DIAGNOSTICO.bat -VerifyModel
```

## Licencias de los componentes

- **Rotulación.** Comic Neue Bold e Italic se incluyen bajo SIL Open Font License 1.1. Los archivos proceden de la revisión `6b14a9ece26ffab0a37c9a697faf75b36f31f883` de Google Fonts. El [aviso distribuido](../assets/fonts/OFL.txt) acompaña a los archivos. [Proyecto de la fuente](https://github.com/crozynski/comicneue)

- **División silábica.** Pyphen 0.19.0 se instala con el hash fijado. El diccionario español incluido conserva las licencias GPL 3+, LGPL 3+ y MPL 1.1+ declaradas por su distribución. [Pyphen](https://pyphen.org/) · [Procedencia y licencias del diccionario español](https://github.com/Kozea/Pyphen/blob/main/pyphen/dictionaries/README_hyph_es.txt)
- **Traducción.** llama.cpp usa MIT y Tencent publica estos pesos Hy-MT3 bajo Apache 2.0. [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/b13079/LICENSE) · [Hy-MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/blob/02969629feae5b30a9c084179517a5de188f8862/LICENSE.txt)
- **Traducción ligera.** Los dos archivos originales de Helsinki-NLP incluyen CC BY 4.0. El instalador conserva la licencia y atribución de cada archivo y convierte los pesos a INT8 con CTranslate2 (MIT). SentencePiece usa Apache 2.0. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [CTranslate2](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE) · [SentencePiece](https://github.com/google/sentencepiece/blob/master/LICENSE)
- **OCR e idiomas.** RapidOCR usa Apache 2.0 y documenta la atribución de los pesos PP-OCR incluidos. ONNX Runtime usa MIT y OpenCV usa Apache 2.0. Los diccionarios de OpenCC y el identificador py3langid mantienen la licencia y los avisos de sus proyectos. [RapidOCR y atribución de pesos](https://rapidai.github.io/RapidOCRDocs/main/en/model_licenses/) · [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) · [OpenCV](https://opencv.org/license/) · [OpenCC](https://github.com/BYVoid/OpenCC/blob/ver.1.1.9/LICENSE) · [py3langid](https://github.com/adbar/py3langid)
- **Interfaz, PDF e imágenes.** Qt for Python ofrece licencias libres LGPL/GPL y licencia comercial. pypdfium2 documenta las licencias de su código y de los binarios PDFium que incluye. Pillow incluye su licencia de tipo MIT. [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) · [pypdfium2 y PDFium](https://pypdfium2.readthedocs.io/en/stable/readme.html#licensing) · [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE)
- **Supervisión.** Consulta los avisos de psutil y las condiciones de las bibliotecas de administración de NVIDIA si preparas un paquete redistribuible. Los paquetes del entorno virtual conservan sus avisos y licencias. [psutil](https://github.com/giampaolo/psutil/blob/master/LICENSE) · [nvidia-ml-py](https://pypi.org/project/nvidia-ml-py/)

## Problemas frecuentes

| Síntoma | Comprobación |
| --- | --- |
| Se interrumpe una descarga | Vuelve a ejecutar el comando y conserva `-InstallReviewer` si estabas agregando el revisor. Las descargas con `curl` pueden reanudar un parcial si el servidor lo admite. Los complementos de Python vuelven a descargar los recursos incompletos. Ambas rutas validan el archivo completo. |
| Falla una comprobación SHA-256 | Ejecuta `REPARAR.bat` desde la carpeta del proyecto. El instalador comprueba también las descargas en caché y vuelve a descargar las que presenten diferencias. |
| Falta una DLL al cargar ONNX Runtime | Revisa el diagnóstico y el requisito de Visual C++ x64 de ONNX Runtime. [Requisitos oficiales](https://onnxruntime.ai/docs/install/) |
| El motor Vulkan no enumera la GTX 1650 o hay presión de VRAM | Usa la opción CPU disponible en la aplicación. `DIAGNOSTICO.bat` comprueba ambos ejecutables instalados. |
| Windows mantiene un archivo de `.venv` o del motor abierto durante la reparación | Cierra la aplicación y vuelve a intentar la reparación. |
