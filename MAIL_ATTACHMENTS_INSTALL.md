# 「メール添付保存」を別のMacにインストールする

**移植する方へ**　`mail-attachments-public.zip` を移植先のMacで展開し、そのフォルダをCodexで開いてください。依頼文は次の一文で十分です。

> このフォルダの MAIL_ATTACHMENTS_INSTALL.md に従って、このMacのメールに「添付を日本語名で保存」をインストールし、⌥⌘S を設定して動作確認してください。

## 持っていくもの

| 役割 | 元のMacにあるファイル | 移植先での扱い |
|---|---|---|
| 保存処理 | `mail_attachments.py`、`mail_focus.py`、`mail_attachments_service.py` | 必須。インストール後も同じ場所に置く |
| 専用アプリのビルド | `build_mail_attachment_app.py`、`mail_attachment_app.swift` | 移植先でのビルドに使う |
| メールのサービス | `添付を日本語名で保存.workflow` | 必須。フォルダの中身ごと移す |
| 検証 | `test_mail_attachments.py` | 実行時は不要。動作確認用に同梱 |
| ビルド済みのアプリ | `メール添付保存.app` | 転送不要。元のMacのスクリプトの絶対パスが埋め込まれているため、移植先で生成する |
| 過去のバックアップ | `mail_service_backups/` | 転送不要 |

## インストール済みのMacでPythonを更新する

リポジトリで次を実行する。

```sh
/usr/bin/python3 deploy_to_bin.py
```

テストが通ると、保存処理に使う3本のうち内容が異なるものを `~/bin/` に反映する。置き換える旧版は `~/bin/mail_service_backups/` の下に退避し、その場所を表示する。次にメールで **⌥⌘S** を押すと更新版が動く。

## 移植先のCodexが行う作業

以下はログイン中のユーザー用のインストール手順。管理者用の共通フォルダは使わない。元のMacのユーザー名・CPUに依存するパスやバイナリを引き継がず、移植先のホームを使う。

### 1. 環境と既存の配置を確認する

展開したフォルダで `/usr/bin/python3 --version`、`/usr/bin/xcrun --find swiftc`、`/usr/bin/xcrun --show-sdk-path` を確認する。Pythonは標準ライブラリのみを使用する。開発ツールが未導入なら `xcode-select --install` でAppleのインストーラを開き、完了後に再開する。

配置先は次の3か所。

- スクリプトとビルド用ソース　`~/bin/`
- 専用アプリ　`~/Applications/メール添付保存.app`
- メール専用のクイックアクション　`~/Library/Services/添付を日本語名で保存.workflow`

同名の既存ファイルがあれば差分を確認し、置き換えるものだけを退避する。既存アプリの識別子が `local.mailtools.attachment-saver` で署名が有効で、その起動スクリプトが今回の `~/bin/mail_attachments_service.py` を参照し、Swiftの起動処理にも変更がなければ再利用する。Pythonの更新だけでアプリを再ビルドすると、macOSの許可をやり直すことがある。

### 2. スクリプトを配置し、専用アプリを作る

次は**新規インストールの場合**のコマンド。展開したフォルダを作業ディレクトリにする。既存環境では前項の比較結果に従い、必要な箇所だけ実施する。

```sh
mkdir -p "$HOME/bin" "$HOME/Applications" "$HOME/Library/Services"
cp mail_attachments.py mail_focus.py mail_attachments_service.py \
   build_mail_attachment_app.py mail_attachment_app.swift test_mail_attachments.py "$HOME/bin/"
(
  set -e
  cd "$HOME/bin"
  /usr/bin/python3 -B -m unittest -q test_mail_attachments.py
  /usr/bin/python3 -B build_mail_attachment_app.py
  test ! -e "$HOME/Applications/メール添付保存.app"
  mv "メール添付保存.app" "$HOME/Applications/"
)
/usr/bin/codesign --verify --strict "$HOME/Applications/メール添付保存.app"
```

