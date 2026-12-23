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

v0.0.6のインストール版は、スタートメニューから起動するとブラウザーに画面が開きます。写真を追加するとカードで並びます。カードを押すと計器写真と入力欄が開き、同じカードを再度押すと閉じます。解析中も一覧の「写真を追加」やドラッグ＆ドロップで追加できます。確認後、1枚分はJSON、複数枚分は写真ごとのJSONをまとめたZIPで保存します。写真の解析はPC上で行います。使用中は起動時のコンソールを開いたままにしてください。

JSON形式は `salta.viewer.dial-candidate.v1` です。

## ビルドと学習

ビルド用の仮想環境に `& $python -m pip install onnx==1.24.0 ml_dtypes==0.7.0` を追加し、Inno Setupを用意します。`external/build-photo-import.ps1` を実行すると `releases` にインストーラーを生成します。コンパイラーの場所は `-Compiler` で指定できます。

v0.0.5ではビルド時に両モデルをFP32のONNX形式に変換します。配布版はCPUで推論し、PyTorchは同梱しません。ビルド後は `html-preview/start.cmd` でHTML版をインストールせず起動できます。通常のソース起動は従来のPTモデルも利用できます。旧版への上書きでは旧ライブラリが残るため、容量を削減するには旧版をアンインストールしてから導入してください。

学習済みYOLOモデルは `external/gauge-colab-full/detect/weights/best.pt` と `external/gauge-colab-full/pose/weights/best.pt` にあります。学習手順は `external/gauge-colab-full.ipynb`、前処理と学習のコードは `external/train_gauge.py` にあります。学習データは公開元からYOLO11形式で取得します。 [gauge-analog v1](https://universe.roboflow.com/khang-nguyen-4jqxa/gauge-analog/dataset/1)

## ライセンス

本アプリと追加学習したYOLOモデルは [GNU AGPL-3.0](LICENSE) で配布します。元の analog-gauge-reader は [MIT](external/analog-gauge-reader/LICENSE) です。同梱するOpenOCR ONNXモデルは [Apache-2.0](external/ocr-models/LICENSE) です。 [第三者ライセンス表示](external/NOTICE-photo-import.txt)
