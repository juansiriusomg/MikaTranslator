# Instalación y mantenimiento en Windows

Manga Translation Studio usa Python 3.12.16 x64, Qt 6.12 y binarios precompilados de llama.cpp. El equipo verificado usa Windows 10 IoT Enterprise LTSC 21H2, un Ryzen 5 3400G y una GeForce GTX 1650 de 4 GiB. Qt 6.12 admite Windows 10 x64 desde la versión 1809. [Plataformas compatibles de Qt](https://doc.qt.io/qt-6/windows.html)

## Primera instalación y arranque

Abre PowerShell en la carpeta del proyecto. Para una instalación completa desde cero se recomiendan 15 GiB libres más el espacio de las obras. Los seis GGUF suman 8.518.059.808 bytes (7,93 GiB). El instalador reserva otros 4 GiB al comprobar el espacio antes de instalar Python. El entorno, las descargas en caché y las copias de pesos sustituidos pueden necesitar espacio adicional. Mantén la conexión disponible durante las descargas iniciales. La instalación se ejecuta con prioridad inferior a la normal.

```powershell
.\INSTALAR.bat
.\DIAGNOSTICO.bat -VerifyModel
.\INICIAR.bat
```

- `INSTALAR.bat` prepara `.runtime`, instala el intérprete en `.runtime/python`, instala los paquetes fijados en `.venv` y prepara en `models` Hy-MT3, PLaMo, Qwen3.5 de 2B y 4B, sus dos proyectores visuales, MI-GAN, Comic Text Detector y LaMa. También instala los reconocedores OCR adicionales, la morfología japonesa e intenta preparar los modelos ligeros. Una instalación posterior reutiliza los binarios, el caché y las descargas verificadas. [Bloqueo de dependencias](../requirements.txt)
- `DIAGNOSTICO.bat` muestra Windows, CPU, RAM, disco, la GPU NVIDIA, las versiones de paquetes, los recursos OCR adicionales y el estado de los motores y modelos. `-VerifyModel` comprueba SHA-256 de los GGUF, los cuatro recursos OCR externos y los ONNX de reconstrucción presentes. Devuelve `1` ante diferencias, tamaño incorrecto o ausencia de un componente obligatorio del perfil. Comprueba la presencia de Sudachi y su diccionario en la instalación completa. `-ModelsOnly` omite consultas del sistema, Python y motores. El diagnóstico no abre documentos ni ejecuta inferencias. Los presupuestos de memoria de Vulkan y las cifras de NVIDIA se incluyen por separado porque cada interfaz los calcula de manera distinta.
- `INICIAR.bat` abre la aplicación desde el directorio del proyecto usando el intérprete `pythonw.exe` de `.venv`. Puedes abrirlo con doble clic después de instalar.

El entorno vive en la carpeta del proyecto y funciona con el usuario habitual. Los archivos de inicio usan `RemoteSigned` solo en su proceso de PowerShell para ejecutar los scripts locales. Los binarios de CPU y Vulkan están precompilados. El diagnóstico consulta la versión que anuncia el controlador NVIDIA y revisa por separado si `nvcc` está en `PATH`. [Políticas de ejecución de PowerShell](https://learn.microsoft.com/es-es/powershell/module/microsoft.powershell.core/about/about_execution_policies) · [Descargas de llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13079)

## Elección de componentes

Sin argumentos, `INSTALAR.bat` prepara **Máxima calidad editorial automática**. Para ver el plan en JSON antes de descargar, usa `.\INSTALAR.bat -PlanOnly`. La propiedad `ModelBytes` suma los tamaños de los GGUF seleccionados y no descuenta los archivos presentes. La opción también funciona con `REPARAR.bat`.

| Opción | Componentes |
| --- | --- |
| `-InstallEditorial` | Fuerza el conjunto completo, incluso al actualizar una instalación anterior. |
| `-Minimal` | Base con Hy-MT3, OCR, Sudachi, MI-GAN y el intento de instalación de OPUS-MT. Omite PLaMo, Qwen, CTD y LaMa. |
| `-InstallJapaneseTranslator` | Añade PLaMo a la base. |
| `-InstallReviewer` | Añade Qwen3.5 2B textual a la base. |
| `-InstallVisualDirector` | Añade Qwen3.5 4B y el proyector visual correspondiente. |
| `-InstallComicTextDetector` y `-InstallLama` | Añaden sus respectivos complementos a la base. |

Las opciones individuales pueden combinarse. Por ejemplo, `.\INSTALAR.bat -InstallJapaneseTranslator -InstallReviewer` instala traducción japonesa y análisis textual ligero. `-Minimal` y `-InstallEditorial` son incompatibles. Reducir los componentes no elimina pesos que ya tengas en disco. Si eliges una instalación mínima y quieres prescindir del análisis editorial de Qwen, usa el perfil Equilibrado o desactiva el análisis con IA local en Ajustes. Sin un modelo compatible y con la revisión activada, el perfil editorial registra una excepción.

```powershell
.\INSTALAR.bat -PlanOnly
.\DIAGNOSTICO.bat -ModelsOnly -VerifyModel -InstallEditorial
```

## OCR, modelos ligeros y traducción

La traducción ligera usa OPUS-MT en CPU, con un modelo INT8 por par lingüístico. Están disponibles japonés e inglés con traducción directa al español. En este modo se traduce cada región por separado y se aplican las coincidencias exactas del glosario. Si falla la instalación de estos modelos opcionales, el instalador avisa y deja disponible Hy-MT3. `REPARAR.bat` vuelve a comprobar los modelos ligeros y conserva las licencias junto a los pesos en `models/opus-mt`. [OPUS-MT japonés–español](https://github.com/Helsinki-NLP/OPUS-MT-train/blob/master/models/ja-es/README.md) · [OPUS-MT inglés–español](https://github.com/Helsinki-NLP/Tatoeba-Challenge/blob/master/models/eng-spa/README.md)

El instalador agrega en `models/ocr` los reconocedores PP-OCRv5 para coreano y cirílico y los diccionarios de OpenCC para distinguir variantes del chino. También instala la rueda verificada de `py3langid` para identificar idiomas con un modelo local. En el perfil completo, si falla el OCR adicional, Sudachi o la reconstrucción solicitada, el instalador indica qué falta y termina con código `1`. Los complementos opcionales fallidos, como OPUS-MT, producen una advertencia. Puedes reintentar los complementos con `REPARAR.bat`. [Recursos de RapidOCR](https://rapidai.github.io/RapidOCRDocs/main/en/model_list/) · [Diccionarios OpenCC](https://github.com/BYVoid/OpenCC/tree/ver.1.1.9/data/dictionary) · [py3langid](https://github.com/adbar/py3langid)

La instalación de la actualización japonesa añade SudachiPy y el diccionario pequeño a `.runtime/linguistics` con versiones y hashes fijados para Windows x64. El análisis toma evidencia morfológica de ese recurso local. Si falta, Mika usa sus reglas integradas. Puedes agregar lecturas candidatas con un archivo `JMnedict.xml.gz` obtenido de EDRDG. El comando siguiente construye el índice en la misma carpeta. [Dependencias fijadas](../scripts/requirements-japanese.txt) · [Documentación de JMnedict](https://www.edrdg.org/enamdict/enamdict_doc.html) · [Licencia EDRDG](https://www.edrdg.org/edrdg/licence.html)

```powershell
.\.venv\Scripts\python.exe -X utf8 -m app.japanese_lexicon 'C:\Ruta\JMnedict.xml.gz'
```

El perfil editorial incluye PLaMo 3 Translate 2B Q4_K_M. Ocupa 1,81 GB en disco y se verifica por SHA‑256. Máxima calidad editorial automática lo selecciona para japonés con destino español cuando está instalado. **Ajustes → Modelo japonés–español** conserva la selección explícita. Hy‑MT3 es el motor general. Preferred Networks lo publica bajo PLaMo Community License. La ficha admite uso personal y no comercial gratuito sin registro previo. Para uso comercial se aplican otras condiciones. [Revisión de PLaMo](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF/tree/784723518cc5a92bdca184a79b4b9934c9543b2d) · [Licencia y usos permitidos](https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF#license)

## Reparación

Cierra la aplicación antes de reparar para que Windows libere las bibliotecas y ejecutables que se van a sustituir.

```powershell
.\REPARAR.bat
.\DIAGNOSTICO.bat -VerifyModel
```

La reparación reinstala los paquetes fijados, restaura ambos motores desde sus archivos verificados y comprueba Hy-MT3, el OCR adicional y la traducción ligera. También recupera los componentes pedidos en `.runtime/installation-components.txt`, incluso si se perdió un archivo. El instalador guarda esa lista antes de las descargas. En una instalación anterior con Hy-MT3 y sin lista, `REPARAR.bat` conserva la selección que encuentra en disco. Si hay un Qwen3.5 4B o su proyector, verifica ambos. Cuando una reparación incluye los dos modelos Qwen, también recupera el proyector ligero. Para actualizar al conjunto completo o reconstruir una lista dañada usa `REPARAR.bat -InstallEditorial`. Recupera un peso si su comprobación falla. Si encuentra un GGUF distinto en una de las rutas fijadas, lo conserva en `.runtime/downloads` con un nombre fechado al colocar el archivo verificado. Los proyectos, los originales, las traducciones y las bases de datos se conservan.

## Procedencia e integridad

El instalador comprueba SHA-256 de los archivos descargados antes de usarlos. `uv` verifica las ruedas con los hashes de `requirements.txt` y obtiene la compilación de Python de su catálogo de intérpretes administrados. [Publicación de uv 0.13.13](https://github.com/astral-sh/uv/releases/tag/0.13.13) · [Distribución de Python de Astral](https://github.com/astral-sh/python-build-standalone)

| Archivo | SHA-256 |
| --- | --- |
| `uv-x86_64-pc-windows-msvc.zip` 0.13.13 | `b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a` |
| `llama-b13079-bin-win-cpu-x64.zip` | `a34830c6a18f9a3409eebf5ad83d64d06acb74e252612a26b9e10cf4f0f36451` |
| `llama-b13079-bin-win-vulkan-x64.zip` | `25a2dab9aefb5b46b4585479b9e8683fd0ff68f43ad06ba41639383a6fc1ec2e` |
| `Hy-MT3-1.8B-Q4_K_M.gguf` | `bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942` |
| `plamo-3-translate-2b-Q4_K_M.gguf` | `1ffd9073afcc70e35ccc942428aa2b73d7aa2b9ea779bf504b775369e0276c13` |
| `Qwen3.5-2B-mmproj-F16.gguf` | `7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7` |
| `Qwen3.5-4B-Q4_K_M.gguf` | `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4` |
| `Qwen3.5-4B-mmproj-F16.gguf` | `cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864` |
| `Qwen3.5-2B-Q4_K_M.gguf` | `aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223` |
| `korean_PP-OCRv5_rec_mobile.onnx` | `cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b` |
| `cyrillic_PP-OCRv5_rec_mobile.onnx` | `90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711` |
| `STCharacters.txt` de OpenCC 1.1.9 | `ed1d268e0ad028511dcf5b0089faed0a980ad332449ec11d481ceefde6879f41` |
| `TSCharacters.txt` de OpenCC 1.1.9 | `6b5a0a799bea2bb22c001f635eaa3fc2904310f0c08addbff275477a80ecf09a` |
| `py3langid-0.4.0-py3-none-any.whl` | `c25bd038147951ba3a89efe9ec12cc7d2116cb6f311ff8af84ade398a8bc0616` |
| OPUS-MT JA→ES `opus-2020-01-16.zip` | `e75f9b1b950e5ea1daa9de17fa479df32e9403eddd48b55bdc1391b781838b81` |
| OPUS-MT EN→ES `opus-2021-02-19.zip` | `f76bd91280deb275a36ccee61c1069e7808badd3e19ac73f0def08f18aaf896d` |
| CTranslate2 4.9.2, rueda de Python 3.12 para Windows x64 | `a934e7de1423696b7e880e946688829eecee9281e511cc183ee1301a9e23b969` |
| SentencePiece 0.2.3, rueda de Python 3.12 para Windows x64 | `972af959c63cde446210a8935524806820c253afa4b0a97d83c206b857085f44` |

Los pesos del traductor general Hy-MT3 provienen del repositorio de Tencent y se descargan desde la revisión `02969629feae5b30a9c084179517a5de188f8862`. El archivo ocupa 1.348.432.160 bytes. [Revisión y licencia del modelo](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/tree/02969629feae5b30a9c084179517a5de188f8862)

## Qwen3.5 para escenas, revisión y visión

La carpeta `models` contiene dos cuantizaciones Q4_K_M de Unsloth. Tanto los [originales de 2B](https://huggingface.co/Qwen/Qwen3.5-2B) y [4B](https://huggingface.co/Qwen/Qwen3.5-4B) como las distribuciones [GGUF de 2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF) y [GGUF de 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) declaran Apache 2.0.

| Recurso | Tamaño en bytes | Procedencia |
| --- | ---: | --- |
| `Qwen3.5-2B-Q4_K_M.gguf` | 1.280.835.840 | [Revisión de 2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| `Qwen3.5-2B-mmproj-F16.gguf` | 668.227.264 | [Proyector F16 de 2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| `Qwen3.5-4B-Q4_K_M.gguf` | 2.740.937.888 | [Revisión de 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| `Qwen3.5-4B-mmproj-F16.gguf` | 672.423.616 | [Archivo remoto mmproj-F16.gguf de la misma revisión](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |

El proyector se guarda con el prefijo del modelo para impedir confundirlo con el de otra variante. El perfil completo instala ambos proyectores. Con `-InstallReviewer` se instala únicamente el modelo textual de 2B junto a la base. En Ajustes puedes elegir el modelo editorial. En automático, Mika usa los pesos disponibles según el trabajo y el margen de memoria. La traducción, la revisión y las consultas visuales se ejecutan en fases separadas. La verificación de los archivos comprueba su integridad. Las pruebas de inferencia y el análisis del rendimiento se describen en [Pruebas](PRUEBAS.md).

## Reconstrucción de fondos

El instalador prepara `models/inpaint/migan_pipeline_v2.onnx`, de 28 079 181 bytes, con SHA-256 `6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b`. Conserva el aviso MIT en el mismo directorio. El modelo se usa desde ONNX Runtime en CPU. Máxima calidad editorial automática lo considera cuando la reparación clásica del recorte resulta insuficiente. Se descarga el artefacto de inferencia de la revisión fijada. [Pesos oficiales publicados por el primer autor](https://huggingface.co/andraniksargsyan/migan/tree/406830d0fa60666da0071c342ad2fbc8f30c5c64) · [Licencia de los pesos](https://github.com/Picsart-AI-Research/MI-GAN/blob/main/LICENSE-WEIGHTS)

El perfil completo incluye el detector de máscaras Comic Text Detector. Ocupa 94 669 756 bytes. El instalador conserva su licencia GPL 3.0 y verifica SHA‑256 `1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f`. La detección se ejecuta en CPU cuando una edición de fondo complejo autorizada necesita una máscara adicional y existen polígonos OCR para delimitarla. `REPARAR.bat` vuelve a verificar el modelo si ya está instalado. [Publicación de pesos](https://github.com/zyddnys/manga-image-translator/releases/tag/beta-0.2.1) · [Licencia de la publicación](https://github.com/zyddnys/manga-image-translator/blob/162c05a0e6bd9c6170157b64b216f5a0f28196a2/LICENSE)

También se incluye LaMa. El peso local `models/inpaint/lama_fp32.onnx` ocupa 208 044 816 bytes. La revisión Apache 2.0 está fijada a `c3c0c9e468934d62e79c329e35d82dd09ff8c444` y SHA‑256 `1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6`. Mika lo usa en CPU y dispone mosaicos de 512 px en recortes grandes. [Publicación de LaMa ONNX](https://huggingface.co/Carve/LaMa-ONNX/tree/c3c0c9e468934d62e79c329e35d82dd09ff8c444)

## Licencias de los componentes

- **Rotulación.** Comic Neue Bold e Italic, Kalam, Bangers y Noto Sans se incluyen bajo SIL Open Font License 1.1. Consulta [variantes y avisos de cada familia](ESTILO_EDITORIAL.md#fuentes). Los archivos de Comic Neue proceden de la revisión `6b14a9ece26ffab0a37c9a697faf75b36f31f883` de Google Fonts. El [aviso distribuido](../assets/fonts/OFL.txt) acompaña a los archivos. [Proyecto de la fuente](https://github.com/crozynski/comicneue)

- **División silábica.** Pyphen 0.19.0 se instala con el hash fijado. El diccionario español incluido conserva las licencias GPL 3+, LGPL 3+ y MPL 1.1+ declaradas por su distribución. [Pyphen](https://pyphen.org/) · [Procedencia y licencias del diccionario español](https://github.com/Kozea/Pyphen/blob/main/pyphen/dictionaries/README_hyph_es.txt)
- **Traducción.** llama.cpp usa MIT y Tencent publica estos pesos Hy-MT3 bajo Apache 2.0. [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/b13079/LICENSE) · [Hy-MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/blob/02969629feae5b30a9c084179517a5de188f8862/LICENSE.txt)
- **Traducción ligera.** Los dos archivos originales de Helsinki-NLP incluyen CC BY 4.0. El instalador conserva la licencia y atribución de cada archivo y convierte los pesos a INT8 con CTranslate2 (MIT). SentencePiece usa Apache 2.0. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [CTranslate2](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE) · [SentencePiece](https://github.com/google/sentencepiece/blob/master/LICENSE)
- **OCR e idiomas.** RapidOCR usa Apache 2.0 y documenta la atribución de los pesos PP-OCR incluidos. ONNX Runtime usa MIT y OpenCV usa Apache 2.0. Los diccionarios de OpenCC y el identificador py3langid mantienen la licencia y los avisos de sus proyectos. [RapidOCR y atribución de pesos](https://rapidai.github.io/RapidOCRDocs/main/en/model_licenses/) · [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) · [OpenCV](https://opencv.org/license/) · [OpenCC](https://github.com/BYVoid/OpenCC/blob/ver.1.1.9/LICENSE) · [py3langid](https://github.com/adbar/py3langid)
- **Interfaz, PDF e imágenes.** Qt for Python ofrece licencias libres LGPL/GPL y licencia comercial. pypdfium2 documenta las licencias de su código y de los binarios PDFium que incluye. Pillow incluye su licencia de tipo MIT. [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) · [pypdfium2 y PDFium](https://pypdfium2.readthedocs.io/en/stable/readme.html#licensing) · [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE)
- **Supervisión.** Consulta los avisos de psutil y las condiciones de las bibliotecas de administración de NVIDIA si preparas un paquete redistribuible. Los paquetes del entorno virtual conservan sus avisos y licencias. [psutil](https://github.com/giampaolo/psutil/blob/master/LICENSE) · [nvidia-ml-py](https://pypi.org/project/nvidia-ml-py/)

## Problemas frecuentes

| Síntoma | Comprobación |
| --- | --- |
| Se interrumpe una descarga | Vuelve a ejecutar el comando con las mismas opciones. Las descargas con `curl` pueden reanudar un parcial si el servidor lo admite. Los complementos de Python vuelven a descargar los recursos incompletos. Ambas rutas validan el archivo completo. |
| Falla una comprobación SHA-256 | Ejecuta `REPARAR.bat` desde la carpeta del proyecto. El instalador comprueba también las descargas en caché y vuelve a descargar las que presenten diferencias. |
| Falta una DLL al cargar ONNX Runtime | Revisa el diagnóstico y el requisito de Visual C++ x64 de ONNX Runtime. [Requisitos oficiales](https://onnxruntime.ai/docs/install/) |
| El motor Vulkan no enumera la GTX 1650 o hay presión de VRAM | Usa la opción CPU disponible en la aplicación. `DIAGNOSTICO.bat` comprueba ambos ejecutables instalados. |
| Windows mantiene un archivo de `.venv` o del motor abierto durante la reparación | Cierra la aplicación y vuelve a intentar la reparación. |
