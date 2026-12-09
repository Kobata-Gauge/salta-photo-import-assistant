# Salta 写真取込アシスタントの公開

取込アシスタントの公開ライセンスは GNU AGPL-3.0 とします。全文は
`LICENSE-photo-import.txt` にあります。元の analog-gauge-reader は
`analog-gauge-reader/LICENSE` の著作権表示と MIT ライセンス全文を配布物にも残します。

公開する版のタグには、アシスタントのソース、同梱する `salta_gauge_reader`、
変更を含む analog-gauge-reader の対象ソース、起動・ビルド・インストール用スクリプト、
依存関係の再現手順、検出・姿勢の追加学習コードと設定を揃えます。対応する両モデルの
`best.pt` をその版から入手できるようにします。実行ファイルのダウンロードページに
同じ版のソースとモデルへのリンクを置きます。

対象は独立した取込アシスタントです。Viewerとのインターフェースは
`salta.viewer.dial-candidate.v1` のJSONファイルです。

OpenOCRのONNX重み2本は、公式ModelScopeのモデル情報でApache-2.0を確認し、
配布ファイルのSHA-256を照合しました。両方の重みとApache-2.0全文を同梱します。
