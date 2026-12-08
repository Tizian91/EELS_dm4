# Hinweise zu Fremdkomponenten (Third-Party Notices)

Die EELS-Auswertung selbst steht unter der **GNU General Public License v3.0**
(siehe [`LICENSE`](LICENSE)). Das Programm baut auf freier Software auf; die
Windows-Version (`EELS-Auswertung.exe`, gebaut mit PyInstaller) enthält diese
Komponenten. Jede Komponente bleibt unter ihrer eigenen Lizenz; die
Lizenztexte liegen den jeweiligen Paketen bei (in der exe unter `_internal\`,
z. B. in den Ordnern `*.dist-info`) bzw. sind über die Projektseiten abrufbar.

## Wichtigste Komponenten

| Komponente | Lizenz | Projekt |
|---|---|---|
| HyperSpy | GPL-3.0-or-later | https://hyperspy.org |
| exspy (EELS/EDS für HyperSpy) | GPL-3.0-or-later | https://github.com/hyperspy/exspy |
| RosettaSciIO (Dateiformate, u. a. .dm3/.dm4) | GPL-3.0-or-later | https://github.com/hyperspy/rosettasciio |
| PyQt5 | GPL-3.0 | https://www.riverbankcomputing.com/software/pyqt/ |
| Qt 5 | LGPL-3.0 | https://www.qt.io |
| Python | PSF License | https://www.python.org |
| NumPy, SciPy, scikit-image, h5py, dask, numba, pint, pooch | BSD-3-Clause / BSD | jeweilige Projektseite |
| matplotlib | Matplotlib License (PSF-basiert) | https://matplotlib.org |
| markdown-it-py | MIT | https://github.com/executablebooks/markdown-it-py |
| HDF5 | BSD-3-Clause | https://www.hdfgroup.org |
| OpenBLAS | BSD-3-Clause | https://www.openblas.net |
| PyInstaller (Bootloader der exe) | GPL-2.0 mit Bootloader-Ausnahme | https://pyinstaller.org |

## Datensatz: GOS-Datenbank „dft"

Die Windows-Version enthält die Datenbank generalisierter Oszillatorstärken,
die exspy für die Kanten-Modelle (`GOS = "dft"`) verwendet:

> L. Segger, G. Guzzinati, H. Kohl: *Generalised Oscillator Strengths for the
> simulation of EELS spectra, with a broader coverage of high energy and minor
> edges*, Version 1.5.0 (2023). Zenodo.
> [doi:10.5281/zenodo.7645765](https://doi.org/10.5281/zenodo.7645765)

Lizenz: [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
Die Datei (`Segger_Guzzinati_Kohl_1.5.0.gosh`) wird unverändert weitergegeben.

## Vollständige Paketliste der Build-Umgebung

Automatisch aus der conda-Umgebung erzeugt, mit der die exe gebaut wurde
(Lizenzangaben laut Paket-Metadaten). Nicht jedes Paket landet tatsächlich in
der exe; reine Build-Werkzeuge sind nicht aufgeführt.

| Komponente | Version | Lizenz |
|---|---|---|
| aom | 3.15.3 | BSD-2-Clause |
| asttokens | 3.0.2 | Apache-2.0 |
| aws-c-auth | 1.0.0 | Apache-2.0 |
| aws-c-cal | 1.0.0 | Apache-2.0 |
| aws-c-common | 1.0.7 | Apache-2.0 |
| aws-c-compression | 1.0.0 | Apache-2.0 |
| aws-c-event-stream | 1.0.0 | Apache-2.0 |
| aws-c-http | 1.0.0 | Apache-2.0 |
| aws-c-io | 1.0.0 | Apache-2.0 |
| aws-c-mqtt | 1.0.0 | Apache-2.0 |
| aws-c-s3 | 1.0.0 | Apache-2.0 |
| aws-c-sdkutils | 1.0.1 | Apache-2.0 |
| aws-checksums | 1.0.1 | Apache-2.0 |
| aws-crt-cpp | 0.43.8 | Apache-2.0 |
| aws-sdk-cpp | 1.11.905 | Apache-2.0 |
| azure-core-cpp | 1.16.4 | MIT |
| azure-identity-cpp | 1.13.3 | MIT |
| azure-storage-blobs-cpp | 12.19.0 | MIT |
| azure-storage-common-cpp | 12.15.0 | MIT |
| azure-storage-files-datalake-cpp | 12.17.0 | MIT |
| blosc | 1.21.7 | BSD-3-Clause |
| bokeh | 3.9.2 | BSD-3-Clause |
| brotli | 1.2.1 | MIT |
| brotli-bin | 1.2.1 | MIT |
| bzip2 | 1.0.8 | bzip2-1.0.6 |
| c-ares | 1.34.9 | MIT |
| c-blosc2 | 3.0.3 | BSD-3-Clause |
| cached-property | 2.0.1 | BSD-3-Clause |
| cached_property | 2.0.1 | BSD-3-Clause |
| cairo | 1.18.6 | LGPL-2.1-only or MPL-1.1 |
| certifi | 2026.11.20 | ISC |
| charls | 2.4.5 | BSD-3-Clause |
| charset-normalizer | 3.5.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| cloudpickle | 3.1.3 | BSD-3-Clause |
| colorama | 0.4.6 | BSD-3-Clause |
| comm | 0.2.3 | BSD-3-Clause |
| contourpy | 1.3.3 | BSD-3-Clause |
| cpython | 3.11.18 | Python-2.0 |
| cycler | 0.12.1 | BSD-3-Clause |
| cytoolz | 1.2.0 | BSD-3-Clause |
| dask | 2026.1.2 | BSD-3-Clause |
| dask-core | 2026.1.2 | BSD-3-Clause |
| dask-image | 2026.5.0 | BSD-3-Clause |
| distributed | 2026.1.2 | BSD-3-Clause |
| double-conversion | 3.4.0 | BSD-3-Clause |
| executing | 2.3.0 | MIT |
| exspy | 0.3.2 | GPL-3.0-or-later |
| flexcache | 0.3 | BSD-3-Clause |
| flexparser | 0.4 | BSD-3-Clause |
| font-ttf-dejavu-sans-mono | 2.37 | BSD-3-Clause |
| font-ttf-inconsolata | 3.000 | OFL-1.1 |
| font-ttf-source-code-pro | 2.038 | OFL-1.1 |
| font-ttf-ubuntu | 0.83 | Ubuntu-font-1.0 |
| fontconfig | 2.18.4 | MIT |
| fonts-conda-ecosystem | 1 | BSD-3-Clause |
| fonts-conda-forge | 1 | BSD-3-Clause |
| fonttools | 4.69.1 | MIT |
| freetype | 2.15.0 | GPL-2.0-only OR FTL |
| fribidi | 1.0.18 | LGPL-2.1-or-later |
| fsspec | 2026.9.0 | BSD-3-Clause |
| future | 1.0.0 | MIT |
| giflib | 5.2.2 | MIT |
| glib | 2.90.2 | LGPL-2.1-or-later |
| glib-tools | 2.90.2 | LGPL-2.1-or-later |
| graphite2 | 1.3.15 | LGPL-2.0-or-later |
| gst-plugins-base | 1.26.11 | LGPL-2.0-or-later |
| gstreamer | 1.26.11 | LGPL-2.0-or-later |
| h5py | 3.16.0 | BSD-3-Clause |
| hdf5 | 2.2.0 | BSD-3-Clause |
| hyperspy | 2.4.0 | GPL-3.0-or-later |
| hyperspy-base | 2.4.0 | GPL-3.0-or-later |
| hyperspy-gui-ipywidgets | 2.1.1 | GPL-3.0-or-later |
| hyperspy-gui-traitsui | 2.1.1 | GPL-3.0-or-later |
| icu | 78.3 | MIT |
| idna | 3.21 | BSD-3-Clause |
| imagecodecs | 2026.3.6 | BSD-3-Clause |
| imageio | 2.38.2 | BSD-2-Clause |
| importlib-metadata | 10.0.0 | Apache-2.0 |
| importlib_resources | 7.1.0 | Apache-2.0 |
| ipympl | 0.10.0 | BSD-3-Clause |
| ipython | 9.19.1 | BSD-3-Clause |
| ipython_pygments_lexers | 1.2.0 | BSD-3-Clause |
| ipywidgets | 8.1.9 | BSD-3-Clause |
| jedi | 0.20.1 | Apache-2.0 AND MIT |
| jinja2 | 3.1.6 | BSD-3-Clause |
| joblib | 1.6.0 | BSD-3-Clause |
| jupyterlab_widgets | 3.0.17 | BSD-3-Clause |
| jxrlib | 1.1 | BSD-2-Clause |
| kiwisolver | 1.5.1 | BSD-3-Clause |
| krb5 | 1.22.3 | MIT |
| lazy-loader | 0.6 | BSD-3-Clause |
| lcms2 | 2.20 | MIT |
| lerc | 4.3.0 | Apache-2.0 |
| libabseil | 20260817.0 | Apache-2.0 |
| libaec | 1.1.8 | BSD-2-Clause |
| libarrow | 26.0.1 | Apache-2.0 |
| libarrow-acero | 26.0.1 | Apache-2.0 |
| libarrow-compute | 26.0.1 | Apache-2.0 |
| libarrow-dataset | 26.0.1 | Apache-2.0 |
| libarrow-s3 | 26.0.1 | Apache-2.0 |
| libarrow-substrait | 26.0.1 | Apache-2.0 |
| libavif16 | 1.4.2 | BSD-2-Clause |
| libblas | 3.11.0 | BSD-3-Clause |
| libbrotlicommon | 1.2.1 | MIT |
| libbrotlidec | 1.2.1 | MIT |
| libbrotlienc | 1.2.1 | MIT |
| libcblas | 3.11.0 | BSD-3-Clause |
| libclang13 | 23.1.6 | Apache-2.0 WITH LLVM-exception |
| libcrc32c | 1.1.2 | BSD-3-Clause |
| libcurl | 8.23.0 | curl |
| libdav1d | 1.5.5 | BSD-2-Clause |
| libdav1d7 | 1.5.5 | BSD-2-Clause |
| libdeflate | 1.25 | MIT |
| libevent | 2.1.13 | BSD-3-Clause |
| libexpat | 2.11.0 | MIT |
| libffi | 3.7.0 | MIT |
| libfreetype | 2.15.0 | GPL-2.0-only OR FTL |
| libfreetype6 | 2.15.0 | GPL-2.0-only OR FTL |
| libglib | 2.90.2 | LGPL-2.1-or-later |
| libgoogle-cloud | 3.12.0 | Apache-2.0 |
| libgoogle-cloud-storage | 3.12.0 | Apache-2.0 |
| libgrpc | 1.85.4 | Apache-2.0 |
| libharfbuzz | 15.0.0 | MIT |
| libharfbuzz-devel | 15.0.0 | MIT |
| libhwy | 1.4.0 | Apache-2.0 OR BSD-3-Clause |
| libiconv | 1.18 | LGPL-2.1-only |
| libintl | 0.22.5 | LGPL-2.1-or-later |
| libintl-devel | 0.22.5 | LGPL-2.1-or-later |
| libjpeg-turbo | 3.2.1 | IJG AND BSD-3-Clause AND Zlib |
| libjxl | 0.11.2 | BSD-3-Clause |
| liblapack | 3.11.0 | BSD-3-Clause |
| liblzma | 5.8.5 | 0BSD |
| libnanoarrow | 0.9.0 | Apache-2.0 |
| libogg | 1.3.5 | BSD-3-Clause |
| libopenblas | 0.3.34 | BSD-3-Clause |
| libopentelemetry-cpp | 1.30.0 | Apache-2.0 |
| libopentelemetry-cpp-headers | 1.30.0 | Apache-2.0 |
| libpango | 1.58.2 | LGPL-2.1-or-later |
| libpango-devel | 1.58.2 | LGPL-2.1-or-later |
| libparquet | 26.0.1 | Apache-2.0 |
| libpng | 1.6.59 | zlib-acknowledgement |
| libprotobuf | 7.35.1 | BSD-3-Clause |
| libpsl | 0.23.1 | MIT |
| libpython | 3.11.18 | Python-2.0 |
| libre2-11 | 2025.11.05 | BSD-3-Clause |
| libsqlite | 3.55.0 | blessing |
| libssh2 | 1.11.1 | BSD-3-Clause |
| libthrift | 0.25.0 | Apache-2.0 |
| libtiff | 4.7.2 | HPND |
| libutf8proc | 2.12.0 | MIT |
| libvorbis | 1.3.7 | BSD-3-Clause |
| libvulkan-loader | 1.4.363.0 | Apache-2.0 |
| libwebp-base | 1.6.0 | BSD-3-Clause |
| libxml2 | 2.15.4 | MIT |
| libxml2-16 | 2.15.4 | MIT |
| libxslt | 1.1.45 | MIT |
| libzlib | 1.3.2 | Zlib |
| libzopfli | 1.0.3 | Apache-2.0 |
| link-traits | 1.0.3 | BSD-3-Clause |
| llvm-openmp | 23.1.7 | Apache-2.0 WITH LLVM-exception |
| llvmlite | 0.46.0 | BSD-2-Clause |
| locket | 1.0.0 | BSD-2-Clause |
| lz4 | 4.4.5 | BSD-3-Clause |
| lz4-c | 1.10.0 | BSD-2-Clause |
| markdown-it-py | 4.3.0 | MIT |
| markupsafe | 3.0.4 | BSD-3-Clause |
| matplotlib | 3.10.9 | PSF-2.0 |
| matplotlib-base | 3.10.9 | PSF-2.0 |
| matplotlib-inline | 0.2.2 | BSD-3-Clause |
| mdurl | 0.1.2 | MIT |
| mpmath | 1.4.1 | BSD-3-Clause |
| msgpack | 1.2.4 | Apache-2.0 |
| msgpack-python | 1.2.4 | Apache-2.0 |
| munkres | 1.1.4 | Apache-2.0 |
| narwhals | 2.30.0 | MIT |
| natsort | 8.4.0 | MIT |
| networkx | 3.6.1 | BSD-3-Clause |
| nlohmann_json | 3.12.0 | MIT |
| nomkl | 1.0 | BSD-3-Clause |
| numba | 0.64.0 | BSD-2-Clause |
| numexpr | 2.14.2 | MIT |
| numpy | 2.4.6 | BSD-3-Clause |
| openjpeg | 2.5.4 | BSD-2-Clause |
| openjph | 0.27.4 | BSD-2-Clause |
| openssl | 3.6.5 | Apache-2.0 |
| orc | 2.3.1 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 |
| pandas | 3.1.2 | BSD-3-Clause |
| pango | 1.58.2 | LGPL-2.1-or-later |
| parso | 0.8.7 | MIT |
| partd | 1.4.2 | BSD-3-Clause |
| pcre2 | 10.49 | BSD-3-Clause |
| pentapy | 1.4.1 | MIT |
| pillow | 13.0.0 | HPND |
| pims | 0.7 | BSD-3-Clause |
| pint | 0.25.3 | BSD-3-Clause |
| pixman | 0.46.4 | MIT |
| platformdirs | 4.14.9 | MIT |
| ply | 3.11 | BSD-3-Clause |
| pooch | 1.9.0 | BSD-3-Clause |
| prettytable | 3.19.0 | BSD-3-Clause |
| prometheus-cpp | 1.3.0 | MIT |
| prompt-toolkit | 3.0.53 | BSD-3-Clause |
| psutil | 7.2.2 | BSD-3-Clause |
| pure_eval | 0.2.4 | MIT |
| pyarrow | 26.0.1 | Apache-2.0 |
| pyarrow-core | 26.0.1 | Apache-2.0 |
| pybaselines | 1.2.1 | BSD-3-Clause |
| pyface | 8.0.0 | BSD-3-Clause |
| pygments | 2.21.0 | BSD-2-Clause |
| pyparsing | 3.3.3 | MIT |
| pyqt | 5.15.11 | GPL-3.0-only |
| PyQt5 | 5.15.11 | GPL v3 |
| pyqt5-sip | 12.17.0 | GPL-3.0-only |
| python | 3.11.18 | Python-2.0 |
| python-abi3 | 3.11 | MIT |
| python-box | 7.4.1 | MIT |
| python-dateutil | 4.0.0 | Apache-2.0 |
| python-gil | 3.11.18 | Python-2.0 |
| python-tzdata | 2026.6 | Apache-2.0 |
| pywin32 | 312 | PSF-2.0 |
| pyyaml | 6.0.3 | MIT |
| qhull | 2020.2 | LicenseRef-Qhull |
| qt-main | 5.15.15 | LGPL-3.0-only |
| qt6-main | 6.12.1 | LGPL-3.0-only |
| rav1e | 0.8.1 | BSD-2-Clause |
| re2 | 2025.11.05 | BSD-3-Clause |
| requests | 2.34.2 | Apache-2.0 |
| rosettasciio | 0.16.0 | GPL-3.0-or-later |
| rosettasciio-base | 0.16.0 | GPL-3.0-or-later |
| ruamel.yaml | 0.19.1 | MIT |
| ruamel.yaml.clib | 0.2.15 | MIT |
| scikit-image | 0.26.0 | BSD-3-Clause |
| scikit-learn | 1.9.1 | BSD-3-Clause |
| scipy | 1.17.1 | BSD-3-Clause |
| simdjson | 5.1.1 | Apache-2.0 |
| sip | 6.10.0 | BSD-2-Clause |
| slicerator | 1.1.0 | BSD-3-Clause |
| snappy | 1.2.2 | BSD-3-Clause |
| sortedcontainers | 2.4.0 | Apache-2.0 |
| stack_data | 0.6.3 | MIT |
| svt-av1 | 4.3.0 | BSD-2-Clause |
| sympy | 1.14.0 | BSD-3-Clause |
| tblib | 3.2.2 | BSD-2-Clause |
| threadpoolctl | 3.8.0 | BSD-3-Clause |
| tifffile | 2026.3.3 | BSD-3-Clause |
| tk | 8.6.13 | TCL |
| toml | 0.10.2 | MIT |
| tomli | 2.5.0 | MIT |
| toolz | 1.2.0 | BSD-3-Clause |
| tornado | 6.6.2 | Apache-2.0 |
| tqdm | 4.70.1 | MPL-2.0 and MIT |
| traitlets | 5.16.1 | BSD-3-Clause |
| traits | 7.3.0 | BSD-3-Clause |
| traitsui | 8.0.0 | BSD-3-Clause |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing_extensions | 4.16.0 | PSF-2.0 |
| unicodedata2 | 18.0.0 | Apache-2.0 |
| uriparser | 0.9.9 | BSD-3-Clause |
| urllib3 | 2.8.0 | MIT |
| vcomp14 | 14.52.37029 | LicenseRef-MicrosoftVisualCpp2015-2022Runtime |
| wcwidth | 0.9.6 | MIT |
| widgetsnbextension | 4.0.16 | BSD-3-Clause |
| xyzservices | 2026.9.1 | BSD-3-Clause |
| yaml | 0.2.7 | MIT |
| zfp | 1.0.1 | BSD-3-Clause |
| zict | 3.0.0 | BSD-3-Clause |
| zipp | 4.1.2 | MIT |
| zlib | 1.3.2 | Zlib |
| zlib-ng | 2.3.3 | Zlib |
| zstd | 1.5.7 | BSD-3-Clause |
