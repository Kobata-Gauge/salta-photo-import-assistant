param(
    [string] $Compiler = "C:\Program Files\Inno Setup 7\ISCC.exe",
    [string] $OcrModels = "$PSScriptRoot\ocr-models",
    [string] $Venv = "$PSScriptRoot\analog-gauge-reader\.venv"
)

$ErrorActionPreference = "Stop"
if (!(Test-Path -LiteralPath $OcrModels)) {
    $OcrModels = "$env:USERPROFILE\.cache\openocr"
}
$repo = Split-Path $PSScriptRoot
$stage = Join-Path $repo "tmp\photo-import-0.0.6"
$app = Join-Path $stage "app"
$runtime = Join-Path $stage "runtime"
$base = (& "$venv\Scripts\python.exe" -c "import sys; print(sys.base_prefix)").Trim()
if ($LASTEXITCODE -ne 0 -or !(Test-Path "$base\pythonw.exe")) {
    throw "Python runtime is unavailable."
}

function Copy-Tree($source, $destination, $extra = @()) {
    & robocopy $source $destination /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP /XF '*.pyc' /XD __pycache__ @extra
    if ($LASTEXITCODE -ge 8) { throw "Copy failed: $source" }
}

New-Item -ItemType Directory -Force -Path $app, $runtime | Out-Null
Copy-Item -LiteralPath @("$base\python.exe", "$base\pythonw.exe", "$base\LICENSE.txt") -Destination $runtime
Get-ChildItem -LiteralPath $base -Filter '*.dll' | Copy-Item -Destination $runtime
Copy-Tree "$base\DLLs" "$runtime\DLLs"
Copy-Tree "$base\tcl" "$runtime\tcl"
Copy-Tree "$base\Lib" "$runtime\Lib" @('/XD', 'site-packages', 'test')
# Explicit runtime allowlist. Keep package licences and Windows native libraries.
$packages = "$venv\Lib\site-packages"
$dest = "$runtime\Lib\site-packages"
$modules = 'numpy', 'numpy.libs', 'cv2', 'PIL', 'onnxruntime', 'openocr', 'pyclipper',
           'yaml', 'shapely', 'shapely.libs', 'rapidfuzz', 'rapidfuzz.libs', 'tqdm', 'colorama', 'packaging'
$metadata = Get-ChildItem -LiteralPath $packages -Directory -Filter '*.dist-info' |
    Where-Object { $_.Name.Split('-')[0] -in ($modules + @('opencv_python','pillow','openocr_python','pyyaml')) }
foreach ($name in ($modules + $metadata.Name)) {
    Copy-Tree "$packages\$name" "$dest\$name" @('/XF','opencv_videoio_ffmpeg*.dll','/XD','tests','__pycache__')
}
& "$venv\Scripts\python.exe" "$PSScriptRoot\export_gauges.py" "$app\gauge-colab-full"
if ($LASTEXITCODE -ne 0) { throw "Gauge model export failed." }

foreach ($name in 'salta_dial_workbench.py', 'photo_import_ui.py', 'gauge_viewer_bridge.py', 'gauge_ocr_geometry.py', 'mounted_needle.py', 'gauge_inference.py') {
    Copy-Item -LiteralPath "$PSScriptRoot\$name" -Destination $app
}
foreach ($name in 'LICENSE-photo-import.txt', 'NOTICE-photo-import.txt') {
    Copy-Item -LiteralPath "$PSScriptRoot\$name" -Destination $app
}
$upstream = New-Item -ItemType Directory -Force -Path "$app\analog-gauge-reader"
foreach ($name in 'LICENSE') {
    Copy-Item -LiteralPath "$PSScriptRoot\analog-gauge-reader\$name" -Destination $upstream
}
Copy-Tree "$repo\salta-gauge-reader\salta_gauge_reader" "$stage\salta-gauge-reader\salta_gauge_reader"
$ocr = New-Item -ItemType Directory -Force -Path "$app\ocr-models"
$ocrLicense = Get-ChildItem "$venv\Lib\site-packages\openocr*.dist-info\licenses\LICENSE"
Copy-Item -LiteralPath $ocrLicense.FullName -Destination $ocr
foreach ($name in 'openocr_det_model.onnx', 'openocr_rec_model.onnx') {
    Copy-Item -LiteralPath "$OcrModels\$name" -Destination $ocr
}

$html = New-Item -ItemType Directory -Force -Path "$stage\html-preview"
foreach ($name in 'server.py', 'index.html', 'style.css', 'app.js', 'start.cmd') {
    Copy-Item -LiteralPath "$repo\html-preview\$name" -Destination $html
}

& $Compiler "/DStage=$stage" "$PSScriptRoot\Setup-photo-import.iss"
if ($LASTEXITCODE -ne 0) { throw "Installer compilation failed." }
