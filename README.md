# Salta 写真取込アシスタント

Windowsでアナログ計器の写真を読み取り、レンジ、単位、針の指示値、SaltaのBDアドレス下4桁を確認・編集して、Viewer用JSONに保存する単体アプリです。画像の認識はローカルで行います。

## 起動

Windows x64とPython 3.12を使います。PowerShellで次を実行します。

```powershell
py -3.12 -m venv external/analog-gauge-reader/.venv
$python = "external/analog-gauge-reader/.venv/Scripts/python.exe"
& $python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.15.0+cpu' 'torchvision==0.29.2+cpu'
& $python -m pip install -r requirements.txt
& 'external/計器設定アシスタント.cmd'
```

画面中央に写真をドラッグ＆ドロップするか、「写真を選ぶ」を押します。サムネイルの「内容を確認」で入力を確定してから「Viewer用JSONを保存」を押します。JSON形式は `salta.viewer.dial-candidate.v1` です。

## ビルドと学習

Inno Setupを用意し、`external/build-photo-import.ps1` を実行すると `releases` にインストーラーを生成します。コンパイラーの場所は `-Compiler` で指定できます。

学習済みYOLOモデルは `external/gauge-colab-full/detect/weights/best.pt` と `external/gauge-colab-full/pose/weights/best.pt` にあります。学習手順は `external/gauge-colab-full.ipynb`、前処理と学習のコードは `external/train_gauge.py` にあります。学習データは公開元からYOLO11形式で取得します。 [gauge-analog v1](https://universe.roboflow.com/khang-nguyen-4jqxa/gauge-analog/dataset/1)

## ライセンス

本アプリと追加学習したYOLOモデルは [GNU AGPL-3.0](LICENSE) で配布します。元の analog-gauge-reader は [MIT](external/analog-gauge-reader/LICENSE) です。同梱するOpenOCR ONNXモデルは [Apache-2.0](external/ocr-models/LICENSE) です。 [第三者ライセンス表示](external/NOTICE-photo-import.txt)