ビルドは必ずソースを恒久配置してから行う。生成したアプリ内の `Contents/Resources/mail_attachments_service.py` が、このMacのホーム配下の `bin/mail_attachments_service.py` を呼んでいることを確認する。展開フォルダを削除しても動くことが必要。

### 3. メールのサービスと ⌥⌘S を登録する

1. 同梱の `添付を日本語名で保存.workflow` をディレクトリごと `~/Library/Services/` に配置する。更新時は新旧のディレクトリを重ねてコピーしない。
2. 配置した `Contents/document.wflow` をPythonの `plistlib` で読み、`actions[0].action.ActionParameters.COMMAND_STRING` が次の**1行**であることを確認する。ZIP同梱版は設定済み。元のMacから手動でコピーした場合はこの値を書き換える。

   ```sh
   exec /usr/bin/open -g -a "$HOME/Applications/メール添付保存.app"
   ```

3. `Contents/Info.plist` の `NSServices[0].NSRequiredContext.NSApplicationIdentifier` が `com.apple.mail` であることを確認し、両方のplistを `plutil -lint` で検査する。`/System/Library/CoreServices/pbs -update` が利用できれば実行し、メールの「サービス」に「添付を日本語名で保存」が出ることを確認する。必要ならメールを開き直す。
4. このサービスに **Option＋Command＋S（⌥⌘S）** を割り当てる。システム設定からは「キーボード → キーボードショートカット → サービス」でサービス名を選び、キーを入力する。移植元と同じ `pbs` 設定形式を使う場合は、移植先の現在値を `defaults export pbs -` で取得・退避し、`NSServicesStatus` 内の下記項目だけをマージする。既存項目のほかのキーは保持する。トップレベルの `ServicesShortcutsPresent` を真にし、更新後のplistを `defaults import pbs` で読み込んでサービスを再登録する。書き戻した値を確認する。形式を確認できない場合はシステム設定から割り当てる。

   | サービスの設定項目 | 値 |
   |---|---|
   | `NSServicesStatus` 内のキー | `(null) - 添付を日本語名で保存 - runWorkflowAsService` |
   | `key_equivalent` | `~@s`（小文字のs） |
   | `enabled_services_menu` | 真 |

### 4. インストール先のアプリに許可を与える

次のコマンドで、添付を保存する前に専用アプリからmacOSの許可案内を出せる。

```sh
/usr/bin/open -g "$HOME/Applications/メール添付保存.app" --args --request-access
```

ユーザーに「システム設定を開く」を選んでもらい、「プライバシーとセキュリティ → デバイスの制御とデータへのアクセス」（macOSによっては「アクセシビリティ」）で **メール添付保存.app** をオンにする。初回実行時にメールの操作やダウンロードへの保存を求められたら、その用途の許可を選んでもらう。このサービスで右側の選択を読む権限は専用アプリに与える。WorkflowServiceRunner、ターミナル、Codexを追加する必要はない。

更新後にオンでも権限エラーが繰り返される場合は、まず実際の起動先と署名を確認する。旧版の署名との不一致が確認できた場合に限り、ユーザーに説明して `/usr/bin/tccutil reset Accessibility local.mailtools.attachment-saver` でこのアプリの当該許可だけをリセットし、上の手順で再登録する。

### 5. メールから動作確認する

- テストに使うメールをユーザーに選んでもらい、「メール → サービス → 添付を日本語名で保存」と **⌥⌘S** の両方から起動できることを確認する。
- スレッド全体を選んだ場合、**添付のあるメールが1通なら即保存、2通以上なら該当するメールだけを一覧表示**する。右側で個別に選んだメールを特定できた場合は、その1通を使う。
- **保存する添付が1個なら** `~/Downloads/` に直接保存し、同名があれば `資料 (2).pdf` のように連番にする。**複数なら** `~/Downloads/Mail-Attachments-…/` にまとめる。保存後はFinderで結果が選択される。
- 作業の最後に、テスト結果、実際にメールから確認できた操作、ユーザーの許可待ちや実機で未確認の項目があれば、その内容を報告する。
